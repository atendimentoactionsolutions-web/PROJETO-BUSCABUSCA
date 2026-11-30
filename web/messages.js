// Cálculo do simulador e textos copiados (simulação, card e listas de preço).
// Nenhum texto daqui mostra custo, margem, DFU ou taxa interna.
import { CATEGORIES } from './catalog.js';
import { activeFees, MAX_INSTALLMENTS } from './store-pricing.js';

const CATEGORY_LABELS = { ...Object.fromEntries(CATEGORIES), mac: 'MacBook' };
const CATEGORY_ORDER = Object.fromEntries(CATEGORIES.map(([id], i) => [id, i]));

// Sempre duas casas: R$ 8.850,00
export function brl(value) {
  return Number(value || 0).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL', minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
const round2 = v => Math.round(v * 100) / 100;
const isUsed = category => category === 'seminovos' || category === 'cpo';

// "16 GB RAM · 512 GB" → { ram: '16GB', storage: '512GB' }
export function splitCapacity(capacity) {
  const parts = String(capacity || '').split('·').map(p => p.trim().replace(/\s+(GB|TB)\b/gi, '$1').toUpperCase()).filter(Boolean);
  const ram = parts.find(p => /RAM/.test(p));
  const storage = parts.filter(p => p !== ram).join(' ');
  return { ram: ram ? ram.replace(/\s*RAM\s*/, '').trim() : '', storage };
}
function productTitle(model, capacity) {
  const { ram, storage } = splitCapacity(capacity);
  return [model, ram, storage].filter(Boolean).join(' ').toUpperCase();
}

// ===== Simulador =====
// items: [{model, capacity, color, category, price, qty}]
// discount: {type:'fixed'|'percent', value}; entry: número; trade: {active, label, value}
export function computeQuote({ items = [], discount = null, entry = 0, trade = null, fees = null } = {}) {
  const lines = items.map(item => {
    const qty = Math.max(1, Math.floor(Number(item.qty) || 1));
    const price = Math.max(0, Number(item.price) || 0);
    return { ...item, qty, price, subtotal: round2(price * qty) };
  });
  const subtotal = round2(lines.reduce((sum, l) => sum + l.subtotal, 0));
  let discountValue = 0, discountPct = null;
  if (discount && Number(discount.value) > 0) {
    if (discount.type === 'percent') {
      discountPct = Math.min(100, Number(discount.value));
      discountValue = round2(subtotal * discountPct / 100);
    } else {
      discountValue = Math.min(subtotal, round2(Number(discount.value)));
    }
  }
  const total = round2(subtotal - discountValue);
  const entryValue = Math.min(total, Math.max(0, round2(Number(entry) || 0)));
  const tradeActive = Boolean(trade && trade.active && Number(trade.value) > 0);
  const tradeValue = tradeActive ? Math.min(round2(total - entryValue), Math.max(0, round2(Number(trade.value)))) : 0;
  const balance = Math.max(0, round2(total - entryValue - tradeValue));
  const options = [];
  if (balance > 0) {
    const credit = activeFees(fees).credit;
    for (let n = 1; n <= MAX_INSTALLMENTS; n++) {
      const entryFee = credit[String(n)];
      if (!entryFee || entryFee.rate >= 100) continue;
      const cardTotal = balance / (1 - entryFee.rate / 100);   // repasse da taxa, precisão total
      options.push({ n, total: cardTotal, each: cardTotal / n });
    }
  }
  return { lines, subtotal, discountValue, discountPct, total, entryValue, tradeActive, tradeValue,
    tradeLabel: tradeActive ? String(trade.label || '').trim() : '', balance, options };
}

function itemDetails(line, { unitLabel }) {
  const { ram } = splitCapacity(line.capacity);
  const out = [`Quantidade: ${line.qty} ${line.qty === 1 ? 'unidade' : 'unidades'}`];
  if (ram) out.push(`RAM: ${ram}`);
  if (line.color && line.color.toUpperCase() !== 'PADRÃO') out.push(`Cor: ${line.color}`);
  if (unitLabel) out.push(`${unitLabel}: ${brl(line.price)}`);
  return out;
}
function productHeading(line) {
  if (!line.model) return 'VALOR AVULSO';
  const { storage } = splitCapacity(line.capacity);
  return `${String(line.model || '').toUpperCase()}${storage ? ` (${storage})` : ''}`;
}

export function simulationMessage(quote) {
  const out = ['SIMULAÇÃO DE PARCELAMENTO', ''];
  if (quote.lines.length === 1) {
    const line = quote.lines[0];
    if (!line.model) {   // calculadora de taxas: valor digitado, sem produto do catálogo
      if (line.qty > 1) out.push(`Quantidade: ${line.qty} unidades`, `Valor unitário: ${brl(line.price)}`);
      else out.push(`Valor: ${brl(line.price)}`);
    } else {
      out.push(`Produto: ${productHeading(line)}`, ...itemDetails(line, { unitLabel: line.qty > 1 ? 'Preço Unitário' : '' }));
    }
  } else {
    out.push('PRODUTOS DA COTAÇÃO:', '');
    quote.lines.forEach((line, i) => {
      out.push(`${i + 1}. ${productHeading(line)}`, ...itemDetails(line, { unitLabel: 'Preço unitário' }), `Subtotal: ${brl(line.subtotal)}`, '');
    });
    if (out[out.length - 1] === '') out.pop();
  }
  if (quote.discountValue > 0) {
    const pct = quote.discountPct !== null ? ` (${String(quote.discountPct).replace('.', ',')}%)` : '';
    out.push('', `Desconto: - ${brl(quote.discountValue)}${pct}`);   // linha em branco antes, como na vitrine
  }
  out.push('', `Valor Total À Vista (PIX): ${brl(quote.total)}`);
  if (quote.tradeActive && quote.tradeValue > 0) {
    if (quote.tradeLabel) out.push('', `Aparelho na Troca: ${quote.tradeLabel}`);
    out.push('', `Valor Avaliado na Troca: - ${brl(quote.tradeValue)}`);
  }
  if (quote.entryValue > 0) out.push('', `Entrada em PIX: - ${brl(quote.entryValue)}`);
  if (quote.entryValue > 0 || quote.tradeValue > 0) out.push('', `Saldo a Parcelar no Cartão: ${brl(quote.balance)}`);
  if (quote.options.length) {
    out.push('', 'OPÇÕES DE PARCELAMENTO NO CARTÃO:', '');
    for (const o of quote.options) out.push(installmentText(o));
  }
  const products = quote.lines.filter(l => l.category !== 'avulso');   // valor avulso não leva rodapé de garantia
  const used = products.map(l => isUsed(l.category));
  if (!products.length) {
    // sem rodapé
  } else if (!used.some(Boolean)) {
    out.push('', 'Produto novo lacrado com 1 ano de garantia Apple.', 'Emitimos nota fiscal.');
  } else if (products.length > 1) {
    out.push('', 'Garantia: 1 ano Apple para produtos novos lacrados e 90 dias da loja para seminovos.', 'Emitimos nota fiscal.');
  }
  return out.join('\n');
}

// 1x = "Crédito à vista: R$ X"; 2x em diante = "2x de R$ X". Nunca mostra o total parcelado.
export function installmentText(o) {
  return o.n === 1 ? `Crédito à vista: ${brl(o.each)}` : `${o.n}x de ${brl(o.each)}`;
}

// ===== Card e listas de preço =====
const PAYMENT_LINES = ['Valores válidos para pagamento à vista.', 'Consulte opções de parcelamento no cartão.'];

// group: {model, capacity, category, variants:[{color, minimum}]}
export function cardMessage(group) {
  const out = [productTitle(group.model, group.capacity), ''];
  for (const v of group.variants || []) out.push(`${v.color} • ${brl(v.minimum)}`);
  if (!isUsed(group.category)) out.push('', 'Produto novo lacrado com 1 ano de garantia Apple.', 'Emitimos nota fiscal.');
  out.push('', ...PAYMENT_LINES);
  return out.join('\n');
}

// rows: saída de exportRows (categoria, modelo, capacidade, cor, preço, card opcional)
export function priceListMessage(rows, { cost = false, withCard = false } = {}) {
  const sectionOrder = category => category === 'seminovos' ? -1 : (CATEGORY_ORDER[category] ?? 99);
  const sorted = [...rows].sort((a, b) => sectionOrder(a.category) - sectionOrder(b.category));
  const out = [];
  let category = null, product = null;
  function appendFooter() {
    if (cost) return;
    let warranty = '1 ano de garantia Apple.';
    if (category === 'seminovos') warranty = '3 meses de garantia da loja.';
    if (category === 'cpo' || category === 'accessories') warranty = 'Consulte a garantia deste produto.';
    out.push('', warranty, 'Emitimos nota fiscal.', 'Parcelamos em até 18x. Consulte as taxas da maquininha.');
  }
  for (const row of sorted) {
    if (row.category !== category) {
      if (out.length) {
        appendFooter();
        out.push('');
      }
      category = row.category; product = null;
      out.push('-----------------', (CATEGORY_LABELS[row.category] || row.categoryLabel || '').toUpperCase(), '-----------------');
    }
    const title = productTitle(row.model, row.capacity);
    if (title !== product) {
      product = title;
      out.push('', title, '');
    }
    const card = withCard && row.card ? ` (ou ${row.card.n === 1 ? `crédito à vista ${brl(row.card.each)}` : `${row.card.n}x de ${brl(row.card.each)}`})` : '';
    out.push(`${row.color} • ${brl(row.price)}${card}`);
  }
  if (!rows.length) return 'Nenhum produto selecionado.';
  appendFooter();
  return out.join('\n');
}
