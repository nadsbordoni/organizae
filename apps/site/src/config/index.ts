import { exemplo } from './sites/_exemplo';
import type { SiteConfig } from '@/types/site';

/** Única lista a atualizar ao adicionar cliente; as rotas saem daqui no build. */
export const sites: SiteConfig[] = [exemplo];

/** Site mostrado na raiz `/`. */
export const defaultSite = exemplo;

export function getSite(slug: string): SiteConfig | undefined {
  return sites.find((site) => site.slug === slug);
}
