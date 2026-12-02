const {test}=require('node:test');
const assert=require('node:assert/strict');
const TOTAL={1:5.74,2:4.19,3:4.94,4:5.69,5:6.44,6:7.19,7:7.94,8:8.69,9:9.44,10:10.19,11:10.94,12:11.69,13:12.44,14:13.19,15:13.94,16:14.69,17:15.44,18:16.19};
const fees={debit:null,credit:Object.fromEntries(Object.entries(TOTAL).map(([n,r])=>[n,{rate:r,on:true}]))};
const iphone={model:'iPhone 17 Pro Max',capacity:'256 GB',color:'Laranja',category:'iphone',price:8200};
test('quote: discount, PIX entry and trade-in are deducted before the card; fee is passed on by division',async()=>{
  const {computeQuote}=await import('../web/messages.js');
  const q=computeQuote({items:[{...iphone,qty:2}],discount:{type:'percent',value:5},entry:1000,trade:{active:true,label:'IPHONE 14 PRO',value:2500},fees});
  assert.equal(q.subtotal,16400); assert.equal(q.discountValue,820); assert.equal(q.total,15580);
  assert.equal(q.balance,12080);
  assert.equal(q.options.length,18);
  const one=q.options[0], twelve=q.options[11];
  assert.ok(Math.abs(one.total-12080/(1-0.0574))<1e-9);          // não é saldo × (1 + taxa)
  assert.ok(Math.abs(twelve.each-12080/(1-0.1169)/12)<1e-9);
  assert.ok(one.total>q.options[1].total);                         // 1x mais caro que 2x, preservado
});
test('quote limits: percent discount capped at 100, deductions never make the balance negative, no balance = no options',async()=>{
  const {computeQuote}=await import('../web/messages.js');
  assert.equal(computeQuote({items:[{...iphone,qty:1}],discount:{type:'percent',value:150},fees}).total,0);
  const q=computeQuote({items:[{...iphone,qty:1}],entry:5000,trade:{active:true,value:9000},fees});
  assert.equal(q.entryValue,5000); assert.equal(q.tradeValue,3200); assert.equal(q.balance,0); assert.equal(q.options.length,0);
  assert.equal(computeQuote({items:[{...iphone,qty:1}],trade:{active:false,value:9000},fees}).balance,8200);
});
test('simulation message follows the agreed template and hides internal numbers',async()=>{
  const {computeQuote,simulationMessage}=await import('../web/messages.js');
  const one=simulationMessage(computeQuote({items:[{...iphone,qty:1}],fees}));
  assert.ok(one.startsWith('SIMULAÇÃO DE PARCELAMENTO\n\nProduto: IPHONE 17 PRO MAX (256GB)\nQuantidade: 1 unidade\nCor: Laranja\n\nValor Total À Vista (PIX): R$\u00a08.200,00'));
  assert.ok(!one.includes('Preço Unitário'));       // só com quantidade > 1
  assert.ok(!one.includes('Desconto') && !one.includes('Troca') && !one.includes('Entrada') && !one.includes('Saldo'));
  for (let n=2;n<=18;n++) assert.match(one,new RegExp(`\\n${n}x de R\\$`));
  assert.match(one,/OPÇÕES DE PARCELAMENTO NO CARTÃO:\n\nCrédito à vista: R\$\s8\.699,34\n2x de R\$/);
  assert.ok(!/(^|\n)1x de|total parcelado|\(total/i.test(one));
  assert.ok(one.endsWith('Produto novo lacrado com 1 ano de garantia Apple.\nEmitimos nota fiscal.'));
  assert.ok(!/%|margem|custo|DFU/i.test(one.replace('(PIX)','')));
  const used={model:'iPhone 15',capacity:'128 GB',color:'Azul',category:'seminovos',price:3150,qty:1};
  assert.ok(!/garantia|nota fiscal/i.test(simulationMessage(computeQuote({items:[used],fees}))));
  const many=simulationMessage(computeQuote({items:[{...iphone,qty:2},used],discount:{type:'fixed',value:100},entry:500,fees}));
  assert.match(many,/PRODUTOS DA COTAÇÃO:\n\n1\. IPHONE 17 PRO MAX \(256GB\)\nQuantidade: 2 unidades\nCor: Laranja\nPreço unitário: R\$\s8\.200,00\nSubtotal: R\$\s16\.400,00/);
  assert.match(many,/\n\nDesconto: - R\$\s100,00\n\nValor Total À Vista \(PIX\): R\$\s19\.450,00\n\nEntrada em PIX: - R\$\s500,00\n\nSaldo a Parcelar no Cartão: R\$\s18\.950,00/);
  assert.ok(many.endsWith('Garantia: 1 ano Apple para produtos novos lacrados e 90 dias da loja para seminovos.\nEmitimos nota fiscal.'));
});
test('card and price lists use the agreed format; cost list has no commercial footer',async()=>{
  const {cardMessage,priceListMessage}=await import('../web/messages.js');
  const mac={model:'MacBook Air M5 13"',capacity:'16 GB RAM · 512 GB',category:'mac',variants:[{color:'Prata',minimum:9200}]};
  assert.equal(cardMessage(mac),'MACBOOK AIR M5 13" 16GB 512GB\n\nPrata • R$\u00a09.200,00\n\nProduto novo lacrado com 1 ano de garantia Apple.\nEmitimos nota fiscal.\n\nValores válidos para pagamento à vista.\nConsulte opções de parcelamento no cartão.');
  const usedCard=cardMessage({model:'iPhone 15',capacity:'128 GB',category:'seminovos',variants:[{color:'Azul',minimum:3150}]});
  assert.ok(!usedCard.includes('lacrado') && usedCard.endsWith('Consulte opções de parcelamento no cartão.'));
  const rows=[{category:'seminovos',model:'iPhone 15',capacity:'128 GB',color:'Azul',price:3150},{category:'iphone',model:'iPhone 17',capacity:'256 GB',color:'Preto',price:5950}];
  const list=priceListMessage(rows);
  assert.ok(list.startsWith('-----------------\nIPHONES NOVOS\n-----------------\n\nIPHONE 17 256GB\n\nPreto • R$'));
  assert.match(list,/-----------------\nIPHONES SEMINOVOS\n-----------------/);
  assert.ok(list.indexOf('IPHONES NOVOS') < list.indexOf('IPHONES SEMINOVOS'));
  assert.ok(list.indexOf('1 ano de garantia Apple.') < list.indexOf('IPHONES SEMINOVOS'));
  assert.equal(list.split('Emitimos nota fiscal.').length - 1, 2);
  assert.ok(list.endsWith('3 meses de garantia da loja.\nEmitimos nota fiscal.\nParcelamos em até 18x. Consulte as taxas da maquininha.'));
  const cost=priceListMessage(rows,{cost:true});
  assert.ok(!/garantia|nota fiscal|à vista/i.test(cost));
});

test('priceListMessage exports all 11 categories in exact catalog order from iPhones Novos through CPO',async()=>{
  const {priceListMessage}=await import('../web/messages.js');
  const shuffled=[
    {category:'cpo',model:'iPhone 14',capacity:'128 GB',color:'Preto',price:3200},
    {category:'accessories',model:'Apple Pencil Pro',capacity:'',color:'Branco',price:750},
    {category:'seminovos',model:'iPhone 15',capacity:'128 GB',color:'Azul',price:2600},
    {category:'airpods',model:'AirPods Pro 3',capacity:'',color:'Branco',price:1400},
    {category:'watch',model:'Apple Watch Ultra 4 GPS + Cellular',capacity:'49MM',color:'Preto',price:5200},
    {category:'ipad',model:'iPad Mini A20 Pro 8.5" Wi-Fi',capacity:'128 GB',color:'Estelar',price:5600},
    {category:'imac',model:'iMac M4 24"',capacity:'16GB RAM · 256GB',color:'Prata',price:9500},
    {category:'mac',model:'MacBook Air M5 13"',capacity:'16GB RAM · 512GB',color:'Prata',price:7850},
    {category:'mac-mini',model:'Mac Mini M4',capacity:'16GB RAM · 256GB',color:'Prata',price:5950},
    {category:'mac-studio',model:'Mac Studio M5 Max',capacity:'64GB RAM · 1TB',color:'Prata',price:18000},
    {category:'iphone',model:'iPhone 18 Pro Max',capacity:'256 GB',color:'Glacier',price:8600},
  ];
  const list=priceListMessage(shuffled);
  const sections=[...list.matchAll(/-----------------\n(.+)\n-----------------/g)].map(m=>m[1]);
  assert.deepEqual(sections,[
    'IPHONES NOVOS',
    'IPHONES SEMINOVOS',
    'MACBOOK',
    'IMAC',
    'MAC MINI',
    'MAC STUDIO',
    'IPAD',
    'APPLE WATCH',
    'AIRPODS',
    'ACESSÓRIOS',
    'CPO',
  ]);
  assert.ok(list.includes('IPHONE 18 PRO MAX 256GB'));
  assert.ok(list.includes('IPHONE 14 128GB'));
});
