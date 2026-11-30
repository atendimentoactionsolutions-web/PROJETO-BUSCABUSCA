// Margens do lojista: fonte única do cálculo de preço final.
// Usado pela aba "Vitrine" (navegador) e pelo link público (servidor, via scripts/showcase.mjs).
import { CATEGORIES, normalize } from './catalog.js';

export const MARGIN_TYPES = ['percent', 'fixed'];
export const CATEGORY_IDS = CATEGORIES.map(([id]) => id);
export const MAX_PERCENT = 1000;
export const MAX_FIXED = 1000000;
export const MAX_MODEL_RULES = 500;
export const MAX_FEE_PERCENT = 30;
export const MAX_INSTALLMENTS = 21;

export function modelRuleKey(model) {
  return normalize(model).replace(/\s+/g, ' ').trim();
}

export function sanitizeRule(rule) {
  if (!rule || typeof rule !== 'object') return null;
  const type = MARGIN_TYPES.includes(rule.type) ? rule.type : null;
  const value = Number(rule.value);
  if (!type || !Number.isFinite(value) || value < 0) return null;
  if (type === 'percent' && value > MAX_PERCENT) return null;
  if (type === 'fixed' && value > MAX_FIXED) return null;
  return { type, value: Math.round(value * 100) / 100 };
}

export function sanitizeRules(rules) {
  const src = rules && typeof rules === 'object' ? rules : {};
  const out = { default: sanitizeRule(src.default) || { type: 'percent', value: 0 }, categories: {}, models: {} };
  for (const id of CATEGORY_IDS) {
    const rule = sanitizeRule(src.categories?.[id]);
    if (rule) out.categories[id] = rule;
  }
  for (const [key, value] of Object.entries(src.models || {}).slice(0, MAX_MODEL_RULES)) {
    const k = modelRuleKey(key);
    const rule = sanitizeRule(value);
    if (k && rule) out.models[k] = rule;
  }
  return out;
}

// Taxas da maquininha (%): débito e crédito de 1x a 21x, cada um com liga/desliga.
// Formato salvo: { debit: {rate, on} | null, credit: { "n": {rate, on} } }.
// Aceita também o formato antigo (número = taxa ativa). Desligar mantém a taxa guardada.
function feeRate(value) {
  if (value === null || value === undefined || value === '') return null;
  const n = Number(value);
  if (!Number.isFinite(n) || n < 0 || n > MAX_FEE_PERCENT) return null;
  return Math.round(n * 100) / 100;
}
function feeEntry(value) {
  if (value && typeof value === 'object') {
    const rate = feeRate(value.rate);
    return rate === null ? null : { rate, on: value.on !== false };
  }
  const rate = feeRate(value);
  return rate === null ? null : { rate, on: true };
}
export function sanitizeFees(fees) {
  const src = fees && typeof fees === 'object' ? fees : {};
  const out = { debit: feeEntry(src.debit), credit: {} };
  for (let n = 1; n <= MAX_INSTALLMENTS; n++) {
    const entry = feeEntry(src.credit?.[n] ?? src.credit?.[String(n)]);
    if (entry) out.credit[String(n)] = entry;
  }
  return out;
}
// Somente as formas ligadas (para cálculo e para o link público).
export function activeFees(fees) {
  const clean = sanitizeFees(fees);
  const out = { debit: clean.debit?.on ? clean.debit : null, credit: {} };
  for (const [n, entry] of Object.entries(clean.credit)) if (entry.on) out.credit[n] = entry;
  return out;
}
// Repasse da taxa: o lojista recebe o mesmo valor do preço à vista.
export function cardTotal(price, rate) {
  const p = Number(price), r = Number(rate) || 0;
  if (!Number.isFinite(p) || p <= 0 || r >= 100) return p;
  return Math.round((p / (1 - r / 100)) * 100) / 100;
}
export function bestInstallment(price, fees) {
  const credit = activeFees(fees).credit;
  const counts = Object.keys(credit).map(Number).sort((a, b) => b - a);
  if (!counts.length) return null;
  const n = counts[0];
  const total = cardTotal(price, credit[String(n)].rate);
  return { n, total, each: Math.round((total / n) * 100) / 100 };
}

// Regra mais específica vence: modelo > categoria > geral.
export function ruleFor(group, rules) {
  const r = rules || {};
  const byModel = r.models?.[modelRuleKey(group?.model)];
  if (byModel) return { ...byModel, source: 'model' };
  const byCategory = r.categories?.[group?.category];
  if (byCategory) return { ...byCategory, source: 'category' };
  return { ...(r.default || { type: 'percent', value: 0 }), source: 'default' };
}

// Sem arredondamento comercial: apenas centavos.
export function applyMargin(cost, rule) {
  const c = Number(cost);
  if (!Number.isFinite(c) || c <= 0) return c;
  const v = Number(rule?.value) || 0;
  const price = rule?.type === 'fixed' ? c + v : c * (1 + v / 100);
  return Math.round(price * 100) / 100;
}

// Converte grupos do catálogo (custo) em grupos da vitrine (preço final).
// includeCost=false remove qualquer rastro de custo/fornecedor (link público).
export function showcaseGroups(groups, rules, { includeCost = false, costOf = (group, variant) => variant.minimum, fees = null } = {}) {
  const clean = sanitizeRules(rules);
  return (groups || []).map(group => {
    const rule = ruleFor(group, clean);
    const sealed = Array.isArray(group.offers)
      ? group.offers.length > 0 && group.offers.every(o => /lacrad/i.test(o?.condicao || ''))
      : Boolean(group.sealed);
    const variants = (group.variants || []).map(variant => {
      const cost = Number(costOf(group, variant));
      const item = { key: variant.key, color: variant.color, minimum: applyMargin(cost, rule) };
      const card = fees ? bestInstallment(item.minimum, fees) : null;
      if (card) item.card = card;
      if (includeCost) item.cost = cost;
      return item;
    }).filter(v => Number.isFinite(v.minimum) && v.minimum > 0)
      .sort((a, b) => a.minimum - b.minimum || String(a.color).localeCompare(String(b.color), 'pt-BR'));
    const out = {
      key: group.key, category: group.category, model: group.model, capacity: group.capacity,
      condition: group.condition, sealed, variants,
      minimum: variants.length ? variants[0].minimum : Infinity,
    };
    if (includeCost) out.rule = rule;
    return out;
  }).filter(group => group.variants.length);
}
