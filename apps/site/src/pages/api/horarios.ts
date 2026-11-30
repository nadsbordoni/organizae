import type { APIRoute } from 'astro';
import { isIsoDate } from '@/lib/agenda';
import { ApiError } from '@/lib/api';
import { UUID, freeSlots } from '@/lib/public-booking';

/** Horários livres de um dia, para o calendário do agendamento online: `?negocio=&servico=&data=`. */
export const prerender = false;

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' },
  });

export const GET: APIRoute = async ({ url }) => {
  const business = url.searchParams.get('negocio') ?? '';
  const service = url.searchParams.get('servico') ?? '';
  const date = url.searchParams.get('data') ?? '';
  if (!UUID.test(business) || !UUID.test(service) || !isIsoDate(date)) return json([], 400);
  try {
    return json((await freeSlots(business, service, date)).map((slot) => slot.time));
  } catch (error) {
    // Serviço ou negócio que não existe mais: só não há horário.
    if (error instanceof ApiError && error.status < 500) return json([]);
    throw error;
  }
};
