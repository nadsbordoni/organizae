import type { APIRoute } from 'astro';
import { apiFile } from '@/lib/api';

/** O logo do negócio, buscado pelo servidor do site: o navegador nunca fala com a API. */
export const prerender = false;

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const GET: APIRoute = async ({ params }) => {
  const id = params.id ?? '';
  const image = UUID.test(id) ? await apiFile(`/public/businesses/${id}/logo`) : undefined;
  if (!image) return new Response(null, { status: 404 });
  return new Response(image.body, {
    headers: {
      'content-type': image.headers.get('content-type') ?? 'image/webp',
      // A URL muda a cada envio (`?v=`): pode guardar por uma semana.
      'cache-control': 'public, max-age=604800',
    },
  });
};
