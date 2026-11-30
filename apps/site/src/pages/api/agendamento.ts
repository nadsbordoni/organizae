import type { APIRoute } from 'astro';
import { api } from '@/lib/api';
import { safeNext, sessionToken } from '@/lib/session';

/** Confirmar ou cancelar um atendimento pelos detalhes da agenda: `PATCH /appointments/{id}/status`. */
export const prerender = false;

const STATUS = { confirmar: 'CONFIRMED', cancelar: 'CANCELLED' } as const;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const POST: APIRoute = async ({ request, cookies, redirect }) => {
  const form = await request.formData();
  const next = safeNext(form.get('next'));
  const status = STATUS[String(form.get('acao')) as keyof typeof STATUS];
  const id = String(form.get('id') ?? '');
  const token = sessionToken(cookies);
  if (!token) return redirect(`/painel/login?next=${encodeURIComponent(next)}`, 303);
  if (!status || !UUID.test(id)) return redirect(next, 303);

  const back = new URL(next, 'http://painel');
  try {
    await api(`/appointments/${id}/status`, { method: 'PATCH', token, body: { status } });
    back.searchParams.set('atendimento', status === 'CONFIRMED' ? 'confirmado' : 'cancelado');
  } catch (error) {
    console.error('Falha ao mudar o atendimento', error);
    back.searchParams.set('atendimento', 'erro');
  }
  return redirect(back.pathname + back.search, 303);
};
