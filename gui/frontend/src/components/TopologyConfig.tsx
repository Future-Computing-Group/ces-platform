import { useState, useEffect, useRef } from 'react';
import axios from 'axios';
import { BarChart3, Cpu, Layers, Map as MapIcon, MapPin, Network } from 'lucide-react';
import { AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from 'recharts';
import TopologyMap from './TopologyMap';
import ArchitectureConfig from './topology/ArchitectureConfig';
import ServerCapacityConfig from './topology/ServerCapacityConfig';
import StrategyConfig from './topology/StrategyConfig';
import MapConfig from './topology/MapConfig';
import LocationConfig from './topology/LocationConfig';
import ProviderConfig from './topology/ProviderConfig';

import type { SharedConfig } from '../App';
import { BACKEND_URL } from '../config';

interface TopologyConfigProps {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
}

const getPatternPreviewData = (pattern: string) => {
    switch (pattern) {
        case 'ramp_up':
            return [
                { time: '0%', val: 0.25 }, { time: '25%', val: 0.5 },
                { time: '50%', val: 0.75 }, { time: '100%', val: 1.0 }
            ];
        case 'ramp_down':
            return [
                { time: '0%', val: 1.0 }, { time: '25%', val: 0.75 },
                { time: '50%', val: 0.5 }, { time: '100%', val: 0.25 }
            ];
        case 'burst':
            return [
                { time: '0%', val: 1.0 }, { time: '20%', val: 1.0 },
                { time: '21%', val: 3.0 }, { time: '40%', val: 3.0 },
                { time: '41%', val: 1.0 }, { time: '60%', val: 1.0 },
                { time: '61%', val: 3.0 }, { time: '80%', val: 3.0 },
                { time: '81%', val: 1.0 }, { time: '100%', val: 1.0 }
            ];
        case 'sustained_overload':
            return [
                { time: '0%', val: 1.0 }, { time: '10%', val: 1.0 },
                { time: '11%', val: 3.0 }, { time: '90%', val: 3.0 },
                { time: '91%', val: 1.0 }, { time: '100%', val: 1.0 }
            ];
        case 'sawtooth':
            return [
                { time: '0%', val: 0.5 }, { time: '12.5%', val: 1.5 },
                { time: '25%', val: 0.5 }, { time: '37.5%', val: 1.5 },
                { time: '50%', val: 0.5 }, { time: '62.5%', val: 1.5 },
                { time: '75%', val: 0.5 }, { time: '100%', val: 1.5 }
            ];
        case 'peak_hours':
            return [
                { time: '0%', val: 0.3 }, { time: '15%', val: 1.5 },
                { time: '30%', val: 0.8 }, { time: '45%', val: 0.6 },
                { time: '60%', val: 1.2 }, { time: '75%', val: 1.8 },
                { time: '90%', val: 0.5 }, { time: '100%', val: 0.3 }
            ];
        case 'random':
            return [
                { time: '0%', val: 0.7 }, { time: '15%', val: 1.3 },
                { time: '30%', val: 0.9 }, { time: '45%', val: 1.5 },
                { time: '60%', val: 0.5 }, { time: '75%', val: 1.2 },
                { time: '90%', val: 0.8 }, { time: '100%', val: 1.4 }
            ];
        default:
            return [
                { time: '0%', val: 1.0 }, { time: '100%', val: 1.0 }
            ];
    }
};

const TopologyConfig = ({ sharedConfig, setSharedConfig }: TopologyConfigProps) => {
    const [topologyData, setTopologyData] = useState<any>(null);
    const previewTimeout = useRef<ReturnType<typeof setTimeout> | null>(null);

    useEffect(() => {
        const fetchPreview = async () => {
            try {
                const topologyCode = sharedConfig.controlArchitecture === 'Centralized' ? 'C' :
                    sharedConfig.controlArchitecture === 'Hybrid' ? 'H' : 'D';
                const count = sharedConfig.serverCount === 'Custom' ? sharedConfig.customServerCount : sharedConfig.serverCount;
                const isHetero = sharedConfig.heteroConfigs !== undefined;

                const resp = await axios.post(`${BACKEND_URL}/api/config/preview`, {
                    topology: topologyCode,
                    server_count: count,
                    heterogeneous: isHetero,
                    seed: sharedConfig.seed,
                    map_length: sharedConfig.mapLength,
                    map_width: sharedConfig.mapWidth,
                    coverage_radius: sharedConfig.coverageRadius,
                    link_strategy: sharedConfig.linkStrategy,
                    placement_strategy: sharedConfig.placementStrategy,
                    placement: sharedConfig.placement,
                    cloud_config: sharedConfig.cloudConfig,
                    providers: sharedConfig.providerMode ? sharedConfig.providers : null,
                    broker_config: sharedConfig.providerMode ? sharedConfig.brokerConfig : null,
                    workload_calibration: sharedConfig.workloadCalibration,
                    homo_config: sharedConfig.homoConfig,
                    hetero_configs: sharedConfig.heteroConfigs,
                    network_config: sharedConfig.networkConfig,
                    device_classes: sharedConfig.deviceClasses,
                    applications: sharedConfig.applications,
                    orchestration: sharedConfig.orchestration,
                });
                setTopologyData(resp.data.data);
            } catch (err) {
                console.error('Failed to fetch preview', err);
            }
        };

        if (previewTimeout.current) clearTimeout(previewTimeout.current);
        previewTimeout.current = setTimeout(() => {
            if (sharedConfig.serverCount !== 'Custom' || sharedConfig.customServerCount > 0) {
                fetchPreview();
            }
        }, 500);

        return () => {
            if (previewTimeout.current) clearTimeout(previewTimeout.current);
        };
    }, [sharedConfig.controlArchitecture, sharedConfig.serverCount, sharedConfig.customServerCount, sharedConfig.heteroConfigs, sharedConfig.mapLength, sharedConfig.mapWidth, sharedConfig.coverageRadius, sharedConfig.linkStrategy, sharedConfig.placementStrategy, sharedConfig.placement, sharedConfig.cloudConfig, sharedConfig.seed, sharedConfig.providerMode, sharedConfig.providers, sharedConfig.brokerConfig, sharedConfig.workloadCalibration, sharedConfig.homoConfig, sharedConfig.networkConfig, sharedConfig.deviceClasses, sharedConfig.applications, sharedConfig.orchestration]);

    return (
        <div className="space-y-5 w-full max-w-[1760px] mx-auto">
            {/* 1. Header & Quick Info */}
            <div className="flex flex-col xl:flex-row xl:items-end justify-between gap-4 mb-1">
                <div>
                    <div className="section-label mb-2">Scenario setup</div>
                    <h1 className="text-2xl font-semibold text-[var(--ink)] tracking-tight">Configure experiment</h1>
                    <p className="text-sm text-[var(--ink2)] mt-1 max-w-3xl">
                        Define the scientific scenario, inspect the resolved topology, and verify the exact configuration before queueing a run.
                    </p>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-[10px] font-mono text-[var(--ink2)]">
                    <div className="field-panel px-3 py-2">
                        <div className="section-label !text-[8px] mb-1">Architecture</div>
                        <div className="text-[var(--ink)] font-bold">
                            {sharedConfig.providerMode ? 'Provider-defined' : sharedConfig.controlArchitecture}
                        </div>
                    </div>
                    <div className="field-panel px-3 py-2">
                        <div className="section-label !text-[8px] mb-1">Servers</div>
                        <div className="text-[var(--ink)] font-bold">{sharedConfig.serverCount === 'Custom' ? sharedConfig.customServerCount : sharedConfig.serverCount}</div>
                    </div>
                    <div className="field-panel px-3 py-2">
                        <div className="section-label !text-[8px] mb-1">Model</div>
                        <div className="text-[var(--ink)] font-bold">
                            {sharedConfig.providerMode ? 'Provider-specific' : sharedConfig.pricingModel}
                        </div>
                    </div>
                </div>
            </div>

            <section id="scenario-providers" className="premium-card scenario-section-anchor" aria-labelledby="provider-market-heading">
                <div className="scenario-card-heading mb-2" id="provider-market-heading">
                    Provider market
                </div>
                <ProviderConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} />
            </section>

            <section id="scenario-continuum-editor" className="premium-card overflow-hidden !p-0 scenario-section-anchor" aria-labelledby="continuum-editor-heading">
                <div className="p-4 border-b border-[var(--line)] flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-[var(--surface2)]">
                    <div>
                        <div className="section-label">Topology editor</div>
                        <h2 id="continuum-editor-heading" className="text-base font-semibold text-[var(--ink)] mt-1">Device–Edge–Cloud continuum</h2>
                        <p className="text-[11px] text-[var(--ink3)] mt-1 max-w-3xl">
                            Add, select, move, and remove deployment components. Solid lines show infrastructure links; dashed paths show device access and region-specific WAN communication.
                        </p>
                    </div>
                    <div className="text-[10px] font-mono text-[var(--accent-strong)] whitespace-nowrap">
                        {sharedConfig.mapWidth} × {sharedConfig.mapLength} m · seed {sharedConfig.seed}
                    </div>
                </div>
                <div className="h-[520px] lg:h-[600px] w-full relative">
                    {topologyData ? (
                        <TopologyMap
                            data={topologyData}
                            sharedConfig={sharedConfig}
                            setSharedConfig={setSharedConfig}
                        />
                    ) : (
                        <div className="w-full h-full flex flex-col items-center justify-center gap-3 bg-[var(--bg)]">
                            <div className="w-6 h-6 border-2 border-[var(--accent-line)] border-t-[var(--accent-strong)] rounded-full animate-spin" />
                            <div className="text-[11px] text-[var(--ink3)] font-mono">Resolving reproducible topology...</div>
                        </div>
                    )}
                </div>
            </section>

            <div className="grid grid-cols-1 2xl:grid-cols-[minmax(0,1.75fr)_minmax(390px,0.8fr)] gap-5 items-start">
                {/* Left Column: Logic & Strategy */}
                <div className="space-y-5 min-w-0">

                    <div id="scenario-architecture" className="premium-card scenario-section-anchor">
                        <div className="scenario-card-heading mb-4">
                            <Layers className="section-heading-icon" />
                            Architecture
                        </div>
                        <ArchitectureConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} />
                    </div>

                    <div id="scenario-capacity" className="premium-card scenario-section-anchor">
                        <div className="scenario-card-heading mb-2">
                            <Cpu className="section-heading-icon" />
                            Computation & Capacity
                        </div>
                        <p className="scenario-subcopy mb-5">Choose the scale and heterogeneity of the edge server pool. Class cards represent server tiers used by the generated topology.</p>
                        <ServerCapacityConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} />
                    </div>

                    <div id="scenario-network" className="premium-card scenario-section-anchor">
                        <div className="scenario-card-heading mb-4">
                            <Network className="section-heading-icon" />
                            Network & Placement Strategy
                        </div>
                        <StrategyConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} />
                    </div>

                    <div id="scenario-locations" className="premium-card scenario-section-anchor">
                        <div className="scenario-card-heading mb-2">
                            <MapPin className="section-heading-icon" />
                            Deployment locations
                        </div>
                        <p className="scenario-subcopy mb-5">Configure device populations and named infrastructure sites using the same placement contract consumed by API and CLI runs.</p>
                        <LocationConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} />
                    </div>

                </div>

                {/* Right Column: Load and bounds */}
                <div id="scenario-load-map" className="space-y-5 2xl:sticky 2xl:top-4 min-w-0 scenario-section-anchor">
                    <div className="premium-card">
                        <div className="scenario-card-heading mb-4">
                            <BarChart3 className="section-heading-icon" />
                            Load pattern
                        </div>
                        <div className="space-y-4">
                            <label htmlFor="scenario-load-pattern" className="sr-only">Load pattern</label>
                            <select
                                id="scenario-load-pattern"
                                value={sharedConfig.loadPattern}
                                onChange={(e) => setSharedConfig({ ...sharedConfig, loadPattern: e.target.value })}
                                className="field-input w-full text-sm"
                            >
                                <option value="steady">Steady (Constant)</option>
                                <option value="ramp_up">Ramp Up</option>
                                <option value="ramp_down">Ramp Down</option>
                                <option value="burst">Temporal Burst</option>
                                <option value="sustained_overload">Sustained Overload</option>
                                <option value="sawtooth">Sawtooth</option>
                                <option value="peak_hours">Peak Hours</option>
                                <option value="random">Stochastic</option>
                            </select>

                            <div className="h-32 w-full bg-[var(--bg)] rounded-md border border-[var(--line)] p-2">
                                <ResponsiveContainer width="100%" height="100%">
                                    <AreaChart data={getPatternPreviewData(sharedConfig.loadPattern)}>
                                        <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" vertical={false} opacity={0.5} />
                                        <XAxis dataKey="time" hide />
                                        <YAxis hide domain={[0, 3.5]} />
                                        <Tooltip
                                            contentStyle={{ backgroundColor: 'var(--surface)', border: '1px solid var(--line)', borderRadius: '6px', fontSize: '10px', color: 'var(--ink)' }}
                                            labelStyle={{ display: 'none' }}
                                            formatter={(value: any) => [`${(Number(value) * 100).toFixed(0)}% Load`, 'Intensity']}
                                        />
                                        <Area
                                            type="monotone"
                                            dataKey="val"
                                            stroke="#00aeef"
                                            fillOpacity={0.16}
                                            fill="#23408f"
                                            strokeWidth={2}
                                            isAnimationActive={true}
                                        />
                                    </AreaChart>
                                </ResponsiveContainer>
                            </div>
                        </div>
                    </div>

                    <div className="premium-card">
                        <div className="scenario-card-heading mb-4">
                            <MapIcon className="section-heading-icon" />
                            Map bounds
                        </div>
                        <MapConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} />
                    </div>
                </div>
            </div>
        </div>
    );
};

export default TopologyConfig;
