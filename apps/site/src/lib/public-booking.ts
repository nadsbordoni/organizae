import { nowInBusinessTime, toClock } from './agenda';
import { ApiError, api } from './api';
import type { IsoDate } from '@/types/agenda';

/**
 * Agendamento online pela API. O servidor do site faz as chamadas: o navegador só recebe os
 * horários do dia e envia o pedido para cá. A API reserva com uma profissional; quem atende o
 * serviço é escolhido aqui, a primeira com o horário livre.
 */

const TIMEZONE = 'America/Sao_Paulo';
export const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

interface Slot {
  /** 'HH:MM' na hora do negócio. */
  time: string;
  /** O instante que a API devolveu, para reservar exatamente ele. */
  startsAt: string;
  professionalId: string;
}

/** Horários livres do dia para o serviço, juntando as profissionais que o fazem. */
export async function freeSlots(businessId: string, serviceId: string, date: IsoDate): Promise<Slot[]> {
  const root = `/public/businesses/${businessId}`;
  const professionals = await api<Array<{ id: string }>>(`${root}/professionals?service_id=${serviceId}`);
  const lists = await Promise.all(
    professionals.map(async (professional) => {
      const query = new URLSearchParams({ service_id: serviceId, professional_id: professional.id, date });
      const times = await api<string[]>(`${root}/availability?${query}`);
      return times.map((startsAt) => {
        const local = nowInBusinessTime(TIMEZONE, new Date(startsAt));
        return { time: toClock(local.minutes), date: local.date, startsAt, professionalId: professional.id };
      });
    }),
  );
  const byTime = new Map<string, Slot>();
  for (const slot of lists.flat()) {
    if (slot.date === date && !byTime.has(slot.time)) byTime.set(slot.time, slot);
  }
  return [...byTime.values()].sort((a, b) => a.time.localeCompare(b.time));
}

export interface Customer {
  name: string;
  phone: string;
  email: string;
  notes: string;
}

/** Reserva o horário. 409: alguém pegou antes, ou ele deixou de existir no caminho. */
export async function bookOnline(businessId: string, serviceId: string, date: IsoDate, time: string, customer: Customer) {
  const slot = (await freeSlots(businessId, serviceId, date)).find((item) => item.time === time);
  if (!slot) throw new ApiError(409, 'This time is no longer available');
  return api<{ id: string; status: string }>(`/public/businesses/${businessId}/appointments`, {
    method: 'POST',
    body: {
      service_id: serviceId,
      professional_id: slot.professionalId,
      starts_at: slot.startsAt,
      customer_name: customer.name,
      customer_phone: customer.phone,
      customer_email: customer.email || null,
      notes: customer.notes || null,
    },
  });
}
