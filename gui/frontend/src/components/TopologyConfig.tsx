import { useState, useEffect, useRef } from 'react';
import axios from 'axios';
import TopologyMap from './TopologyMap';
import ServerCapacityConfig from './topology/ServerCapacityConfig';
import StrategyConfig from './topology/StrategyConfig';
import MapConfig from './topology/MapConfig';
import LocationConfig from './topology/LocationConfig';
import NetworkDeviceConfig from './NetworkDeviceConfig';

import type { SharedConfig } from '../App';
import { BACKEND_URL } from '../config';

interface TopologyConfigProps {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
}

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
        <div className="flex flex-col gap-5">
            <section id="scenario-continuum-editor" className="premium-card !p-0 overflow-hidden scenario-section-anchor" aria-labelledby="continuum-editor-heading">
                <div className="px-5 pt-5 pb-4 flex flex-wrap items-start justify-between gap-3">
                    <div>
                        <h2 id="continuum-editor-heading" className="card-title">Topology</h2>
                        <p className="card-subtitle">Drag components onto the map, or select a node to move or remove it.</p>
                    </div>
                    <span className="font-mono text-[12px] text-[var(--ink4)] pt-1 whitespace-nowrap">
                        {sharedConfig.mapWidth} × {sharedConfig.mapLength} m · seed {sharedConfig.seed}
                    </span>
                </div>
                <div className="h-[520px] lg:h-[600px] w-full relative border-t border-[var(--line)]">
                    {topologyData ? (
                        <TopologyMap
                            data={topologyData}
                            sharedConfig={sharedConfig}
                            setSharedConfig={setSharedConfig}
                        />
                    ) : (
                        <div className="w-full h-full flex flex-col items-center justify-center gap-3 bg-[var(--bg3)]">
                            <div className="w-6 h-6 border-2 border-[var(--line2)] border-t-[var(--accent-deep)] rounded-full animate-spin" />
                            <div className="text-[13px] text-[var(--ink3)]">Resolving the topology…</div>
                        </div>
                    )}
                </div>
            </section>

            <div className="grid grid-cols-1 2xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)] gap-5 items-start">
                <section id="scenario-capacity" className="premium-card scenario-section-anchor min-w-0" aria-labelledby="capacity-heading">
                    <h2 id="capacity-heading" className="card-title">Edge servers</h2>
                    <p className="card-subtitle mb-5">Pool size, server classes and the offered load they serve.</p>
                    <ServerCapacityConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} />
                </section>

                <div className="flex flex-col gap-5 min-w-0">
                    <section id="scenario-network" className="premium-card scenario-section-anchor" aria-labelledby="network-heading">
                        <h2 id="network-heading" className="card-title mb-4">Network</h2>
                        <StrategyConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} />
                    </section>
                    <section id="scenario-map" className="premium-card scenario-section-anchor" aria-labelledby="map-heading">
                        <h2 id="map-heading" className="card-title mb-4">Map bounds</h2>
                        <MapConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} />
                    </section>
                </div>
            </div>

            <section id="scenario-locations" className="premium-card scenario-section-anchor" aria-labelledby="locations-heading">
                <h2 id="locations-heading" className="card-title">Deployment locations</h2>
                <p className="card-subtitle mb-5">Device populations and named Edge and Cloud sites.</p>
                <LocationConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} />
            </section>

            <NetworkDeviceConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} embedded sections={['network']} />
        </div>
    );
};

export default TopologyConfig;
