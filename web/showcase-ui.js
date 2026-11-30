// Cartão da vitrine (preço final). Usado na aba "Vitrine" do lojista e no link público.
import { money, swatch } from './catalog.js';

export function element(tag, className, content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content !== undefined) node.textContent = content;
  return node;
}

function marginText(rule) {
  if (!rule || !Number(rule.value)) return 'sem margem';
  return rule.type === 'fixed' ? `+${money(rule.value)}` : `+${String(rule.value).replace('.', ',')}%`;
}

const SOURCE_LABEL = { model: 'modelo', category: 'categoria', default: 'geral' };

export function showcaseCard(group, { showCost = false } = {}) {
  const article = element('article', 'product-card showcase-card');
  const header = element('div', 'card-head');
  const title = element('h2', 'product-name', String(group.model || '').toUpperCase());
  title.title = title.textContent;
  header.append(title);
  if (group.capacity) {
    header.append(element('span', 'capacity', group.capacity.includes('·') ? group.capacity : group.capacity.replace(/\s+/g, '')));
  }
  article.append(header);
  const isNew = group.condition === 'Novo / Lacrado';
  const conditionText = isNew ? (group.sealed ? 'Lacrado' : 'Novo') : group.condition;
  article.append(element('div', 'condition-label' + (isNew ? ' sealed' : ''), conditionText));
  if (showCost && group.rule) {
    article.append(element('div', 'margin-note', `Margem ${marginText(group.rule)} · regra ${SOURCE_LABEL[group.rule.source] || 'geral'}`));
  }
  for (const variant of group.variants || []) {
    const row = element('div', 'variant-row');
    const color = element('div', 'variant-color');
    const dot = element('span', 'color-dot');
    dot.style.backgroundColor = swatch(variant.key);
    dot.setAttribute('aria-hidden', 'true');
    color.append(dot, element('span', 'color-name', String(variant.color || '').toUpperCase()));
    const pricing = element('div', 'price-stack');
    pricing.append(element('span', 'price-label', 'À VISTA'), element('strong', 'price', money(variant.minimum)));
    if (variant.card) pricing.append(element('span', 'card-note', `ou ${variant.card.n}x de ${money(variant.card.each)}`));
    if (showCost && Number.isFinite(variant.cost)) pricing.append(element('span', 'cost-note', `custo ${money(variant.cost)}`));
    const actions = element('div', 'variant-actions');
    actions.append(pricing);
    row.append(color, actions);
    article.append(row);
  }
  return article;
}
