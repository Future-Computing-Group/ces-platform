import { lazy, Suspense, useState, useEffect, useRef, useCallback, type ChangeEvent } from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate, useNavigate } from 'react-router-dom';
import axios from 'axios';
import Layout from './components/ui/Layout';
import { BACKEND_URL, DEFAULT_TARGET_ID } from './config';
import {
  buildSubmissionPayload,
  describeRequestError,
  resolveConfigurationReview,
  type EvidenceState,
  type SystemDefaults,
} from './scenario/submission';
import { createRunReview, type RunReview } from './scenario/review';
import RunReviewDialog from './components/RunReviewDialog';
import {
  createDefaultComputeTargets,
  loadComputeTargetPreferences,
  saveComputeTargetPreferences,
} from './computeTargets';
import {
  applyScenarioDocument,
  createScenarioDocument,
  parseScenarioDocument,
} from './scenario/document';

const ScenarioWorkspace = lazy(() => import('./components/scenario/ScenarioWorkspace'));
const TrainingDashboard = lazy(() => import('./components/TrainingDashboard'));
const ComputeConfig = lazy(() => import('./components/ComputeConfig'));
const EvaluationResults = lazy(() => import('./components/EvaluationResults'));
const SimulationDetail = lazy(() => import('./components/SimulationDetail'));
const ExperimentHistory = lazy(() => import('./components/ExperimentHistory'));
const SimulationCompare = lazy(() => import('./components/SimulationCompare'));
const ScientificWorkflow = lazy(() => import('./components/ScientificWorkflow'));

export interface HomoConfig {
  cores: number;
  mips: number;
  ram: number;
  storage: number;
  idleConsumption: number;
  maxConsumption: number;
}

export interface HeteroConfig {
  cores: number; mips: number; ram: number; storage: number; idleConsumption: number; maxConsumption: number; count: number;
}

export interface DdpgConfig {
  randomDecisionSteps: number;
  replayBufferSize: number;
  batchSize: number;
  discountFactor: number;
  learningRateActor: number;
  learningRateCritic: number;
  tau: number;
  modelUpdates: number;
  noiseSD: number;
  noiseDecay: number;
}

export interface LoadProportionalConfig {
  lowThreshold: number;
  highThreshold: number;
}

export interface LyapunovConfig {
  v: number;
}

export interface ComputeTarget {
  id: string;
  name: string;
  mode: 'local' | 'remote';
  accessMethod: 'ssh';
  bastionHost: string;
  bastionPort: number;
  bastionUser: string;
  targetHost: string;
  targetUser: string;
  sshKeyPath: string;
  remoteDir: string;
  useSshConfigHost?: boolean;
  dockerImage?: string;
  useSudo?: boolean;
  containerRuntime?: 'docker' | 'apptainer';
  containerImage?: string;
  containerDigest?: string;
  remoteScheduler?: 'direct' | 'slurm';
  detachRemoteDispatch?: boolean;
  slurmResourceMode?: 'auto' | 'manual';
  slurmAccount?: string;
  slurmPartition?: string;
  slurmGresGpu?: string;
  slurmNvmeGb?: number;
  slurmTime?: string;
  slurmCpus?: number;
  slurmMemMb?: number;
  slurmWorkdir?: string;
  slurmUseLocalScratch?: boolean;
  slurmScratchEnvironment?: 'auto' | 'tmpdir' | 'local_scratch' | 'shared';
  apptainerSifPath?: string;
  apptainerSifSha256?: string;
  apptainerCacheDir?: string;
  apptainerTmpDir?: string;
  apptainerExecutable?: string;
  apptainerAuthfile?: string;
  runtimeArtifactCacheDir?: string;
  runtimeArtifactAllowMutable?: boolean;
  runtimeArtifactMode?: 'auto' | 'manual';
}

export interface TargetCheckResult {
  reachable: boolean;
  status: string;
  specs?: {
    hostname?: string;
    os?: string;
    cpu_cores?: number;
    memory_bytes?: number;
    docker?: string;
    tmux?: string;
    apptainer?: string;
    slurm_sbatch?: string;
    slurm_squeue?: string;
    container_runtime?: string;
    remote_scheduler?: string;
    image_found?: string;
  };
  message?: string;
  checked_at?: string;
}

export interface ResourceSpec {
  memory_mb: number;
  cpu_cores: number;
  storage_mb: number;
  tier?: string;
  confidence?: string;
  warnings?: string[];
}

export interface NetworkLink {
  bandwidth: number;  // Mbps
  latency: number;    // seconds
  variability?: LinkVariability;
}

export interface LinkCalibrationSource {
  kind: 'MEASURED' | 'PUBLIC_DATASET' | 'ASSUMPTION';
  label: string;
  version: string;
  uri: string;
  sha256: string;
  observationStart: string;
  observationEnd: string;
  method: string;
  sourceLocation: string;
  targetLocation: string;
}

export interface LinkVariability {
  mode: 'EMPIRICAL_TRACE';
  updateIntervalSeconds: number;
  replayMode: 'HOLD_LAST' | 'LOOP';
  offsetStrategy: 'FIXED' | 'SEEDED';
  fixedOffset: number;
  correlationGroup: string;
  latencySamplesSeconds: number[];
  bandwidthSamplesMbps: number[];
  source: LinkCalibrationSource;
  realizedOffset?: number;
}

export interface DeviceZone {
  id: string;
  name: string;
  x: number;
  y: number;
  radius: number;
  weight: number;
}

export interface DevicePlacement {
  mode: 'uniform' | 'weighted_zones';
  zones: DeviceZone[];
}

export interface EdgeSite {
  id: string;
  name: string;
  tier: 'LOCAL_EDGE' | 'REGIONAL_EDGE';
  x: number;
  y: number;
  serverCount: number;
  accessLatency: number;
  accessBandwidth: number;
  accessVariability?: LinkVariability;
}

export interface CloudRegion {
  id: string;
  name: string;
  serverCount: number;
  accessLatency: number;
  accessBandwidth: number;
  gatewaySiteId?: string;
  carbonIntensityGco2PerKWh?: number;
  priceAction?: number;
  providerId?: string;
  accessVariability?: LinkVariability;
}

export type DecisionPolicy = 'WEIGHTED' | 'LATENCY_FIRST' | 'CARBON_FIRST' | 'ENERGY_FIRST' | 'PAYMENT_FIRST';

export interface DecisionConfig {
  policy: DecisionPolicy;
}

export interface SloConfig {
  enforceDeadline: boolean;
  completionSafetyMargin: number;
  maxPaymentPerTask: number | null;
  maxCarbonPerTaskGco2: number | null;
  minSuccessRate: number;
  maxOperationalCarbonRateGco2PerHour: number | null;
}

export interface CarbonConfig {
  enabled: boolean;
  deviceIntensityGco2PerKWh: number;
  edgeIntensityGco2PerKWh: number;
  defaultCloudIntensityGco2PerKWh: number;
  sourceLabel: string;
}

export interface PlacementConfig {
  coordinateSystem: 'cartesian_meters';
  devices: DevicePlacement;
  edgeSites: EdgeSite[];
  cloudRegions: CloudRegion[];
}

export interface DeviceClass {
  percentage: number;
  cores: number;
  mips: number;
  ram: number;         // MB
  storage: number;     // MB
  battery: boolean;
  batteryCapacity: number;  // Wh
  idleConsumption: number;  // W
  maxConsumption: number;   // W
  mobility: boolean;
  speed: number;       // m/s
}

export interface AppConfig {
  name: string;
  rate: number;           // tasks/s
  usagePercentage: number;
  latency: number;        // seconds max tolerable
  requestSizeMin: number; // kB
  requestSizeMax: number; // kB
  resultRatioMin: number;
  resultRatioMax: number;
  taskLength: number;     // MI
}

export interface CloudConfig {
  count: number;
  cores: number;
  mips: number;
  ram: number;
  storage: number;
  idleConsumption: number;
  maxConsumption: number;
  priceAction: number;
}

export interface EconomicsConfig {
  currencyCode: string;
  electricityPricePerKWh: number;
  powerUsageEffectiveness: number;
  maxTariffPerGi: number;
  referencePriceAction: number;
  ingressCostPerGb: number;
  egressCostPerGb: number;
  slaPenaltyFraction: number;
  edgeInfrastructureCostPerServerHour: number;
  cloudInfrastructureCostPerServerHour: number;
  pricingIntervalSeconds: number;
}

export type ProviderControlTopology = 'CENTRALIZED' | 'DECENTRALIZED';
export type ProviderPricingModel = 'FIXED' | 'LOAD_PROPORTIONAL';

export interface ProviderConfig {
  id: string;
  name: string;
  serverCount: number;
  controlTopology: ProviderControlTopology;
  pricing: {
    model: ProviderPricingModel;
    fixed: { price: number };
    greedy: LoadProportionalConfig & { minimumPrice: number; maximumPrice: number };
  };
}

export interface BrokerConfig {
  enabled: true;
  tieBreaking: 'SEEDED_UNIFORM';
  requireSymmetricInfrastructure: boolean;
  allowLocalExecution: boolean;
}

export interface WorkloadCalibrationConfig {
  mode: 'EXPLICIT_RATE' | 'TARGET_EDGE_UTILIZATION';
  targetEdgeUtilization: number;
}

export interface SharedConfig {
  experimentName: string;
  campaignName: string;
  controlArchitecture: string;
  orchestration: string;
  serverCount: number | 'Custom';
  customServerCount: number;
  pricingModel: string;
  pricingCategory: string;
  executionMode: string;
  ddpgConfig: DdpgConfig;
  greedyConfig: LoadProportionalConfig;
  lyapunovConfig: LyapunovConfig;
  fixedPrice?: number;
  cloudConfig: CloudConfig;
  economicsConfig: EconomicsConfig;
  decisionConfig: DecisionConfig;
  sloConfig: SloConfig;
  carbonConfig: CarbonConfig;
  providerMode: boolean;
  providers: [ProviderConfig, ProviderConfig];
  brokerConfig: BrokerConfig;
  workloadCalibration: WorkloadCalibrationConfig;
  mapLength: number;
  mapWidth: number;
  coverageRadius: number;
  placement: PlacementConfig;
  bastionHost: string;
  bastionPort: number;
  bastionUser: string;
  targetHost: string;
  targetUser: string;
  sshKeyPath: string;
  remoteDir: string;
  heteroConfigs?: Record<string, HeteroConfig>;
  homoConfig: HomoConfig;
  linkStrategy: string;
  placementStrategy: string;
  computeTargets: ComputeTarget[];
  selectedTargetId: string;
  targetCheckResults?: Record<string, TargetCheckResult>;
  publicationEvidenceRequired: boolean;
  loadPattern: string;
  seed: number;
  duration: number;
  iterations: number;
  parallelSimulation: boolean;
  updateInterval: number;
  simBatchSize: number;
  waitForAllTasks: boolean;
  deviceCount: number;
  // Resource configuration
  resourceMode: 'auto' | 'manual';
  resourceSpec: ResourceSpec | null;
  pretrainedModelPath?: string;
  // Network configuration
  networkConfig: Record<string, NetworkLink>;
  // Device classes
  deviceClasses: Record<string, DeviceClass>;
  // Application workloads
  applications: AppConfig[];
}

export interface ActiveJob {
  id: string;
  status: string;
  startedAt?: string;
  targetName?: string;
  config?: {
    topology?: string;
    server_count?: number;
    seed?: number;
    iterations?: number;
    duration?: number;
    pricing_model?: string;
    target_name?: string;
  };
}

export interface UserNotice {
  tone: 'info' | 'success' | 'error';
  message: string;
  href?: string;
}

const DEFAULT_COMPUTE_TARGETS = createDefaultComputeTargets();

const PlaceholderView = ({ title }: { title: string }) => (
  <div className="p-8">
    <h1 className="page-title mb-6">{title}</h1>
    <div className="border border-[var(--line)] border-dashed rounded-[var(--radius-card)] p-12 text-center text-[var(--ink4)]">
      Content for {title} goes here.
    </div>
  </div>
);

function changedOnlyByAutomaticResourceEstimate(
  before: SharedConfig,
  after: SharedConfig,
): boolean {
  if (before === after || before.resourceMode !== 'auto' || after.resourceMode !== 'auto') {
    return false;
  }
  const keys = new Set([...Object.keys(before), ...Object.keys(after)]);
  return [...keys].every(key => (
    key === 'resourceSpec'
    || before[key as keyof SharedConfig] === after[key as keyof SharedConfig]
  ));
}

const AppContent = () => {
  const navigate = useNavigate();
  const [initialTargetPreferences] = useState(() => loadComputeTargetPreferences(
    DEFAULT_COMPUTE_TARGETS,
    DEFAULT_TARGET_ID,
  ));
  const [sharedConfig, setSharedConfig] = useState<SharedConfig>({
    experimentName: '',
    campaignName: '',
    controlArchitecture: 'Centralized',
    orchestration: 'EDGE_ONLY',
    serverCount: 20 as number | 'Custom',
    customServerCount: 50,
    pricingModel: 'Fixed',
    pricingCategory: 'classic',
    executionMode: 'both',
    seed: 42,
    ddpgConfig: {
      randomDecisionSteps: 0, replayBufferSize: 2000, batchSize: 128,
      discountFactor: 0.99, learningRateActor: 0.001, learningRateCritic: 0.001,
      tau: 0.005, modelUpdates: 1, noiseSD: 0.5, noiseDecay: 0.000001,
    },
    greedyConfig: { lowThreshold: 0.30, highThreshold: 0.70 },
    lyapunovConfig: { v: 10.0 },
    fixedPrice: 0.5,
    cloudConfig: {
      count: 1, cores: 64, mips: 50000, ram: 262144, storage: 10000000,
      idleConsumption: 400, maxConsumption: 900, priceAction: 0.5,
    },
    economicsConfig: {
      currencyCode: 'USD', electricityPricePerKWh: 0.1341,
      powerUsageEffectiveness: 1.56, maxTariffPerGi: 0.000005555555555555556,
      referencePriceAction: 0.50, ingressCostPerGb: 0.0, egressCostPerGb: 0.09,
      slaPenaltyFraction: 0.10, edgeInfrastructureCostPerServerHour: 0.16,
      cloudInfrastructureCostPerServerHour: 0.50, pricingIntervalSeconds: 5.0,
    },
    decisionConfig: { policy: 'WEIGHTED' },
    sloConfig: {
      enforceDeadline: true, completionSafetyMargin: 1.0,
      maxPaymentPerTask: null, maxCarbonPerTaskGco2: null,
      minSuccessRate: 0.95, maxOperationalCarbonRateGco2PerHour: null,
    },
    carbonConfig: {
      enabled: true, deviceIntensityGco2PerKWh: 250,
      edgeIntensityGco2PerKWh: 200, defaultCloudIntensityGco2PerKWh: 300,
      sourceLabel: 'User-specified fixed location-based intensity',
    },
    providerMode: false,
    providers: [
      {
        id: 'provider-a', name: 'Provider A', serverCount: 10,
        controlTopology: 'CENTRALIZED',
        pricing: {
          model: 'FIXED', fixed: { price: 0.45 },
          greedy: {
            lowThreshold: 0.30, highThreshold: 0.70,
            minimumPrice: 0.30, maximumPrice: 1.00,
          },
        },
      },
      {
        id: 'provider-b', name: 'Provider B', serverCount: 10,
        controlTopology: 'DECENTRALIZED',
        pricing: {
          model: 'LOAD_PROPORTIONAL', fixed: { price: 0.45 },
          greedy: {
            lowThreshold: 0.30, highThreshold: 0.70,
            minimumPrice: 0.30, maximumPrice: 1.00,
          },
        },
      },
    ],
    brokerConfig: {
      enabled: true, tieBreaking: 'SEEDED_UNIFORM', requireSymmetricInfrastructure: true,
      allowLocalExecution: false,
    },
    workloadCalibration: {
      mode: 'TARGET_EDGE_UTILIZATION', targetEdgeUtilization: 0.65,
    },
    mapLength: 1100, mapWidth: 1100, coverageRadius: 48,
    placement: {
      coordinateSystem: 'cartesian_meters',
      devices: {
        mode: 'uniform',
        zones: [
          { id: 'zone-1', name: 'Primary device zone', x: 550, y: 550, radius: 250, weight: 1 },
        ],
      },
      edgeSites: [],
      cloudRegions: [],
    },
    bastionHost: '', bastionPort: 22, bastionUser: '',
    targetHost: '', targetUser: '',
    sshKeyPath: '~/.ssh/id_ed25519', remoteDir: '',
    heteroConfigs: {
      A: { cores: 20, mips: 23809, ram: 115663, storage: 1893492, idleConsumption: 125, maxConsumption: 220, count: 6 },
      B: { cores: 15, mips: 19048, ram: 77108, storage: 1211834, idleConsumption: 105, maxConsumption: 185, count: 8 },
      C: { cores: 10, mips: 14286, ram: 48193, storage: 757396, idleConsumption: 85, maxConsumption: 150, count: 6 },
    },
    homoConfig: { cores: 15, mips: 20000, ram: 80000, storage: 1280000, idleConsumption: 105, maxConsumption: 185 },
    linkStrategy: 'mesh', placementStrategy: 'degree',
    loadPattern: 'steady',
    computeTargets: initialTargetPreferences.targets,
    selectedTargetId: initialTargetPreferences.selectedTargetId,
    targetCheckResults: {},
    publicationEvidenceRequired: false,
    duration: 5,
    iterations: 1,
    parallelSimulation: false,
    updateInterval: 1.0,
    simBatchSize: 100,
    waitForAllTasks: true,
    deviceCount: 50,
    resourceMode: 'auto',
    resourceSpec: null,
    networkConfig: {
      wan: { bandwidth: 20, latency: 0.06 },
      man: { bandwidth: 1000, latency: 0.005 },
      wifi: { bandwidth: 1300, latency: 0.0025 },
      cellular: { bandwidth: 100, latency: 0.03 },
      ethernet: { bandwidth: 1000, latency: 0.005 },
    },
    deviceClasses: {
      smartphone_high: { percentage: 30, cores: 6, mips: 6000, ram: 6000, storage: 128000, battery: true, batteryCapacity: 19.25, idleConsumption: 0.9, maxConsumption: 6.2, mobility: true, speed: 1.1 },
      smartphone_low: { percentage: 40, cores: 4, mips: 4000, ram: 4000, storage: 64000, battery: true, batteryCapacity: 15.4, idleConsumption: 0.6, maxConsumption: 5.5, mobility: true, speed: 1.1 },
      tablet: { percentage: 20, cores: 4, mips: 3000, ram: 2000, storage: 32000, battery: true, batteryCapacity: 25.9, idleConsumption: 1.1, maxConsumption: 6.5, mobility: true, speed: 0.6 },
      laptop: { percentage: 10, cores: 6, mips: 7000, ram: 8000, storage: 256000, battery: true, batteryCapacity: 56.5, idleConsumption: 1.7, maxConsumption: 23.6, mobility: false, speed: 0.0 },
    },
    applications: [
      { name: 'App1', rate: 1.0, usagePercentage: 100, latency: 0.5, requestSizeMin: 100, requestSizeMax: 1000, resultRatioMin: 0.2, resultRatioMax: 0.8, taskLength: 2000 },
    ],
  });

  const [expIds, setExpIds] = useState<string[]>([]);
  const [running, setRunning] = useState(false);
  const [activeCount, setActiveCount] = useState(0);
  const [activeJob, setActiveJob] = useState<ActiveJob | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [evidenceState, setEvidenceState] = useState<EvidenceState>({ status: 'unverified' });
  const [pendingReview, setPendingReview] = useState<RunReview | null>(null);
  const [notice, setNotice] = useState<UserNotice | null>(null);
  const scenarioFileInputRef = useRef<HTMLInputElement>(null);
  const expIdsRef = useRef(expIds);
  const submissionInFlightRef = useRef(false);
  const sharedConfigRef = useRef(sharedConfig);
  sharedConfigRef.current = sharedConfig;

  useEffect(() => { expIdsRef.current = expIds; }, [expIds]);

  useEffect(() => {
    saveComputeTargetPreferences({
      targets: sharedConfig.computeTargets,
      selectedTargetId: sharedConfig.selectedTargetId,
    });
  }, [sharedConfig.computeTargets, sharedConfig.selectedTargetId]);

  const [systemDefaults, setSystemDefaults] = useState<SystemDefaults | null>(null);

  useEffect(() => {
    setEvidenceState({ status: 'unverified' });
    setPendingReview(null);
  }, [sharedConfig]);

  useEffect(() => {
    const fetchDefaults = async () => {
      try {
        const resp = await axios.get(`${BACKEND_URL}/api/config/defaults`);
        if (resp.data.status === 'success') {
          setSystemDefaults({
            defaultDockerImage: resp.data.data.default_docker_image,
            defaultApptainerSif: resp.data.data.default_apptainer_sif,
            runtimeArtifacts: {
              remoteDockerImage: resp.data.data.runtime_artifacts?.remote_docker_image || resp.data.data.default_docker_image,
              remoteDockerDigest: resp.data.data.runtime_artifacts?.remote_docker_digest || '',
              apptainerSource: resp.data.data.runtime_artifacts?.apptainer_source || '',
              apptainerSifPath: resp.data.data.runtime_artifacts?.apptainer_sif_path || '',
              apptainerSifSha256: resp.data.data.runtime_artifacts?.apptainer_sif_sha256 || '',
              runtimeArtifactCacheDir: resp.data.data.runtime_artifacts?.runtime_artifact_cache_dir || '',
            },
          });
        }
      } catch { /* ignored */ }
    };
    fetchDefaults();
  }, []);

  // Check for active jobs on initial load
  useEffect(() => {
    const checkInitialActive = async () => {
      try {
        const resp = await axios.get(`${BACKEND_URL}/api/queue/active-status`);
        if (resp.data.status === 'success') {
          const active = resp.data.data as { id: string; status: string }[];
          if (active.length > 0) {
            setExpIds(active.map(a => a.id));
            setActiveCount(active.length);
            setRunning(true);
          } else {
            setExpIds([]);
          }
        }
      } catch { /* ignored */ }
    };
    checkInitialActive();
  }, []);

  useEffect(() => {
    if (!running) return;
    const poll = async () => {
      try {
        const resp = await axios.get(`${BACKEND_URL}/api/queue/active-status`);
        if (resp.data.status === 'success') {
          const active = resp.data.data as { id: string; status: string; started_at?: string; config?: any }[];
          setActiveCount(active.length);

          // Get detailed info for the first running job (or queued if none running)
          const runningJob = active.find(a => a.status === 'running') || active.find(a => a.status === 'queued');
          if (runningJob) {
            try {
              const detailResp = await axios.get(`${BACKEND_URL}/api/queue/${runningJob.id}`);
              if (detailResp.data) {
                const data = detailResp.data;
                setActiveJob({
                  id: runningJob.id,
                  status: data.status || runningJob.status,
                  startedAt: data.started_at,
                  targetName: data.config?.target_name || data.target_name,
                  config: data.config,
                });
              }
            } catch {
              setActiveJob({
                id: runningJob.id,
                status: runningJob.status,
              });
            }
          } else {
            setActiveJob(null);
          }

          const currentIds = expIdsRef.current;
          if (currentIds.length > 0) {
            const stillRunning = active.some(a =>
              currentIds.includes(a.id) && (a.status === 'running' || a.status === 'queued')
            );
            if (!stillRunning) {
              // Surface failures even when the user is viewing another workspace page.
              for (const finishedId of currentIds) {
                try {
                  const failure = await axios.get(`${BACKEND_URL}/api/queue/${finishedId}/failure-diagnostics`);
                  if (failure.data?.status === 'ready' && failure.data.data?.failure) {
                    const diagnosis = failure.data.data.failure;
                    setNotice({ tone: 'error',
                      message: `${diagnosis.cause} Suggested fix: ${diagnosis.suggested_fix}`,
                      href: `/simulations/${finishedId}`,
                    });
                    break;
                  }
                } catch { /* The detail page retries automatic diagnosis retrieval. */ }
              }
              setRunning(false);
              setExpIds([]);
              setActiveJob(null);
            }
          } else if (active.length === 0) {
            setRunning(false);
            setActiveJob(null);
          }
        }
      } catch { /* ignored */ }
    };
    poll();
    // Poll every 3 seconds for more responsive updates
    const iv = setInterval(poll, 3000);
    return () => clearInterval(iv);
  }, [running]);

  const verifyConfiguration = async () => {
    setEvidenceState({ status: 'checking' });
    setNotice(null);
    try {
      for (let attempt = 0; attempt < 2; attempt += 1) {
        const configAtStart = sharedConfigRef.current;
        const payload = buildSubmissionPayload(configAtStart, systemDefaults);
        const resolution = await resolveConfigurationReview(payload);
        const configAfterResolution = sharedConfigRef.current;
        if (configAfterResolution === configAtStart) {
          setEvidenceState({ status: 'valid', evidence: resolution.evidence });
          return { payload, ...resolution };
        }
        if (attempt === 0 && changedOnlyByAutomaticResourceEstimate(
          configAtStart,
          configAfterResolution,
        )) {
          continue;
        }
        throw new Error(
          'The scenario changed while verification was running. Verify the current values again.',
        );
      }
      throw new Error('Configuration verification did not reach a stable scenario.');
    } catch (error) {
      const message = describeRequestError(error);
      setEvidenceState({ status: 'invalid', message });
      setNotice({ tone: 'error', message: `Configuration verification failed: ${message}` });
      throw error;
    }
  };

  const startSimulation = async () => {
    if (submissionInFlightRef.current) return;
    submissionInFlightRef.current = true;
    setIsSubmitting(true);
    setNotice(null);
    try {
      // Resolve and freeze the exact Java-facing scenario before presenting
      // the mandatory local/remote submission review.
      const { payload, evidence, resolvedConfig } = await verifyConfiguration();
      setPendingReview(createRunReview(payload, evidence, resolvedConfig));
    } catch {
      // verifyConfiguration already exposes the precise validation message.
    } finally {
      submissionInFlightRef.current = false;
      setIsSubmitting(false);
    }
  };

  const cancelRunReview = useCallback(() => {
    if (!isSubmitting) setPendingReview(null);
  }, [isSubmitting]);

  const confirmSimulation = async () => {
    if (submissionInFlightRef.current || !pendingReview) return;
    const reviewed = pendingReview;
    submissionInFlightRef.current = true;
    setIsSubmitting(true);
    setNotice(null);
    try {
      const submissionPayload = {
        ...reviewed.payload,
        expected_config_sha256: reviewed.evidence.configSha256,
      };
      const resp = await axios.post(`${BACKEND_URL}/api/queue`, submissionPayload);
      const newIds: string[] = Array.isArray(resp.data?.exp_ids)
        ? resp.data.exp_ids
        : (resp.data?.exp_id ? [resp.data.exp_id] : []);
      if (newIds.length === 0) {
        throw new Error('The queue accepted the request but returned no experiment identifier.');
      }
      setExpIds(prev => Array.from(new Set([...(prev || []), ...newIds])));
      setRunning(true);
      setNotice({
        tone: 'success',
        message: newIds.length === 1
          ? `Run ${newIds[0]} was queued.`
          : `${newIds.length} runs were queued.`,
      });

      if (newIds.length > 0) {
        const firstId = newIds[0];
        setActiveJob({
          id: firstId,
          status: 'queued',
          targetName: reviewed.payload.target_name,
          config: submissionPayload,
        });
        setActiveCount(prev => Math.max(prev, newIds.length));
      }

      setPendingReview(null);

      // Single-run flow should land directly on the active session detail page.
      if (newIds.length === 1) {
        navigate(`/simulations/${newIds[0]}`);
      } else {
        navigate('/results/charts');
      }
    } catch (error) {
      setNotice({
        tone: 'error',
        message: `Run submission failed: ${describeRequestError(error)}`,
      });
    } finally {
      submissionInFlightRef.current = false;
      setIsSubmitting(false);
    }
  };

  const stopSimulation = async () => {
    if (expIds.length === 0) return;
    try {
      for (const id of expIds) {
        await axios.post(`${BACKEND_URL}/api/queue/${id}/stop`);
      }
      setRunning(false);
      setExpIds([]);
      setActiveJob(null);
      setNotice({ tone: 'info', message: 'Stop requested for all active runs.' });
    } catch (error) {
      setNotice({
        tone: 'error',
        message: `Unable to stop the active runs: ${describeRequestError(error)}`,
      });
    }
  };

  const exportScenario = () => {
    const scenario = createScenarioDocument(sharedConfig);
    const blob = new Blob([`${JSON.stringify(scenario, null, 2)}\n`], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `ces-scenario-seed-${sharedConfig.seed}.json`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
    setNotice({
      tone: 'success',
      message: 'Portable scenario exported. Compute credentials and host paths were excluded.',
    });
  };

  const importScenario = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;

    try {
      const parsed = parseScenarioDocument(JSON.parse(await file.text()));
      setSharedConfig(current => applyScenarioDocument(current, parsed));
      setNotice({
        tone: 'success',
        message: `Imported ${file.name}. Verify the resolved configuration before running.`,
      });
    } catch (error) {
      setNotice({
        tone: 'error',
        message: `Scenario import failed: ${describeRequestError(error)}`,
      });
    }
  };

  return (
    <>
      <Layout
        sharedConfig={sharedConfig}
        setSharedConfig={setSharedConfig}
        activeCount={activeCount}
        activeJob={activeJob}
        running={running}
        onStart={startSimulation}
        onStop={stopSimulation}
        isSubmitting={isSubmitting}
        evidenceState={evidenceState}
        onVerify={verifyConfiguration}
        notice={notice}
        onDismissNotice={() => setNotice(null)}
        onExport={exportScenario}
        onImport={() => scenarioFileInputRef.current?.click()}
      >
        <input
          ref={scenarioFileInputRef}
          type="file"
          accept="application/json,.json"
          className="sr-only"
          tabIndex={-1}
          aria-hidden="true"
          onChange={importScenario}
        />
        <Suspense fallback={<div className="route-loading" role="status">Loading workspace…</div>}>
          <Routes>
          <Route path="/" element={<Navigate to="/scenario/infrastructure" replace />} />
          <Route path="/scenario/:step?" element={(
            <ScenarioWorkspace
              sharedConfig={sharedConfig}
              setSharedConfig={setSharedConfig}
              evidenceState={evidenceState}
              onVerify={verifyConfiguration}
              onStart={startSimulation}
              isSubmitting={isSubmitting}
            />
          )} />
          <Route path="/config/compute" element={<ComputeConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} systemDefaults={systemDefaults} />} />
          <Route path="/results/charts" element={<TrainingDashboard expIds={expIds} setRunning={setRunning} />} />
          <Route path="/results/evaluation" element={<EvaluationResults />} />
          <Route path="/results/history" element={<ExperimentHistory />} />
          <Route path="/simulations/:id" element={<SimulationDetail />} />
          <Route path="/compare" element={<SimulationCompare />} />
          {/* Earlier standalone configuration pages now live inside the scenario steps. */}
          <Route path="/config/devices" element={<Navigate to="/scenario/workload" replace />} />
          <Route path="/config/tasks" element={<Navigate to="/scenario/workload" replace />} />
          <Route path="/config/pricing" element={<Navigate to="/scenario/economics" replace />} />
          <Route path="/workflows" element={<ScientificWorkflow />} />
          <Route path="/config/*" element={<PlaceholderView title="Configuration Settings" />} />
          <Route path="/results/*" element={<PlaceholderView title="Results & Evaluation" />} />
          <Route path="*" element={<Navigate to="/scenario" />} />
          </Routes>
        </Suspense>
      </Layout>
      {pendingReview && (
        <RunReviewDialog
          review={pendingReview}
          isSubmitting={isSubmitting}
          onCancel={cancelRunReview}
          onConfirm={confirmSimulation}
        />
      )}
    </>
  );
};

const App = () => (
  <Router>
    <AppContent />
  </Router>
);

export default App;
