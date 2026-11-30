import { formatPrice, instantAt } from './agenda';
import { ApiError, api } from './api';
import { apiPrice } from './catalog-api';
import { failureMessage } from './form-post';
import type { IsoDate } from '@/types/agenda';
import type { FinancialEntryRow, FinancialType } from '@/types/painel';

/**
 * Lançamentos pela API (`/financial-entries`). O back guarda o vencimento (`due_date`), que aqui é
 * a data de pagamento do formulário; a competência de lançamento avulso e a forma de pagamento
 * ainda não existem lá.
 */

const TIMEZONE = 'America/Sao_Paulo';

/** As categorias com que o Financeiro de um negócio novo começa. */
const STARTING_CATEGORIES: Array<{ name: string; type: FinancialType }> = [
  { name: 'Serviços', type: 'INCOME' },
  { name: 'Produtos', type: 'INCOME' },
  { name: 'Outras receitas', type: 'INCOME' },
  { name: 'Insumos', type: 'EXPENSE' },
  { name: 'Aluguel e estrutura', type: 'EXPENSE' },
  { name: 'Pró-labore', type: 'EXPENSE' },
  { name: 'Divulgação', type: 'EXPENSE' },
  { name: 'Impostos', type: 'EXPENSE' },
];

/** Sem nenhuma categoria não dá para lançar: o negócio novo recebe as do início. */
export async function ensureFinancialCategories(token: string): Promise<boolean> {
  const existing = await api<unknown[]>('/financial-categories?limit=1', { token });
  if (existing.length) return false;
  for (const category of STARTING_CATEGORIES) {
    await api('/financial-categories', { method: 'POST', token, body: category });
  }
  return true;
}

export interface EntryInput {
  type: FinancialType;
  description: string;
  amount: string;
  categoryId: string;
  /** Data de pagamento ou, se ainda não foi pago, o previsto. */
  payDate: string;
  /** `paid:pix`, `pending`, `scheduled:debit`... Só o começo importa para a API. */
  situation: string;
}

export function readEntryForm(form: FormData, type: FinancialType): EntryInput {
  const text = (name: string) => String(form.get(name) ?? '').trim();
  return {
    type,
    description: text('descricao'),
    amount: text('valor'),
    categoryId: text('categoria'),
    payDate: text('pagamento'),
    situation: text('situacao'),
  };
}

/** Cria ou atualiza; o pago ganha `POST /{id}/pay` com o dia do pagamento. */
export async function saveEntry(token: string, input: EntryInput, today: IsoDate, existing?: FinancialEntryRow): Promise<void> {
  const amount = apiPrice(input.amount);
  if (amount === undefined) throw new ApiError(422, 'invalid amount', ['amount']);
  const paid = input.situation.startsWith('paid');
  if (paid && input.payDate > today) throw new ApiError(422, 'future payment', ['paid_at']);

  const body = { category_id: input.categoryId, description: input.description, amount, due_date: input.payDate };
  const id = existing
    ? (await api<{ id: string }>(`/financial-entries/${existing.id}`, { method: 'PATCH', token, body })).id
    : (await api<{ id: string }>('/financial-entries', { method: 'POST', token, body: { ...body, type: input.type } })).id;

  if (paid && existing?.status !== 'PAID') {
    // Pago hoje vale agora; em outro dia, meio-dia, para cair no dia certo em qualquer fuso.
    const paidAt = input.payDate === today ? undefined : instantAt(input.payDate, 12 * 60, TIMEZONE);
    await api(`/financial-entries/${id}/pay`, { method: 'POST', token, body: paidAt ? { paid_at: paidAt } : {} });
  }
}

export function entryError(error: unknown): string {
  return failureMessage(error, {
    amount: 'Confira o valor: use o formato R$ 90 ou R$ 90,50.',
    paid_at: 'O que já foi pago não pode ter data de pagamento no futuro. Marque como "a receber" ou "a pagar".',
    description: 'Confira a descrição.',
    category_id: 'Escolha uma categoria.',
    due_date: 'Confira a data.',
    conflict: 'Lançamento já pago não pode ser alterado.',
  });
}

/** O que a leitura do comprovante pela IA devolve, nos ids do `EntryForm`. */
interface ExtractedData {
  type: FinancialType | null;
  description: string | null;
  amount: string | number | null;
  category_id: string | null;
  competence_date: string | null;
  payment_date: string | null;
  due_date: string | null;
  status: 'PENDING' | 'PAID' | 'CANCELLED' | null;
  payment_method: string | null;
  scheduled: boolean | null;
}

export async function readReceipt(token: string, file: File): Promise<Record<string, string>> {
  const form = new FormData();
  form.append('file', file, file.name);
  const { extracted_data: data } = await api<{ extracted_data: ExtractedData }>('/financial/document-extraction', {
    method: 'POST',
    token,
    form,
    timeout: 60_000,
  });
  const values: Record<string, string> = {};
  if (data.description) values.descricao = data.description;
  if (data.amount !== null) values.valor = formatPrice(Math.round(Number(data.amount) * 100));
  if (data.category_id) values.categoria = data.category_id;
  if (data.competence_date) values.competencia = data.competence_date;
  const pay = data.payment_date ?? data.due_date;
  if (pay) values.pagamento = pay;
  if (data.status) {
    const state = data.scheduled ? 'scheduled' : data.status === 'PAID' ? 'paid' : 'pending';
    values.situacao = [state, data.payment_method].filter(Boolean).join(':');
  }
  return values;
}
