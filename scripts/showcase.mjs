// Gera a vitrine pública de um lojista: lê {products, rules} em stdin e devolve {groups}.
// Usa exatamente o mesmo agrupamento e cálculo do navegador (web/catalog.js + web/store-pricing.js).
import { groupProducts, supplierOffers } from '../web/catalog.js';
import { showcaseGroups } from '../web/store-pricing.js';

let raw = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', chunk => { raw += chunk; });
process.stdin.on('end', () => {
  try {
    const input = JSON.parse(raw || '{}');
    const catalog = groupProducts(input.products || []);
    if (input.customer) {
      const compact = offer => Object.fromEntries(['supplierRef', 'fornecedor', 'cor', 'preco', 'condicao', 'data', 'hora'].map(key => [key, offer[key]]));
      const groups = catalog.map(({key, category, model, capacity, condition, minimum, median, offers, variants}) => ({
        key, category, model, capacity, condition, minimum, median,
        offers: supplierOffers(offers, null).map(compact),
        variants: variants.map(v => ({key: v.key, color: v.color, minimum: v.minimum, note: '',
          offers: supplierOffers(v.offers, null).map(compact)})),
      }));
      process.stdout.write(JSON.stringify({groups}));
      return;
    }
    const groups = showcaseGroups(catalog, input.rules || {}, { includeCost: false, fees: input.fees || null });
    process.stdout.write(JSON.stringify({ ok: true, groups }));
  } catch (error) {
    process.stdout.write(JSON.stringify({ ok: false, error: String(error && error.message || error) }));
    process.exitCode = 1;
  }
});
