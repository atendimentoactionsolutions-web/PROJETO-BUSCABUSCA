const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');

async function fixture(t, deliver) {
  const { CaptureQueue } = await import('../capture_queue.js');
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'buscabusca-capture-'));
  let time = 100000;
  const options = { directory, deliver, now: () => time };
  const queue = new CaptureQueue(options);
  const queues = [queue];
  // Drive retries explicitly without real-time background processing.
  queue.wake = () => {};
  t.after(() => { queues.forEach(q => q.stop()); fs.rmSync(directory, { recursive: true, force: true }); });
  return { queue, directory, advance: ms => { time += ms; }, restart() {
    queue.stop();
    const resumed = new CaptureQueue(options);
    resumed.wake = () => {};
    queues.push(resumed);
    return resumed;
  } };
}
const payload = id => ({ remoteJid: 'group@g.us', participantJid: 'supplier@s.whatsapp.net', messageId: id, timestamp: 1000, text: 'IPHONE 16 128GB PRETO R$ 5000' });

test('a failed panel request survives a process restart and resumes once', async t => {
  let calls = 0;
  const f = await fixture(t, async () => { if (++calls === 1) throw new Error('offline'); });
  f.queue.enqueue(payload('A'));
  await f.queue.run();
  assert.equal(f.queue.status().pending, 1);
  const resumed = f.restart();
  await resumed.run();
  assert.equal(calls, 1);
  f.advance(3001);
  await resumed.run();
  assert.equal(calls, 2);
  assert.equal(resumed.status().pending, 0);
  assert.ok(resumed.status().lastProcessedAt);
});

test('duplicate live and history messages stay deduplicated after restart', async t => {
  let calls = 0;
  const f = await fixture(t, async () => { calls++; });
  assert.equal(f.queue.enqueue(payload('A')), true);
  assert.equal(f.queue.enqueue(payload('A')), false);
  await Promise.all([f.queue.run(), f.queue.run()]);
  const resumed = f.restart();
  assert.equal(resumed.enqueue(payload('A')), false);
  await resumed.run();
  assert.equal(calls, 1);
  const saved = JSON.parse(fs.readFileSync(path.join(f.directory, fs.readdirSync(f.directory)[0])));
  assert.equal(saved.payload, undefined);
});

test('one rejected list remains available for review without blocking the next', async t => {
  const f = await fixture(t, async item => {
    if (item.messageId === 'A') throw Object.assign(new Error('HTTP 413'), { retryable: false });
  });
  f.queue.enqueue(payload('A')); f.queue.enqueue(payload('B'));
  await f.queue.run(); await f.queue.run();
  assert.equal(f.queue.status().failed, 1);
  assert.equal(f.queue.status().pending, 0);
  assert.equal([...f.queue.items.values()].find(i => i.status === 'FAILED').payload.messageId, 'A');
});

test('unavailable panel retains messages beyond five retries', async t => {
  const f = await fixture(t, async () => { throw new Error('offline'); });
  f.queue.enqueue(payload('A'));
  for (let i = 0; i < 8; i++) { await f.queue.run(); f.advance(60001); }
  assert.equal(f.queue.status().pending, 1);
  assert.equal([...f.queue.items.values()][0].attempts, 8);
});

test('corrupt pending records are preserved and reported without stopping healthy work', async t => {
  const f = await fixture(t, async () => {});
  f.queue.enqueue(payload('A'));
  const name = fs.readdirSync(f.directory)[0];
  fs.writeFileSync(path.join(f.directory, name), '{broken');
  const resumed = f.restart();
  assert.equal(resumed.status().failed, 1);
  assert.throws(() => resumed.enqueue(payload('A')), /ilegível/);
  resumed.enqueue(payload('B'));
  await resumed.run();
  assert.equal(resumed.status().pending, 0);
  assert.equal(fs.readFileSync(path.join(f.directory, name), 'utf8'), '{broken');
});

test('delivery times out against a real HTTP server that does not respond', async t => {
  const { deliverCapture } = await import('../capture_queue.js');
  const server = http.createServer(() => {});
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(() => { server.closeAllConnections(); server.close(); });
  await assert.rejects(deliverCapture(`http://127.0.0.1:${server.address().port}`, payload('A'), { timeoutMs: 50 }), /timeout|abort/i);
});

test('delivery requires actual parse confirmation and classifies HTTP failures', async () => {
  const { deliverCapture } = await import('../capture_queue.js');
  for (const status of [400, 413, 503]) {
    await assert.rejects(deliverCapture('http://localhost', {}, {
      fetchImpl: async () => ({ ok: false, status })
    }), error => error.retryable === (status === 503));
  }
  await assert.rejects(deliverCapture('http://localhost', {}, { fetchImpl: async () => ({ ok: true, json: async () => ({}) }) }), /não confirmou/);
});

test('image download timeout releases the queue to try other lists', async t => {
  const { withTimeout } = await import('../capture_queue.js');
  const f = await fixture(t, item => item.messageId === 'A' ? withTimeout(new Promise(() => {}), 10, 'imagem indisponível') : Promise.resolve());
  f.queue.enqueue(payload('A')); f.queue.enqueue(payload('B'));
  await f.queue.run(); await f.queue.run();
  assert.equal(f.queue.status().pending, 1);
  assert.ok(f.queue.status().lastProcessedAt);
});

test('edited messages with distinct editKey re-enqueue while identical edits deduplicate', async t => {
  const texts = [];
  const f = await fixture(t, async item => { texts.push(item.text); });
  assert.equal(f.queue.enqueue(payload('A')), true);
  assert.equal(f.queue.enqueue(payload('A')), false);
  assert.equal(f.queue.enqueue({ ...payload('A'), text: 'IPHONE 16 128GB PRETO R$ 4850', editKey: 'ed1' }), true);
  assert.equal(f.queue.enqueue({ ...payload('A'), text: 'IPHONE 16 128GB PRETO R$ 4850', editKey: 'ed1' }), false);
  await f.queue.run();
  await f.queue.run();
  assert.deepEqual(texts, [
    'IPHONE 16 128GB PRETO R$ 5000',
    'IPHONE 16 128GB PRETO R$ 4850',
  ]);
});

test('history keeps the original edit time and allows a later return to an earlier price', async t => {
  const { supplierEventTime } = await import('../capture_queue.js');
  const morning = 1795435200, noon = morning + 10800;
  assert.equal(supplierEventTime({protocolMessage: {timestampMs: noon * 1000}}, morning), noon);
  assert.equal(supplierEventTime({editedMessage: {}}, noon), noon);
  assert.equal(supplierEventTime({}, undefined), 0);
  const f = await fixture(t, async () => {});
  const offer = { ...payload('A'), editKey: 'same-content', timestamp: noon };
  assert.equal(f.queue.enqueue(offer), true);
  assert.equal(f.queue.enqueue(offer), false);
  assert.equal(f.queue.enqueue({ ...offer, timestamp: noon + 3600 }), true);
});

test('text-only lists are prioritized ahead of slower image/OCR messages', async t => {
  const order = [];
  const f = await fixture(t, async item => { order.push(item.messageId); });
  f.queue.stop();
  f.queue.stopped = false;
  // Enqueue two image messages first, then a text price list
  f.queue.save({ id: 'a'.repeat(64), payload: { ...payload('IMG1'), mediaMessage: '{"key":{"id":"IMG1"}}' }, status: 'PENDING', attempts: 0, nextAttempt: 0, updatedAt: 1 });
  f.queue.save({ id: 'b'.repeat(64), payload: { ...payload('IMG2'), hasImage: true }, status: 'PENDING', attempts: 0, nextAttempt: 0, updatedAt: 2 });
  f.queue.save({ id: 'c'.repeat(64), payload: payload('TXT1'), status: 'PENDING', attempts: 0, nextAttempt: 0, updatedAt: 3 });
  await f.queue.run();
  await f.queue.run();
  await f.queue.run();
  assert.deepEqual(order, ['TXT1', 'IMG1', 'IMG2']);
});

test('text is published while an unrelated image is still in OCR, without overtaking its edit', async t => {
  let finishImage;
  const imageGate = new Promise(resolve => { finishImage = resolve; });
  const started = [];
  const f = await fixture(t, async item => {
    started.push(item.messageId + (item.editKey || ''));
    if (item.messageId === 'IMG') await imageGate;
  });
  f.queue.enqueue({ ...payload('IMG'), mediaMessage: '{}' });
  const imageRun = f.queue.run();
  await Promise.resolve();
  f.queue.enqueue({ ...payload('IMG'), editKey: 'edit1' });
  f.queue.enqueue(payload('TEXT'));
  await f.queue.run();
  assert.deepEqual(started, ['IMG', 'TEXT']);
  assert.equal(f.queue.status().pending, 2);
  finishImage();
  await imageRun;
  await f.queue.run();
  assert.deepEqual(started, ['IMG', 'TEXT', 'IMGedit1']);
  assert.equal(f.queue.status().pending, 0);
});

test('automatic wake starts text delivery during an active media delivery', async t => {
  const { CaptureQueue } = await import('../capture_queue.js');
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'buscabusca-capture-live-'));
  let releaseMedia;
  const mediaGate = new Promise(resolve => { releaseMedia = resolve; });
  let mediaStarted;
  const startedGate = new Promise(resolve => { mediaStarted = resolve; });
  let textDelivered;
  const textGate = new Promise(resolve => { textDelivered = resolve; });
  const queue = new CaptureQueue({ directory, deliver: async item => {
    if (item.messageId === 'IMG') { mediaStarted(); await mediaGate; }
    if (item.messageId === 'TEXT') textDelivered();
  }});
  t.after(() => { releaseMedia(); queue.stop(); fs.rmSync(directory, { recursive: true, force: true }); });
  queue.enqueue({ ...payload('IMG'), mediaMessage: '{}' });
  await Promise.race([startedGate, new Promise((_, reject) => setTimeout(() => reject(new Error('mídia não iniciou')), 500))]);
  queue.enqueue(payload('TEXT'));
  await Promise.race([textGate, new Promise((_, reject) => setTimeout(() => reject(new Error('texto aguardou OCR')), 500))]);
  assert.equal(queue.status().pending, 1);
  releaseMedia();
  for (let i = 0; i < 20 && queue.status().pending; i++) await new Promise(resolve => setTimeout(resolve, 10));
  assert.equal(queue.status().pending, 0);
});
