import type { SharedConfig } from '../App';

export const SCENARIO_DOCUMENT_SCHEMA = 'ces-scenario/v2' as const;
const LEGACY_SCENARIO_DOCUMENT_SCHEMA = 'ces-scenario/v1' as const;

const PORTABLE_CONFIG_KEYS = [
  'experimentName',
  'campaignName',
  'controlArchitecture',
  'orchestration',
  'serverCount',
  'customServerCount',
  'pricingModel',
  'pricingCategory',
  'executionMode',
  'ddpgConfig',
  'greedyConfig',
  'lyapunovConfig',
  'fixedPrice',
  'cloudConfig',
  'economicsConfig',
  'decisionConfig',
  'sloConfig',
  'carbonConfig',
  'providerMode',
  'providers',
  'brokerConfig',
  'workloadCalibration',
  'mapLength',
  'mapWidth',
  'coverageRadius',
  'placement',
  'heteroConfigs',
  'homoConfig',
  'linkStrategy',
  'placementStrategy',
  'loadPattern',
  'seed',
  'duration',
  'iterations',
  'parallelSimulation',
  'updateInterval',
  'simBatchSize',
  'waitForAllTasks',
  'deviceCount',
  'networkConfig',
  'deviceClasses',
  'applications',
] as const satisfies readonly (keyof SharedConfig)[];

type PortableKey = typeof PORTABLE_CONFIG_KEYS[number];
export type PortableScenarioConfig = Pick<SharedConfig, PortableKey>;

const OPTIONAL_PORTABLE_KEYS = new Set<PortableKey>([
  'experimentName', 'campaignName', 'fixedPrice', 'heteroConfigs', 'placement',
  'decisionConfig', 'sloConfig', 'carbonConfig',
  'workloadCalibration',
]);

export interface ScenarioDocument {
  schema: typeof SCENARIO_DOCUMENT_SCHEMA;
  exportedAt: string;
  config: PortableScenarioConfig;
}

export function createScenarioDocument(
  config: SharedConfig,
  exportedAt = new Date().toISOString(),
): ScenarioDocument {
  const portable = {} as PortableScenarioConfig;
  for (const key of PORTABLE_CONFIG_KEYS) {
    Object.assign(portable, { [key]: config[key] });
  }
  return {
    schema: SCENARIO_DOCUMENT_SCHEMA,
    exportedAt,
    config: portable,
  };
}

export function parseScenarioDocument(value: unknown): ScenarioDocument {
  if (!value || typeof value !== 'object') {
    throw new Error('Scenario file must contain a JSON object.');
  }
  const candidate = value as Partial<ScenarioDocument> & { schema?: string };
  const isLegacy = candidate.schema === LEGACY_SCENARIO_DOCUMENT_SCHEMA;
  if (candidate.schema !== SCENARIO_DOCUMENT_SCHEMA && !isLegacy) {
    throw new Error(`Unsupported scenario schema. Expected ${SCENARIO_DOCUMENT_SCHEMA}.`);
  }
  if (!candidate.config || typeof candidate.config !== 'object') {
    throw new Error('Scenario file is missing its config object.');
  }

  const legacyOnlyKeys = new Set<PortableKey>(['providerMode', 'providers', 'brokerConfig']);
  const missing = PORTABLE_CONFIG_KEYS.filter(
    key => !OPTIONAL_PORTABLE_KEYS.has(key)
      && !(isLegacy && legacyOnlyKeys.has(key))
      && !(key in candidate.config!),
  );
  if (missing.length > 0) {
    throw new Error(`Scenario file is missing required fields: ${missing.join(', ')}.`);
  }
  return {
    ...candidate,
    schema: SCENARIO_DOCUMENT_SCHEMA,
  } as ScenarioDocument;
}

export function applyScenarioDocument(
  current: SharedConfig,
  document: ScenarioDocument,
): SharedConfig {
  const importedProviders = document.config.providers || current.providers;
  const providers = importedProviders.map((provider, index) => ({
    ...current.providers[index],
    ...provider,
    pricing: {
      ...current.providers[index].pricing,
      ...provider.pricing,
      fixed: {
        ...current.providers[index].pricing.fixed,
        ...provider.pricing.fixed,
      },
      greedy: {
        ...current.providers[index].pricing.greedy,
        ...provider.pricing.greedy,
      },
    },
  })) as SharedConfig['providers'];
  return {
    ...current,
    ...document.config,
    providers,
    brokerConfig: {
      ...current.brokerConfig,
      ...(document.config.brokerConfig || {}),
    },
    // Execution targets and target-specific paths intentionally remain local.
    computeTargets: current.computeTargets,
    selectedTargetId: current.selectedTargetId,
    targetCheckResults: current.targetCheckResults,
  };
}
