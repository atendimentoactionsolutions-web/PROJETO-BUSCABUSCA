const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const http=require('node:http');
const express=require('express');
const source=fs.readFileSync('whatsapp_bridge.js','utf8');
let projectInviteDecision;
test.before(async()=>{({projectInviteDecision}=await import('../invite_policy.js'));});
test('bridge rejects browser and DNS-rebinding requests while accepting local JSON calls', async () => {
  const app = express();
  const guard = source.slice(source.indexOf('function protectBridgeFromBrowser'), source.indexOf('\napp.use(protectBridgeFromBrowser)'));
  const context = { PORT: 0 };
  vm.createContext(context);
  vm.runInContext(guard, context);
  app.use(context.protectBridgeFromBrowser);
  let processed = 0;
  app.post('/api/join-pending-invites', (_req, res) => { processed++; res.json({ ok: true }); });
  app.get('/api/status', (_req, res) => res.json({ ok: true }));
  const server = await new Promise(resolve => {
    const listener = app.listen(0, '127.0.0.1', () => resolve(listener));
  });
  context.PORT = server.address().port;
  const request = (method, path, headers = {}) => new Promise((resolve, reject) => {
    const req = http.request({ hostname: '127.0.0.1', port: context.PORT, method, path, headers }, res => {
      res.resume();
      res.on('end', () => resolve(res.statusCode));
    });
    req.on('error', reject);
    req.end(method === 'POST' ? '{}' : undefined);
  });
  try {
    const post = headers => request('POST', '/api/join-pending-invites', headers);
    assert.equal(await post({ 'Content-Type': 'application/json' }), 200);
    assert.equal(await post({ 'Content-Type': 'text/plain', Origin: 'https://malicioso.example' }), 403);
    assert.equal(await post({ 'Content-Type': 'text/plain', Origin: 'null' }), 403);
    assert.equal(await post({ 'Content-Type': 'text/plain' }), 415);
    assert.equal(await post({ 'Content-Type': 'application/json', 'Sec-Fetch-Site': 'same-origin' }), 403);
    assert.equal(await request('GET', '/api/status', { Referer: 'https://malicioso.example/' }), 403);
    assert.equal(await request('GET', '/api/status', { Host: `malicioso.example:${context.PORT}` }), 403);
    assert.equal(await request('GET', '/api/status'), 200);
    assert.equal(processed, 1);
  } finally {
    await new Promise((resolve, reject) => server.close(error => error ? reject(error) : resolve()));
  }
});
const archiveSource=source.slice(source.indexOf('async function archiveChatJid'),source.indexOf('// Solicita ao WhatsApp'));
function setup(message){
  const calls=[];
  const context={waSocket:{chatModify:async (...args)=>calls.push(args)},socketGeneration:1,connectionStatus:'CONNECTED',stopping:false,runPacedWhatsAppRequest:async(_socket,_generation,_label,action)=>{await action();return true},chatLastMsgMap:new Map(message?[['chat@g.us',message]]:[]),realMessageAnchorsMap:new Map(),archiveInFlight:new Map(),archivedMessageIds:new Map(),groupSubjectCache:new Map(),isSafeGroupName:()=>true,isInviteBlocked:()=>false,registerMonitoredArchivedChat(){},saveMonitoredArchived(){},addLog(){}};
  vm.createContext(context);vm.runInContext(archiveSource,context);
  return {context,calls};
}
test('archive never sends invented state when no message is available',async()=>{
  const {context,calls}=setup();
  assert.equal(await context.archiveChatJid('chat@g.us','','','',true),false);
  assert.equal(calls.length,0);
});
test('archive uses the real message id and participant',async()=>{
  const {context,calls}=setup({key:{id:'REAL_ID',fromMe:false,participant:'sender@s.whatsapp.net'},messageTimestamp:12345});
  assert.equal(await context.archiveChatJid('chat@g.us'),true);
  assert.equal(calls[0][0].lastMessages[0].key.id,'REAL_ID');
  assert.equal(calls[0][0].lastMessages[0].key.participant,'sender@s.whatsapp.net');
});
test('archive skips a previously fabricated anchor',async()=>{
  const {context,calls}=setup({key:{id:'ARCHIVE_123'},messageTimestamp:12345});
  await context.archiveChatJid('chat@g.us','','','',true);
  assert.equal(calls.length,0);
});
test('duplicate archive events share a request and do not write the same state again',async()=>{
  const {context,calls}=setup({key:{id:'REAL',fromMe:false},messageTimestamp:12345});
  await Promise.all([context.archiveChatJid('chat@g.us'),context.archiveChatJid('chat@g.us')]);
  await context.archiveChatJid('chat@g.us');
  assert.equal(calls.length,1);
});
test('blocked groups never trigger archive writes',async()=>{
  const {context,calls}=setup({key:{id:'REAL'},messageTimestamp:12345});
  context.isInviteBlocked=()=>true;
  assert.equal(await context.archiveChatJid('chat@g.us'),false);
  assert.equal(calls.length,0);
});
const reconnectSource=source.slice(source.indexOf('function scheduleReconnect'),source.indexOf('let connectionStatus'));
test('duplicate reconnect events schedule one connection attempt',()=>{
  let callback;let scheduled=0;let starts=0;
  const context={stopping:false,reconnectTimer:null,setTimeout(fn){callback=fn;scheduled++;return 123},startWhatsApp(){starts++}};
  vm.createContext(context);vm.runInContext(reconnectSource,context);
  context.scheduleReconnect(100);context.scheduleReconnect(100);
  assert.equal(scheduled,1);callback();assert.equal(starts,1);assert.equal(context.reconnectTimer,null);
});
const pacedQueueSource=source.slice(source.indexOf('function createPacedQueue'),source.indexOf('const pacedWhatsAppRequest'));
test('paced WhatsApp requests are serialized and spaced',async()=>{
  const context={Date,Promise,setTimeout};vm.createContext(context);vm.runInContext(pacedQueueSource,context);
  const enqueue=context.createPacedQueue(50),started=[];
  await Promise.all([1,2,3].map(()=>enqueue(async()=>started.push(Date.now()))));
  assert.equal(started.length,3);
  assert.ok(started[1]-started[0]>=40);
  assert.ok(started[2]-started[1]>=40);
});
const deepScanDueSource=source.slice(source.indexOf('function isDeepScanDue'),source.indexOf('async function deepScanAllArchivedAndCommunities'));
test('a recent persisted deep scan prevents reconnect scans, but a new day remains eligible',()=>{
  const context={lastDeepScanAt:1000,lastDeepScanDay:'day-1',DEEP_SCAN_INTERVAL_MS:45*60*1000};
  vm.createContext(context);vm.runInContext(deepScanDueSource,context);
  assert.equal(context.isDeepScanDue('day-1',1000+20*60*1000),false);
  assert.equal(context.isDeepScanDue('day-1',1000+45*60*1000),true);
  assert.equal(context.isDeepScanDue('day-2',1000+20*60*1000),true);
});
test('outbound supplier messaging routes and acknowledgments are absent',()=>{
  assert.equal(source.includes("app.post('/api/send'"),false);
  const withoutSecurityAlerts = source.replace(/async function deliverSecurityAlerts\(\)[\s\S]*?const securityAlertsTimer/, '');
  assert.equal(withoutSecurityAlerts.includes('waSocket.sendMessage('),false);
  assert.equal(source.includes('/api/internal/message-ack'),false);
  assert.match(source,/app\.post\('\/api\/join-community'/);
});
const inviteSource=source.slice(source.indexOf('function parseManualInvite'),source.indexOf('async function processInviteCode'));
test('manual invites accept valid codes and links, rejecting unrelated URLs',()=>{
  const context={URL};vm.createContext(context);vm.runInContext(inviteSource,context);
  const code='AbCdEfGhIjKlMnOpQrStUv';
  assert.equal(context.parseManualInvite(code),code);
  assert.equal(context.parseManualInvite('https://chat.whatsapp.com/'+code+'?mode=invite'),code);
  assert.equal(context.parseManualInvite('chat.whatsapp.com/invite/'+code),code);
  assert.equal(context.parseManualInvite('https://example.com/'+code),null);
  assert.equal(context.parseManualInvite('not an invite'),null);
});
test('invite errors distinguish expired links, restrictions and limits',()=>{
  const context={URL};vm.createContext(context);vm.runInContext(inviteSource,context);
  assert.match(context.inviteErrorMessage({output:{statusCode:404}}),/expirou/);
  assert.match(context.inviteErrorMessage({output:{statusCode:403}}),/administrador/);
  assert.match(context.inviteErrorMessage({output:{statusCode:429}}),/limitou/);
});
const extractionSource=source.slice(source.indexOf('function extractInviteCodesFromMessage'),source.indexOf('function findNativeGroupInvite'));
test('invites are extracted from captions and native messages, excluding quoted messages and lookalike hosts',()=>{
  const context={Buffer};vm.createContext(context);vm.runInContext(extractionSource,context);
  const code='AbCdEfGhIjKlMnOpQrStUv';
  assert.deepEqual([...context.extractInviteCodesFromMessage({imageMessage:{caption:'Entre: https://chat.whatsapp.com/'+code}})],[code]);
  assert.deepEqual([...context.extractInviteCodesFromMessage({groupInviteMessage:{inviteCode:code}})],[code]);
  assert.equal(context.extractInviteCodesFromMessage({extendedTextMessage:{text:'ok',contextInfo:{quotedMessage:{conversation:'https://chat.whatsapp.com/'+code}}}}).length,0);
  assert.equal(context.extractInviteCodesFromMessage({conversation:'https://evilchat.whatsapp.com/'+code}).length,0);
});
const supplierInviteSource=source.slice(source.indexOf('function enqueueSupplierInvites'),source.indexOf('async function inspectIncomingMessage'));
test('automatic entry is triggered only for known suppliers, never own messages',()=>{
  const queued=[];const context={loadKnownSuppliers(){},resolveLidJid:jid=>jid,isKnownSupplierJid:jid=>jid==='supplier@s.whatsapp.net',extractInviteCodesFromMessage:()=>['ABC'],joinedCommunitiesMap:new Map(),inviteQueue:{enqueue:item=>{queued.push(item);return true}},contactNameCache:new Map(),addLog(){}};
  vm.createContext(context);vm.runInContext(supplierInviteSource,context);
  context.enqueueSupplierInvites({key:{remoteJid:'unknown@s.whatsapp.net'},message:{}});
  context.enqueueSupplierInvites({key:{remoteJid:'supplier@s.whatsapp.net',fromMe:true},message:{}});
  assert.equal(queued.length,0);
  context.enqueueSupplierInvites({key:{remoteJid:'supplier@s.whatsapp.net'},message:{}});
  context.enqueueSupplierInvites({key:{remoteJid:'group@g.us',participantAlt:'supplier@s.whatsapp.net'},message:{}});
  assert.equal(queued.length,2);
  context.joinedCommunitiesMap.set('ABC',{status:'ENTROU'});
  context.enqueueSupplierInvites({key:{remoteJid:'supplier@s.whatsapp.net'},message:{}});
  assert.equal(queued.length,2);
});
const processingSource=source.slice(source.indexOf('async function processInviteCode'),source.indexOf('const inviteQueue'));
function inviteContext(socket){
  const context={projectInviteDecision,isKnownSupplierJid:()=>true,isInviteBlocked:()=>false,waSocket:socket,connectionStatus:'CONNECTED',joinedCommunitiesMap:new Map(),pendingInviteCodes:new Set(),saveJoinedCommunities(){},registerMonitoredArchivedChat(){},groupSubjectCache:new Map(),saveMonitoredArchived(){},archiveChatJid:async()=>false,addLog(){},inviteErrorMessage:error=>error.message};
  vm.createContext(context);vm.runInContext(processingSource,context);return context;
}
test('confirmed entry is registered and never falsely labeled archived',async()=>{
  const context=inviteContext({groupGetInviteInfo:async()=>({id:'group@g.us',subject:'Supplier Group'}),groupAcceptInvite:async()=>'group@g.us'});
  const result=await context.processInviteCode('ABC');
  assert.equal(result.status,'ENTROU');
  assert.equal(context.joinedCommunitiesMap.size,1);
  assert.equal(context.pendingInviteCodes.size,0);
});
test('a missing join confirmation is not success; admin approval is a separate state',async()=>{
  let approval=false;
  const context=inviteContext({groupGetInviteInfo:async()=>({id:'group@g.us',joinApprovalMode:approval}),groupAcceptInvite:async()=>undefined});
  assert.equal((await context.processInviteCode('ABC')).status,'ERRO');
  approval=true;
  assert.equal((await context.processInviteCode('DEF')).status,'AGUARDANDO_APROVACAO');
});
test('expired invites do not get retried, network failures do',async()=>{
  let code=404;
  const context=inviteContext({groupGetInviteInfo:async()=>{throw Object.assign(new Error('failure'),{output:{statusCode:code}})}});
  assert.equal((await context.processInviteCode('ABC')).retryable,false);
  code=408;
  assert.equal((await context.processInviteCode('DEF')).retryable,true);
});
test('conflict responses require proof of current membership',async()=>{
  let member=false;
  const context=inviteContext({user:{id:'55119999:2@s.whatsapp.net'},groupGetInviteInfo:async()=>({id:'group@g.us'}),groupAcceptInvite:async()=>{throw Object.assign(new Error('conflict'),{output:{statusCode:409}})},groupMetadata:async()=>({participants:member?[{id:'55119999@s.whatsapp.net'}]:[]})});
  assert.equal((await context.processInviteCode('ABC')).status,'ERRO');
  member=true;
  assert.equal((await context.processInviteCode('DEF')).status,'ENTROU');
});

test('unrelated groups are rejected before accepting an invite, including supplier-forwarded links',async()=>{
  for(const subject of ['Desapega iPhones','Feira do rolo','Vendas Osasco e região','Capital Gain company']){
    let accepted=0;
    const context=inviteContext({groupGetInviteInfo:async()=>({id:'group@g.us',subject}),groupAcceptInvite:async()=>{accepted++;return 'group@g.us';}});
    const result=await context.processInviteCode('CODE');
    assert.equal(result.status,'FORA_ESCOPO');assert.equal(accepted,0);assert.equal(result.retryable,false);
  }
});

test('unidentified communities and explicitly blocked group IDs cannot be joined manually',async()=>{
  let accepted=0;
  const context=inviteContext({groupGetInviteInfo:async()=>({id:'group@g.us',subject:'Grupo qualquer'}),groupAcceptInvite:async()=>{accepted++;return 'group@g.us';}});
  context.isKnownSupplierJid=()=>false;
  assert.equal((await context.processInviteCode('UNKNOWN','Manual')).status,'REVISAR_ESCOPO');
  context.isKnownSupplierJid=()=>true;context.isInviteBlocked=()=>true;
  assert.equal((await context.processInviteCode('BLOCKED')).status,'FORA_ESCOPO');
  assert.equal(accepted,0);
});

test('first group message waits for its name and a blocked name never reaches ingestion', async () => {
  const start = source.indexOf('deliver: async payload =>');
  const end = source.indexOf('\n});', start);
  const names = new Map(), posted = [];
  const ctx = { groupMetaCache: names, groupSubjectCache: new Map(), groupMetaLastAttempt: new Map(),
    GROUP_METADATA_RETRY_MS: 15 * 60 * 1000,
    getGroupDetails: async () => {}, isSafeGroupName: name => name !== 'iFindz',
    isNeverArchiveGroup: () => false, isInviteBlocked: () => false, PANEL_INGEST_URL: 'panel',
    deliverCapture: async (_, body) => { posted.push(body); return { parsedCount: 0 }; } };
  const deliver = vm.runInNewContext('({' + source.slice(start,end) + '}).deliver', ctx);
  const msg = {remoteJid:'group@g.us', timestamp:Math.floor(Date.now()/1000)};
  await assert.rejects(deliver(msg), /confirmação/);
  names.set(msg.remoteJid,{subject:'iFindz'});
  await deliver(msg);
  assert.equal(posted.length,0);
  names.set(msg.remoteJid,{subject:'Grupo autorizado'});
  await deliver(msg);
  assert.equal(posted[0].groupName,'Grupo autorizado');
});
test('capture uses a known cached group name without waiting for a metadata refresh', async () => {
  const start = source.indexOf('deliver: async payload =>');
  const end = source.indexOf('\n});', start);
  const posted = [];
  const ctx = {
    groupMetaCache: new Map(),
    groupSubjectCache: new Map([['group@g.us', 'Fornecedor conhecido']]),
    groupMetaLastAttempt: new Map(),
    GROUP_METADATA_RETRY_MS: 15 * 60 * 1000,
    getGroupDetails: async () => { throw new Error('unexpected metadata lookup'); },
    isSafeGroupName: () => true,
    isNeverArchiveGroup: () => false,
    isInviteBlocked: () => false,
    PANEL_INGEST_URL: 'panel',
    deliverCapture: async (_, body) => { posted.push(body); return { parsedCount: 0 }; }
  };
  vm.createContext(ctx);
  const deliver = vm.runInContext('({' + source.slice(start, end) + '}).deliver', ctx);
  await deliver({ remoteJid: 'group@g.us', timestamp: Math.floor(Date.now() / 1000) });
  assert.equal(posted.length, 1);
  assert.equal(posted[0].groupName, 'Fornecedor conhecido');
});
test('busca avança até a mensagem mais antiga de cada conversa e reinicia na virada', () => {
  const fragment = source.slice(source.indexOf('const historyPages ='), source.indexOf("app.post('/api/search-today'"));
  const ctx = vm.createContext({getBrasiliaTimeParts: () => ({dayKey:'2026-12-02'})});
  vm.runInContext(fragment, ctx);
  const message = n => ({key:{remoteJid:'group@g.us',id:String(n)}, messageTimestamp:n});
  ctx.observeHistoryPage([message(140), message(120), message(135)]);
  assert.equal(vm.runInContext("historyPages.get('group@g.us').key.id",ctx),'120');
  ctx.resetHistorySearchDay('2026-12-03');
  assert.equal(vm.runInContext('historyPages.size',ctx),0);
});

test('security worker sends only to configured owner and acknowledges after sending', async () => {
  const alerts = [{id: 2, username: 'cliente', kind: 'contacts', observed: 1796408061, magnitude: 16,
    phone: 'untrusted', text: 'untrusted'}];
  const sent = [], acknowledged = [];
  const context = {
    stopping:false, AUTOMATION_PAUSED:false, connectionStatus:'CONNECTED', PANEL_PORT:3050,
    waSocket:{sendMessage:async (...args) => sent.push(args)}, process:{env:{}},
    fs:{existsSync:()=>true,readFileSync:()=>'5511000000000'}, path:require('node:path'),
    createHash:require('node:crypto').createHash, AbortSignal, addLog:()=>{},
    fetch:async (url, options) => {
      if (url.endsWith('/security-alerts')) return {ok:true,json:async()=>({alerts})};
      acknowledged.push(JSON.parse(options.body)); return {ok:true};
    },
  };
  vm.createContext(context);
  vm.runInContext(source.slice(source.indexOf('let securityAlertsBusy'), source.indexOf('const securityAlertsTimer')), context);
  await context.deliverSecurityAlerts();
  assert.equal(sent.length, 1);
  assert.equal(sent[0][0], '5511000000000@s.whatsapp.net');
  assert.match(sent[0][1].text, /16 fornecedores distintos/);
  assert.ok(!sent[0][1].text.includes('untrusted'));
  assert.deepEqual(acknowledged, [{id:2}]);
  alerts[0].kind = 'test';
  await context.deliverSecurityAlerts();
  assert.match(sent[1][1].text, /TESTE DE ALERTA/);
  assert.match(sent[1][1].text, /login cliente-exemplo/);
  assert.match(sent[1][1].text, /3 IPs distintos em 30 minutos/);
  context.waSocket.sendMessage = async () => { throw Error('offline'); };
  await context.deliverSecurityAlerts();
  assert.equal(acknowledged.length, 2);
});
