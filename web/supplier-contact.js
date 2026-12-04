import { colorLabel, money } from './catalog.js';

export function supplierUrl(group, offer) {
  const phone = String(offer.telefone || '').replace(/\D/g, '');
  if (phone.length < 10 || phone.length > 15) return null;
  const product = [group.model, group.capacity].filter(Boolean).join(' ');
  const message = `Olá, tudo bem?\nO ${product}, na cor ${colorLabel(offer.cor)}, por ${money(offer.preco)}, está disponível?`;
  return `https://wa.me/${phone}?text=${encodeURIComponent(message)}`;
}

export async function consultSupplier(group, offer, screenHeaders, {
  request = fetch,
  open = () => window.open('', '_blank'),
} = {}) {
  const popup = open();
  if (popup) popup.opener = null;
  try {
    const response = await request('/api/customer/contact', {
      method: 'POST',
      headers: { ...screenHeaders, 'Content-Type': 'application/json' },
      body: JSON.stringify({ ref: offer.supplierRef }),
    });
    if (response.status === 401) {
      if (popup) popup.close();
      return { expired: true };
    }
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Falha na consulta');
    const contact = { fornecedor: data.fornecedor || 'Fornecedor não identificado', telefone: data.telefone };
    const url = supplierUrl(group, { ...offer, ...contact });
    if (popup) {
      if (url) popup.location.replace(url);
      else popup.close();
    }
    return { contact, url, popupBlocked: !popup };
  } catch (error) {
    if (popup) popup.close();
    throw error;
  }
}
