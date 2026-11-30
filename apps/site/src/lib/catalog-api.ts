import { ApiError, api } from './api';
import { formatPrice, parsePrice } from './agenda';
import { failureMessage } from './form-post';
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

/** O formulário de serviço do painel (`ServiceForm`), já lido. */
export interface ServiceInput {
  name: string;
  description: string;
  price: string;
  minutes: number;
  /** Id da categoria, `UNCATEGORIZED` ou `nova`. */
  categoryId: string;
  newCategory: string;
  /** Só quando a equipe tem mais de uma pessoa e o formulário mostrou a escolha. */
  professionals?: string[];
  /** `active`, `soon` ou `draft`: a API só tem ativo ou não, então "em breve" fica fora da página. */
  state: string;
}

export function readServiceForm(form: FormData): ServiceInput {
  const text = (name: string) => String(form.get(name) ?? '').trim();
  return {
    name: text('nome'),
    description: text('descricao'),
    price: text('preco'),
    minutes: Number(text('duracao')),
    categoryId: text('categoria'),
    newCategory: text('nova-categoria'),
    ...(form.has('equipe') ? { professionals: form.getAll('profissionais').map(String) } : {}),
    state: text('situacao') || 'active',
  };
}

/** Cria ou atualiza o serviço e quem o atende; devolve o id. */
export async function saveService(token: string, input: ServiceInput, ownerName: string, id?: string): Promise<string> {
  const price = apiPrice(input.price);
  if (price === undefined) throw new ApiError(422, 'invalid price', ['price']);

  let categoryId: string | null = input.categoryId === UNCATEGORIZED ? null : input.categoryId;
  if (input.categoryId === 'nova') {
    const categories = await api<CategoryResponse[]>('/categories', { token });
    categoryId =
      categories.find((c) => sameName(c.name, input.newCategory))?.id ??
      (await api<CategoryResponse>('/categories', { method: 'POST', token, body: { name: input.newCategory } })).id;
  }
  const body = {
    name: input.name,
    description: input.description || null,
    price,
    duration_minutes: input.minutes,
    category_id: categoryId,
    is_active: input.state === 'active',
  };
  const saved = await api<ServiceResponse>(id ? `/services/${id}` : '/services', { method: id ? 'PATCH' : 'POST', token, body });

  if (!input.professionals) {
    await ensureOwnerProfessional(token, ownerName);
    return saved.id;
  }
  const team = await api<Array<{ id: string; services: Array<{ id: string }> }>>('/professionals?limit=100', { token });
  for (const professional of team) {
    const ids = professional.services.map((service) => service.id).filter((serviceId) => serviceId !== saved.id);
    const wanted = input.professionals.includes(professional.id);
    if (wanted === professional.services.some((service) => service.id === saved.id)) continue;
    await api(`/professionals/${professional.id}/services`, {
      method: 'PUT',
      token,
      body: { service_ids: wanted ? [...ids, saved.id] : ids },
    });
  }
  return saved.id;
}

export function serviceError(error: unknown): string {
  return failureMessage(error, {
    name: 'Confira o nome do serviço.',
    price: 'Confira o preço: use o formato R$ 90 ou R$ 90,50.',
    duration_minutes: 'Confira a duração.',
    conflict: 'Já existe uma categoria com esse nome.',
  });
}
