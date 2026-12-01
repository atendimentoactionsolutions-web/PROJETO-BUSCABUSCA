import { renderAndroidBrands, matchesAndroidBrand } from './showcase-ui.js';
import { CATEGORY_TABS, sortCatalogForDisplay, catalogSections } from './catalog.js';
import { element, showcaseCard, revealActiveTab } from './showcase-ui.js';

const $ = id => document.getElementById(id);
const PAGE_SIZE = 60;
const REFRESH_MS = 120000;
const slug = decodeURIComponent((location.pathname.split('/')[2] || '').trim());
let groups = [], selected = null, limit = PAGE_SIZE, lastPayload = '', fees = null;

function renderCategories() {
  const counts = new Map(CATEGORY_TABS.map(([id]) => [id, 0]));
  for (const g of groups) counts.set(g.category, (counts.get(g.category) || 0) + 1);
  const available = CATEGORY_TABS.filter(([id]) => counts.get(id));
  if (!selected || !counts.get(selected)) selected = available[0]?.[0] || 'iphone';
  renderAndroidBrands(groups, selected);
  $('categories').replaceChildren(...available.map(([id, label]) => {
    const button = element('button', 'category-tab' + (id === selected ? ' active' : ''));
    button.type = 'button';
    button.setAttribute('aria-pressed', String(id === selected));
    button.append(element('span', 'tab-label', label), element('span', 'tab-count', String(counts.get(id))));
    button.addEventListener('click', () => { selected = id; limit = PAGE_SIZE; renderCategories(); renderCatalog(); revealActiveTab(); });
    return button;
  }));
}

$('androidBrand').addEventListener('change', () => { limit = PAGE_SIZE; renderCatalog(); });
function renderCatalog(error = false) {
  const visible = sortCatalogForDisplay(groups.filter(g => g.category === selected && matchesAndroidBrand(g)));
  const shown = visible.slice(0, limit);
  $('loadMore').hidden = visible.length <= limit;
  if (!visible.length) {
    const empty = element('section', 'empty-state');
    empty.append(element('h2', '', error ? 'Não foi possível carregar os produtos' : 'Nenhum produto disponível agora'),
      element('p', '', error ? 'Tente novamente em instantes.' : 'Volte mais tarde para ver as novidades.'));
    $('catalogGrid').replaceChildren(empty);
    return;
  }
  $('catalogGrid').replaceChildren(...catalogSections(shown).map(section => {
    const wrap = element('section', 'model-section');
    const head = element('div', 'model-section-head');
    head.append(element('h2', 'model-section-title', section.family));
    const grid = element('div', 'catalog-grid showcase-grid');
    grid.append(...section.items.map(g => showcaseCard(g, { fees })));
    wrap.append(head, grid);
    return wrap;
  }));
}

async function refresh() {
  try {
    const response = await fetch(`/api/loja/${encodeURIComponent(slug)}`, { cache: 'no-store', signal: AbortSignal.timeout(20000) });
    const data = await response.json();
    if (!response.ok || !data.ok || !Array.isArray(data.groups)) throw new Error(data.error || 'Falha');
    if (data.storeName) { $('storeName').textContent = data.storeName; document.title = data.storeName; }
    if (data.hasLogo) {
      const src = `/loja/${encodeURIComponent(slug)}/logo.png?v=${encodeURIComponent(data.logoVersion || '')}`;
      if ($('storeLogo').getAttribute('src') !== src) $('storeLogo').src = src;
      $('storeLogo').alt = data.storeName || 'Logo da loja';
      $('storeLogo').hidden = false;
      $('storeName').hidden = true;
    } else { $('storeLogo').hidden = true; $('storeName').hidden = false; }
    fees = data.fees || null;
    const payload = JSON.stringify([data.groups, fees]);
    if (payload !== lastPayload) {
      lastPayload = payload;
      groups = data.groups;
      renderCategories();
      renderCatalog();
    }
    $('storeUpdated').textContent = `Atualizado às ${new Date().toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}`;
    $('storeUpdated').hidden = false;
    $('catalogStatus').textContent = `${groups.length} ${groups.length === 1 ? 'produto' : 'produtos'} disponíveis`;
  } catch (error) {
    $('catalogStatus').textContent = 'Sem atualização no momento · tentando novamente';
    if (!lastPayload) renderCatalog(true);
  } finally {
    $('catalogGrid').setAttribute('aria-busy', 'false');
  }
}

$('loadMore').addEventListener('click', () => { limit += PAGE_SIZE; renderCatalog(); });
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, REFRESH_MS);
