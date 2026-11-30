import type { Agenda } from '@/types/agenda';
import type { AppointmentRow, ClientPurchaseRow, ClientRow } from '@/types/painel';
import { nowInBusinessTime } from './agenda';
import { ApiError, api, apiEnabled } from './api';
import { businessAgenda, toRow } from './appointments';
import type { AppointmentResponse } from './appointments';
import { isAway, summarize } from './clients';
import type { ClientStatus, ClientSummary, ClientTotals } from './clients';
import { forTenant } from './dados-exemplo';

/** Clientes do negócio logado (`/clients`), no mesmo formato dos dados de exemplo. */

interface ClientResponse {
  id: string;
  name: string;
  phone: string;
  email: string | null;
  notes: string | null;
  birth_date: string | null;
  referral: Referral | null;
  whatsapp_opt_in: boolean;
  created_at: string;
}

interface ClientSummaryResponse {
  status: 'ACTIVE' | 'NEW' | 'INACTIVE';
  visits: number;
  first_visit_at: string | null;
  last_visit_at: string | null;
  days_since_last_visit: number | null;
  total_spent: string;
}

interface ClientWithSummaryResponse {
  client: ClientResponse;
  summary: ClientSummaryResponse;
}

const STATUS: Record<ClientSummaryResponse['status'], ClientStatus> = {
  ACTIVE: 'regular',
  NEW: 'new',
  INACTIVE: 'away',
};

interface ClientPurchaseResponse {
  id: string;
  description: string;
  amount: string;
  paid_at: string;
}

/** O máximo que a API devolve por pedido. */
const PAGE_SIZE = 100;

/** A API manda `Decimal` em texto. */
const toCents = (amount: string) => Math.round(Number(amount) * 100);

type Referral = 'INSTAGRAM' | 'REFERRAL' | 'GOOGLE' | 'WHATSAPP' | 'OTHER';

/** O formulário mostra o rótulo; a API guarda o código. "Não informado" é `null`. */
const REFERRAL_LABELS: Record<Referral, string> = {
  INSTAGRAM: 'Instagram',
  REFERRAL: 'Indicação',
  GOOGLE: 'Google',
  WHATSAPP: 'WhatsApp',
  OTHER: 'Outro',
};

const referralCode = (label: string) =>
  (Object.keys(REFERRAL_LABELS) as Referral[]).find((code) => REFERRAL_LABELS[code] === label) ?? null;

const toClientRow = (client: ClientResponse): ClientRow => ({
  ...client,
  referral: client.referral && REFERRAL_LABELS[client.referral],
});

function toTotals(summary: ClientSummaryResponse, timezone: string): ClientTotals {
  const localDate = (instant: string | null) =>
    instant ? nowInBusinessTime(timezone, new Date(instant)).date : undefined;
  return {
    status: STATUS[summary.status],
    visits: summary.visits,
    spentCents: toCents(summary.total_spent),
    firstVisit: localDate(summary.first_visit_at),
    lastVisit: localDate(summary.last_visit_at),
    daysAway: summary.days_since_last_visit ?? undefined,
  };
}

/** Todas as páginas de uma lista de clientes com os totais. */
async function allSummaries(token: string, timezone: string, path: string, params: Record<string, string> = {}) {
  const found: ClientSummary[] = [];
  for (;;) {
    const query = new URLSearchParams({ ...params, offset: String(found.length), limit: String(PAGE_SIZE) });
    const page = await api<ClientWithSummaryResponse[]>(`${path}?${query}`, { token });
    found.push(...page.map((item) => ({ client: toClientRow(item.client), ...toTotals(item.summary, timezone) })));
    if (page.length < PAGE_SIZE) return found;
  }
}

export function clientsApi(token: string, timezone: string) {
  return {
    async clients(): Promise<ClientRow[]> {
      // PROTÓTIPO: só a primeira página (até 100); paginar quando algum negócio passar disso.
      return (await api<ClientResponse[]>('/clients?limit=100', { token })).map(toClientRow);
    },

    /** `undefined` se não existe ou é de outro negócio: a API responde 404 nos dois casos. */
    async client(id: string): Promise<ClientRow | undefined> {
      try {
        return toClientRow(await api<ClientResponse>(`/clients/${encodeURIComponent(id)}`, { token }));
      } catch (error) {
        if (error instanceof ApiError && (error.status === 404 || error.status === 422)) return undefined;
        throw error;
      }
    },

    /** Do mais recente ao mais antigo. */
    async clientAppointments(id: string): Promise<AppointmentRow[]> {
      const history = await api<AppointmentResponse[]>(`/clients/${encodeURIComponent(id)}/appointments`, { token });
      return history.map((item) => toRow(item, timezone)).filter((row): row is AppointmentRow => row !== undefined);
    },

    /** Somados pela API: não dependem de quantos atendimentos a ficha carregou. */
    async clientTotals(id: string): Promise<ClientTotals | undefined> {
      return toTotals(await api<ClientSummaryResponse>(`/clients/${encodeURIComponent(id)}/summary`, { token }), timezone);
    },

    /** Da mais recente à mais antiga (até 100). */
    async clientPurchases(id: string): Promise<ClientPurchaseRow[]> {
      const purchases = await api<ClientPurchaseResponse[]>(`/clients/${encodeURIComponent(id)}/purchases`, { token });
      return purchases.map((item) => ({
        id: item.id,
        description: item.description,
        amount_cents: toCents(item.amount),
        paid_on: nowInBusinessTime(timezone, new Date(item.paid_at)).date,
      }));
    },
  };
}

/**
 * Com a API, clientes e catálogo do banco; sem ela, os do exemplo. `summaries` traz a carteira inteira
 * e `inactive`, quem está há mais de `days` dias sem visita.
 */
export async function clientData(token: string | undefined, tenantSlug: string, siteAgenda: Agenda | undefined) {
  if (!apiEnabled() || !token) {
    const dados = forTenant(tenantSlug);
    const summaries = async (): Promise<ClientSummary[]> => {
      const today = nowInBusinessTime(siteAgenda?.timezone ?? 'America/Sao_Paulo').date;
      const clients = await dados.clients();
      return Promise.all(clients.map(async (c) => summarize(c, await dados.clientAppointments(c.id), today, siteAgenda)));
    };
    const inactive = async (days: number) =>
      (await summaries())
        .filter((summary) => isAway(summary, days))
        .sort((a, b) => (a.daysAway ?? Infinity) - (b.daysAway ?? Infinity));
    return { live: false, agenda: siteAgenda, dados, summaries, inactive };
  }
  const { agenda } = await businessAgenda(token, siteAgenda);
  const { timezone } = agenda;
  return {
    live: true,
    agenda,
    dados: clientsApi(token, timezone),
    summaries: () => allSummaries(token, timezone, '/clients/summaries'),
    inactive: (days: number) => allSummaries(token, timezone, '/clients/inactive', { days: String(days) }),
  };
}

export interface ClientInput {
  name: string;
  phone: string;
  email: string;
  notes: string;
  /** 'AAAA-MM-DD' ou vazio. */
  birthDate: string;
  /** Rótulo do formulário, ex.: 'Instagram'. */
  referral: string;
  whatsappOptIn: boolean;
}

export function readClientForm(form: FormData): ClientInput {
  const text = (name: string) => String(form.get(name) ?? '').trim();
  return {
    name: text('nome'),
    phone: text('telefone'),
    email: text('email').toLowerCase(),
    notes: text('observacoes'),
    birthDate: text('nascimento'),
    referral: text('origem'),
    whatsappOptIn: form.get('whatsapp') !== null,
  };
}

/** Cria (`POST`) ou atualiza (`PATCH`) e devolve o id. Campo opcional vazio vai como `null`, para apagar. */
export async function saveClient(token: string, input: ClientInput, id?: string): Promise<string> {
  const body = {
    name: input.name,
    phone: input.phone,
    email: input.email || null,
    notes: input.notes || null,
    birth_date: input.birthDate || null,
    referral: referralCode(input.referral),
    whatsapp_opt_in: input.whatsappOptIn,
  };
  const saved = await api<ClientResponse>(id ? `/clients/${encodeURIComponent(id)}` : '/clients', {
    method: id ? 'PATCH' : 'POST',
    token,
    body,
  });
  return saved.id;
}

export function clientError(error: unknown): string {
  if (error instanceof ApiError && error.status === 409) return 'Já existe um cliente com este telefone.';
  if (error instanceof ApiError && error.status === 422) {
    if (error.fields.includes('phone')) return 'Telefone inválido. Use DDD e número, ex.: (81) 99999-9999.';
    if (error.fields.includes('email')) return 'E-mail inválido. Confira o endereço.';
    if (error.fields.includes('birth_date')) return 'Data de nascimento inválida. Use uma data entre 1900 e hoje.';
    return 'Confira os dados do cliente e tente de novo.';
  }
  return 'Não foi possível salvar o cliente agora. Tente de novo em instantes.';
}

/** Valores digitados de volta no formulário, depois de um erro. */
export function draftClient(input: ClientInput, base?: ClientRow): ClientRow {
  return {
    id: base?.id ?? '',
    created_at: base?.created_at ?? '',
    birth_date: input.birthDate || null,
    referral: input.referral || null,
    whatsapp_opt_in: input.whatsappOptIn,
    name: input.name,
    phone: input.phone,
    email: input.email || null,
    notes: input.notes || null,
  };
}
