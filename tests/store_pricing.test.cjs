const {test}=require('node:test');
const assert=require('node:assert/strict');
const base={modelo:'IPHONE 16',categoria:'iPhones',capacidade:'128GB',condicao:'Novo / Lacrado',cor:'PRETO',preco:5000,fornecedor:'Alfa',telefone:'5511'};
test('most specific margin wins: model > category > default',async()=>{
  const {ruleFor}=await import('../web/store-pricing.js');
  const rules={default:{type:'percent',value:10},categories:{iphone:{type:'fixed',value:300}},models:{'iphone 16':{type:'percent',value:5}}};
  assert.equal(ruleFor({category:'iphone',model:'iPhone 16'},rules).source,'model');
  assert.equal(ruleFor({category:'iphone',model:'iPhone 17'},rules).source,'category');
  assert.equal(ruleFor({category:'mac',model:'MacBook Air M5'},rules).source,'default');
});
test('universal CPO category margin overrides model and name rules only when configured',async()=>{
  const {ruleFor,sanitizeRules}=await import('../web/store-pricing.js');
  const fixed=value=>({type:'fixed',value});
  const universal=sanitizeRules({
    categories:{cpo:{...fixed(750),overrideSpecific:true}},
    models:{'Apple TV 4K':fixed(500),'MacBook Pro M5 Pro ProLED 14"':fixed(4000)},
    patterns:[{match:'apple tv',...fixed(300)}],
  });
  assert.equal(ruleFor({category:'cpo',model:'Apple TV 4K'},universal).value,750);
  assert.equal(ruleFor({category:'cpo',model:'MacBook Pro M5 Pro ProLED 14"'},universal).value,750);
  assert.equal(ruleFor({category:'accessories',model:'Apple TV 4K'},universal).value,500);
  assert.deepEqual(universal.categories.cpo,{...fixed(750),overrideSpecific:true});
  const normal=sanitizeRules({categories:{cpo:fixed(750)},models:{'Apple TV 4K':fixed(500)}});
  assert.equal(ruleFor({category:'cpo',model:'Apple TV 4K'},normal).value,500);
});
test('new Mac family margins inherit legacy Mac margin until explicitly configured', async () => {
  const { ruleFor, sanitizeRules } = await import('../web/store-pricing.js');
  const fixed = value => ({ type: 'fixed', value });
  const legacy = sanitizeRules({ categories: { mac: fixed(1300), 'mac-mini': { type: 'fixed', value: 700 } } });
  assert.deepEqual(ruleFor({ category: 'mac-mini', model: 'Mac Mini M4' }, legacy), { type: 'fixed', value: 700, source: 'category' });
  assert.deepEqual(ruleFor({ category: 'mac-studio', model: 'Mac Studio M5' }, legacy), { type: 'fixed', value: 1300, source: 'category' });
});
test('percent and fixed margins without commercial rounding',async()=>{
  const {applyMargin}=await import('../web/store-pricing.js');
  assert.equal(applyMargin(4999,{type:'percent',value:12.5}),5623.88);
  assert.equal(applyMargin(4999,{type:'fixed',value:351}),5350);
  assert.equal(applyMargin(4999,{type:'percent',value:0}),4999);
});
test('invalid or negative rules fall back to safe defaults',async()=>{
  const {sanitizeRules}=await import('../web/store-pricing.js');
  const r=sanitizeRules({default:{type:'percent',value:-3},categories:{iphone:{type:'x',value:2},mac:{type:'fixed',value:200}},models:{'  IPHONE   16 ':{type:'fixed',value:'150'}}});
  assert.deepEqual(r,{default:{type:'percent',value:0},categories:{mac:{type:'fixed',value:200}},models:{'iphone 16':{type:'fixed',value:150}},patterns:[],seminovoReference:'min'});
});
test('public showcase groups carry final prices only, without offers, costs or suppliers',async()=>{
  const {groupProducts}=await import('../web/catalog.js');
  const {showcaseGroups}=await import('../web/store-pricing.js');
  const groups=showcaseGroups(groupProducts([base,{...base,preco:4800,fornecedor:'Beta'},{...base,cor:'BRANCO',preco:4900}]),{default:{type:'fixed',value:200}});
  assert.equal(groups.length,1);
  assert.deepEqual(groups[0].variants.map(v=>v.minimum),[5000,5100]);
  const raw=JSON.stringify(groups);
  for (const word of ['Alfa','Beta','5511','fornecedor','telefone','offers','cost']) assert.ok(!raw.includes(word),word);
});
test('logged showcase can show cost next to the final price',async()=>{
  const {groupProducts}=await import('../web/catalog.js');
  const {showcaseGroups}=await import('../web/store-pricing.js');
  const [group]=showcaseGroups(groupProducts([base]),{default:{type:'percent',value:10}},{includeCost:true});
  assert.equal(group.variants[0].cost,5000);
  assert.equal(group.variants[0].minimum,5500);
  assert.equal(group.rule.source,'default');
});
test('iPhone 18 Pro Max black uses the captured cost and configured margin',async()=>{
  const {groupProducts}=await import('../web/catalog.js');
  const {showcaseGroups}=await import('../web/store-pricing.js');
  const product={...base,modelo:'IPHONE 18 PRO MAX',capacidade:'256GB',cor:'PRETO',preco:8550};
  const [group]=showcaseGroups(groupProducts([product]),{models:{'iPhone 18 Pro Max':{type:'fixed',value:1300}}});
  assert.equal(group.variants[0].minimum,9850);
});
test('card fees are passed on: retailer receives the cash price',async()=>{
  const {cardTotal,bestInstallment,sanitizeFees}=await import('../web/store-pricing.js');
  assert.equal(cardTotal(1000,5),1052.63);
  assert.deepEqual(bestInstallment(1000,{credit:{1:3,6:8,12:15}}),{n:12,total:1176.47,each:98.04});
  assert.equal(bestInstallment(1000,{debit:1}),null);
  assert.deepEqual(sanitizeFees({debit:-1,credit:{0:2,3:31,4:4,21:{rate:20,on:false},22:3}}),{debit:null,credit:{4:{rate:4,on:true},21:{rate:20,on:false}}});
});
test('payment simulation lists cash, debit and configured credit installments with the fee passed on',async()=>{
  globalThis.document ??= undefined;
  const {paymentOptions}=await import('../web/showcase-ui.js');
  const rows=paymentOptions(5000,{debit:1.5,credit:{1:3,12:15}});
  assert.deepEqual(rows.map(r=>r.label),['À vista','Débito','Crédito à vista','12x']);
  assert.equal(rows[0].total,5000);
  assert.equal(rows[1].total,5076.14);
  assert.equal(rows[3].total,5882.35);
  assert.equal(rows[3].each,490.2);
  assert.equal(paymentOptions(5000,null).length,1);
});
test('switched-off payment methods keep their fee but are not offered',async()=>{
  const {bestInstallment,activeFees}=await import('../web/store-pricing.js');
  const {paymentOptions}=await import('../web/showcase-ui.js');
  const fees={debit:{rate:1.2,on:false},credit:{1:{rate:3,on:true},18:{rate:18,on:true},21:{rate:21,on:false}}};
  assert.deepEqual(bestInstallment(1000,fees),{n:18,total:1219.51,each:67.75});
  assert.deepEqual(paymentOptions(1000,fees).map(r=>r.label),['À vista','Crédito à vista','18x']);
  assert.equal(activeFees(fees).debit,null);
  fees.credit[21].on=true;
  assert.equal(bestInstallment(1000,fees).n,21);
});
test('admin margin table: one margin only, exception > seminovo > name rules > category > default',async()=>{
  const {ruleFor,sanitizeRules}=await import('../web/store-pricing.js');
  const fixed=value=>({type:'fixed',value});
  const R=sanitizeRules({default:fixed(500),
    categories:{seminovos:fixed(600),iphone:fixed(750),mac:fixed(1300),imac:fixed(1500),ipad:fixed(500),watch:fixed(500),airpods:fixed(400),accessories:fixed(100),cpo:{...fixed(750),overrideSpecific:true}},
    patterns:[{match:'iphone duo',...fixed(2300)},{match:'iphone 18',...fixed(1300)},{match:'macbook max',...fixed(2500)},{match:'macbook air',...fixed(1000)},
      {match:'folio',...fixed(400)},{match:'pencil',...fixed(200)},{match:'airtag 4',...fixed(350)},{match:'airtag',...fixed(100)},{match:'magic keyboard',...fixed(400)},
      {match:'smart keyboard',...fixed(400)},{match:'magic mouse',...fixed(430)},{match:'apple tv',...fixed(500)},
      {match:'ipad pro',...fixed(750)},{match:'ipad air',...fixed(750)},{match:'watch ultra',...fixed(800)},{match:'s12',...fixed(800)}],
    models:{'MacBook Pro M5 Pro ProLED 14"':fixed(4000),'MacBook Pro M5 Pro ProLED 16"':fixed(4000),
      'MacBook Pro M5 Max ProLED 14"':fixed(4500),'MacBook Pro M5 Max ProLED 16"':fixed(4500),
      'MacBook Pro M5 Max 14"':fixed(2500),'iPhone Duo':fixed(2300)}});
  const m=(model,category)=>ruleFor({model,category},R).value;
  assert.equal(m('iPhone Duo','iphone'),2300);
  assert.equal(m('iPhone 18 Pro Max','iphone'),1300);
  assert.equal(m('iPhone 17 Pro Max','iphone'),750);
  assert.equal(m('iPhone 17 Pro Max','seminovos'),600);       // seminovo vence a linha
  assert.equal(m('MacBook Pro M4 Max 16"','mac'),2500);
  assert.equal(m('MacBook Pro M5 Pro ProLED 14"','mac'),4000);
  assert.equal(m('MacBook Pro M5 Pro ProLED 16"','mac'),4000);
  assert.equal(m('MacBook Pro M5 Max ProLED 14"','mac'),4500);
  assert.equal(m('MacBook Pro M5 Max ProLED 16"','mac'),4500);
  assert.equal(m('MacBook Air M5 13"','mac'),1000);
  assert.equal(m('Mac Mini M4','mac'),1300);
  assert.equal(m('iMac M4','imac'),1500);
  assert.equal(m('iPad Pro M5 11" Wi-Fi','ipad'),750);
  assert.equal(m('iPad 11 A16 Wi-Fi','ipad'),500);
  assert.equal(m('Apple Watch Ultra 3','watch'),800);
  assert.equal(m('Apple Watch S12 GPS','watch'),800);
  assert.equal(m('Apple Watch SE 3','watch'),500);
  assert.equal(m('AirPods Pro 3','airpods'),400);
  assert.equal(m('AirTag (4 Pack)','accessories'),350);
  assert.equal(m('AirTag','accessories'),100);
  assert.equal(m('Apple Pencil Pro','accessories'),200);
  assert.equal(m('Smart Folio iPad Air','accessories'),400);
  assert.equal(m('Magic Mouse 2 USB-C','accessories'),430);
  assert.equal(m('Magic Keyboard iPad Pro 13"','accessories'),400);
  assert.equal(m('Cabo USB-C','accessories'),100);
  assert.equal(m('Apple TV 4K','cpo'),750);
  assert.equal(m('Produto qualquer','cpo'),750);
  assert.equal(m('iPhone 17 Pro Max','cpo'),750);
  assert.equal(m('MacBook Pro M5 Max ProLED 14"','cpo'),750);
});
test('seminovo reference: 1 offer, mean of 2, middle of 3, trimmed mean of 4+',async()=>{
  const {seminovoReference,showcaseGroups}=await import('../web/store-pricing.js');
  const {groupProducts}=await import('../web/catalog.js');
  assert.equal(seminovoReference([2550]),2550);
  assert.equal(seminovoReference([2500,2601]),2551);
  assert.equal(seminovoReference([2700,2500,2600]),2600);
  assert.equal(seminovoReference([2000,2500,2600,2700,9000]),2600);
  const s={categoria:'iPhones',capacidade:'128GB',condicao:'Seminovo',modelo:'IPHONE 15',cor:'AZUL'};
  const g=groupProducts([{...s,preco:2400,fornecedor:'A'},{...s,preco:2500,fornecedor:'B'},{...s,preco:2600,fornecedor:'C'},{...s,preco:3000,fornecedor:'D'}]);
  const [trimmed]=showcaseGroups(g,{categories:{seminovos:{type:'fixed',value:600}},seminovoReference:'trimmed'});
  const [lowest]=showcaseGroups(g,{categories:{seminovos:{type:'fixed',value:600}}});
  assert.equal(trimmed.variants[0].minimum,3150); // média de 2500 e 2600 + 600
  assert.equal(lowest.variants[0].minimum,3000);  // menor preço + 600
});
