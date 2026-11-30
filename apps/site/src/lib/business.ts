import { getSite } from '@/config';
import { ApiError, api, apiEnabled } from './api';
import { businessAgenda } from './appointments';
import { BUSINESS_SEGMENTS } from './painel';
import { SUGGESTED_RULES } from './booking-rules';
import type { BookingRuleValues } from './booking-rules';
import { businessCategories } from './signup';
import type { SiteConfig } from '@/types/site';

/** Como o negócio atende: o `service_mode` da API. */
export const SERVICE_MODES = [
  { value: 'PRESENCIAL', label: 'No meu espaço' },
  { value: 'ONLINE', label: 'Online' },
  { value: 'HIBRIDO', label: 'No meu espaço e online' },
] as const;

export type ServiceMode = (typeof SERVICE_MODES)[number]['value'];

export const isServiceMode = (value: string): value is ServiceMode => SERVICE_MODES.some((mode) => mode.value === value);

/** Negócio, no formato de `GET /businesses/{id}`. */
export interface BusinessRow {
  id: string;
  name: string;
  category_id: number;
  whatsapp: string;
  service_mode: ServiceMode;
  description: string | null;
  address: string | null;
  city: string | null;
  instagram: string | null;
  tax_id: string | null;
  slug: string | null;
  is_published: boolean;
  /** Muda a cada logo enviado: é a versão na URL da imagem. */
  logo_updated_at: string | null;
  booking_buffer_minutes: number;
  min_notice_hours: number;
  booking_horizon_days: number;
  cancel_notice_hours: number;
}

/**
 * As regras salvas. Negócio que nunca passou pelo passo 5 ainda está com os valores de antes das
 * regras (sem intervalo, sem antecedência, 120 dias): o passo abre com as sugestões do protótipo.
 */
export function savedRules(business: BusinessRow): BookingRuleValues {
  const untouched =
    business.booking_buffer_minutes === 0 && business.min_notice_hours === 0 && business.booking_horizon_days === 120;
  if (untouched && business.cancel_notice_hours === 12) return SUGGESTED_RULES;
  const { booking_buffer_minutes, min_notice_hours, booking_horizon_days, cancel_notice_hours } = business;
  return { booking_buffer_minutes, min_notice_hours, booking_horizon_days, cancel_notice_hours };
}

export const onlyDigits = (value: string) => value.replace(/\D/g, '');

/** O logo pelo próprio site (`/logo/{id}`), com a versão para o navegador não mostrar o antigo. */
export function logoAvatar(business: { id: string; name: string; logo_updated_at: string | null }) {
  if (!business.logo_updated_at) return undefined;
  return { src: `/logo/${business.id}?v=${encodeURIComponent(business.logo_updated_at)}`, alt: `Logo de ${business.name}` };
}

/** Envia o logo escolhido no formulário (`PUT /businesses/{id}/logo`); a API confere e reduz a imagem. */
export async function uploadLogo(token: string, businessId: string, file: File): Promise<void> {
  const form = new FormData();
  form.append('file', file, file.name);
  try {
    await api(`/businesses/${businessId}/logo`, { method: 'PUT', token, form, timeout: 30_000 });
  } catch (error) {
    // 413 e 422 viram o campo `logo`, para a tela dizer o que fazer.
    if (error instanceof ApiError && (error.status === 413 || error.status === 422)) {
      throw new ApiError(422, error.message, [error.status === 413 ? 'logo_size' : 'logo']);
    }
    throw error;
  }
}

/** Formato do link do WhatsApp: só dígitos, com o 55 na frente quando falta. */
export function whatsappLink(phone: string): string {
  const digits = onlyDigits(phone);
  return digits.length <= 11 ? `55${digits}` : digits;
}

// A API guarda o endereço num campo só; o bairro vai junto, depois deste separador.
const DISTRICT_SEPARATOR = ' — ';

export function joinAddress(street: string, district: string): string | null {
  return [street, district].filter(Boolean).join(DISTRICT_SEPARATOR) || null;
}

export function splitAddress(address: string | null): { street: string; district: string } {
  const at = address?.lastIndexOf(DISTRICT_SEPARATOR) ?? -1;
  if (!address || at < 0) return { street: address ?? '', district: '' };
  return { street: address.slice(0, at), district: address.slice(at + DISTRICT_SEPARATOR.length) };
}

/** Categorias do cadastro. Com a API, o valor enviado é o id de `GET /business-categories`. */
export async function categoryOptions(): Promise<Array<{ value: string; label: string }>> {
  if (!apiEnabled()) return BUSINESS_SEGMENTS.map((name) => ({ value: name, label: name }));
  return (await businessCategories()).map((row) => ({ value: String(row.id), label: row.name }));
}

/** O negócio de quem entrou, buscado uma vez por requisição. `undefined` na demonstração ou sem negócio. */
export async function currentBusiness(locals: App.Locals): Promise<BusinessRow | undefined> {
  const { user, token } = locals;
  if (user.sessionId !== 'api' || !user.businessId || !token) return undefined;
  locals.business ??= await api<BusinessRow>(`/businesses/${user.businessId}`, { token });
  return locals.business;
}

/**
 * Configuração que monta o painel. Com a API, nome, descrição, WhatsApp, serviços e horário vêm do
 * negócio de verdade; do exemplo fica só o que o back não guarda, como o tema e as regras da agenda.
 */
export async function panelSite(locals: App.Locals): Promise<SiteConfig | undefined> {
  const site = getSite(locals.user.tenantSlug);
  const business = await currentBusiness(locals);
  if (!site || !business || !locals.token) return site;
  const { nameSuffix: _suffix, headline: _headline, ...profile } = site.profile;
  const request = { via: 'whatsapp' as const, phone: whatsappLink(business.whatsapp) };
  const { agenda } = await businessAgenda(locals.token, site.agenda && { ...site.agenda, request });
  return {
    ...site,
    // Os links para a página pública (agendar, campanha) apontam para a do negócio, depois de publicada.
    ...(business.slug ? { slug: business.slug } : {}),
    profile: {
      ...profile,
      name: business.name,
      ...(business.description ? { headline: business.description } : {}),
      ...(logoAvatar(business) ? { avatar: logoAvatar(business)! } : {}),
    },
    agenda: {
      ...site.agenda,
      ...agenda,
      request,
      minNoticeHours: business.min_notice_hours,
      horizonDays: business.booking_horizon_days,
      cancelNoticeHours: business.cancel_notice_hours,
    },
  };
}
