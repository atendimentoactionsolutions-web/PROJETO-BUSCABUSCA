import { CATEGORIES, groupProducts, sortCatalogForDisplay, catalogSections, supplierOffers, money, swatch, colorLabel, effectivePrice, getDfuDelta } from './catalog.js';
import { showcaseGroups, sanitizeRules, sanitizeFees, activeFees, bestInstallment, modelRuleKey, ruleFor, CATEGORY_IDS, MAX_INSTALLMENTS } from './store-pricing.js';
import { showcaseCard, selectBox } from './showcase-ui.js';
import { exportRows, exportText, exportCsv, variantId } from './export.js';
import { computeQuote, simulationMessage, cardMessage, priceListMessage, brl } from './messages.js';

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
// Seleção para exportar: guarda "grupo::cor" e vale para custo e loja física.
const picks = {
  active: false,
  ids: new Set(),
  has(group, variant) { return this.ids.has(variantId(group, variant)); },
  toggle(group, variant, on) { const id = variantId(group, variant); if (on) this.ids.add(id); else this.ids.delete(id); updateSelectionBar(); },
};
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
  const knownVariants = group.variants.filter(v => v.key !== 'cor nao informada');
  const displayVariants = knownVariants.length ? knownVariants : group.variants;
  for (const variant of displayVariants) {
    const displayColor = variant.key === 'cor nao informada' ? 'CONSULTAR COR' : variant.color.toUpperCase();
    const row=element('div','variant-row');
    row.title=`Clique no olho para ver fornecedores de ${group.model} (${displayColor})`;
    row.addEventListener('click',()=>openSuppliers(group,variant.key));
    const color=element('div','variant-color'), dot=element('span','color-dot');
    dot.style.backgroundColor=swatch(variant.key); dot.setAttribute('aria-hidden','true');
    if (picks.active) color.append(selectBox(group, variant, picks, row));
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
      grid.append(...section.items.map(item => viewMode === 'showcase' ? showcaseCard(item, { fees: storeSettings?.fees, selection: picks, actionsFor: cardActions, emptyHint: 'Configure as taxas da maquininha na engrenagem ⚙ para simular o cartão.' }) : card(item)));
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
  return showcaseGroups(catalog, storeSettings?.rules, { costOf });
}
function statusText() {
  const base = `O Fornecedor · ${catalog.length} ${catalog.length===1?'produto':'produtos'} · Atualizado às ${new Date().toLocaleTimeString('pt-BR')}`;
  return viewMode === 'showcase' ? `${base} · Loja física: preços finais com a sua margem` : base;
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
  updateBrand();
  if (catalog.length) $('catalogStatus').textContent = statusText();
  renderCatalog();
}
for (const button of document.querySelectorAll('#modeSwitch .mode-btn')) button.addEventListener('click', () => setViewMode(button.dataset.mode));

// Topo: "O Fornecedor" no custo; logo (ou nome) da loja do usuário na loja física.
function updateBrand() {
  const store = viewMode === 'showcase';
  const logo = $('storeLogo'), name = $('storeBrandName');
  const hasLogo = Boolean(store && storeSettings?.hasLogo);
  document.body.classList.toggle('store-brand', store && Boolean(storeSettings?.hasLogo || storeSettings?.storeName));
  if (logo) {
    logo.hidden = !hasLogo;
    if (hasLogo) {
      const src = `/api/store/logo?v=${encodeURIComponent(storeSettings.logoVersion || '')}`;
      if (logo.getAttribute('src') !== src) logo.src = src;
      logo.alt = storeSettings.storeName || 'Logo da loja';
    }
  }
  if (name) {
    name.textContent = storeSettings?.storeName || '';
    name.hidden = !(store && !hasLogo && storeSettings?.storeName);
  }
}

// Logo: redimensiona, remove fundo liso (a partir das bordas) e recorta, tudo no navegador.
function loadImage(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => { URL.revokeObjectURL(url); resolve(img); };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('Não foi possível ler a imagem.')); };
    img.src = url;
  });
}
function removeFlatBackground(data, w, h) {
  const px = data.data;
  const at = (x, y) => (y * w + x) * 4;
  const corners = [at(0, 0), at(w - 1, 0), at(0, h - 1), at(w - 1, h - 1)];
  if (corners.some(i => px[i + 3] < 20)) return false; // já tem transparência
  const ref = [0, 1, 2].map(c => corners.reduce((sum, i) => sum + px[i + c], 0) / 4);
  const dist = i => Math.abs(px[i] - ref[0]) + Math.abs(px[i + 1] - ref[1]) + Math.abs(px[i + 2] - ref[2]);
  if (corners.some(i => dist(i) > 60)) return false; // fundo não é liso
  const seen = new Uint8Array(w * h), stack = [];
  for (let x = 0; x < w; x++) stack.push(x, (h - 1) * w + x);
  for (let y = 0; y < h; y++) stack.push(y * w, y * w + w - 1);
  while (stack.length) {
    const p = stack.pop();
    if (seen[p]) continue;
    seen[p] = 1;
    const i = p * 4;
    if (px[i + 3] < 20 || dist(i) > 90) continue;
    px[i + 3] = 0;
    const x = p % w, y = (p - x) / w;
    if (x > 0) stack.push(p - 1);
    if (x < w - 1) stack.push(p + 1);
    if (y > 0) stack.push(p - w);
    if (y < h - 1) stack.push(p + w);
  }
  return true;
}
async function prepareLogo(file, cutBackground) {
  if (!/^image\/(png|jpeg|webp)$/.test(file.type)) throw new Error('Envie uma imagem PNG, JPG ou WebP.');
  const img = await loadImage(file);
  for (const maxW of [800, 600, 420, 300]) {
    const scale = Math.min(1, maxW / img.naturalWidth, 320 / img.naturalHeight);
    const w = Math.max(1, Math.round(img.naturalWidth * scale)), h = Math.max(1, Math.round(img.naturalHeight * scale));
    const canvas = document.createElement('canvas');
    canvas.width = w; canvas.height = h;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(img, 0, 0, w, h);
    const data = ctx.getImageData(0, 0, w, h);
    if (cutBackground) removeFlatBackground(data, w, h);
    let minX = w, minY = h, maxX = -1, maxY = -1;
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      if (data.data[(y * w + x) * 4 + 3] > 10) { if (x < minX) minX = x; if (x > maxX) maxX = x; if (y < minY) minY = y; if (y > maxY) maxY = y; }
    }
    if (maxX < 0) throw new Error('A imagem ficou vazia. Desmarque “Remover fundo” e tente de novo.');
    ctx.putImageData(data, 0, 0);
    const out = document.createElement('canvas');
    out.width = maxX - minX + 1; out.height = maxY - minY + 1;
    out.getContext('2d').drawImage(canvas, minX, minY, out.width, out.height, 0, 0, out.width, out.height);
    const url = out.toDataURL('image/png');
    if (url.length * 0.75 < 380 * 1024) return url;
  }
  throw new Error('Imagem grande demais. Use um logo menor.');
}
function renderLogoPreview() {
  const box = $('logoPreview');
  if (!box) return;
  if (storeSettings?.hasLogo) {
    const img = element('img');
    img.src = `/api/store/logo?v=${encodeURIComponent(storeSettings.logoVersion || '')}`;
    img.alt = 'Logo atual';
    box.replaceChildren(img);
  } else box.replaceChildren(element('span', '', 'Sem logo'));
  $('logoRemove').hidden = !storeSettings?.hasLogo;
}
async function sendLogo(body, okText) {
  const status = $('marginsStatus');
  status.textContent = 'Salvando logo…';
  const response = await fetch('/api/store/logo', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const data = await response.json();
  if (!response.ok || !data.ok) throw new Error(data.error || 'Não foi possível salvar o logo.');
  storeSettings = { ...(storeSettings || {}), ...data.settings };
  renderLogoPreview();
  updateBrand();
  status.textContent = okText;
}
if ($('logoFile')) $('logoFile').addEventListener('change', async event => {
  const file = event.target.files?.[0];
  event.target.value = '';
  if (!file) return;
  try {
    const image = await prepareLogo(file, $('logoCutBg').checked);
    await sendLogo({ image }, 'Logo salvo. Ele aparece na loja física.');
  } catch (error) { $('marginsStatus').textContent = error.message; }
});
if ($('logoRemove')) $('logoRemove').addEventListener('click', async () => {
  try { await sendLogo({ remove: true }, 'Logo removido.'); } catch (error) { $('marginsStatus').textContent = error.message; }
});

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
function feeInput(label, entry) {
  const row = element('div', 'fee-field');
  const toggle = element('label', 'toggle');
  const check = element('input');
  check.type = 'checkbox';
  check.checked = Boolean(entry && entry.on);
  check.setAttribute('aria-label', `Ativar ${label}`);
  toggle.append(check, element('span', 'toggle-track'));
  const input = element('input');
  input.type = 'number'; input.min = '0'; input.max = '30'; input.step = '0.01'; input.inputMode = 'decimal';
  input.placeholder = '0,00';
  input.value = entry ? String(entry.rate) : '';
  input.setAttribute('aria-label', `Taxa ${label} em %`);
  const sync = () => { row.classList.toggle('off', !check.checked); input.disabled = !check.checked; };
  check.addEventListener('change', () => { sync(); if (check.checked && !input.value) input.focus(); updateFeePreview(); });
  input.addEventListener('input', updateFeePreview);
  row.append(toggle, element('span', 'fee-label', label), input, element('span', 'fee-unit', '%'));
  sync();
  row.read = () => {
    const raw = input.value.trim().replace(',', '.');
    if (!raw) {
      if (check.checked) throw new Error(`Informe a taxa de ${label} ou desative.`);
      return null;
    }
    const n = Number(raw);
    if (!Number.isFinite(n) || n < 0 || n > 30) throw new Error(`Taxa inválida em ${label} (use de 0 a 30%).`);
    return { rate: n, on: check.checked };
  };
  return row;
}
function readFees() {
  const fees = { debit: marginEditors.fees.debit.read(), credit: {} };
  marginEditors.fees.credit.forEach((field, i) => { const v = field.read(); if (v) fees.credit[String(i + 1)] = v; });
  return fees;
}
function updateFeePreview() {
  const out = $('feePreview');
  if (!out || !marginEditors?.fees) return;
  try {
    const fees = activeFees(readFees());
    const best = bestInstallment(1000, fees);
    const parts = [];
    if (fees.debit) parts.push(`débito ${money(Math.round(1000 / (1 - fees.debit.rate / 100) * 100) / 100)}`);
    if (best) parts.push(best.n === 1 ? `crédito à vista ${money(best.each)}` : `${best.n}x de ${money(best.each)}`);
    out.textContent = parts.length ? `Exemplo para um produto de R$ 1.000 à vista: ${parts.join(' · ')}.` : 'Nenhuma forma no cartão ativa: a simulação mostra só o preço à vista.';
  } catch (error) { out.textContent = error.message; }
}

function patternRuleRow(rule) {
  const row = element('div', 'rule-row rule-row-pattern');
  const terms = element('input', 'pattern-input');
  terms.type = 'text'; terms.maxLength = 80; terms.placeholder = 'palavras do nome';
  terms.value = rule?.match || '';
  terms.setAttribute('aria-label', 'Palavras do nome do produto');
  const input = ruleInput(rule || { type: 'fixed', value: 0 }, { label: 'regra por nome' });
  const tools = element('span', 'pattern-tools');
  const up = element('button', 'topbar-btn', '↑'); up.type = 'button'; up.title = 'Subir';
  const down = element('button', 'topbar-btn', '↓'); down.type = 'button'; down.title = 'Descer';
  const remove = element('button', 'topbar-btn rule-remove', 'Remover'); remove.type = 'button';
  up.addEventListener('click', () => { if (row.previousElementSibling) row.parentNode.insertBefore(row, row.previousElementSibling); });
  down.addEventListener('click', () => { if (row.nextElementSibling) row.parentNode.insertBefore(row.nextElementSibling, row); });
  remove.addEventListener('click', () => row.remove());
  tools.append(up, down, remove);
  row.append(terms, input, tools);
  row.read = () => {
    const match = terms.value.trim();
    if (!match) return null;
    return { match, ...input.read() };
  };
  return row;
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
  $('patternRules').replaceChildren(...(rules.patterns || []).map(patternRuleRow));
  $('seminovoReference').value = rules.seminovoReference || 'min';
  const fees = sanitizeFees(settings.fees);
  marginEditors.fees = {
    debit: feeInput('Débito', fees.debit),
    credit: Array.from({ length: MAX_INSTALLMENTS }, (_, i) => feeInput(i === 0 ? 'Crédito à vista' : `${i + 1}x`, fees.credit[String(i + 1)])),
  };
  $('feeRules').replaceChildren(marginEditors.fees.debit, ...marginEditors.fees.credit);
  updateFeePreview();
  renderLogoPreview();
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
  updateBrand();
  if (viewMode === 'showcase') renderCatalog();
}
if ($('btnMargins')) $('btnMargins').addEventListener('click', openMargins);
if ($('addPatternRule')) $('addPatternRule').addEventListener('click', () => {
  const row = patternRuleRow({ match: '', type: 'fixed', value: 0 });
  $('patternRules').append(row);
  row.querySelector('input').focus();
});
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
    rules.patterns = [...$('patternRules').children].map(row => row.read()).filter(Boolean);
    rules.seminovoReference = $('seminovoReference').value;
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
    updateBrand();
    updatePublicLink();
    status.textContent = 'Margens e taxas salvas.';
    renderCatalog();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    $('saveMargins').disabled = false;
  }
});

// ===== Simulador de parcelamento =====
// Guarda só identificação e quantidade; o preço é sempre o da Loja física no momento.
let quoteItems = [];
try { quoteItems = JSON.parse(localStorage.getItem('ofQuote') || '[]').filter(i => i && i.id && i.qty > 0); } catch (_) { quoteItems = []; }
function saveQuote() {
  try { localStorage.setItem('ofQuote', JSON.stringify(quoteItems)); } catch (_) {}
  const n = quoteItems.reduce((sum, i) => sum + i.qty, 0);
  $('quoteCount').hidden = !n;
  $('quoteCount').textContent = n ? ` (${n})` : '';
}
async function copyText(text, statusEl, okText) {
  try { await navigator.clipboard.writeText(text); statusEl.textContent = okText; }
  catch (_) {
    const area = element('textarea'); area.value = text; document.body.append(area); area.select();
    try { document.execCommand('copy'); statusEl.textContent = okText; } catch (__) { statusEl.textContent = 'Não foi possível copiar.'; }
    area.remove();
  }
}
function cardActions(group, variant) {
  return [
    { label: 'Copiar card', onClick: async (dialog, button) => {
      const status = dialog.querySelector('.payment-status') || dialog.querySelector('.payment-actions').appendChild(element('span', 'payment-status'));
      await copyText(cardMessage(group), status, 'Card copiado.');
    } },
    { label: 'Adicionar à simulação', primary: true, onClick: dialog => {
      const id = variantId(group, variant);
      const found = quoteItems.find(i => i.id === id);
      if (found) found.qty += 1; else quoteItems.push({ id, qty: 1 });
      saveQuote();
      dialog.close();
      openQuote();
    } },
  ];
}
function quoteLookup() {
  const map = new Map();
  for (const group of showcaseSource()) for (const v of group.variants) {
    map.set(variantId(group, v), { model: group.model, capacity: group.capacity, color: v.color, category: group.category, price: v.minimum });
  }
  return map;
}
function quoteInputs() {
  return {
    discount: { type: $('quoteDiscountType').value, value: Number($('quoteDiscount').value.replace?.(',', '.') ?? $('quoteDiscount').value) || 0 },
    entry: Number($('quoteEntry').value) || 0,
    trade: { active: $('quoteTradeOn').checked, label: $('quoteTradeLabel').value, value: Number($('quoteTradeValue').value) || 0 },
  };
}
function currentQuote() {
  const lookup = quoteLookup();
  const items = [];
  for (const item of quoteItems) {
    const info = lookup.get(item.id);
    if (info) items.push({ ...info, qty: item.qty, id: item.id });
  }
  return computeQuote({ items, ...quoteInputs(), fees: storeSettings?.fees });
}
function renderQuote() {
  const quote = currentQuote();
  const missing = quoteItems.length - quote.lines.length;
  $('quoteItems').replaceChildren(...(quote.lines.length ? quote.lines.map(line => {
    const row = element('div', 'quote-item');
    const info = element('div', 'quote-item-info');
    info.append(element('strong', '', `${String(line.model).toUpperCase()} ${line.capacity ? '· ' + line.capacity.replace(/\s+/g, '') : ''}`),
      element('span', '', `${line.color} · ${brl(line.price)}`));
    const qty = element('input', 'quote-qty');
    qty.type = 'number'; qty.min = '1'; qty.step = '1'; qty.value = String(line.qty);
    qty.setAttribute('aria-label', `Quantidade de ${line.model}`);
    qty.addEventListener('change', () => {
      const it = quoteItems.find(i => i.id === line.id);
      if (it) it.qty = Math.max(1, Math.floor(Number(qty.value) || 1));
      saveQuote(); renderQuote();
    });
    const remove = element('button', 'topbar-btn', 'Remover'); remove.type = 'button';
    remove.addEventListener('click', () => { quoteItems = quoteItems.filter(i => i.id !== line.id); saveQuote(); renderQuote(); });
    row.append(info, qty, element('strong', 'quote-subtotal', brl(line.subtotal)), remove);
    return row;
  }) : [element('p', 'hint', 'Nenhum produto ainda. Na Loja física, clique no ícone de cartão de um produto e em “Adicionar à simulação”.')]));
  if (missing > 0) $('quoteItems').append(element('p', 'hint', `${missing} produto(s) saíram do catálogo de hoje e não entram na conta.`));
  const lines = [['Total à vista (PIX)', brl(quote.total)]];
  if (quote.discountValue > 0) lines.unshift(['Desconto', '- ' + brl(quote.discountValue)]);
  if (quote.tradeValue > 0) lines.push(['Troca', '- ' + brl(quote.tradeValue)]);
  if (quote.entryValue > 0) lines.push(['Entrada em PIX', '- ' + brl(quote.entryValue)]);
  if (quote.tradeValue > 0 || quote.entryValue > 0) lines.push(['Saldo no cartão', brl(quote.balance)]);
  $('quoteSummary').replaceChildren(...lines.map(([k, v]) => { const r = element('div', 'payment-row'); r.append(element('span', '', k), element('strong', '', v)); return r; }));
  $('quoteOptions').replaceChildren(...(quote.options.length ? quote.options.map(o => {
    const r = element('div', 'payment-row');
    r.append(element('span', '', o.n === 1 ? 'Crédito à vista' : `${o.n}x`), element('strong', '', o.n === 1 ? brl(o.each) : `${o.n}x de ${brl(o.each)}`));
    return r;
  }) : [element('p', 'hint', quote.balance > 0 ? 'Configure as taxas da maquininha na engrenagem ⚙.' : (quote.lines.length ? 'Sem saldo para parcelar.' : ''))]));
  $('quoteStatus').textContent = '';
  return quote;
}
function openQuote() {
  renderQuote();
  if (!$('quoteDialog').open) $('quoteDialog').showModal();
}
if ($('btnQuote')) {
  saveQuote();
  $('btnQuote').addEventListener('click', openQuote);
  for (const id of ['quoteDiscount', 'quoteDiscountType', 'quoteEntry', 'quoteTradeOn', 'quoteTradeLabel', 'quoteTradeValue']) {
    $(id).addEventListener('input', renderQuote);
    $(id).addEventListener('change', renderQuote);
  }
  $('quoteTradeOn').addEventListener('change', () => { $('quoteTrade').hidden = !$('quoteTradeOn').checked; });
  $('quoteClear').addEventListener('click', () => {
    quoteItems = []; saveQuote();
    for (const id of ['quoteDiscount', 'quoteEntry', 'quoteTradeLabel', 'quoteTradeValue']) $(id).value = '';
    $('quoteTradeOn').checked = false; $('quoteTrade').hidden = true;
    renderQuote();
  });
  $('quoteCopy').addEventListener('click', async () => {
    const quote = renderQuote();
    if (!quote.lines.length) { $('quoteStatus').textContent = 'Adicione um produto primeiro.'; return; }
    await copyText(simulationMessage(quote), $('quoteStatus'), 'Mensagem copiada. Cole no WhatsApp.');
  });
}

// ===== Exportar valores =====
function updateSelectionBar() {
  const n = picks.ids.size;
  $('selectionBar').hidden = !picks.active;
  $('selectionCount').textContent = `${n} ${n === 1 ? 'selecionado' : 'selecionados'}`;
  $('selectionExport').disabled = n === 0;
  document.body.classList.toggle('selecting', picks.active);
}
function setSelecting(on) {
  picks.active = on;
  updateSelectionBar();
  renderCatalog();
}
function exportGroups(priceMode) {
  if (priceMode === 'showcase') return showcaseSource();
  return catalog.map(group => ({ ...group, variants: group.variants.map(v => ({ ...v, minimum: costOf(group, v) })) }));
}
function exportState() {
  const scopeType = document.querySelector('input[name=exportScope]:checked')?.value || 'all';
  const priceMode = document.querySelector('input[name=exportPrice]:checked')?.value || 'showcase';
  const scope = scopeType === 'category' ? { type: 'category', category: $('exportCategory').value }
    : scopeType === 'selected' ? { type: 'selected', ids: picks.ids } : { type: 'all' };
  const withCard = priceMode === 'showcase' && $('exportCard').checked;
  const rows = exportRows(exportGroups(priceMode), scope, {
    cardOf: withCard ? price => bestInstallment(price, storeSettings?.fees) : null,
  });
  const store = storeSettings?.storeName || '';
  const title = priceMode === 'showcase' ? (store || 'Loja física') : 'Custo · O Fornecedor';
  return { rows, scopeType, priceMode, title, scope };
}
function refreshExportPreview() {
  const hasFees = Boolean(bestInstallment(1000, storeSettings?.fees));
  const priceMode = document.querySelector('input[name=exportPrice]:checked')?.value;
  $('exportCardRow').hidden = !(priceMode === 'showcase' && hasFees);
  const n = picks.ids.size;
  $('exportSelectedCount').textContent = n ? `(${n})` : '(nenhum — use “Selecionar produtos”)';
  const { rows, title } = exportState();
  const priceMode2 = document.querySelector('input[name=exportPrice]:checked')?.value;
  $('exportPreview').value = priceListMessage(rows, { cost: priceMode2 === 'cost', withCard: priceMode2 === 'showcase' && $('exportCard').checked });
  $('exportStatus').textContent = `${rows.length} ${rows.length === 1 ? 'valor' : 'valores'}`;
}
function openExport(defaultScope) {
  const counts = new Map();
  for (const g of catalog) counts.set(g.category, (counts.get(g.category) || 0) + 1);
  $('exportCategory').replaceChildren(...CATEGORIES.filter(([id]) => counts.get(id)).map(([id, label]) => new Option(`${label} (${counts.get(id)})`, id)));
  if (counts.get(selectedCategory)) $('exportCategory').value = selectedCategory;
  const scope = defaultScope || (picks.ids.size ? 'selected' : 'all');
  document.querySelector(`input[name=exportScope][value=${scope}]`).checked = true;
  document.querySelector(`input[name=exportPrice][value=${viewMode === 'showcase' ? 'showcase' : 'cost'}]`).checked = true;
  refreshExportPreview();
  $('exportDialog').showModal();
}
if ($('btnExport')) {
  $('btnExport').addEventListener('click', () => openExport());
  for (const input of document.querySelectorAll('#exportDialog input, #exportCategory')) input.addEventListener('change', refreshExportPreview);
  $('exportCategory').addEventListener('focus', () => { document.querySelector('input[name=exportScope][value=category]').checked = true; });
  $('exportCategory').addEventListener('change', () => { document.querySelector('input[name=exportScope][value=category]').checked = true; refreshExportPreview(); });
  $('exportPick').addEventListener('click', () => { $('exportDialog').close(); setSelecting(true); });
  $('selectionDone').addEventListener('click', () => setSelecting(false));
  $('selectionClear').addEventListener('click', () => { picks.ids.clear(); updateSelectionBar(); renderCatalog(); });
  $('selectionExport').addEventListener('click', () => openExport('selected'));
  $('exportCopy').addEventListener('click', async () => {
    const text = $('exportPreview').value;
    try { await navigator.clipboard.writeText(text); $('exportStatus').textContent = 'Texto copiado. É só colar no WhatsApp.'; }
    catch (_) { $('exportPreview').select(); $('exportStatus').textContent = 'Selecionei o texto: use Copiar do seu aparelho.'; }
  });
  $('exportWhats').addEventListener('click', () => {
    const text = $('exportPreview').value;
    if (text.length > 6000) { $('exportStatus').textContent = 'Texto grande demais para abrir direto: use “Copiar texto” e cole no WhatsApp.'; return; }
    window.open(`https://wa.me/?text=${encodeURIComponent(text)}`, '_blank', 'noopener');
  });
  $('exportCsv').addEventListener('click', () => {
    const { rows, scopeType, priceMode, scope } = exportState();
    if (!rows.length) { $('exportStatus').textContent = 'Nada para exportar nesta seleção.'; return; }
    const csv = exportCsv(rows, { priceLabel: priceMode === 'showcase' ? 'Preço à vista' : 'Custo' });
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
    const part = scopeType === 'category' ? scope.category : scopeType === 'selected' ? 'selecionados' : 'tudo';
    const day = new Date().toISOString().slice(0, 10);
    const link = element('a');
    link.href = URL.createObjectURL(blob);
    link.download = `valores-${priceMode === 'showcase' ? 'loja' : 'custo'}-${part}-${day}.csv`;
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 2000);
    $('exportStatus').textContent = 'Planilha baixada.';
  });
}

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
