import type { IconName } from '@/types/blocks';

/**
 * Regras de agendamento (passo 5 e Configurações › Agendamento), nos campos do negócio na API.
 * O valor de cada opção é o número que a API guarda; sem a API, valem os padrões do protótipo.
 */

export interface BookingRuleValues {
  booking_buffer_minutes: number;
  min_notice_hours: number;
  booking_horizon_days: number;
  cancel_notice_hours: number;
}

type Field = keyof BookingRuleValues;

export const BOOKING_RULES: Array<{ field: Field; name: string; title: string; hint: string; icon: IconName; options: number[]; label: (n: number) => string }> = [
  {
    field: 'booking_buffer_minutes',
    name: 'intervalo',
    title: 'Intervalo entre horários',
    hint: 'Tempo livre depois de cada atendimento, para preparar o espaço.',
    icon: 'clock',
    options: [0, 10, 15, 30],
    label: (n) => (n ? `${n} minutos` : 'Sem intervalo'),
  },
  {
    field: 'min_notice_hours',
    name: 'antecedencia',
    title: 'Antecedência mínima',
    hint: 'Quanto antes a cliente precisa marcar.',
    icon: 'calendar',
    options: [0, 1, 2, 6, 12, 24],
    label: (n) => (n ? `${n} ${n === 1 ? 'hora' : 'horas'}` : 'Sem antecedência'),
  },
  {
    field: 'booking_horizon_days',
    name: 'janela',
    title: 'Janela de agendamento',
    hint: 'Até quantos dias à frente dá para marcar.',
    icon: 'calendar',
    options: [15, 30, 60, 90],
    label: (n) => `${n} dias`,
  },
  {
    field: 'cancel_notice_hours',
    name: 'cancelamento',
    title: 'Cancelamento',
    hint: 'Até quando a cliente cancela sozinha, pela área dela.',
    icon: 'close',
    options: [2, 6, 12, 24],
    label: (n) => `Até ${n}h antes`,
  },
];

/** Os padrões do protótipo, para o negócio ainda sem regras escolhidas e para a demonstração. */
export const SUGGESTED_RULES: BookingRuleValues = {
  booking_buffer_minutes: 15,
  min_notice_hours: 2,
  booking_horizon_days: 60,
  cancel_notice_hours: 12,
};

/** Lê as quatro escolhas do formulário; `undefined` se alguma não for uma das opções. */
export function readRulesForm(form: FormData): BookingRuleValues | undefined {
  const values = {} as BookingRuleValues;
  for (const rule of BOOKING_RULES) {
    const value = Number(form.get(rule.name));
    if (!rule.options.includes(value)) return undefined;
    values[rule.field] = value;
  }
  return values;
}
