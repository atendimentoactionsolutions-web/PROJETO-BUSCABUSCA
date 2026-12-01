const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('whatsapp_bridge.js', 'utf8');
const watchdog = source.slice(source.indexOf('async function checkConnectionHealth'), source.indexOf('const connectionWatchdog'));

function fixture() {
  const scheduled = [];
  const context = {
    stopping: false, AUTOMATION_PAUSED: false, watchdogBusy: false,
    connectionStatus: 'CONNECTED', connecting: false, reconnectTimer: null,
    lastDisconnectReason: null, DisconnectReason: { connectionReplaced: 440 },
    connectionChangedAt: Date.now(), socketGeneration: 1,
    waSocket: { sendPresenceUpdate: async () => {} },
    setTimeout, clearTimeout, addLog() {},
    scheduleReconnect: delay => scheduled.push(delay),
    setConnectionStatus: value => { context.connectionStatus = value; }
  };
  vm.createContext(context); vm.runInContext(watchdog, context);
  return { context, scheduled };
}
test('a connecting state that never finishes is retried', async () => {
  const { context, scheduled } = fixture();
  context.connectionStatus = 'CONNECTING'; context.connectionChangedAt = Date.now() - 121000;
  await context.checkConnectionHealth();
  assert.equal(context.connectionStatus, 'DISCONNECTED'); assert.equal(scheduled.length, 1);
});
test('an old heartbeat cannot disconnect the replacement socket', async () => {
  const { context, scheduled } = fixture();
  let reject;
  context.waSocket.sendPresenceUpdate = () => new Promise((_, fail) => { reject = fail; });
  const checking = context.checkConnectionHealth();
  context.socketGeneration++;
  reject(new Error('old socket closed'));
  await checking;
  assert.equal(context.connectionStatus, 'CONNECTED'); assert.equal(scheduled.length, 0);
});
test('failed heartbeat reconnects the active socket, but does not fight another instance', async () => {
  const { context, scheduled } = fixture();
  context.waSocket.sendPresenceUpdate = async () => { throw new Error('offline'); };
  await context.checkConnectionHealth();
  assert.equal(scheduled.length, 1);
  context.lastDisconnectReason = { code: 440 };
  await context.checkConnectionHealth();
  assert.equal(scheduled.length, 1);
});
test('waiting for QR and administrative pause never trigger forced reconnects', async () => {
  const { context, scheduled } = fixture();
  context.connectionChangedAt = Date.now() - 900000;
  context.connectionStatus = 'QR_READY'; await context.checkConnectionHealth();
  context.connectionStatus = 'DISCONNECTED'; context.AUTOMATION_PAUSED = true; await context.checkConnectionHealth();
  assert.equal(scheduled.length, 0);
});

const versionResolverSource = source.slice(
  source.indexOf('async function resolveWhatsAppVersion'),
  source.indexOf('async function startWhatsApp')
);

test('resolveWhatsAppVersion fetches latest WA Web version, caches it, and refreshes on forceRefresh (405)', async () => {
  let calls = 0;
  const logs = [];
  const versions = [
    { version: [2, 3000, 1056670190], isLatest: true },
    { version: [2, 3000, 1057000001], isLatest: true }
  ];
  const ctx = {
    cachedWaWebVersion: null,
    cachedWaWebVersionAt: 0,
    WA_WEB_VERSION_TTL_MS: 6 * 60 * 60 * 1000,
    withTimeout: p => p,
    fetchLatestWaWebVersion: async () => versions[calls++],
    fetchLatestBaileysVersion: async () => ({ version: [2, 3000, 1043857760], isLatest: true }),
    addLog: msg => logs.push(msg),
    Date,
    Array,
    Number
  };
  vm.createContext(ctx);
  vm.runInContext(versionResolverSource, ctx);

  const first = await ctx.resolveWhatsAppVersion(false);
  assert.deepEqual(first, [2, 3000, 1056670190]);
  const cached = await ctx.resolveWhatsAppVersion(false);
  assert.deepEqual(cached, [2, 3000, 1056670190]);
  assert.equal(calls, 1);

  const refreshed = await ctx.resolveWhatsAppVersion(true);
  assert.deepEqual(refreshed, [2, 3000, 1057000001]);
  assert.equal(calls, 2);
  assert.equal(logs.length, 2);
});

test('resolveWhatsAppVersion falls back to cached or Baileys version when WA Web fetch fails', async () => {
  const ctx = {
    cachedWaWebVersion: null,
    cachedWaWebVersionAt: 0,
    WA_WEB_VERSION_TTL_MS: 6 * 60 * 60 * 1000,
    withTimeout: p => p,
    fetchLatestWaWebVersion: async () => { throw new Error('network down'); },
    fetchLatestBaileysVersion: async () => ({ version: [2, 3000, 1043857760], isLatest: true }),
    addLog() {},
    Date,
    Array,
    Number
  };
  vm.createContext(ctx);
  vm.runInContext(versionResolverSource, ctx);

  const fallback = await ctx.resolveWhatsAppVersion(false);
  assert.deepEqual(fallback, [2, 3000, 1043857760]);
  assert.match(source, /statusCode === 405/);
  assert.match(source, /\.\.\.\(waVersion \? \{ version: waVersion \} : \{\}\)/);
  assert.match(source, /CB:ib,,offline_preview/);
  assert.match(source, /offline_batch/);
  assert.match(source, /CB:ib,,offline/);
});
