import { addDays } from './agenda';
import { clientData } from './clients-api';
import { loadFinance } from './finance-page';
import type { SiteConfig } from '@/types/site';
import type { IsoDate } from '@/types/agenda';

/** O que as telas de inteligência carregam: o financeiro, os clientes resumidos e a agenda da semana que vem. */
export async function loadIntelligence(url: URL, locals: App.Locals, site: SiteConfig, today: IsoDate) {
  const finance = await loadFinance(url, locals, today);
  const { dados } = finance;
  const carteira = await clientData(locals.token, locals.user.tenantSlug, site.agenda);
  const summaries = await carteira.summaries();
  const nextWeek = await dados.appointmentsBetween(addDays(today, 1), addDays(today, 7));
  return { ...finance, summaries, nextWeek };
}
