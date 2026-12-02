const {test}=require('node:test');
const assert=require('node:assert/strict');
const b={categoria:'iPhones',capacidade:'256GB',condicao:'Novo / Lacrado',fornecedor:'Fornecedor Secreto',telefone:'5511999990000'};
const products=[
  {...b,modelo:'IPHONE 17',cor:'PRETO',preco:5200},
  {...b,modelo:'IPHONE 17',cor:'LAVANDA',preco:5250},
  {...b,modelo:'IPHONE 15',condicao:'Seminovo',cor:'AZUL',preco:2550,capacidade:'128GB'},
];
test('export scopes: all, one category and hand-picked values',async()=>{
  const {groupProducts}=await import('../web/catalog.js');
  const {exportRows,initialExportScope,variantId}=await import('../web/export.js');
  const groups=groupProducts(products);
  assert.equal(exportRows(groups,{type:'all'}).length,3);
  const scope = initialExportScope(undefined, 'seminovos');
  assert.equal(scope, 'category');
  const seminovos = exportRows(groups,{type:scope,category:'seminovos'});
  assert.deepEqual(seminovos.map(r=>r.model),['iPhone 15']);
  assert.ok(seminovos.every(row=>row.category==='seminovos'));
  assert.equal(initialExportScope('all','seminovos'),'all');
  assert.equal(initialExportScope('selected','seminovos'),'selected');
  const iphone17=groups.find(g=>g.model==='iPhone 17');
  const picked=new Set([variantId(iphone17,iphone17.variants[1])]);
  const rows=exportRows(groups,{type:'selected',ids:picked});
  assert.deepEqual(rows.map(r=>[r.model,r.color,r.price]),[['iPhone 17',iphone17.variants[1].color,5250]]);
  assert.equal(exportRows(groups,{type:'selected',ids:new Set()}).length,0);
});
test('MacBook, iMac, Mac Mini and Mac Studio stay in distinct export sections', async () => {
  const { groupProducts } = await import('../web/catalog.js');
  const { exportRows, exportText, exportCsv } = await import('../web/export.js');
  const groups = groupProducts([
    { ...b, modelo: 'MACBOOK AIR M5 13"', categoria: 'MacBook & iMac', capacidade: '16/512GB', cor: 'PRATA', preco: 8000 },
    { ...b, modelo: 'IMAC M4 24"', categoria: 'MacBook & iMac', capacidade: '16/256GB', cor: 'PRATA', preco: 9500 },
    { ...b, modelo: 'MAC MINI M4', categoria: 'MacBook & iMac', capacidade: '16/256GB', cor: 'PRATA', preco: 5950 },
    { ...b, modelo: 'MAC STUDIO M5 MAX', categoria: 'MacBook & iMac', capacidade: '64/1TB', cor: 'PRATA', preco: 18000 },
  ]);
  const miniRows = exportRows(groups, { type: 'category', category: 'mac-mini' });
  assert.equal(miniRows.length, 1);
  assert.equal(miniRows[0].categoryLabel, 'Mac Mini');
  assert.equal(miniRows[0].model, 'Mac Mini M4');
  assert.match(exportText(miniRows), /MAC MINI/);
  assert.match(exportCsv(miniRows), /Mac Mini;Mac Mini M4;16GB RAM · 256GB/);
  const allRows = exportRows(groups, { type: 'all' });
  assert.deepEqual(allRows.map(row => row.category), ['mac', 'imac', 'mac-mini', 'mac-studio']);
});
test('store prices and installments flow into text and spreadsheet without suppliers',async()=>{
  const {groupProducts}=await import('../web/catalog.js');
  const {showcaseGroups,bestInstallment}=await import('../web/store-pricing.js');
  const {exportRows,exportText,exportCsv}=await import('../web/export.js');
  const fees={credit:{12:{rate:15,on:true}}};
  const groups=showcaseGroups(groupProducts(products),{default:{type:'fixed',value:300}});
  const rows=exportRows(groups,{type:'all'},{cardOf:p=>bestInstallment(p,fees)});
  assert.deepEqual(rows.map(r=>r.price),[5500,5550,2850]);
  const text=exportText(rows,{title:'Loja Demo',date:new Date(2026,10,30)});
  assert.match(text,/\*Loja Demo\*/);
  assert.match(text,/IPHONES NOVOS/);
  assert.match(text,/R\$\s5\.500 \(ou 12x de R\$\s539,22\)/);
  const csv=exportCsv(rows,{priceLabel:'Preço à vista'});
  assert.ok(csv.startsWith('﻿Categoria;Modelo;Armazenamento;Cor;Preço à vista;Parcelas'));
  assert.match(csv,/iPhones Novos;iPhone 17;256 GB;[^;]+;5500,00;12;539,22\r?\n/);
  assert.ok(!csv.includes('Total parcelado') && !csv.includes('6470,59'));
  for (const out of [text,csv]) for (const secret of ['Fornecedor Secreto','5511999990000']) assert.ok(!out.includes(secret),secret);
});
