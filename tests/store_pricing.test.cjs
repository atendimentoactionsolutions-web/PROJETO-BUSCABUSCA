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
test('percent and fixed margins without commercial rounding',async()=>{
  const {applyMargin}=await import('../web/store-pricing.js');
  assert.equal(applyMargin(4999,{type:'percent',value:12.5}),5623.88);
  assert.equal(applyMargin(4999,{type:'fixed',value:351}),5350);
  assert.equal(applyMargin(4999,{type:'percent',value:0}),4999);
});
test('invalid or negative rules fall back to safe defaults',async()=>{
  const {sanitizeRules}=await import('../web/store-pricing.js');
  const r=sanitizeRules({default:{type:'percent',value:-3},categories:{iphone:{type:'x',value:2},mac:{type:'fixed',value:200}},models:{'  IPHONE   16 ':{type:'fixed',value:'150'}}});
  assert.deepEqual(r,{default:{type:'percent',value:0},categories:{mac:{type:'fixed',value:200}},models:{'iphone 16':{type:'fixed',value:150}}});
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
  assert.deepEqual(rows.map(r=>r.label),['À vista','Débito','Crédito 1x','12x']);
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
  assert.deepEqual(paymentOptions(1000,fees).map(r=>r.label),['À vista','Crédito 1x','18x']);
  assert.equal(activeFees(fees).debit,null);
  fees.credit[21].on=true;
  assert.equal(bestInstallment(1000,fees).n,21);
});
