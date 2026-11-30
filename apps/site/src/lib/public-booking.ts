import { nowInBusinessTime, toClock } from './agenda';
import { ApiError, api } from './api';
import type { IsoDate } from '@/types/agenda';

/**
 * Agendamento pela API: o da página pública e o marcado pelo painel. O servidor do site faz as
 * chamadas: o navegador só recebe os horários do dia e envia o pedido para cá. A API reserva com
 * uma profissional; sem uma escolhida, vai a primeira com o horário livre.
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

/** Horários livres do dia para o serviço, juntando as profissionais que o fazem (ou só a escolhida). */
export async function freeSlots(businessId: string, serviceId: string, date: IsoDate, professionalId?: string): Promise<Slot[]> {
  const root = `/public/businesses/${businessId}`;
  const professionals = professionalId
    ? [{ id: professionalId }]
    : await api<Array<{ id: string }>>(`${root}/professionals?service_id=${serviceId}`);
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

/**
 * Marca pelo painel (`POST /appointments`) e já confirma: quem marcou foi o próprio negócio. A
 * confirmação manda o e-mail para a cliente, quando ela tem um.
 */
export async function bookFromPanel(
  token: string,
  businessId: string,
  { serviceId, professionalId, date, time }: { serviceId: string; professionalId?: string; date: IsoDate; time: string },
  customer: Customer,
) {
  const slot = (await freeSlots(businessId, serviceId, date, professionalId)).find((item) => item.time === time);
  if (!slot) throw new ApiError(409, 'This time is no longer available');
  const created = await api<{ id: string }>('/appointments', {
    method: 'POST',
    token,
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
  await api(`/appointments/${created.id}/status`, { method: 'PATCH', token, body: { status: 'CONFIRMED' } });
}

/** Reserva o horário. 409: alguém pegou antes, ou ele deixou de existir no caminho. */
export async function bookOnline(businessId: string, serviceId: string, date: IsoDate, time: string, customer: Customer) {
  const slot = (await freeSlots(businessId, serviceId, date)).find((item) => item.time === time);
  if (!slot) throw new ApiError(409, 'This time is no longer available');
  return api<{ id: string; status: string; customer_token: string | null }>(`/public/businesses/${businessId}/appointments`, {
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
