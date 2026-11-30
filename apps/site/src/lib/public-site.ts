import { getSite } from '@/config';
import { assertValidAgenda, formatPrice } from './agenda';
import { ApiError, api, apiEnabled } from './api';
import { toWeekHours } from './appointments';
import type { BusinessHourResponse } from './appointments';
import { logoAvatar, whatsappLink } from './business';
import { baseTheme } from '@/themes/base';
import type { Block } from '@/types/blocks';
import type { SiteConfig } from '@/types/site';

/**
 * Página pública `/{slug}`: a de `config/sites/` quando existe (o exemplo); senão, com a API, a
 * página publicada no painel (`GET /public/pages/{slug}`), montada no mesmo formato.
 */

interface PublicPageResponse {
  id: string;
  slug: string;
  name: string;
  description: string | null;
  whatsapp: string;
  instagram: string | null;
  address: string | null;
  city: string | null;
  services: Array<{ id: string; name: string; description: string | null; price: string; duration_minutes: number }>;
  hours: BusinessHourResponse[];
  logo_updated_at: string | null;
  min_notice_hours: number;
  booking_horizon_days: number;
  cancel_notice_hours: number;
}

const SLUG = /^[a-z0-9]+(-[a-z0-9]+)*$/;

function toSite(page: PublicPageResponse): SiteConfig {
  const phone = whatsappLink(page.whatsapp);
  const place = [page.address, page.city].filter((line): line is string => Boolean(line));
  const blocks: Block[] = [
    { type: 'booking', title: 'Agendar um horário', emphasis: 'primary' },
    { type: 'whatsapp', title: 'Falar no WhatsApp', phone, message: `Oi! Vim pela página da ${page.name}.` },
    { type: 'hours', subtitle: 'Somente com hora marcada' },
    ...(place.length
      ? [
          {
            type: 'location' as const,
            title: 'Onde fica',
            address: place,
            mapsUrl: `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(place.join(', '))}`,
          },
        ]
      : []),
    ...(page.instagram
      ? [{ type: 'section' as const, title: 'Redes' }, { type: 'socials' as const, items: [{ network: 'instagram' as const, handle: page.instagram }] }]
      : []),
  ];

  return {
    slug: page.slug,
    theme: baseTheme,
    profile: {
      name: page.name,
      ...(page.description ? { headline: page.description } : {}),
      ...(logoAvatar(page) ? { avatar: logoAvatar(page)! } : {}),
    },
    seo: { title: page.name, ...(page.description ? { description: page.description } : {}) },
    blocks,
    api: { businessId: page.id },
    agenda: {
      timezone: 'America/Sao_Paulo',
      hours: toWeekHours(page.hours),
      // As regras do negócio: o calendário não oferece dia fora delas, e a API confere de novo.
      minNoticeHours: page.min_notice_hours,
      horizonDays: page.booking_horizon_days,
      cancelNoticeHours: page.cancel_notice_hours,
      request: { via: 'whatsapp', phone },
      categories: [
        {
          id: 'servicos',
          name: 'Serviços',
          services: page.services.map((service) => ({
            id: service.id,
            name: service.name,
            durationMinutes: service.duration_minutes,
            price: formatPrice(Math.round(Number(service.price) * 100)),
            ...(service.description ? { description: service.description } : {}),
          })),
        },
      ],
    },
  };
}

export async function publicSite(slug: string | undefined): Promise<SiteConfig | undefined> {
  const config = slug ? getSite(slug) : undefined;
  // Agenda escrita à mão em `config/sites/`: um horário errado quebra aqui, e não no meio do agendamento.
  if (config?.agenda) assertValidAgenda(config.agenda, config.slug);
  if (config || !slug || !apiEnabled() || !SLUG.test(slug)) return config;
  try {
    return toSite(await api<PublicPageResponse>(`/public/pages/${slug}`));
  } catch (error) {
    // Página que não existe e página ainda não publicada respondem igual: 404.
    if (error instanceof ApiError && (error.status === 404 || error.status === 422)) return undefined;
    throw error;
  }
}
