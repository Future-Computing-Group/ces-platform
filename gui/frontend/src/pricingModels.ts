export const PRICING_MODEL_OPTIONS = [
  { id: 'DDPG', label: 'DDPG', category: 'Deep RL' },
  { id: 'Stackelberg', label: 'Stackelberg', category: 'Game Theory' },
  { id: 'Load-Proportional', label: 'Load-Proportional', category: 'Heuristic' },
  { id: 'Lyapunov', label: 'Lyapunov', category: 'Optimization' },
  { id: 'Fixed', label: 'Fixed', category: 'Control' },
] as const;

export const NON_RL_PRICING_MODELS = new Set<string>(
  PRICING_MODEL_OPTIONS.filter((option) => option.id !== 'DDPG').map((option) => option.id),
);

export type PricingModelId = (typeof PRICING_MODEL_OPTIONS)[number]['id'];
