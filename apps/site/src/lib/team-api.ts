import { addDays, instantAt } from './agenda';
import { ApiError, api } from './api';
import { failureMessage } from './form-post';
import type { TimeOffRow } from '@/types/painel';

/**
 * Cadastro de profissional pela API: dados e serviços em `/professionals`; férias e folgas como
 * bloqueios de dia inteiro em `/appointments/blocks`.
 */

export interface ProfessionalInput {
  name: string;
  phone: string;
  description: string;
  serviceIds: string[];
  /** Só na edição: o formulário novo não mostra a situação nem as férias. */
  active?: boolean;
  timeOff?: TimeOffRow[];
}

export function readProfessionalForm(form: FormData, editing: boolean): ProfessionalInput {
  const text = (name: string) => String(form.get(name) ?? '').trim();
  return {
    name: text('nome'),
    phone: text('telefone').replace(/\D/g, ''),
    description: text('especialidade'),
    serviceIds: form.getAll('servicos').map(String),
    ...(editing
      ? { active: form.has('agenda-aberta'), timeOff: JSON.parse(text('ausencias') || '[]') as TimeOffRow[] }
      : {}),
  };
}

export async function saveProfessional(
  token: string,
  input: ProfessionalInput,
  { id, timezone, current = [] }: { id?: string; timezone: string; current?: TimeOffRow[] },
): Promise<string> {
  const data = { name: input.name, phone: input.phone || null, description: input.description || null };
  let professionalId = id;
  if (!professionalId) {
    const created = await api<{ id: string }>('/professionals', {
      method: 'POST',
      token,
      body: { ...data, is_active: true, service_ids: input.serviceIds },
    });
    professionalId = created.id;
  } else {
    await api(`/professionals/${professionalId}`, { method: 'PATCH', token, body: { ...data, is_active: input.active ?? true } });
    await api(`/professionals/${professionalId}/services`, { method: 'PUT', token, body: { service_ids: input.serviceIds } });
  }

  if (input.timeOff) {
    const kept = new Set(input.timeOff.map((t) => t.id));
    for (const old of current.filter((t) => !kept.has(t.id))) {
      await api(`/appointments/blocks/${old.id}`, { method: 'DELETE', token });
    }
    const existing = new Set(current.map((t) => t.id));
    for (const item of input.timeOff.filter((t) => !existing.has(t.id))) {
      await api('/appointments/blocks', {
        method: 'POST',
        token,
        body: {
          professional_id: professionalId,
          // Dia inteiro: da meia-noite do primeiro dia à meia-noite depois do último.
          starts_at: instantAt(item.starts_on, 0, timezone),
          ends_at: instantAt(addDays(item.ends_on, 1), 0, timezone),
          notes: item.reason,
        },
      });
    }
  }
  return professionalId;
}

export function professionalError(error: unknown): string {
  if (error instanceof SyntaxError) return 'Não foi possível ler as férias e folgas. Recarregue a página e tente de novo.';
  if (error instanceof ApiError && error.status === 409 && /overlap/i.test(error.message)) {
    return 'Esse período de férias ou folga tem atendimento marcado. Remarque ou cancele antes de bloquear.';
  }
  return failureMessage(error, {
    name: 'Confira o nome.',
    phone: 'Confira o telefone, com DDD.',
    service_ids: 'Confira os serviços escolhidos.',
    conflict: 'Já existe um profissional com esses dados.',
  });
}
