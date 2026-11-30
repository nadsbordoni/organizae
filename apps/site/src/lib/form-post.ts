import { ApiError } from './api';

/** A API caiu ou não respondeu a tempo: o `fetch` falha antes de haver resposta. */
const isUnreachable = (error: unknown) =>
  error instanceof TypeError || (error instanceof DOMException && error.name === 'TimeoutError');

/**
 * Lê o formulário enviado: `field(nome)` vem sem espaços nas pontas e vazio quando não veio.
 * `field.raw(nome)` vem como foi digitado, para a senha; `field.file(nome)`, o arquivo escolhido.
 */
export async function readForm(request: Request) {
  const data = await request.formData();
  const raw = (name: string) => String(data.get(name) ?? '');
  // Campo de arquivo sem arquivo escolhido chega como um `File` vazio.
  const file = (name: string) => {
    const value = data.get(name);
    return value instanceof File && value.size > 0 ? value : undefined;
  };
  return Object.assign((name: string) => raw(name).trim(), { raw, file });
}

/**
 * O que dizer quando a API recusa um envio. `messages` traz o texto de cada campo do JSON e,
 * opcionalmente, `conflict` (409) e `invalid` (outro dado recusado). Erro de programação continua subindo.
 */
export function failureMessage(error: unknown, messages: Record<string, string> = {}): string {
  if (isUnreachable(error)) return 'Não foi possível falar com o servidor agora. Tente de novo em instantes.';
  if (!(error instanceof ApiError)) throw error;
  if (error.status === 401) return 'Sua sessão expirou. Entre de novo para continuar.';
  if (error.status === 402) return 'A assinatura está suspensa. Regularize o pagamento para voltar a salvar.';
  if (error.status === 409 && messages.conflict) return messages.conflict;
  const field = error.fields.find((name) => name in messages);
  if (field) return messages[field]!;
  if (error.status < 500) return messages.invalid ?? 'Confira os dados e tente de novo.';
  return 'Não foi possível salvar agora. Tente de novo em instantes.';
}
