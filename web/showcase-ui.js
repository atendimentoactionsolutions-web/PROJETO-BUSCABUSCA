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

const CARD_ICON = ['M3 6.5A1.5 1.5 0 0 1 4.5 5h15A1.5 1.5 0 0 1 21 6.5v11a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5v-11Z', 'M3 9.5h18', 'M6.5 15h4'];
function cardIcon() {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  for (const d of CARD_ICON) {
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

// Cartão do produto: somente nome, armazenamento, cor, valor e o botão de simulação.
export function showcaseCard(group, { fees = null, emptyHint = '', selection = null, actionsFor = null } = {}) {
  const article = element('article', 'product-card showcase-card');
  const header = element('div', 'card-head');
  const title = element('h2', 'product-name', String(group.model || '').toUpperCase());
  title.title = title.textContent;
  header.append(title);
  if (group.capacity) {
    header.append(element('span', 'capacity', group.capacity.includes('·') ? group.capacity : group.capacity.replace(/\s+/g, '')));
  }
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
    pricing.append(element('strong', 'price', money(variant.minimum)));
    const button = element('button', 'eye-button card-button');
    button.type = 'button';
    button.append(cardIcon());
    button.title = 'Simular pagamento no cartão';
    button.setAttribute('aria-label', `Simular pagamento de ${group.model} ${variant.color}`);
    button.addEventListener('click', event => { event.stopPropagation(); openPaymentSimulation(group, variant, fees, { emptyHint, actions: actionsFor ? actionsFor(group, variant) : [] }); });
    actions.append(pricing, button);
    row.append(color, actions);
    article.append(row);
  }
  return article;
}
