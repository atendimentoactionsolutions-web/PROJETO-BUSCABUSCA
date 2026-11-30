// Simulador de Parcelamento no Cartão (Loja física): produto, outros produtos do catálogo,
// preço unitário, quantidade, desconto, entrada no PIX, aparelho na troca e parcelas.
// 1x aparece como "Crédito à vista"; nunca mostra o total parcelado.
import { brl, computeQuote, simulationMessage, cardMessage } from './messages.js';
import { swatch } from './catalog.js';

export const TRADE_MODELS = [
  'iPhone 18 Pro Max', 'iPhone 18 Pro', 'iPhone 18 Plus', 'iPhone 18', 'iPhone 17 Pro Max', 'iPhone 17 Pro', 'iPhone 17 Air',
  'iPhone 17 Plus', 'iPhone 17', 'iPhone 17e', 'iPhone 16 Pro Max', 'iPhone 16 Pro', 'iPhone 16 Plus', 'iPhone 16', 'iPhone 16e',
  'iPhone 15 Pro Max', 'iPhone 15 Pro', 'iPhone 15 Plus', 'iPhone 15', 'iPhone 14 Pro Max', 'iPhone 14 Pro', 'iPhone 14 Plus',
  'iPhone 14', 'iPhone 13 Pro Max', 'iPhone 13 Pro', 'iPhone 13', 'iPhone 13 Mini', 'iPhone 12 Pro Max', 'iPhone 12 Pro',
  'iPhone 12', 'iPhone 12 Mini', 'iPhone 11 Pro Max', 'iPhone 11 Pro', 'iPhone 11',
];
export const OTHER_MODEL = '__outro__';
export const TRADE_STORAGES = ['64GB', '128GB', '256GB', '512GB', '1TB', '2TB'];

// "16.600,00" / "16600" / "16600.5" / "R$ 1.000" → número (0 quando vazio ou inválido)
export function parseMoney(text) {
  let s = String(text ?? '').replace(/R\$|\s/g, '');
  if (!s) return 0;
  if (s.includes(',')) s = s.replace(/\./g, '').replace(',', '.');
  else if (!/^\d+\.\d{1,2}$/.test(s)) s = s.replace(/\./g, '');
  const n = Number(s);
  return Number.isFinite(n) && n > 0 ? Math.round(n * 100) / 100 : 0;
}
export function formatMoneyInput(n) {
  return n > 0 ? Number(n).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '';
}

const normalize = s => String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
  .replace(/(\d)\s+(gb|tb)\b/g, '$1$2').replace(/\s+/g, ' ').trim();
// Busca por todas as palavras (modelo, capacidade ou cor), sem acento e sem diferenciar "256 GB" de "256GB".
export function searchCatalog(items, query, limit = 60) {
  const terms = normalize(query).split(' ').filter(Boolean);
  const out = [];
  for (const item of items || []) {
    const hay = normalize(`${item.model} ${item.capacity || ''} ${item.color || ''}`);
    if (terms.every(t => hay.includes(t))) { out.push(item); if (out.length >= limit) break; }
  }
  return out;
}

export function emptySimState(main = null) {
  return {
    main, mainPrice: main ? Number(main.price) || 0 : 0, mainQty: 1, extras: [],
    discountType: 'fixed', discountValue: 0, entry: 0,
    trade: { active: false, model: 'iPhone 13', other: '', storage: '128GB', value: 0 },
  };
}
export function tradeLabel(trade) {
  const model = trade.model === OTHER_MODEL ? String(trade.other || '').trim() : trade.model;
  return [model, trade.storage].filter(Boolean).join(' ');
}
// Produto principal (ou valor avulso da calculadora) + outros produtos → mesma conta do simulador.
export function simulatorQuote(state, fees) {
  const items = [];
  if (state.mainPrice > 0) {
    items.push(state.main
      ? { ...state.main, price: state.mainPrice, qty: state.mainQty }
      : { model: '', capacity: '', color: '', category: 'avulso', price: state.mainPrice, qty: state.mainQty });
  }
  for (const extra of state.extras) items.push({ ...extra });
  return computeQuote({
    items,
    discount: { type: state.discountType, value: state.discountValue },
    entry: state.entry,
    trade: { active: state.trade.active, label: tradeLabel(state.trade), value: state.trade.value },
    fees,
  });
}

// ===== Interface =====
const ICONS = {
  card: ['M3 6.5A1.5 1.5 0 0 1 4.5 5h15A1.5 1.5 0 0 1 21 6.5v11a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5v-11Z', 'M3 9.5h18', 'M6.5 15h4'],
  close: ['m6 6 12 12', 'M18 6 6 18'],
  plus: ['M12 5v14', 'M5 12h14'],
  minus: ['M5 12h14'],
  box: ['M21 8 12 3 3 8v8l9 5 9-5V8Z', 'M3 8l9 5 9-5', 'M12 13v8'],
  cash: ['M3 7h18v10H3z', 'M12 14.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z', 'M6.5 12h.01M17.5 12h.01'],
  percent: ['M19 5 5 19', 'M6.5 9a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z', 'M17.5 20a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z'],
  dollar: ['M12 2v20', 'M17 6H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6'],
  swap: ['M7 4 3 8l4 4', 'M3 8h14', 'm17 20 4-4-4-4', 'M21 16H7'],
  phone: ['M7 2h10a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2Z', 'M11 18h2'],
  copy: ['M9 9h11v11H9z', 'M5 15H4V4h11v1'],
  eye: ['M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z', 'M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0'],
};
export function svgIcon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  for (const d of ICONS[name] || []) {
    const path = document.createElementNS(svg.namespaceURI, 'path');
    path.setAttribute('d', d);
    svg.append(path);
  }
  return svg;
}
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
function fieldLabel(iconName, text) {
  const label = el('span', 'sim-label');
  label.append(svgIcon(iconName), document.createTextNode(text));
  return label;
}
function moneyInput(id, ariaLabel) {
  const wrap = el('div', 'sim-input sim-money');
  wrap.append(el('span', 'sim-prefix', 'R$'));
  const input = el('input');
  input.type = 'text'; input.inputMode = 'decimal'; input.placeholder = '0,00'; input.id = id; input.autocomplete = 'off';
  input.setAttribute('aria-label', ariaLabel);
  input.addEventListener('blur', () => { input.value = formatMoneyInput(parseMoney(input.value)); });
  wrap.append(input);
  return { wrap, input };
}
function capacityText(capacity) {
  const text = String(capacity || '');
  return text.includes('·') ? text : text.replace(/\s+/g, '');
}

// options: { catalog: () => itens [{id, model, capacity, color, colorKey, category, price, group}],
//            fees: () => taxas da conta, copy: (texto, elementoStatus, mensagemOk) => Promise }
export function createSimulator({ catalog, fees, copy }) {
  let state = emptySimState();
  const dialog = el('dialog', 'sim-dialog');
  dialog.setAttribute('aria-labelledby', 'simTitle');
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const r = dialog.getBoundingClientRect();
    if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) dialog.close();
  });

  const header = el('div', 'sim-header');
  const title = el('h2', 'sim-title');
  title.id = 'simTitle';
  title.append(svgIcon('card'), document.createTextNode('Simulador de Parcelamento no Cartão'));
  const closeBtn = el('button', 'sim-close');
  closeBtn.type = 'button'; closeBtn.setAttribute('aria-label', 'Fechar simulador');
  closeBtn.append(svgIcon('close'));
  closeBtn.addEventListener('click', () => dialog.close());
  header.append(title, closeBtn);

  const body = el('div', 'sim-body');
  // Produto principal
  const product = el('div', 'sim-box sim-product');
  const productName = el('h3', 'sim-product-name');
  const chips = el('div', 'sim-chips');
  product.append(productName, chips);

  // Outros produtos
  const products = el('div', 'sim-box sim-products');
  const productsHead = el('div', 'sim-products-head');
  const addBtn = el('button', 'sim-add');
  addBtn.type = 'button';
  addBtn.append(svgIcon('plus'), document.createTextNode('Adicionar outro produto'));
  productsHead.append(addBtn);
  const search = el('div', 'sim-search');
  search.hidden = true;
  const searchLabel = el('label', 'sim-search-label', 'Buscar no catálogo');
  const searchInput = el('input', 'sim-search-input');
  searchInput.type = 'search'; searchInput.id = 'simSearch'; searchInput.placeholder = 'Busque modelo, capacidade ou cor…'; searchInput.autocomplete = 'off';
  searchLabel.htmlFor = 'simSearch';
  const results = el('div', 'sim-results');
  search.append(searchLabel, searchInput, results);
  const extrasList = el('div', 'sim-extras');
  const productsTotal = el('div', 'sim-products-total');
  const productsTotalValue = el('strong');
  productsTotal.append(el('span', '', 'Total dos produtos'), productsTotalValue);
  products.append(productsHead, search, extrasList, productsTotal);

  // Preço, quantidade, desconto, entrada e saldo
  const fields = el('div', 'sim-box sim-fields');
  const grid = el('div', 'sim-grid');
  const priceField = el('div', 'sim-field');
  const price = moneyInput('simPrice', 'Preço unitário');
  priceField.append(fieldLabel('cash', 'Preço unitário'), price.wrap);
  const qtyField = el('div', 'sim-field');
  const qtyWrap = el('div', 'sim-input sim-qty');
  const minus = el('button', 'sim-step'); minus.type = 'button'; minus.setAttribute('aria-label', 'Diminuir quantidade'); minus.append(svgIcon('minus'));
  const qty = el('input'); qty.type = 'number'; qty.min = '1'; qty.step = '1'; qty.inputMode = 'numeric'; qty.id = 'simQty'; qty.setAttribute('aria-label', 'Quantidade');
  const plus = el('button', 'sim-step'); plus.type = 'button'; plus.setAttribute('aria-label', 'Aumentar quantidade'); plus.append(svgIcon('plus'));
  qtyWrap.append(minus, qty, plus);
  qtyField.append(fieldLabel('plus', 'Quantidade'), qtyWrap);
  const discountField = el('div', 'sim-field');
  const discountWrap = el('div', 'sim-input sim-discount');
  const discountType = el('select'); discountType.id = 'simDiscountType'; discountType.setAttribute('aria-label', 'Tipo de desconto');
  discountType.append(new Option('R$', 'fixed'), new Option('%', 'percent'));
  const discount = el('input'); discount.type = 'text'; discount.inputMode = 'decimal'; discount.placeholder = '0'; discount.id = 'simDiscount'; discount.autocomplete = 'off';
  discount.setAttribute('aria-label', 'Desconto total');
  discountWrap.append(discountType, discount);
  discountField.append(fieldLabel('percent', 'Desconto total'), discountWrap);
  const entryField = el('div', 'sim-field');
  const entry = moneyInput('simEntry', 'Entrada no PIX ou dinheiro');
  entryField.append(fieldLabel('dollar', 'Entrada PIX'), entry.wrap);
  grid.append(priceField, qtyField, discountField, entryField);
  const balanceField = el('div', 'sim-field sim-balance-field');
  const balance = el('div', 'sim-balance');
  balanceField.append(fieldLabel('card', 'Saldo no cartão'), balance);
  fields.append(grid, balanceField);

  // Troca
  const trade = el('div', 'sim-box sim-trade');
  const tradeToggle = el('label', 'sim-trade-toggle');
  const tradeOn = el('input'); tradeOn.type = 'checkbox'; tradeOn.id = 'simTradeOn';
  tradeToggle.append(tradeOn, svgIcon('swap'), document.createTextNode('Deseja dar algum aparelho na troca?'));
  const tradeFields = el('div', 'sim-trade-fields');
  tradeFields.hidden = true;
  const modelField = el('div', 'sim-field');
  const tradeModel = el('select', 'sim-select'); tradeModel.id = 'simTradeModel'; tradeModel.setAttribute('aria-label', 'Modelo do celular');
  for (const m of TRADE_MODELS) tradeModel.append(new Option(m, m));
  tradeModel.append(new Option('Outro modelo (digitar)…', OTHER_MODEL));
  const tradeOther = el('input', 'sim-text'); tradeOther.type = 'text'; tradeOther.maxLength = 60; tradeOther.placeholder = 'Digite o modelo'; tradeOther.hidden = true;
  tradeOther.setAttribute('aria-label', 'Outro modelo');
  modelField.append(fieldLabel('phone', 'Modelo do celular'), tradeModel, tradeOther);
  const storageField = el('div', 'sim-field');
  const tradeStorage = el('select', 'sim-select'); tradeStorage.id = 'simTradeStorage'; tradeStorage.setAttribute('aria-label', 'Capacidade');
  for (const s of TRADE_STORAGES) tradeStorage.append(new Option(s, s));
  storageField.append(fieldLabel('box', 'Capacidade (GB)'), tradeStorage);
  const valueField = el('div', 'sim-field');
  const tradeValue = moneyInput('simTradeValue', 'Valor da avaliação');
  valueField.append(fieldLabel('dollar', 'Avaliação'), tradeValue.wrap);
  tradeFields.append(modelField, storageField, valueField);
  trade.append(tradeToggle, tradeFields);

  // Parcelas
  const table = el('div', 'sim-table');
  const tableHead = el('div', 'sim-table-head');
  tableHead.append(el('span', '', 'Parcela'), el('span', '', 'Valor da parcela'));
  const tableRows = el('div', 'sim-table-rows');
  table.append(tableHead, tableRows);

  body.append(product, products, fields, trade, table);

  const footer = el('div', 'sim-footer');
  const status = el('span', 'sim-status'); status.setAttribute('role', 'status');
  const copyCard = el('button', 'topbar-btn sim-copy-card', 'Copiar card'); copyCard.type = 'button';
  const copyBtn = el('button', 'sim-copy'); copyBtn.type = 'button';
  copyBtn.append(svgIcon('copy'), document.createTextNode('Copiar texto WhatsApp'));
  footer.append(status, copyCard, copyBtn);

  dialog.append(header, body, footer);
  document.body.append(dialog);

  // ===== Atualização =====
  function quote() { return simulatorQuote(state, fees()); }
  function refresh() {
    const q = quote();
    balance.textContent = brl(q.balance);
    productsTotal.hidden = !state.extras.length;
    productsTotalValue.textContent = brl(q.subtotal);
    const options = q.options;
    if (!options.length) {
      const hint = !q.lines.length ? 'Informe o preço ou adicione um produto.'
        : q.balance <= 0 ? 'Sem saldo para parcelar.'
        : 'Configure as taxas da maquininha na engrenagem ao lado do seu nome.';
      tableRows.replaceChildren(el('p', 'sim-hint', hint));
    } else {
      tableRows.replaceChildren(...options.map(o => {
        const row = el('div', 'sim-row' + (o.n === 1 ? ' sim-row-first' : ''));
        row.append(el('span', '', o.n === 1 ? 'Crédito à vista' : `${o.n}x`), el('strong', '', brl(o.each)));
        return row;
      }));
    }
    status.textContent = '';
    return q;
  }
  function renderExtras() {
    extrasList.replaceChildren(...state.extras.map((item, index) => {
      const row = el('div', 'sim-extra');
      const info = el('div', 'sim-extra-info');
      info.append(el('strong', '', [item.model, capacityText(item.capacity)].filter(Boolean).join(' ')), el('span', '', String(item.color || '').toUpperCase()));
      const unit = el('div', 'sim-extra-col');
      unit.append(el('span', '', 'Valor unitário'), el('strong', '', brl(item.price)));
      const qtyCol = el('div', 'sim-extra-col');
      const q = el('input', 'sim-extra-qty'); q.type = 'number'; q.min = '1'; q.step = '1'; q.value = String(item.qty);
      q.setAttribute('aria-label', `Quantidade de ${item.model}`);
      qtyCol.append(el('span', '', 'Qtd'), q);
      const subCol = el('div', 'sim-extra-col');
      const sub = el('strong', 'sim-extra-sub', brl(item.price * item.qty));
      subCol.append(el('span', '', 'Subtotal'), sub);
      q.addEventListener('input', () => {
        item.qty = Math.max(1, Math.floor(Number(q.value) || 1));
        sub.textContent = brl(item.price * item.qty);
        refresh();
      });
      q.addEventListener('blur', () => { q.value = String(item.qty); });
      const remove = el('button', 'sim-remove'); remove.type = 'button';
      remove.setAttribute('aria-label', `Remover ${item.model}`); remove.append(svgIcon('close'));
      remove.addEventListener('click', () => { state.extras.splice(index, 1); renderExtras(); refresh(); });
      row.append(info, unit, qtyCol, subCol, remove);
      return row;
    }));
  }
  function renderResults() {
    const found = searchCatalog(catalog(), searchInput.value);
    results.replaceChildren(...(found.length ? found.map(item => {
      const row = el('button', 'sim-result'); row.type = 'button';
      const info = el('span', 'sim-result-info');
      info.append(el('strong', '', [item.model, capacityText(item.capacity)].filter(Boolean).join(' ')), el('span', '', String(item.color || '').toUpperCase()));
      const value = el('span', 'sim-result-price', `${brl(item.price)} +`);
      row.append(info, value);
      row.addEventListener('click', () => {
        const existing = state.extras.find(e => e.id === item.id);
        if (existing) existing.qty += 1;
        else state.extras.push({ id: item.id, model: item.model, capacity: item.capacity, color: item.color, category: item.category, price: item.price, qty: 1 });
        renderExtras(); refresh();
        status.textContent = `${item.model} adicionado.`;
      });
      return row;
    }) : [el('p', 'sim-hint', 'Nenhum produto encontrado.')]));
  }
  function renderProduct() {
    const main = state.main;
    productName.textContent = main ? String(main.model || '').toUpperCase() : 'CALCULADORA DE TAXAS';
    chips.replaceChildren();
    if (main) {
      if (main.capacity) { const chip = el('span', 'sim-chip'); chip.append(svgIcon('box'), document.createTextNode(capacityText(main.capacity))); chips.append(chip); }
      if (main.color) {
        const chip = el('span', 'sim-chip');
        const dot = el('span', 'color-dot'); dot.style.backgroundColor = swatch(main.colorKey || main.color);
        chip.append(dot, document.createTextNode(`Cor: ${String(main.color).toUpperCase()}`));
        chips.append(chip);
      }
    }
    chips.hidden = !chips.childElementCount;
    copyCard.hidden = !(main && main.group);
  }

  // ===== Eventos =====
  addBtn.addEventListener('click', () => {
    search.hidden = !search.hidden;
    addBtn.classList.toggle('active', !search.hidden);
    if (!search.hidden) { renderResults(); searchInput.focus(); }
  });
  searchInput.addEventListener('input', renderResults);
  price.input.addEventListener('input', () => { state.mainPrice = parseMoney(price.input.value); refresh(); });
  const setQty = n => { state.mainQty = Math.max(1, Math.floor(n) || 1); qty.value = String(state.mainQty); refresh(); };
  qty.addEventListener('input', () => { state.mainQty = Math.max(1, Math.floor(Number(qty.value) || 1)); refresh(); });
  qty.addEventListener('blur', () => { qty.value = String(state.mainQty); });
  minus.addEventListener('click', () => setQty(state.mainQty - 1));
  plus.addEventListener('click', () => setQty(state.mainQty + 1));
  const readDiscount = () => { state.discountType = discountType.value; state.discountValue = parseMoney(discount.value); refresh(); };
  discountType.addEventListener('change', readDiscount);
  discount.addEventListener('input', readDiscount);
  entry.input.addEventListener('input', () => { state.entry = parseMoney(entry.input.value); refresh(); });
  tradeOn.addEventListener('change', () => { state.trade.active = tradeOn.checked; tradeFields.hidden = !tradeOn.checked; refresh(); });
  tradeModel.addEventListener('change', () => {
    state.trade.model = tradeModel.value;
    tradeOther.hidden = tradeModel.value !== OTHER_MODEL;
    if (!tradeOther.hidden) tradeOther.focus();
    refresh();
  });
  tradeOther.addEventListener('input', () => { state.trade.other = tradeOther.value; refresh(); });
  tradeStorage.addEventListener('change', () => { state.trade.storage = tradeStorage.value; refresh(); });
  tradeValue.input.addEventListener('input', () => { state.trade.value = parseMoney(tradeValue.input.value); refresh(); });
  copyBtn.addEventListener('click', async () => {
    const q = refresh();
    if (!q.lines.length) { status.textContent = 'Informe o preço ou adicione um produto.'; return; }
    await copy(simulationMessage(q), status, 'Texto copiado. Cole no WhatsApp.');
  });
  copyCard.addEventListener('click', async () => {
    if (state.main?.group) await copy(cardMessage(state.main.group), status, 'Card copiado.');
  });

  function open(main) {
    state = emptySimState(main);
    price.input.value = formatMoneyInput(state.mainPrice);
    qty.value = '1';
    discountType.value = 'fixed'; discount.value = '';
    entry.input.value = '';
    tradeOn.checked = false; tradeFields.hidden = true;
    tradeModel.value = state.trade.model; tradeOther.value = ''; tradeOther.hidden = true;
    tradeStorage.value = state.trade.storage; tradeValue.input.value = '';
    search.hidden = true; addBtn.classList.remove('active'); searchInput.value = '';
    renderProduct(); renderExtras(); refresh();
    body.scrollTop = 0;
    if (!dialog.open) dialog.showModal();
    if (!main) price.input.focus();
  }
  return {
    openForProduct: item => open(item),
    openCalculator: () => open(null),
    dialog,
  };
}
