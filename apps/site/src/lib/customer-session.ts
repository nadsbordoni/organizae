import type { AstroCookies } from 'astro';

/**
 * Acesso da cliente aos próprios horários: o código assinado pela API fica num cookie `httpOnly`
 * só do caminho do negócio (`/{slug}`), para o acesso de um negócio não valer em outro.
 */

const COOKIE = 'organizae_cliente';
const DAYS = 60;

export function rememberCustomer(cookies: AstroCookies, slug: string, token: string, { secure }: { secure: boolean }) {
  cookies.set(COOKIE, token, { httpOnly: true, sameSite: 'lax', secure, path: `/${slug}`, maxAge: DAYS * 24 * 60 * 60 });
}

export const customerToken = (cookies: AstroCookies) => cookies.get(COOKIE)?.value;

export function forgetCustomer(cookies: AstroCookies, slug: string) {
  cookies.delete(COOKIE, { path: `/${slug}` });
}
