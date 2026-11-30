const {test}=require('node:test');
const assert=require('node:assert/strict');
const TOTAL={1:5.74,2:4.19,3:4.94,4:5.69,5:6.44,6:7.19,7:7.94,8:8.69,9:9.44,10:10.19,11:10.94,12:11.69,13:12.44,14:13.19,15:13.94,16:14.69,17:15.44,18:16.19};
const fees={debit:null,credit:Object.fromEntries(Object.entries(TOTAL).map(([n,r])=>[n,{rate:r,on:true}]))};
const duo={id:'duo::ns',model:'iPhone Duo',capacity:'256 GB',color:'Night Sky',colorKey:'NIGHT SKY',category:'iphone',price:16600};
const airpods={id:'ap3::w',model:'AirPods 3',capacity:'',color:'White',category:'airpods',price:1000};

test('money typed in pt-BR is read correctly',async()=>{
  const {parseMoney,formatMoneyInput}=await import('../web/simulator.js');
  assert.equal(parseMoney('16.600,00'),16600);
  assert.equal(parseMoney('R$ 1.000'),1000);
  assert.equal(parseMoney('16600'),16600);
  assert.equal(parseMoney('2500,5'),2500.5);
  assert.equal(parseMoney('99.90'),99.9);
  assert.equal(parseMoney(''),0);
  assert.equal(parseMoney('abc'),0);
  assert.equal(parseMoney('-50'),0);
  assert.equal(formatMoneyInput(16600),'16.600,00');
  assert.equal(formatMoneyInput(0),'');
});

test('catalog search matches every word, ignores accents and "256 GB" spacing',async()=>{
  const {searchCatalog}=await import('../web/simulator.js');
  const items=[duo,airpods,{...duo,id:'duo::b',color:'Branco'},{id:'x',model:'iPad Pro',capacity:'256 GB',color:'Prateado',price:9000}];
  assert.deepEqual(searchCatalog(items,'duo 256gb').map(i=>i.id),['duo::ns','duo::b']);
  assert.deepEqual(searchCatalog(items,'duo branco').map(i=>i.id),['duo::b']);
  assert.deepEqual(searchCatalog(items,'PRATEADO').map(i=>i.id),['x']);
  assert.equal(searchCatalog(items,'').length,4);
  assert.equal(searchCatalog(items,'',2).length,2);
});

test('simulator: unit price, quantity, extra products, discount, PIX entry and trade-in',async()=>{
  const {emptySimState,simulatorQuote,OTHER_MODEL,tradeLabel}=await import('../web/simulator.js');
  const s=emptySimState(duo);
  assert.equal(s.mainPrice,16600);
  s.mainQty=2; s.extras.push({...airpods,qty:1});
  s.discountType='fixed'; s.discountValue=200;
  s.entry=1000; s.trade={active:true,model:'iPhone 13',other:'',storage:'128GB',value:2500};
  const q=simulatorQuote(s,fees);
  assert.equal(q.subtotal,34200);
  assert.equal(q.total,34000);
  assert.equal(q.balance,30500);
  assert.equal(q.tradeLabel,'iPhone 13 128GB');
  assert.equal(q.options.length,18);
  assert.ok(Math.abs(q.options[0].each-30500/(1-0.0574))<1e-9);
  // preço editado pelo vendedor
  s.mainPrice=16000; assert.equal(simulatorQuote(s,fees).subtotal,33000);
  // troca desligada não desconta
  s.trade.active=false; assert.equal(simulatorQuote(s,fees).tradeValue,0);
  assert.equal(tradeLabel({model:OTHER_MODEL,other:' Galaxy S24 ',storage:'256GB'}),'Galaxy S24 256GB');
});

test('fee calculator: typed value without product; message has no warranty footer and no totals',async()=>{
  const {emptySimState,simulatorQuote}=await import('../web/simulator.js');
  const {simulationMessage}=await import('../web/messages.js');
  const s=emptySimState(null);
  assert.equal(simulatorQuote(s,fees).lines.length,0);
  s.mainPrice=5000;
  const msg=simulationMessage(simulatorQuote(s,fees));
  assert.ok(msg.startsWith('SIMULAÇÃO DE PARCELAMENTO\n\nValor: R$ 5.000,00\n\nValor Total À Vista (PIX): R$ 5.000,00'));
  assert.match(msg,/\nCrédito à vista: R\$/);
  assert.ok(!/garantia|nota fiscal|VALOR AVULSO|total parcelado|(^|\n)1x de/i.test(msg));
  // valor avulso + produto: só o produto define o rodapé
  s.extras.push({...airpods,qty:1});
  const both=simulationMessage(simulatorQuote(s,fees));
  assert.match(both,/1\. VALOR AVULSO/);
  assert.match(both,/2\. AIRPODS 3/);
  assert.ok(both.endsWith('Produto novo lacrado com 1 ano de garantia Apple.\nEmitimos nota fiscal.'));
});
