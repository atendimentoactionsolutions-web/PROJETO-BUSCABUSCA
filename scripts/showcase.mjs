// Gera a vitrine pública de um lojista: lê {products, rules} em stdin e devolve {groups}.
// Usa exatamente o mesmo agrupamento e cálculo do navegador (web/catalog.js + web/store-pricing.js).
import { groupProducts } from '../web/catalog.js';
import { showcaseGroups } from '../web/store-pricing.js';

let raw = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', chunk => { raw += chunk; });
process.stdin.on('end', () => {
  try {
    const input = JSON.parse(raw || '{}');
    const groups = showcaseGroups(groupProducts(input.products || []), input.rules || {}, { includeCost: false, fixedPrices: input.fixedPrices, fees: input.fees || null });
    process.stdout.write(JSON.stringify({ ok: true, groups }));
  } catch (error) {
    process.stdout.write(JSON.stringify({ ok: false, error: String(error && error.message || error) }));
    process.exitCode = 1;
  }
});
