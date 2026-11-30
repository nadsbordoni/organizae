/// <reference types="astro/client" />

declare namespace App {
  interface Locals {
    /** Quem está logado no painel, posto pelo `middleware.ts`. */
    user: import('@/types/painel').AuthenticatedUser;
    /** Token da API, para as páginas chamarem as rotas protegidas. Vazio na demonstração. */
    token?: string;
    /** O negócio de quem entrou, guardado por `currentBusiness` para não buscar duas vezes. */
    business?: import('@/lib/business').BusinessRow;
  }
}
