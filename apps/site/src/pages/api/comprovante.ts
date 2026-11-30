import type { APIRoute } from 'astro';
import { ApiError } from '@/lib/api';
import { readReceipt } from '@/lib/finance-api';
import { sessionToken } from '@/lib/session';

/**
 * Leitura do comprovante no lançamento: o navegador manda o arquivo para cá e o servidor repassa
 * à IA da API (`POST /financial/document-extraction`). Volta só o que preencher no formulário.
 */
export const prerender = false;

const MAX = 5 * 1024 * 1024;
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' } });

export const POST: APIRoute = async ({ request, cookies }) => {
  const token = sessionToken(cookies);
  if (!token) return json({ error: 'Sua sessão expirou. Entre de novo.' }, 401);
  const file = (await request.formData()).get('comprovante');
  if (!(file instanceof File) || !file.size) return json({ error: 'Escolha um arquivo.' }, 400);
  if (file.size > MAX) return json({ error: 'O arquivo passa de 5 MB.' }, 413);
  try {
    return json({ values: await readReceipt(token, file) });
  } catch (error) {
    console.error('Falha ao ler o comprovante', error);
    const unreadable = error instanceof ApiError && error.status < 500;
    return json(
      { error: unreadable ? 'Não deu para ler esse arquivo. Preencha os campos à mão.' : 'A leitura está indisponível agora. Preencha os campos à mão.' },
      unreadable ? 422 : 502,
    );
  }
};
