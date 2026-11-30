import { api } from './api';
import type { Weekday } from '@/types/agenda';

/**
 * Horário de funcionamento da configuração inicial, no formato de `/business-hours`: uma lista de
 * períodos, com 0 = segunda, como o `date.weekday()` do Python. O almoço é o intervalo entre dois períodos.
 */

export const WEEK: Weekday[] = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];

interface BusinessHourItem {
  weekday: number;
  opens_at: string;
  closes_at: string;
}

export type Period = [string, string];

/** Os períodos de cada dia, `undefined` quando o negócio ainda não cadastrou nenhum horário. */
export async function loadWeek(token: string): Promise<Partial<Record<Weekday, Period[]>> | undefined> {
  const rows = await api<BusinessHourItem[]>('/business-hours', { token });
  if (!rows.length) return undefined;
  const week: Partial<Record<Weekday, Period[]>> = {};
  for (const row of [...rows].sort((a, b) => a.opens_at.localeCompare(b.opens_at))) {
    const day = WEEK[row.weekday]!;
    (week[day] ??= []).push([row.opens_at.slice(0, 5), row.closes_at.slice(0, 5)]);
  }
  return week;
}

/** Lê `aberto-<dia>` e `periodos-<dia>` (JSON) do formulário e grava a semana inteira de uma vez. */
export async function saveWeek(token: string, form: FormData): Promise<void> {
  const hours = WEEK.flatMap((day, weekday) => {
    if (form.get(`aberto-${day}`) === null) return [];
    const periods = JSON.parse(String(form.get(`periodos-${day}`) ?? '[]')) as Period[];
    return periods.map(([from, to]) => ({ weekday, opens_at: from, closes_at: to }));
  });
  await api('/business-hours', { method: 'PUT', token, body: { hours } });
}
