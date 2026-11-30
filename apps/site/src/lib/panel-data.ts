import { addDays, nowInBusinessTime } from './agenda';
import { api, apiEnabled } from './api';
import { toRow } from './appointments';
import type { AppointmentResponse } from './appointments';
import { clientsApi } from './clients-api';
import { forTenant } from './dados-exemplo';
import type { DemoOptions } from './dados-exemplo';
import type { IsoDate } from '@/types/agenda';
import type { AppointmentRow, FinancialCategoryRow, FinancialEntryRow, ProfessionalRow, TimeOffRow } from '@/types/painel';

/**
 * Dados do painel: com a API, do negócio logado, no mesmo formato de `forTenant` (os dados de
 * exemplo), para cada tela trocar uma linha só. Sem a API, ou na demonstração, o exemplo de sempre.
 */

const TIMEZONE = 'America/Sao_Paulo';
/** `GET /appointments` aceita até 31 dias; cada pedido leva um dia a mais de cada lado por causa do fuso. */
const CHUNK_DAYS = 29;
/** Quanto à frente a equipe procura férias e folgas. */
const TIME_OFF_DAYS = 120;
/** A listagem financeira devolve no máximo 100 por página. */
const PAGE = 100;

interface ProfessionalResponse {
  id: string;
  name: string;
  phone: string | null;
  description: string | null;
  is_active: boolean;
  services: Array<{ id: string }>;
}

interface FinancialCategoryResponse {
  id: string;
  name: string;
  type: 'INCOME' | 'EXPENSE';
}

interface FinancialEntryResponse {
  id: string;
  category_id: string;
  type: 'INCOME' | 'EXPENSE';
  description: string;
  amount: string;
  due_date: string;
  paid_at: string | null;
  status: 'PENDING' | 'PAID' | 'CANCELLED';
  appointment_id: string | null;
  competence: string | null;
}

/** Atendimentos crus de `from` a `to`, em pedidos de até 29 dias. */
async function rawAppointments(token: string, from: IsoDate, to: IsoDate): Promise<AppointmentResponse[]> {
  const ranges: Array<[IsoDate, IsoDate]> = [];
  for (let start = from; start <= to; start = addDays(start, CHUNK_DAYS)) {
    const end = addDays(start, CHUNK_DAYS - 1);
    ranges.push([start, end < to ? end : to]);
  }
  const pages = await Promise.all(
    ranges.map(([start, end]) => {
      const query = new URLSearchParams({ starts_at: `${addDays(start, -1)}T00:00:00Z`, ends_at: `${addDays(end, 2)}T00:00:00Z` });
      return api<AppointmentResponse[]>(`/appointments?${query}`, { token });
    }),
  );
  // Os pedidos vizinhos se sobrepõem em um dia: o mesmo atendimento pode vir duas vezes.
  return [...new Map(pages.flat().map((item) => [item.id, item])).values()];
}

const localDate = (instant: string) => nowInBusinessTime(TIMEZONE, new Date(instant)).date;

/**
 * O back ainda não guarda o grupo da categoria (serviços, produtos, custo fixo...). Até guardar,
 * ele sai do nome, que é o que a pessoa escolheu ao cadastrar.
 */
function groupOf(category: FinancialCategoryResponse): FinancialCategoryRow['group'] {
  const name = category.name.toLocaleLowerCase('pt-BR');
  if (category.type === 'INCOME') return /servi|atendimento/.test(name) ? 'services' : /produt|venda/.test(name) ? 'products' : 'other';
  if (/impost|tribut|simples|\bdas\b/.test(name)) return 'tax';
  return /aluguel|labore|sal[aá]rio|software|sistema|estrutura|contador|internet|luz|[aá]gua|condom/.test(name) ? 'fixed' : 'variable';
}

function toEntryRow(entry: FinancialEntryResponse): FinancialEntryRow {
  return {
    id: entry.id,
    category_id: entry.category_id,
    type: entry.type,
    description: entry.description,
    amount_cents: Math.round(Number(entry.amount) * 100),
    due_date: entry.due_date,
    paid_on: entry.paid_at && localDate(entry.paid_at),
    status: entry.status,
    appointment_id: entry.appointment_id,
    competence: entry.competence ?? entry.due_date,
    // Ainda não existem no back.
    payment_method: null,
    invoice: null,
    scheduled: false,
  };
}

export function panelData(locals: App.Locals, demo: DemoOptions = {}) {
  const { token, user } = locals;
  if (!apiEnabled() || !token || user.sessionId !== 'api') return forTenant(user.tenantSlug, demo);

  const today = nowInBusinessTime(TIMEZONE).date;
  const between = async (from: IsoDate, to: IsoDate): Promise<AppointmentRow[]> =>
    (await rawAppointments(token, from, to))
      .map((item) => toRow(item, TIMEZONE))
      .filter((row): row is AppointmentRow => row !== undefined && row.date >= from && row.date <= to)
      .sort((a, b) => `${a.date}${a.start_time}`.localeCompare(`${b.date}${b.start_time}`));
  const professionals = async (): Promise<ProfessionalRow[]> =>
    (await api<ProfessionalResponse[]>('/professionals?limit=100', { token })).map((p) => ({
      id: p.id,
      name: p.name,
      phone: p.phone,
      description: p.description,
      is_active: p.is_active,
      service_ids: p.services.map((s) => s.id),
      email: null,
      // A dona aparece na equipe com o próprio nome: é assim que o cadastro inicial a registra.
      role: user.name && p.name.trim().toLocaleLowerCase('pt-BR') === user.name.trim().toLocaleLowerCase('pt-BR') ? 'owner' : 'professional',
    }));
  const clients = clientsApi(token, TIMEZONE);

  return {
    ...clients,
    appointmentsOn: (date: IsoDate) => between(date, date),
    appointmentsBetween: between,
    // A API ainda não guarda dia fechado (feriado, folga do negócio).
    exceptionsBetween: async (_from: IsoDate, _to: IsoDate) => [],

    async financialCategories(): Promise<FinancialCategoryRow[]> {
      const rows = await api<FinancialCategoryResponse[]>('/financial-categories?limit=100', { token });
      return rows.map((row) => ({ id: row.id, name: row.name, type: row.type, group: groupOf(row) }));
    },

    /** Seis meses para trás e três semanas à frente, como o exemplo, página a página. */
    async financialEntries(): Promise<FinancialEntryRow[]> {
      const query = { start_date: addDays(today, -200), end_date: addDays(today, 21) };
      const rows: FinancialEntryResponse[] = [];
      for (let offset = 0; ; offset += PAGE) {
        const page = await api<FinancialEntryResponse[]>(
          `/financial-entries?${new URLSearchParams({ ...query, offset: String(offset), limit: String(PAGE) })}`,
          { token },
        );
        rows.push(...page);
        if (page.length < PAGE) break;
      }
      return rows.map(toEntryRow);
    },

    // A área da cliente ainda não tem login próprio: continua a demonstração.
    clientPortal: () => forTenant(user.tenantSlug).clientPortal(),

    professionals,
    async professional(id: string) {
      return (await professionals()).find((p) => p.id === id);
    },

    /** Bloqueios de dia inteiro de cada profissional, de hoje em diante. */
    async timeOff(): Promise<TimeOffRow[]> {
      const blocks = (await rawAppointments(token, today, addDays(today, TIME_OFF_DAYS))).filter(
        (item) => item.status === 'BLOCKED' && item.professional_id,
      );
      return blocks.map((block) => ({
        id: block.id,
        professional_id: block.professional_id!,
        starts_on: localDate(block.starts_at),
        // O fim é exclusivo (meia-noite do dia seguinte): o último dia é o anterior.
        ends_on: localDate(new Date(Date.parse(block.ends_at) - 1).toISOString()),
        reason: block.notes ?? 'Indisponível',
      }));
    },
  };
}
