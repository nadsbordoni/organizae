import { ApiError, api } from './api';
import { formatPrice, parsePrice } from './agenda';
import type { ServiceCategory } from '@/types/agenda';

/**
 * Catálogo do negócio logado (`/categories` e `/services`), no formato da agenda do site: categorias
 * com os serviços dentro. Serviço sem categoria entra numa categoria à parte, no fim.
 */

export interface ServiceResponse {
  id: string;
  name: string;
  price: string;
  duration_minutes: number;
  description: string | null;
  is_active: boolean;
  category_id: string | null;
}

interface CategoryResponse {
  id: string;
  name: string;
}

export const UNCATEGORIZED = 'sem-categoria';

export async function loadCatalog(token: string): Promise<ServiceCategory[]> {
  const [categories, services] = await Promise.all([
    api<CategoryResponse[]>('/categories', { token }),
    api<ServiceResponse[]>('/services', { token }),
  ]);
  const groups = [...categories, { id: UNCATEGORIZED, name: 'Outros serviços' }].map((category) => ({
    id: category.id,
    name: category.name,
    services: services
      .filter((service) => (service.category_id ?? UNCATEGORIZED) === category.id)
      .map((service) => ({
        id: service.id,
        name: service.name,
        durationMinutes: service.duration_minutes,
        price: formatPrice(Math.round(Number(service.price) * 100)),
        ...(service.description ? { description: service.description } : {}),
        // Pausado no painel some da página pública, como o rascunho do protótipo.
        ...(service.is_active ? {} : { hidden: true }),
      })),
  }));
  // A categoria à parte só aparece quando tem serviço; as do negócio aparecem mesmo vazias.
  return groups.filter((group) => group.id !== UNCATEGORIZED || group.services.length);
}

/** 'R$ 120,00' → '120.00', o `Decimal` que a API espera; `undefined` quando não dá para ler. */
export function apiPrice(text: string): string | undefined {
  const cents = parsePrice(text);
  return cents === undefined ? undefined : (cents / 100).toFixed(2);
}

/** Um item do passo Serviços da configuração inicial, como o campo escondido `servicos` manda. */
interface SetupCategory {
  name: string;
  services: Array<{ name: string; minutes: number; price: string }>;
}

const sameName = (a: string, b: string) => a.trim().toLocaleLowerCase('pt-BR') === b.trim().toLocaleLowerCase('pt-BR');

/** O passo Serviços em formato de tela, a partir do banco. */
export async function setupCatalog(token: string): Promise<SetupCategory[]> {
  return (await loadCatalog(token)).map((category) => ({
    name: category.name,
    services: category.services.map((service) => ({
      name: service.name,
      minutes: service.durationMinutes,
      price: service.price ?? '',
    })),
  }));
}

/**
 * Grava o passo Serviços: cria o que é novo, atualiza duração e preço do que já existe e apaga o que
 * saiu da lista. Serviço que já tem atendimento não pode ser apagado (409): fica pausado.
 */
export async function saveSetupCatalog(token: string, json: string): Promise<void> {
  const wanted = JSON.parse(json) as SetupCategory[];
  const [categories, services] = await Promise.all([
    api<CategoryResponse[]>('/categories', { token }),
    api<ServiceResponse[]>('/services', { token }),
  ]);
  const kept = new Set<string>();

  for (const group of wanted) {
    const category =
      categories.find((c) => sameName(c.name, group.name)) ??
      (await api<CategoryResponse>('/categories', { method: 'POST', token, body: { name: group.name.trim() } }));
    for (const item of group.services) {
      const price = apiPrice(item.price);
      if (price === undefined) throw new ApiError(422, 'invalid price', ['price']);
      const body = { name: item.name.trim(), price, duration_minutes: item.minutes, category_id: category.id, is_active: true };
      const existing = services.find((s) => !kept.has(s.id) && sameName(s.name, item.name) && (s.category_id ?? UNCATEGORIZED) === category.id);
      const saved = existing
        ? await api<ServiceResponse>(`/services/${existing.id}`, { method: 'PATCH', token, body })
        : await api<ServiceResponse>('/services', { method: 'POST', token, body });
      kept.add(saved.id);
    }
  }

  for (const service of services.filter((s) => !kept.has(s.id))) {
    try {
      await api(`/services/${service.id}`, { method: 'DELETE', token });
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 409)) throw error;
      await api(`/services/${service.id}`, { method: 'PATCH', token, body: { is_active: false } });
    }
  }
}

/**
 * O agendamento online sempre escolhe uma profissional. No negócio de uma pessoa só, a dona é essa
 * profissional: sem nenhuma cadastrada, ela entra com todos os serviços; sendo a única, recebe os novos.
 */
export async function ensureOwnerProfessional(token: string, ownerName: string): Promise<void> {
  const [professionals, services] = await Promise.all([
    api<Array<{ id: string }>>('/professionals?limit=100', { token }),
    api<ServiceResponse[]>('/services', { token }),
  ]);
  const serviceIds = services.filter((service) => service.is_active).map((service) => service.id);
  if (!professionals.length) {
    await api('/professionals', { method: 'POST', token, body: { name: ownerName, service_ids: serviceIds } });
  } else if (professionals.length === 1) {
    await api(`/professionals/${professionals[0]!.id}/services`, { method: 'PUT', token, body: { service_ids: serviceIds } });
  }
}
