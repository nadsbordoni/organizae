import { addDays } from './agenda';
import { summarize } from './clients';
import { clientData } from './clients-api';
import { loadFinance } from './finance-page';
import type { SiteConfig } from '@/types/site';
import type { IsoDate } from '@/types/agenda';

/** O que as telas de inteligência carregam: o financeiro, os clientes resumidos e a agenda da semana que vem. */
export async function loadIntelligence(url: URL, locals: App.Locals, site: SiteConfig, today: IsoDate) {
  const finance = await loadFinance(url, locals, today);
  const { dados } = finance;
  // O histórico de todos os clientes de uma vez: com a API, um pedido por cliente demoraria demais.
  const carteira = await clientData(locals.token, locals.user.tenantSlug, site.agenda);
  const clients = await carteira.dados.clients();
  const histories = await carteira.histories(clients);
  const summaries = clients.map((c) => summarize(c, histories.get(c.id) ?? [], today, site.agenda));
  const nextWeek = await dados.appointmentsBetween(addDays(today, 1), addDays(today, 7));
  return { ...finance, summaries, nextWeek };
}
