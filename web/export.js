// Exportação de valores: monta linhas a partir dos grupos do catálogo e gera texto (WhatsApp) ou planilha (CSV para Excel).
import { CATEGORIES, money, sortCatalogForDisplay } from './catalog.js';

const CATEGORY_LABELS = Object.fromEntries(CATEGORIES);
const CATEGORY_ORDER = Object.fromEntries(CATEGORIES.map(([id], i) => [id, i]));

export function variantId(group, variant) {
  return `${group.key}::${variant.key}`;
}

export function initialExportScope(requestedScope, currentCategory) {
  if (['all', 'category', 'selected'].includes(requestedScope)) return requestedScope;
  return CATEGORY_ORDER[currentCategory] !== undefined ? 'category' : 'all';
}

// groups: grupos já com o preço desejado em variant.minimum (custo ou loja física).
// scope: {type:'all'} | {type:'category', category} | {type:'selected', ids:Set}
export function exportRows(groups, scope, { cardOf = null } = {}) {
  const byCategory = new Map();
  for (const g of (groups || [])) {
    if (!g || !g.category) continue;
    if (!byCategory.has(g.category)) byCategory.set(g.category, []);
    byCategory.get(g.category).push(g);
  }
  const orderedCategories = [
    ...CATEGORIES.map(([id]) => id).filter(id => byCategory.has(id)),
    ...[...byCategory.keys()].filter(id => CATEGORY_ORDER[id] === undefined),
  ];
  const rows = [];
  for (const category of orderedCategories) {
    if (scope?.type === 'category' && category !== scope.category) continue;
    const list = byCategory.get(category) || [];
    for (const group of sortCatalogForDisplay(list)) {
      for (const variant of group.variants || []) {
        if (scope?.type === 'selected' && !scope.ids?.has(variantId(group, variant))) continue;
        const price = Number(variant.minimum);
        if (!Number.isFinite(price) || price <= 0) continue;
        const card = cardOf ? cardOf(price) : null;
        rows.push({
          category, categoryLabel: CATEGORY_LABELS[category] || category,
          model: group.model, capacity: group.capacity || '', color: variant.color || '', price, card,
        });
      }
    }
  }
  return rows;
}

export function exportText(rows, { title = '', date = new Date() } = {}) {
  const lines = [];
  if (title) lines.push(`*${title}*`);
  lines.push(`Valores de ${date.toLocaleDateString('pt-BR')}`);
  let category = null, product = null;
  for (const row of rows) {
    if (row.category !== category) {
      category = row.category; product = null;
      lines.push('', `▪️ *${row.categoryLabel.toUpperCase()}*`);
    }
    const name = [row.model, row.capacity].filter(Boolean).join(' ');
    if (name !== product) { product = name; lines.push(`*${name}*`); }
    const card = row.card ? ` (ou ${row.card.n}x de ${money(row.card.each)})` : '';
    lines.push(`${row.color} — ${money(row.price)}${card}`);
  }
  if (!rows.length) lines.push('', 'Nenhum produto selecionado.');
  return lines.join('\n');
}

const csvCell = value => {
  const text = String(value ?? '');
  return /[";\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
};
const brNumber = value => Number(value).toFixed(2).replace('.', ',');

// CSV com ";" e BOM: abre direto no Excel em português.
export function exportCsv(rows, { priceLabel = 'Preço' } = {}) {
  const hasCard = rows.some(r => r.card);
  const header = ['Categoria', 'Modelo', 'Armazenamento', 'Cor', priceLabel];
  if (hasCard) header.push('Parcelas', 'Valor da parcela');
  const lines = [header.map(csvCell).join(';')];
  for (const r of rows) {
    const cells = [r.categoryLabel, r.model, r.capacity, r.color, brNumber(r.price)];
    if (hasCard) cells.push(r.card ? (r.card.n === 1 ? 'Crédito à vista' : r.card.n) : '', r.card ? brNumber(r.card.each) : '');
    lines.push(cells.map(csvCell).join(';'));
  }
  return '﻿' + lines.join('\r\n');
}
