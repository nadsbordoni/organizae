import type { APIRoute } from 'astro';
import { ApiError, api } from '@/lib/api';
import { ROBOT_NAME } from '@/lib/robot';
import { sessionToken } from '@/lib/session';

/** Pergunta livre ao assistente: o navegador manda para cá e o servidor repassa a `POST /assistant/chat`. */
export const prerender = false;

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' } });

export const POST: APIRoute = async ({ request, cookies }) => {
  const token = sessionToken(cookies);
  if (!token) return json({ error: 'Sua sessão expirou. Entre de novo para continuar.' }, 401);
  const { message, conversation } = (await request.json().catch(() => ({}))) as { message?: unknown; conversation?: unknown };
  const text = typeof message === 'string' ? message.trim().slice(0, 4000) : '';
  if (!text) return json({ error: 'Escreva uma pergunta.' }, 400);

  try {
    const reply = await api<{ response: string; conversation_id: string | null }>('/assistant/chat', {
      method: 'POST',
      token,
      body: { message: text, ...(typeof conversation === 'string' && UUID.test(conversation) ? { conversation_id: conversation } : {}) },
      // A resposta vem da IA: bem mais demorada que uma consulta.
      timeout: 60_000,
    });
    return json({ text: reply.response, conversation: reply.conversation_id });
  } catch (error) {
    console.error('Falha ao perguntar ao assistente', error);
    const busy = error instanceof ApiError && error.status === 429;
    return json({ error: busy ? `${ROBOT_NAME} recebeu muitas perguntas seguidas. Tente de novo em um minuto.` : `${ROBOT_NAME} está indisponível agora. Tente de novo em instantes.` }, 502);
  }
};
