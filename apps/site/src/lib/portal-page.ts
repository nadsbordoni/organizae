import type { AstroGlobal } from 'astro';
import { formatDuration, nowInBusinessTime } from './agenda';
import { ApiError, api } from './api';
import { toRow } from './appointments';
import type { AppointmentResponse } from './appointments';
import { customerToken, forgetCustomer, rememberCustomer } from './customer-session';
import { forTenant } from './dados-exemplo';
import { catalogTotal, compactPrice, endTime, serviceIds, serviceNames } from './painel';
import { publicSite } from './public-site';
import type { Agenda } from '@/types/agenda';
import type { AppointmentRow, ClientRow } from '@/types/painel';

/**
 * O que toda tela da área da cliente carrega. Sem a API, a cliente de exemplo. Com ela, os horários
 * do telefone que abriu o link (`?acesso=`, que vira cookie e sai da URL). Sem acesso, vai para a
 * tela que explica como entrar. `undefined`: negócio sem agenda, a página vira 404.
 */
export async function loadPortal(astro: AstroGlobal) {
  const site = await publicSite(astro.params.slug);
  if (!site?.agenda) return undefined;
  const now = nowInBusinessTime(site.agenda.timezone);

  if (!site.api) {
    const { client, appointments } = await forTenant(site.slug).clientPortal();
    return { site, agenda: site.agenda, now, client, appointments, firstName: client.name.split(' ')[0]!, token: undefined };
  }

  const access = astro.url.searchParams.get('acesso');
  if (access) {
    rememberCustomer(astro.cookies, site.slug, access, { secure: astro.url.protocol === 'https:' });
    const clean = new URL(astro.url);
    clean.searchParams.delete('acesso');
    return astro.redirect(clean.pathname + clean.search, 303);
  }
  const locked = astro.redirect(`/${site.slug}/meus-agendamentos/acesso`, 303);
  const token = customerToken(astro.cookies);
  if (!token) return locked;

  let rows: AppointmentResponse[];
  try {
    rows = await api<AppointmentResponse[]>(`/public/businesses/${site.api.businessId}/my/appointments`, { token });
  } catch (error) {
    // Link vencido (60 dias) ou de outro negócio: pede um novo.
    if (error instanceof ApiError && error.status === 401) {
      forgetCustomer(astro.cookies, site.slug);
      return locked;
    }
    throw error;
  }
  const appointments = rows
    .map((item) => toRow(item, site.agenda!.timezone))
    .filter((row): row is AppointmentRow => row !== undefined);
  // O nome e o telefone saem do horário mais recente: a cliente não tem cadastro próprio.
  const latest = rows[0];
  const client: ClientRow = {
    id: '',
    name: latest?.customer_name ?? 'Cliente',
    phone: latest?.customer_phone ?? '',
    email: null,
    notes: null,
    created_at: '',
    birth_date: null,
    referral: null,
    whatsapp_opt_in: false,
  };
  return { site, agenda: site.agenda, now, client, appointments, firstName: client.name.split(' ')[0]!, token };
}

/** Os textos de um atendimento que as telas repetem. */
export function describe(row: AppointmentRow, agenda: Agenda) {
  const price = catalogTotal([row], agenda);
  return {
    service: serviceNames(row, agenda),
    end: endTime(row),
    duration: formatDuration(row.duration_min),
    price: price ? compactPrice(price) : undefined,
    /** Para o reagendar e o "Agendar de novo" abrirem com o mesmo serviço. */
    query: `servicos=${(serviceIds(row) ?? []).join(',')}`,
  };
}
