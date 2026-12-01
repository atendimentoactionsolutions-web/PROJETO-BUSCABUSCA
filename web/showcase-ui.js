// Loja física: cartão do produto (preço final) + simulação de pagamento no cartão.
// Usado no login do lojista (modo "Loja física") e no link público.
import { money, swatch } from './catalog.js';
import { activeFees, cardTotal, MAX_INSTALLMENTS } from './store-pricing.js';
import { brl } from './messages.js';

export function element(tag, className, content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content !== undefined) node.textContent = content;
  return node;
}

export function revealActiveTab() {
  const bar = document.getElementById('categories');
  const tab = bar?.querySelector('.category-tab.active');
  if (!tab || bar.scrollWidth <= bar.clientWidth) return;
  const bounds = bar.getBoundingClientRect();
  const active = tab.getBoundingClientRect();
  const left = Math.min(0, active.left - bounds.left - 16);
  const right = Math.max(0, active.right - bounds.right + 16);
  if (left || right) bar.scrollBy({
    left: left || right,
    behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
  });
}

const CARD_ICON = ['M3 6.5A1.5 1.5 0 0 1 4.5 5h15A1.5 1.5 0 0 1 21 6.5v11a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5v-11Z', 'M3 9.5h18', 'M6.5 15h4'];
function productIcon(paths = CARD_ICON) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  for (const d of paths) {
    const path = document.createElementNS(svg.namespaceURI, 'path');
    path.setAttribute('d', d);
    svg.append(path);
  }
  return svg;
}

// Tabela de pagamento: à vista, débito, crédito à vista (1x) e parcelas (somente as formas configuradas).
// Nunca mostra o total parcelado: só o valor de cada parcela.
export function paymentOptions(price, fees) {
  const clean = activeFees(fees);
  const rows = [{ label: 'À vista', detail: 'Pix ou dinheiro', total: price }];
  if (clean.debit) rows.push({ label: 'Débito', detail: '', total: cardTotal(price, clean.debit.rate) });
  for (let n = 1; n <= MAX_INSTALLMENTS; n++) {
    const entry = clean.credit[String(n)];
    if (!entry) continue;
    const total = cardTotal(price, entry.rate);
    rows.push({ label: n === 1 ? 'Crédito à vista' : `${n}x`, n, each: Math.round((total / n) * 100) / 100, total });
  }
  return rows;
}

let simulationDialog = null;
function ensureDialog() {
  if (simulationDialog) return simulationDialog;
  simulationDialog = element('dialog', 'payment-dialog');
  simulationDialog.setAttribute('aria-labelledby', 'paymentTitle');
  simulationDialog.addEventListener('click', event => {
    const r = simulationDialog.getBoundingClientRect();
    if (event.target === simulationDialog && (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom)) simulationDialog.close();
  });
  document.body.append(simulationDialog);
  return simulationDialog;
}

export function openPaymentSimulation(group, variant, fees, { emptyHint = '', actions = [] } = {}) {
  const dialog = ensureDialog();
  const head = element('div', 'modal-header');
  const titles = element('div');
  const title = element('h2', '', [group.model, group.capacity].filter(Boolean).join(' · '));
  title.id = 'paymentTitle';
  titles.append(title, element('p', 'modal-subtitle', String(variant.color || '')));
  const close = element('button', 'close-button');
  close.type = 'button';
  close.setAttribute('aria-label', 'Fechar simulação');
  close.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>';
  close.addEventListener('click', () => dialog.close());
  head.append(titles, close);

  const body = element('div', 'modal-body');
  const rows = paymentOptions(variant.minimum, fees);
  const table = element('div', 'payment-table');
  for (const row of rows) {
    const line = element('div', 'payment-row' + (row.label === 'À vista' ? ' cash' : ''));
    const left = element('div', 'payment-label');
    left.append(element('strong', '', row.label));
    if (row.detail) left.append(element('span', '', row.detail));
    const right = element('div', 'payment-value');
    if (row.n && row.n > 1) {
      right.append(element('strong', '', `${row.n}x de ${brl(row.each)}`));
    } else {
      right.append(element('strong', '', brl(row.total)));
    }
    line.append(left, right);
    table.append(line);
  }
  body.append(table);
  if (rows.length === 1) body.append(element('p', 'modal-explainer', emptyHint || 'Pagamento no cartão sob consulta.'));
  if (actions.length) {
    const bar = element('div', 'payment-actions');
    for (const action of actions) {
      const button = element('button', action.primary ? 'primary-btn' : 'topbar-btn', action.label);
      button.type = 'button';
      button.addEventListener('click', () => action.onClick(dialog, button));
      bar.append(button);
    }
    body.append(bar);
  }
  dialog.replaceChildren(head, body);
  dialog.showModal();
}

// Caixa de seleção para exportar (aparece só no modo "Selecionar produtos").
export function selectBox(group, variant, selection, row) {
  const box = element('input', 'select-box');
  box.type = 'checkbox';
  box.checked = selection.has(group, variant);
  box.setAttribute('aria-label', `Selecionar ${group.model} ${group.capacity || ''} ${variant.color}`);
  row.classList.toggle('selected', box.checked);
  box.addEventListener('click', event => event.stopPropagation());
  box.addEventListener('change', () => { selection.toggle(group, variant, box.checked); row.classList.toggle('selected', box.checked); });
  return box;
}

function capacityLabel(capacity) {
  const text = String(capacity || '');
  return text.includes('·') ? text : text.replace(/\s+/g, '');
}
function conditionLabel(group) {
  return group.category === 'seminovos' || group.category === 'cpo' ? 'Seminovo' : 'Produto Novo Lacrado';
}

// "Ver": todas as cores e valores à vista do modelo; tocar numa cor abre a simulação no cartão.
let viewDialog = null;
export function openColorsView(group, onCard) {
  if (!viewDialog) {
    viewDialog = element('dialog', 'view-dialog');
    viewDialog.setAttribute('aria-labelledby', 'viewTitle');
    viewDialog.addEventListener('click', event => {
      if (event.target !== viewDialog) return;
      const r = viewDialog.getBoundingClientRect();
      if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) viewDialog.close();
    });
    document.body.append(viewDialog);
  }
  const head = element('div', 'view-header');
  const titles = element('div', 'view-titles');
  const title = element('h2', '', [String(group.model || '').toUpperCase(), capacityLabel(group.capacity)].filter(Boolean).join(' '));
  title.id = 'viewTitle';
  titles.append(title, element('p', '', `${conditionLabel(group)} • Preços válidos à vista e simulação no cartão`));
  const close = element('button', 'sim-close');
  close.type = 'button';
  close.setAttribute('aria-label', 'Fechar');
  close.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>';
  close.addEventListener('click', () => viewDialog.close());
  head.append(titles, close);
  const list = element('div', 'view-list');
  for (const variant of group.variants || []) {
    const row = element('button', 'view-row');
    row.type = 'button';
    row.title = 'Simular no cartão';
    const color = element('span', 'view-color');
    const dot = element('span', 'color-dot');
    dot.style.backgroundColor = swatch(variant.key);
    dot.setAttribute('aria-hidden', 'true');
    color.append(dot, element('span', '', String(variant.color || '')));
    const price = element('span', 'view-price');
    price.append(element('small', '', 'À vista'), element('strong', '', brl(variant.minimum)));
    const card = element('span', 'view-card');
    card.append(productIcon());
    row.append(color, price, card);
    row.addEventListener('click', () => { viewDialog.close(); onCard(group, variant); });
    list.append(row);
  }
  viewDialog.replaceChildren(head, list);
  if (!viewDialog.open) viewDialog.showModal();
}

// Cartão do produto: nome, armazenamento, cores, valor à vista, "Ver" e o botão de simulação. Nunca custo.
// onCard(group, variant): o que o ícone de cartão abre (padrão: tabela de pagamento simples).
export function showcaseCard(group, { fees = null, emptyHint = '', selection = null, onCard = null } = {}) {
  const openCard = onCard || ((g, v) => openPaymentSimulation(g, v, fees, { emptyHint }));
  const article = element('article', 'product-card showcase-card');
  const header = element('div', 'card-head');
  const titles = element('div', 'showcase-titles');
  const title = element('h2', 'product-name', String(group.model || '').toUpperCase());
  title.title = title.textContent;
  titles.append(title);
  if (group.capacity) titles.append(element('span', 'capacity-chip', capacityLabel(group.capacity)));
  const view = element('button', 'view-button');
  view.type = 'button';
  view.append(productIcon(['M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z', 'M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0']));
  view.setAttribute('aria-label', `Ver todas as cores de ${group.model} ${group.capacity || ''}`);
  view.addEventListener('click', event => { event.stopPropagation(); openColorsView(group, openCard); });
  header.append(titles, view);
  article.append(header);
  for (const variant of group.variants || []) {
    const row = element('div', 'variant-row');
    const color = element('div', 'variant-color');
    if (selection?.active) color.append(selectBox(group, variant, selection, row));
    const dot = element('span', 'color-dot');
    dot.style.backgroundColor = swatch(variant.key);
    dot.setAttribute('aria-hidden', 'true');
    color.append(dot, element('span', 'color-name', String(variant.color || '').toUpperCase()));
    const actions = element('div', 'variant-actions');
    const pricing = element('div', 'price-stack');
    pricing.append(element('span', 'price-label', 'À vista'), element('strong', 'price', money(variant.minimum)));
    const button = element('button', 'eye-button card-button');
    button.type = 'button';
    button.append(productIcon());
    button.title = 'Simular pagamento no cartão';
    button.setAttribute('aria-label', `Simular pagamento de ${group.model} ${variant.color}`);
    button.addEventListener('click', event => { event.stopPropagation(); openCard(group, variant); });
    actions.append(pricing, button);
    row.append(color, actions);
    article.append(row);
  }
  return article;
}

export function renderAndroidBrands(groups, category) {
  const filter = document.getElementById('androidFilter');
  filter.hidden = category !== 'android';
  if (filter.hidden) return;
  const select = document.getElementById('androidBrand');
  const previous = select.value;
  const brands = [...new Set(groups.filter(g => g.category === 'android').map(g => g.model.split(' ')[0]))].sort();
  select.replaceChildren(new Option('Todas as marcas', ''), ...brands.map(b => new Option(b, b)));
  if (brands.includes(previous)) select.value = previous;
}

export function matchesAndroidBrand(group) {
  const brand = document.getElementById('androidBrand').value;
  return group.category !== 'android' || !brand || group.model.split(' ')[0] === brand;
}
