import { CATEGORIES, groupProducts, sortCatalogForDisplay, catalogSections, supplierOffers, money, swatch, colorLabel, effectivePrice, getDfuDelta } from './catalog.js';
import { showcaseGroups, sanitizeRules, sanitizeFees, bestInstallment, modelRuleKey, ruleFor, CATEGORY_IDS, MAX_INSTALLMENTS } from './store-pricing.js';
import { showcaseCard } from './showcase-ui.js';

const $ = id => document.getElementById(id);
const eyePaths = ['M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z','M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0'];
const CATEGORY_ICONS = {
  iphone: ['M7 2h10a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2Z','M11 18h2'],
  seminovos: ['M7 2h10a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2Z','M11 18h2','M12 7v4l3 3'],
  mac: ['M4 5h16a1 1 0 0 1 1 1v10H3V6a1 1 0 0 1 1-1Z','M2 18h20'],
  ipad: ['M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z','M12 18h.01'],
  watch: ['M9 2h6v3H9zM9 19h6v3H9z','M7 5h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2Z'],
  airpods: ['M6 12a3 3 0 0 1 6 0v6H9a3 3 0 0 1-3-3v-3Z','M18 12a3 3 0 0 0-6 0v6h3a3 3 0 0 0 3-3v-3Z'],
  accessories: ['M12 2v8M8 6h8M7 10h10l-1 8H8l-1-8Z','M10 18v4M14 18v4'],
  imac: ['M3 4h18v12H3z','M8 20h8M12 16v4'],
  cpo: ['M12 2l3 6 6 .9-4.5 4.4 1 6.2L12 16.5 6.5 19.5l1-6.2L3 8.9 9 8l3-6Z'],
  seminovos: ['M4 4h16v16H4z','M4 9h16','M9 4v16','M12 15l2 2 4-4']
};
const PAGE_SIZE = 60;
let catalog = [], selectedCategory = 'iphone', limit = PAGE_SIZE, refreshing = false, demo = false, serverPriced = false;
let lastPayload = null, lastEtag = null, lastFetchedAt = 0, selection = null;
let viewMode = 'cost', storeSettings = null;
try { if (localStorage.getItem('ofViewMode') === 'showcase') viewMode = 'showcase'; } catch (_) {}
const AUTO_REFRESH_MS = 120000; // 2 minutos (leve para o servidor, sempre atualizado)
function element(tag, className, content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content !== undefined) node.textContent = content;
  return node;
}
function icon(paths = eyePaths) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('viewBox','0 0 24 24');
  svg.setAttribute('aria-hidden','true');
  for (const data of paths) { const path = document.createElementNS(svg.namespaceURI,'path'); path.setAttribute('d',data); svg.append(path); }
  return svg;
}
function renderCategories() {
  const counts = new Map(CATEGORIES.map(([id]) => [id, 0]));
  for (const g of catalog) counts.set(g.category, (counts.get(g.category) || 0) + 1);
  $('categories').replaceChildren(...CATEGORIES.map(([id,label]) => {
    const button = element('button','category-tab'+(id === selectedCategory ? ' active' : ''));
    button.type='button'; button.setAttribute('aria-pressed',String(id === selectedCategory));
    button.append(icon(CATEGORY_ICONS[id] || eyePaths), element('span','',label), element('span','tab-count',String(counts.get(id) || 0)));
    button.addEventListener('click',() => { selectedCategory=id; limit=PAGE_SIZE; renderCategories(); renderCatalog(); });
    return button;
  }));
}
function supplierButton(group) {
  const button=element('button','eye-button model-eye');
  button.type='button';
  button.append(icon());
  const description=[group.model,group.capacity].filter(Boolean).join(' · ');
  button.setAttribute('aria-label',`Ver fornecedores de ${description}`);
  button.title='Ver todos os fornecedores deste modelo';
  button.addEventListener('click',()=>openSuppliers(group,null));
  return button;
}
function card(group) {
  const article=element('article','product-card');
  const header=element('div','card-head');
  const title=element('h2','product-name',group.model.toUpperCase());
  const capText = group.capacity.includes('·') ? group.capacity : group.capacity.replace(/\s+/g,'');
  const cap=element('span','capacity',capText);
  title.title=title.textContent;
  header.append(title);
  if (group.capacity) header.append(cap);
  header.append(supplierButton(group));
  article.append(header);
  const hasAllSealed = group.offers.length > 0 && group.offers.every(o => /lacrad/i.test(o.condicao || ''));
  const conditionText = group.condition === 'Novo / Lacrado'
    ? (hasAllSealed ? 'Lacrado · declarado pelo fornecedor' : 'Novo / Lacrado · conferir obs. no fornecedor')
    : group.condition;
  const condition=element('div','condition-label'+(group.condition === 'Novo / Lacrado' ? ' sealed' : ''),conditionText);
  article.append(condition);
  const knownVariants = group.variants.filter(v => v.key !== 'cor nao informada');
  const displayVariants = knownVariants.length ? knownVariants : group.variants;
  for (const variant of displayVariants) {
    const displayColor = variant.key === 'cor nao informada' ? 'CONSULTAR COR' : variant.color.toUpperCase();
    const row=element('div','variant-row');
    row.title=`Clique no olho para ver fornecedores de ${group.model} (${displayColor})`;
    row.addEventListener('click',()=>openSuppliers(group,variant.key));
    const color=element('div','variant-color'), dot=element('span','color-dot');
    dot.style.backgroundColor=swatch(variant.key); dot.setAttribute('aria-hidden','true');
    color.append(dot,element('span','color-name',displayColor));
    const actions=element('div','variant-actions'), pricing=element('div','price-stack');
    const effMin = serverPriced ? variant.minimum : (variant.minimum + getDfuDelta(group.offers[0] || { modelo: group.model, condicao: group.condition }, group.category));
    pricing.append(element('span','price-label','CUSTO'),element('strong','price',money(effMin)));
    const eyeBtn=element('button','eye-button variant-eye');
    eyeBtn.type='button';
    eyeBtn.append(icon(eyePaths));
    eyeBtn.title=`Ver todos os fornecedores de ${group.model} · ${variant.color}`;
    eyeBtn.setAttribute('aria-label',`Ver fornecedores de ${group.model} ${variant.color}`);
    eyeBtn.addEventListener('click',ev=>{ev.stopPropagation();openSuppliers(group,variant.key);});
    actions.append(pricing,eyeBtn); row.append(color,actions); article.append(row);
  }
  return article;
}
function renderCatalog(error = false) {
  const catInfo = CATEGORIES.find(([id]) => id === selectedCategory);
  if ($('sectionTitle')) $('sectionTitle').textContent = catInfo ? catInfo[1] : 'Produtos';
  const source = viewMode === 'showcase' ? showcaseSource() : catalog;
  const visible = sortCatalogForDisplay(
    source.filter(group => group.category === selectedCategory)
  );
  const shown = visible.slice(0, limit);
  $('loadMore').hidden=visible.length<=limit;
  if (!visible.length) {
    const empty=element('section','empty-state');
    empty.append(icon(),element('h2','',error ? 'Não foi possível carregar as ofertas' : 'Nenhuma oferta nesta categoria'),element('p','',error ? 'Vamos tentar novamente automaticamente. Você também pode atualizar a página.' : 'Os produtos recebidos nas listas dos fornecedores aparecerão aqui.'));
    $('catalogGrid').replaceChildren(empty);
  } else {
    const sections = catalogSections(shown);
    const fragment = sections.map(section => {
      const wrap = element('section', 'model-section');
      const head = element('div', 'model-section-head');
      head.append(
        element('h2', 'model-section-title', section.family),
        element('span', 'model-section-count', `${section.items.length} ${section.items.length === 1 ? 'opção' : 'opções'}`)
      );
      const grid = element('div', 'catalog-grid');
      grid.append(...section.items.map(item => viewMode === 'showcase' ? showcaseCard(item, { showCost: true }) : card(item)));
      wrap.append(head, grid);
      return wrap;
    });
    $('catalogGrid').replaceChildren(...fragment);
  }
}
function renderSupplierList(group,colorKey) {
  const offers=supplierOffers(group.offers,colorKey);
  $('supplierTitle').textContent=[group.model,group.capacity].filter(Boolean).join(' · ');
  const variant=group.variants.find(item=>item.key===colorKey);
  $('supplierSubtitle').textContent=`${variant?.color || 'Todas as cores'} · ${new Set(offers.map(o=>o.condicao)).size === 1 ? (offers[0]?.condicao || 'Condição não informada') : 'Condição por fornecedor'} · ${offers.length} ${offers.length === 1 ? 'oferta' : 'ofertas'} · menor preço primeiro`;
  $('supplierList').replaceChildren(...offers.map((offer,index)=>{
    const row=element('div','supplier-row'); row.dataset.price=Number(offer.preco);
    const info=element('div'), name=element('div','supplier-name',offer.fornecedor || 'Fornecedor não identificado');
    info.append(name,element('div','supplier-details',[offer.modelo,colorLabel(offer.cor),offer.condicao,offer.origem,offer.data,offer.hora].filter(Boolean).join(' · ')));
    if (index===0) info.append(element('span','best-label','MENOR VALOR DESTA SELEÇÃO'));
    const dfuPrice = serverPriced ? Number(offer.preco) : effectivePrice(offer, group.category);
    const pricing=element('div','supplier-cost');
    pricing.append(element('strong','',money(dfuPrice)));
    const phone=String(offer.telefone||'').replace(/\D/g,'');
    if (!demo && phone.length>=10 && phone.length<=15) {
      const link=element('a','','Consultar fornecedor ↗');
      link.target='_blank'; link.rel='noopener noreferrer';
      const product = [group.model, group.capacity].filter(Boolean).join(' ');
      const message = `Olá, tudo bem?\nO ${product}, na cor ${colorLabel(offer.cor)}, por ${money(offer.preco)}, está disponível?`;
      link.href = `https://wa.me/${phone}?text=${encodeURIComponent(message)}`;
      pricing.append(link);
    } else pricing.append(element('small','',demo ? 'Contato indisponível na prévia' : 'Telefone não informado'));
    row.append(element('span','rank',index+1),info,pricing);return row;
  }));
}
function openSuppliers(group,colorKey) {
  selection={key:group.key,colorKey};
  renderSupplierList(group,colorKey);
  $('supplierDialog').showModal();
}
function costOf(group, variant) {
  if (serverPriced) return variant.minimum;
  return variant.minimum + getDfuDelta(group.offers[0] || { modelo: group.model, condicao: group.condition }, group.category);
}
function showcaseSource() {
  return showcaseGroups(catalog, storeSettings?.rules, { includeCost: true, costOf, fees: storeSettings?.fees });
}
function statusText() {
  const base = `O Fornecedor · ${catalog.length} ${catalog.length===1?'produto':'produtos'} · Atualizado às ${new Date().toLocaleTimeString('pt-BR')}`;
  return viewMode === 'showcase' ? `${base} · Vitrine: preços finais com a sua margem` : base;
}
function setViewMode(mode) {
  viewMode = mode === 'showcase' ? 'showcase' : 'cost';
  try { localStorage.setItem('ofViewMode', viewMode); } catch (_) {}
  for (const button of document.querySelectorAll('#modeSwitch .mode-btn')) {
    const active = button.dataset.mode === viewMode;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  }
  document.body.classList.toggle('showcase-mode', viewMode === 'showcase');
  if (catalog.length) $('catalogStatus').textContent = statusText();
  renderCatalog();
}
for (const button of document.querySelectorAll('#modeSwitch .mode-btn')) button.addEventListener('click', () => setViewMode(button.dataset.mode));

const CATEGORY_LABELS = Object.fromEntries(CATEGORIES);
function ruleInput(rule, { allowEmpty = false, label = '' } = {}) {
  const wrap = element('span', 'rule-input');
  const value = element('input');
  value.type = 'number'; value.min = '0'; value.step = '0.01'; value.inputMode = 'decimal';
  value.placeholder = allowEmpty ? 'geral' : '0';
  value.value = rule && Number.isFinite(Number(rule.value)) ? String(rule.value) : '';
  if (label) value.setAttribute('aria-label', `Margem de ${label}`);
  const type = element('select');
  type.append(new Option('%', 'percent'), new Option('R$', 'fixed'));
  type.value = rule?.type === 'fixed' ? 'fixed' : 'percent';
  if (label) type.setAttribute('aria-label', `Tipo de margem de ${label}`);
  wrap.append(value, type);
  wrap.read = () => {
    const raw = value.value.trim().replace(',', '.');
    if (!raw) return allowEmpty ? null : { type: type.value, value: 0 };
    const n = Number(raw);
    if (!Number.isFinite(n) || n < 0) throw new Error(`Margem inválida${label ? ' em ' + label : ''}.`);
    return { type: type.value, value: n };
  };
  return wrap;
}
let marginEditors = null;
function modelRuleRow(key, label, rule) {
  const row = element('div', 'rule-row');
  const input = ruleInput(rule, { label });
  const remove = element('button', 'topbar-btn rule-remove', 'Remover');
  remove.type = 'button';
  remove.addEventListener('click', () => { row.remove(); marginEditors.models.delete(key); fillModelPicker(); });
  row.append(element('span', 'rule-name', label), input, remove);
  marginEditors.models.set(key, { input, label });
  return row;
}
function fillModelPicker() {
  const picker = $('modelPicker');
  const seen = new Map();
  for (const group of catalog) {
    const key = modelRuleKey(group.model);
    if (!seen.has(key) && !marginEditors.models.has(key)) seen.set(key, `${group.model} · ${CATEGORY_LABELS[group.category] || ''}`);
  }
  const options = [...seen.entries()].sort((a, b) => a[1].localeCompare(b[1], 'pt-BR', { numeric: true }));
  picker.replaceChildren(new Option(options.length ? 'Escolha um modelo…' : 'Nenhum modelo disponível hoje', ''), ...options.map(([key, label]) => new Option(label, key)));
}
function updatePublicLink() {
  const slug = $('storeSlugInput').value.trim();
  const url = `${location.origin}/loja/${slug}`;
  const show = Boolean(storeSettings?.publicEnabled && storeSettings?.slug);
  $('publicLinkRow').hidden = !show;
  if (show) { $('publicLink').href = `${location.origin}/loja/${storeSettings.slug}`; $('publicLink').textContent = `${location.host}/loja/${storeSettings.slug}`; }
  $('slugPrefix').textContent = `${location.host}/loja/`;
  return url;
}
function feeInput(label, value) {
  const field = element('label', 'fee-field');
  const input = element('input');
  input.type = 'number'; input.min = '0'; input.max = '30'; input.step = '0.01'; input.inputMode = 'decimal';
  input.placeholder = '—';
  input.value = value === null || value === undefined ? '' : String(value);
  input.setAttribute('aria-label', `Taxa ${label} em %`);
  input.addEventListener('input', updateFeePreview);
  field.append(element('span', '', label), input, element('span', 'fee-unit', '%'));
  field.input = input;
  return field;
}
function readFees() {
  const read = (field, label) => {
    const raw = field.input.value.trim().replace(',', '.');
    if (!raw) return null;
    const n = Number(raw);
    if (!Number.isFinite(n) || n < 0 || n > 30) throw new Error(`Taxa inválida em ${label} (use de 0 a 30%).`);
    return n;
  };
  const fees = { debit: read(marginEditors.fees.debit, 'Débito'), credit: {} };
  marginEditors.fees.credit.forEach((field, i) => { const v = read(field, `${i + 1}x`); if (v !== null) fees.credit[String(i + 1)] = v; });
  return fees;
}
function updateFeePreview() {
  const out = $('feePreview');
  if (!out || !marginEditors?.fees) return;
  try {
    const fees = readFees();
    const best = bestInstallment(1000, fees);
    const parts = [];
    if (fees.debit !== null) parts.push(`débito ${money(1000 / (1 - fees.debit / 100))}`);
    if (best) parts.push(`${best.n}x de ${money(best.each)} (total ${money(best.total)})`);
    out.textContent = parts.length ? `Exemplo para um produto de R$ 1.000 à vista: ${parts.join(' · ')}.` : 'Sem taxas: a vitrine mostra só o preço à vista.';
  } catch (error) { out.textContent = error.message; }
}

function openMargins() {
  const settings = storeSettings || { storeName: '', slug: '', publicEnabled: false, rules: sanitizeRules({}) };
  const rules = sanitizeRules(settings.rules);
  marginEditors = { default: ruleInput(rules.default, { label: 'geral' }), categories: new Map(), models: new Map() };
  $('storeNameInput').value = settings.storeName || '';
  $('storeSlugInput').value = settings.slug || '';
  $('storePublicInput').checked = Boolean(settings.publicEnabled);
  $('defaultRule').replaceChildren(marginEditors.default);
  $('categoryRules').replaceChildren(...CATEGORY_IDS.map(id => {
    const row = element('div', 'rule-row rule-row-category');
    const input = ruleInput(rules.categories[id], { allowEmpty: true, label: CATEGORY_LABELS[id] });
    marginEditors.categories.set(id, input);
    row.append(element('span', 'rule-name', CATEGORY_LABELS[id]), input);
    return row;
  }));
  const labels = new Map(catalog.map(g => [modelRuleKey(g.model), g.model]));
  $('modelRules').replaceChildren(...Object.entries(rules.models).map(([key, rule]) => modelRuleRow(key, labels.get(key) || key.toUpperCase(), rule)));
  fillModelPicker();
  const fees = sanitizeFees(settings.fees);
  marginEditors.fees = {
    debit: feeInput('Débito', fees.debit),
    credit: Array.from({ length: MAX_INSTALLMENTS }, (_, i) => feeInput(`Crédito ${i + 1}x`, fees.credit[String(i + 1)])),
  };
  $('feeRules').replaceChildren(marginEditors.fees.debit, ...marginEditors.fees.credit);
  updateFeePreview();
  $('marginsStatus').textContent = '';
  updatePublicLink();
  $('marginsDialog').showModal();
}
async function loadStoreSettings() {
  try {
    const response = await fetch('/api/store/settings', { cache: 'no-store' });
    const data = await response.json();
    if (response.ok && data.ok) storeSettings = data.settings;
  } catch (_) {}
  if (viewMode === 'showcase') renderCatalog();
}
if ($('btnMargins')) $('btnMargins').addEventListener('click', openMargins);
if ($('addModelRule')) $('addModelRule').addEventListener('click', () => {
  const picker = $('modelPicker');
  const key = picker.value;
  if (!key) return;
  const label = picker.selectedOptions[0].textContent.split(' · ')[0];
  // Começa com a margem que já vale hoje para o modelo (categoria ou geral), nunca com zero.
  const group = catalog.find(g => modelRuleKey(g.model) === key);
  const current = { default: null, categories: {}, models: {} };
  try {
    current.default = marginEditors.default.read();
    for (const [id, input] of marginEditors.categories) { const r = input.read(); if (r) current.categories[id] = r; }
  } catch (_) { current.default = { type: 'percent', value: 0 }; }
  const { type, value } = ruleFor({ model: key, category: group?.category }, current);
  $('modelRules').append(modelRuleRow(key, label, { type, value }));
  fillModelPicker();
});
if ($('storeSlugInput')) $('storeSlugInput').addEventListener('input', updatePublicLink);
if ($('copyLinkBtn')) $('copyLinkBtn').addEventListener('click', async () => {
  try { await navigator.clipboard.writeText($('publicLink').href); $('marginsStatus').textContent = 'Link copiado.'; }
  catch (_) { $('marginsStatus').textContent = $('publicLink').href; }
});
if ($('marginsForm')) $('marginsForm').addEventListener('submit', async event => {
  event.preventDefault();
  const status = $('marginsStatus');
  let rules;
  try {
    rules = { default: marginEditors.default.read(), categories: {}, models: {} };
    for (const [id, input] of marginEditors.categories) { const r = input.read(); if (r) rules.categories[id] = r; }
    for (const [key, { input }] of marginEditors.models) rules.models[key] = input.read();
    var fees = readFees();
  } catch (error) { status.textContent = error.message; return; }
  const body = {
    storeName: $('storeNameInput').value.trim(),
    slug: $('storeSlugInput').value.trim(),
    publicEnabled: $('storePublicInput').checked,
    rules,
    fees,
  };
  $('saveMargins').disabled = true;
  status.textContent = 'Salvando…';
  try {
    const response = await fetch('/api/store/settings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const data = await response.json();
    if (!response.ok || !data.ok) throw new Error(data.error || 'Não foi possível salvar.');
    storeSettings = data.settings;
    $('storeSlugInput').value = storeSettings.slug || '';
    updatePublicLink();
    status.textContent = 'Margens e taxas salvas.';
    renderCatalog();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    $('saveMargins').disabled = false;
  }
});

function updateUserBar(user) {
  if (!user || !user.username) return;
  if ($('userBadge')) {
    const exp = user.expires_at ? ` · até ${user.expires_at}` : '';
    $('userBadge').textContent = `${user.name || user.username}${exp}`;
    $('userBadge').hidden = false;
  }
  const isMaster = user.role === 'master';
  if ($('adminNavBtn')) $('adminNavBtn').hidden = !isMaster;
  if ($('footerAdminLink')) $('footerAdminLink').hidden = !isMaster;
  if ($('btnLogout')) $('btnLogout').hidden = false;
}
if ($('btnLogout')) {
  $('btnLogout').addEventListener('click', async () => {
    try { await fetch('/api/auth/logout', { method: 'POST' }); } catch (_) {}
    window.location.href = '/login';
  });
}
async function refresh(force = false) {
  if (refreshing) return;
  if (!force && document.hidden && lastPayload) return;
  refreshing=true;
  if ($('btnRefresh')) { $('btnRefresh').disabled = true; $('btnRefresh').textContent = 'Atualizando…'; }
  try {
    const headers = {};
    if (!force && lastEtag) headers['If-None-Match'] = lastEtag;
    const response=await fetch('/api/products',{headers,signal:AbortSignal.timeout(12000),cache:'no-store'});
    if (response.status === 401) { window.location.href = '/login'; return; }
    if (response.status === 304) {
      lastFetchedAt = Date.now();
      $('catalogStatus').textContent=statusText();
      return;
    }
    if (!response.ok) throw new Error('Falha no catálogo');
    const etag = response.headers.get('ETag');
    if (etag) lastEtag = etag;
    const data=await response.json();
    if (!Array.isArray(data.products)) throw new Error('Catálogo inválido');
    demo=data.demo===true;
    serverPriced=data.dfuApplied===true;
    if (data.user) updateUserBar(data.user);
    lastFetchedAt = Date.now();
    const payload=JSON.stringify(data.products);
    if (lastPayload!==payload) {
      catalog=groupProducts(data.products);lastPayload=payload;renderCategories();renderCatalog();
      if ($('supplierDialog').open && selection) {
        const group=catalog.find(item=>item.key===selection.key);
        if (group) renderSupplierList(group,selection.colorKey);
        else $('supplierDialog').close();
      }
    }
    $('catalogStatus').textContent=statusText();
  } catch(error) {
    $('catalogStatus').textContent='Sem atualização no momento · tentando novamente';
    if (!lastPayload) renderCatalog(true);
  } finally {
    refreshing=false;
    $('catalogGrid').setAttribute('aria-busy','false');
    if ($('btnRefresh')) { $('btnRefresh').disabled = false; $('btnRefresh').textContent = 'Atualizar'; }
  }
}
if ($('btnRefresh')) $('btnRefresh').addEventListener('click', () => refresh(true));
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && Date.now() - lastFetchedAt > 60000) refresh(false);
});
for(const button of document.querySelectorAll('[data-close]'))button.addEventListener('click',()=>$(button.dataset.close).close());
for(const dialog of document.querySelectorAll('dialog'))dialog.addEventListener('click',event=>{
  const rect=dialog.getBoundingClientRect();
  if(event.target===dialog&&(event.clientX<rect.left||event.clientX>rect.right||event.clientY<rect.top||event.clientY>rect.bottom))dialog.close();
});
$('loadMore').addEventListener('click',()=>{limit+=PAGE_SIZE;renderCatalog();});
setViewMode(viewMode);renderCategories();refresh(true);loadStoreSettings();setInterval(() => refresh(false), AUTO_REFRESH_MS);
