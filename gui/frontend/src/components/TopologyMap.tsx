import { useMemo, useRef, useState, type DragEvent, type PointerEvent } from 'react';
import { Cloud, MapPinPlus, RadioTower, Server, Smartphone, Trash2 } from 'lucide-react';

import type { SharedConfig } from '../App';
import {
    addContinuumComponent,
    moveContinuumComponent,
    removeContinuumComponent,
    type ContinuumComponentType,
} from './topology/placementEditor';

export interface TopologyNode {
    id: string;
    type: 'server' | 'ap' | 'cloud';
    x: number;
    y: number;
    cluster: number;
    isHead: boolean;
    tier?: 'LOCAL_EDGE' | 'REGIONAL_EDGE' | 'ACCESS';
    siteId?: string;
    siteName?: string;
    providerId?: string;
}

export interface TopologyLink {
    source: string | TopologyNode;
    target: string | TopologyNode;
}

interface TopologyPreview {
    nodes: TopologyNode[];
    links: TopologyLink[];
    deviceZones?: Array<{ id: string; name: string; x: number; y: number; radius: number; weight: number }>;
    remoteRegions?: Array<{
        id: string;
        name: string;
        serverCount: number;
        accessLatency: number;
        accessBandwidth: number;
        gatewaySiteId?: string;
        providerId?: string;
    }>;
    providers?: Array<{ id: string; name: string }>;
}

interface Props {
    data: TopologyPreview;
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
}

type SpatialComponentType = Exclude<ContinuumComponentType, 'cloud-region'>;
type Selection = { type: ContinuumComponentType; id: string } | null;

const VIEWBOX_WIDTH = 1000;
const VIEWBOX_HEIGHT = 600;
const LOCAL_LEFT = 36;
const LOCAL_RIGHT = 754;
const LOCAL_TOP = 58;
const LOCAL_BOTTOM = 560;
const CLOUD_LEFT = 792;
const CLOUD_RIGHT = 974;

const PALETTE: Array<{
    type: ContinuumComponentType;
    label: string;
    description: string;
    icon: typeof Smartphone;
}> = [
    { type: 'device-zone', label: 'Device population', description: 'Weighted device region', icon: Smartphone },
    { type: 'local-edge', label: 'Local Edge', description: 'Access-proximate site', icon: RadioTower },
    { type: 'regional-edge', label: 'Regional Edge', description: 'Metro aggregation site', icon: Server },
    { type: 'cloud-region', label: 'Cloud region', description: 'Remote WAN destination', icon: Cloud },
];

const resolveLinkNode = (value: string | TopologyNode, nodeById: Map<string, TopologyNode>) =>
    typeof value === 'string' ? nodeById.get(value) : value;

export default function TopologyMap({ data, sharedConfig, setSharedConfig }: Props) {
    const svgRef = useRef<SVGSVGElement>(null);
    const [selection, setSelection] = useState<Selection>(null);
    const [dragging, setDragging] = useState<{ type: SpatialComponentType; id: string } | null>(null);

    const mapToCanvas = (x: number, y: number) => ({
        x: LOCAL_LEFT + (x / Math.max(1, sharedConfig.mapWidth)) * (LOCAL_RIGHT - LOCAL_LEFT),
        y: LOCAL_BOTTOM - (y / Math.max(1, sharedConfig.mapLength)) * (LOCAL_BOTTOM - LOCAL_TOP),
    });

    const pointerToMap = (event: PointerEvent<SVGElement>) => {
        const bounds = svgRef.current?.getBoundingClientRect();
        if (!bounds) return { x: 0, y: 0 };
        const canvasX = ((event.clientX - bounds.left) / bounds.width) * VIEWBOX_WIDTH;
        const canvasY = ((event.clientY - bounds.top) / bounds.height) * VIEWBOX_HEIGHT;
        return {
            x: Math.min(sharedConfig.mapWidth, Math.max(0,
                ((canvasX - LOCAL_LEFT) / (LOCAL_RIGHT - LOCAL_LEFT)) * sharedConfig.mapWidth)),
            y: Math.min(sharedConfig.mapLength, Math.max(0,
                ((LOCAL_BOTTOM - canvasY) / (LOCAL_BOTTOM - LOCAL_TOP)) * sharedConfig.mapLength)),
        };
    };

    const nodeById = useMemo(() => new Map(data.nodes.map(node => [node.id, node])), [data.nodes]);
    const allEdgeServers = data.nodes.filter(node => node.type === 'server');
    const generatedServers = allEdgeServers.filter(node => !node.siteId);
    const accessPoints = data.nodes.filter(node => node.type === 'ap');
    const deviceZones = sharedConfig.placement.devices.mode === 'weighted_zones'
        ? sharedConfig.placement.devices.zones : [];

    const explicitSitePoints = useMemo(() => new Map(
        sharedConfig.placement.edgeSites.map(site => [site.id, mapToCanvas(site.x, site.y)]),
    // map dimensions and sites are all required to resolve the current preview coordinates.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    ), [sharedConfig.placement.edgeSites, sharedConfig.mapWidth, sharedConfig.mapLength]);

    const fallbackGateway = generatedServers[0]
        ? mapToCanvas(generatedServers[0].x, generatedServers[0].y)
        : { x: (LOCAL_LEFT + LOCAL_RIGHT) / 2, y: (LOCAL_TOP + LOCAL_BOTTOM) / 2 };

    const beginDrag = (event: PointerEvent<SVGGElement>, type: SpatialComponentType, id: string) => {
        event.preventDefault();
        event.currentTarget.setPointerCapture?.(event.pointerId);
        setSelection({ type, id });
        setDragging({ type, id });
    };

    const continueDrag = (event: PointerEvent<SVGGElement>) => {
        if (!dragging) return;
        const point = pointerToMap(event);
        setSharedConfig(previous => moveContinuumComponent(previous, dragging.type, dragging.id, point.x, point.y));
    };

    const endDrag = (event: PointerEvent<SVGGElement>) => {
        if (event.currentTarget.hasPointerCapture?.(event.pointerId)) {
            event.currentTarget.releasePointerCapture?.(event.pointerId);
        }
        setDragging(null);
    };

    const addComponent = (type: ContinuumComponentType, x?: number, y?: number) => {
        setSharedConfig(previous => {
            const enabled = type === 'cloud-region' && previous.orchestration !== 'EDGE_AND_CLOUD'
                ? { ...previous, orchestration: 'EDGE_AND_CLOUD' }
                : previous;
            const defaultPoint = type === 'device-zone'
                ? { x: enabled.mapWidth * 0.22, y: enabled.mapLength * 0.28 }
                : type === 'local-edge'
                    ? { x: enabled.mapWidth * 0.42, y: enabled.mapLength * 0.42 }
                    : { x: enabled.mapWidth * 0.72, y: enabled.mapLength * 0.67 };
            return addContinuumComponent(enabled, type, x ?? defaultPoint.x, y ?? defaultPoint.y);
        });
    };

    const handleDrop = (event: DragEvent<SVGSVGElement>) => {
        event.preventDefault();
        const type = event.dataTransfer.getData('application/x-ces-component') as ContinuumComponentType;
        if (!PALETTE.some(item => item.type === type)) return;
        const bounds = svgRef.current?.getBoundingClientRect();
        if (!bounds) return;
        const canvasX = ((event.clientX - bounds.left) / bounds.width) * VIEWBOX_WIDTH;
        const canvasY = ((event.clientY - bounds.top) / bounds.height) * VIEWBOX_HEIGHT;
        const x = ((canvasX - LOCAL_LEFT) / (LOCAL_RIGHT - LOCAL_LEFT)) * sharedConfig.mapWidth;
        const y = ((LOCAL_BOTTOM - canvasY) / (LOCAL_BOTTOM - LOCAL_TOP)) * sharedConfig.mapLength;
        addComponent(type, x, y);
    };

    const selectedItem = selection?.type === 'device-zone'
        ? sharedConfig.placement.devices.zones.find(zone => zone.id === selection.id)
        : selection?.type === 'cloud-region'
            ? sharedConfig.placement.cloudRegions.find(region => region.id === selection.id)
            : sharedConfig.placement.edgeSites.find(site => site.id === selection?.id);

    const removeSelected = () => {
        if (!selection) return;
        setSharedConfig(previous => removeContinuumComponent(previous, selection.type, selection.id));
        setSelection(null);
    };

    return (
        <div className="continuum-editor h-full flex flex-col bg-[var(--surface)]" data-testid="continuum-editor">
            <div className="border-b border-[var(--line)] px-3 py-3 bg-[var(--surface2)]">
                <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-3">
                    <div>
                        <div className="section-label">Component palette</div>
                        <p className="text-[10px] text-[var(--ink3)] mt-0.5">Drag onto the canvas, or select a component to add it at a sensible default position.</p>
                    </div>
                    <div className="grid grid-cols-2 lg:grid-cols-4 gap-2" role="toolbar" aria-label="Continuum components">
                        {PALETTE.map(item => {
                            const Icon = item.icon;
                            return (
                                <button
                                    key={item.type}
                                    type="button"
                                    draggable
                                    onDragStart={event => {
                                        event.dataTransfer.effectAllowed = 'copy';
                                        event.dataTransfer.setData('application/x-ces-component', item.type);
                                    }}
                                    onClick={() => addComponent(item.type)}
                                    className="continuum-palette-item"
                                    aria-label={`Add ${item.label}`}
                                >
                                    <Icon size={16} aria-hidden="true" />
                                    <span className="min-w-0 text-left">
                                        <span className="block text-[11px] font-semibold text-[var(--ink)]">{item.label}</span>
                                        <span className="block text-[9px] text-[var(--ink3)] truncate">{item.description}</span>
                                    </span>
                                </button>
                            );
                        })}
                    </div>
                </div>
            </div>

            <div className="relative min-h-0 flex-1 bg-[var(--bg)]">
                <svg
                    ref={svgRef}
                    viewBox={`0 0 ${VIEWBOX_WIDTH} ${VIEWBOX_HEIGHT}`}
                    className="w-full h-full select-none touch-none"
                    role="img"
                    aria-label="Interactive edge continuum topology editor"
                    onDragOver={event => { event.preventDefault(); event.dataTransfer.dropEffect = 'copy'; }}
                    onDrop={handleDrop}
                >
                    <defs>
                        <pattern id="continuum-grid" width="36" height="36" patternUnits="userSpaceOnUse">
                            <path d="M 36 0 L 0 0 0 36" fill="none" stroke="var(--line)" strokeWidth="0.7" opacity="0.42" />
                        </pattern>
                        <marker id="path-arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
                            <path d="M0,0 L8,4 L0,8 Z" fill="var(--ink4)" />
                        </marker>
                    </defs>

                    <rect x={LOCAL_LEFT} y={LOCAL_TOP} width={LOCAL_RIGHT - LOCAL_LEFT} height={LOCAL_BOTTOM - LOCAL_TOP}
                        rx="10" fill="url(#continuum-grid)" stroke="var(--line)" />
                    <rect x={CLOUD_LEFT} y={LOCAL_TOP} width={CLOUD_RIGHT - CLOUD_LEFT} height={LOCAL_BOTTOM - LOCAL_TOP}
                        rx="10" fill="var(--surface2)" stroke="var(--line)" />

                    <text x={LOCAL_LEFT + 14} y={LOCAL_TOP + 22} className="continuum-canvas-label">LOCAL + REGIONAL MAP · CARTESIAN METRES</text>
                    <text x={CLOUD_LEFT + 14} y={LOCAL_TOP + 22} className="continuum-canvas-label">REMOTE CLOUD · WAN</text>

                    {data.links.map((link, index) => {
                        const source = resolveLinkNode(link.source, nodeById);
                        const target = resolveLinkNode(link.target, nodeById);
                        if (!source || !target || source.siteId || target.siteId) return null;
                        const start = mapToCanvas(source.x, source.y);
                        const end = mapToCanvas(target.x, target.y);
                        return <line key={`network-${index}`} x1={start.x} y1={start.y} x2={end.x} y2={end.y}
                            stroke="var(--ink4)" strokeWidth="1.2" opacity="0.42" data-link-kind="infrastructure" />;
                    })}

                    {deviceZones.map(zone => {
                        const point = mapToCanvas(zone.x, zone.y);
                        const closestSite = sharedConfig.placement.edgeSites
                            .filter(site => site.tier === 'LOCAL_EDGE')
                            .map(site => ({ site, distance: Math.hypot(site.x - zone.x, site.y - zone.y) }))
                            .sort((left, right) => left.distance - right.distance)[0]?.site;
                        const destination = closestSite ? explicitSitePoints.get(closestSite.id) : fallbackGateway;
                        return destination ? (
                            <line key={`access-${zone.id}`} x1={point.x} y1={point.y} x2={destination.x} y2={destination.y}
                                stroke="#0f8db8" strokeWidth="2" strokeDasharray="6 5" opacity="0.68"
                                markerEnd="url(#path-arrow)" data-link-kind="device-access" />
                        ) : null;
                    })}

                    {sharedConfig.placement.edgeSites
                        .filter(site => site.tier === 'LOCAL_EDGE')
                        .map(site => {
                            const regional = sharedConfig.placement.edgeSites
                                .filter(candidate => candidate.tier === 'REGIONAL_EDGE')
                                .map(candidate => ({
                                    candidate,
                                    distance: Math.hypot(candidate.x - site.x, candidate.y - site.y),
                                }))
                                .sort((left, right) => left.distance - right.distance)[0]?.candidate;
                            if (!regional) return null;
                            const start = explicitSitePoints.get(site.id);
                            const end = explicitSitePoints.get(regional.id);
                            if (!start || !end) return null;
                            return <line key={`man-${site.id}-${regional.id}`} x1={start.x} y1={start.y} x2={end.x} y2={end.y}
                                stroke="#315bb8" strokeWidth="2.2" opacity="0.72" markerEnd="url(#path-arrow)" data-link-kind="man" />;
                        })}

                    {sharedConfig.placement.cloudRegions.map((region, index) => {
                        const gateway = explicitSitePoints.get(region.gatewaySiteId ?? '') ?? fallbackGateway;
                        const cloudY = 130 + index * 106;
                        return <path key={`wan-${region.id}`}
                            d={`M ${gateway.x} ${gateway.y} C 770 ${gateway.y}, 770 ${cloudY}, ${CLOUD_LEFT + 12} ${cloudY}`}
                            fill="none" stroke="#5d6f86" strokeWidth="2" strokeDasharray="8 5" opacity="0.72"
                            markerEnd="url(#path-arrow)" data-link-kind="wan" />;
                    })}

                    {deviceZones.map(zone => {
                        const point = mapToCanvas(zone.x, zone.y);
                        const radius = Math.max(18, (zone.radius / Math.max(sharedConfig.mapWidth, sharedConfig.mapLength)) * 480);
                        const selected = selection?.type === 'device-zone' && selection.id === zone.id;
                        return (
                            <g key={zone.id} transform={`translate(${point.x},${point.y})`} className="continuum-draggable"
                                data-testid={`device-zone-${zone.id}`} role="button" tabIndex={0}
                                aria-label={`${zone.name}, draggable device population`}
                                onPointerDown={event => beginDrag(event, 'device-zone', zone.id)}
                                onPointerMove={continueDrag} onPointerUp={endDrag} onPointerCancel={endDrag}
                                onClick={() => setSelection({ type: 'device-zone', id: zone.id })}>
                                <circle r={radius} fill="#0ea5e9" fillOpacity="0.08" stroke="#0f8db8" strokeWidth={selected ? 3 : 1.5} strokeDasharray="7 5" />
                                <rect x="-8" y="-13" width="16" height="26" rx="3" fill="var(--surface)" stroke="#0f8db8" strokeWidth="2" />
                                <line x1="-3" y1="9" x2="3" y2="9" stroke="#0f8db8" strokeWidth="1.5" />
                                <text y={radius + 16} textAnchor="middle" className="continuum-node-label">{zone.name}</text>
                            </g>
                        );
                    })}

                    {accessPoints.map(node => {
                        const point = mapToCanvas(node.x, node.y);
                        return <g key={node.id} transform={`translate(${point.x},${point.y})`} aria-label={`Access relay ${node.id}`}>
                            <path d="M0,-5 L5,0 L0,5 L-5,0 Z" fill="var(--surface)" stroke="var(--ink4)" strokeWidth="1.4" />
                        </g>;
                    })}

                    {sharedConfig.placement.edgeSites.map(site => {
                        const point = mapToCanvas(site.x, site.y);
                        const type: SpatialComponentType = site.tier === 'LOCAL_EDGE' ? 'local-edge' : 'regional-edge';
                        const selected = selection?.id === site.id && selection.type === type;
                        return (
                            <g key={site.id} transform={`translate(${point.x},${point.y})`} className="continuum-draggable"
                                data-testid={`edge-site-${site.id}`} role="button" tabIndex={0}
                                aria-label={`${site.name}, draggable ${site.tier === 'LOCAL_EDGE' ? 'local' : 'regional'} Edge site`}
                                onPointerDown={event => beginDrag(event, type, site.id)}
                                onPointerMove={continueDrag} onPointerUp={endDrag} onPointerCancel={endDrag}
                                onClick={() => setSelection({ type, id: site.id })}>
                                {site.tier === 'LOCAL_EDGE' ? (
                                    <>
                                        <circle r={selected ? 23 : 20} fill="#e0f2fe" stroke="#0f8db8" strokeWidth={selected ? 3 : 2} />
                                        <rect x="-9" y="-7" width="18" height="16" rx="3" fill="#0f8db8" />
                                        <path d="M-5,-11 Q0,-17 5,-11 M-8,-14 Q0,-23 8,-14" fill="none" stroke="#0f8db8" strokeWidth="2" />
                                    </>
                                ) : (
                                    <>
                                        <path d="M0,-22 L19,-11 L19,11 L0,22 L-19,11 L-19,-11 Z"
                                            fill="#e8edff" stroke="#315bb8" strokeWidth={selected ? 3 : 2} />
                                        <rect x="-9" y="-9" width="18" height="18" rx="2" fill="#315bb8" />
                                        <line x1="-5" y1="-3" x2="5" y2="-3" stroke="white" strokeWidth="1.5" />
                                        <line x1="-5" y1="3" x2="5" y2="3" stroke="white" strokeWidth="1.5" />
                                    </>
                                )}
                                <text y="36" textAnchor="middle" className="continuum-node-label">{site.name}</text>
                                <text y="49" textAnchor="middle" className="continuum-node-meta">{site.serverCount} server{site.serverCount === 1 ? '' : 's'}</text>
                            </g>
                        );
                    })}

                    {allEdgeServers.map((node, index) => {
                        const point = mapToCanvas(node.x, node.y);
                        const providerIndex = sharedConfig.providers?.findIndex(provider => provider.id === node.providerId) ?? -1;
                        const pairedOffset = providerIndex === 0 ? -7 : providerIndex === 1 ? 7 : 0;
                        const localOffset = ((index % 3) - 1) * 1.5;
                        const transform = `translate(${point.x + pairedOffset},${point.y + localOffset})`;
                        if (providerIndex === 0) {
                            return <g key={node.id} transform={transform} aria-label={`${node.id}, Provider A Edge server`}>
                                <circle r="5" fill="#0f6f78" stroke="white" strokeWidth="1.2" />
                            </g>;
                        }
                        if (providerIndex === 1) {
                            return <g key={node.id} transform={transform} aria-label={`${node.id}, Provider B Edge server`}>
                                <rect x="-4.7" y="-4.7" width="9.4" height="9.4" rx="1.2" fill="#405a85" stroke="white" strokeWidth="1.2" />
                            </g>;
                        }
                        return <g key={node.id} transform={transform}>
                            <rect x="-5" y="-5" width="10" height="10" rx="2" fill="#315bb8" stroke="white" strokeWidth="1.2" />
                        </g>;
                    })}

                    {sharedConfig.placement.cloudRegions.map((region, index) => {
                        const y = 88 + index * 106;
                        const selected = selection?.type === 'cloud-region' && selection.id === region.id;
                        return (
                            <g key={region.id} transform={`translate(${CLOUD_LEFT + 12},${y})`} role="button" tabIndex={0}
                                data-testid={`cloud-region-${region.id}`}
                                aria-label={`${region.name}, Cloud region`}
                                onClick={() => setSelection({ type: 'cloud-region', id: region.id })}
                                className="cursor-pointer">
                                <rect width={CLOUD_RIGHT - CLOUD_LEFT - 24} height="88" rx="8"
                                    fill="var(--surface)" stroke={selected ? '#0f8db8' : 'var(--line2)'} strokeWidth={selected ? 3 : 1.5} />
                                <path d="M23,31 C17,31 14,27 14,23 C14,18 18,14 23,14 C26,8 36,7 41,14 C48,13 53,17 53,23 C53,28 49,31 44,31 Z"
                                    fill="#e8edff" stroke="#315bb8" strokeWidth="1.8" />
                                <text x="62" y="22" className="continuum-cloud-title">{region.name}</text>
                                <text x="62" y="39" className="continuum-cloud-meta">
                                    {region.serverCount} instance{region.serverCount === 1 ? '' : 's'}
                                    {region.providerId ? ` · ${sharedConfig.providers?.find(provider => provider.id === region.providerId)?.name ?? region.providerId}` : ''}
                                </text>
                                <text x="12" y="61" className="continuum-cloud-meta">{(region.accessLatency * 1000).toFixed(1)} ms · {region.accessBandwidth} Mbps</text>
                                <text x="12" y="77" className="continuum-cloud-meta">
                                    {region.carbonIntensityGco2PerKWh ?? sharedConfig.carbonConfig?.defaultCloudIntensityGco2PerKWh ?? 300} g/kWh · p {(region.priceAction ?? sharedConfig.cloudConfig.priceAction ?? 0.5).toFixed(2)}
                                </text>
                            </g>
                        );
                    })}

                    {!deviceZones.length && (
                        <g transform={`translate(${LOCAL_LEFT + 18},${LOCAL_BOTTOM - 48})`}>
                            <rect width="230" height="32" rx="6" fill="var(--surface)" stroke="var(--line)" />
                            <text x="12" y="20" className="continuum-cloud-meta">Uniformly distributed: {sharedConfig.deviceCount.toLocaleString()} devices</text>
                        </g>
                    )}

                    {sharedConfig.orchestration !== 'EDGE_AND_CLOUD' && (
                        <g transform={`translate(${CLOUD_LEFT + 12},${LOCAL_TOP + 54})`}>
                            <text className="continuum-cloud-title">Cloud tier disabled</text>
                            <text y="19" className="continuum-cloud-meta">Drop a Cloud region to enable it.</text>
                        </g>
                    )}
                </svg>

                <div className="absolute left-3 top-3 flex flex-wrap gap-1.5 pointer-events-none" aria-hidden="true">
                    <span className="continuum-legend-chip"><Smartphone size={12} /> Device region</span>
                    <span className="continuum-legend-chip"><RadioTower size={12} /> Local Edge</span>
                    <span className="continuum-legend-chip"><Server size={12} /> Regional Edge</span>
                    <span className="continuum-legend-chip"><Cloud size={12} /> Cloud</span>
                    {sharedConfig.providerMode && (
                        <>
                            <span className="continuum-legend-chip"><span className="inline-block h-2.5 w-2.5 rounded-full bg-[#0f6f78]" /> Provider A</span>
                            <span className="continuum-legend-chip"><span className="inline-block h-2.5 w-2.5 rounded-[2px] bg-[#405a85]" /> Provider B</span>
                        </>
                    )}
                </div>

                {selection && selectedItem && (
                    <div className="absolute left-3 bottom-3 right-3 sm:right-auto sm:min-w-[300px] bg-[var(--surface)] border border-[var(--line2)] rounded-lg shadow-xl p-3"
                        role="region" aria-label="Selected continuum component">
                        <div className="flex items-start justify-between gap-4">
                            <div className="min-w-0">
                                <div className="section-label">Selected component</div>
                                <div className="text-sm font-semibold text-[var(--ink)] truncate mt-0.5">{'name' in selectedItem ? selectedItem.name : selection.id}</div>
                                <div className="text-[10px] text-[var(--ink3)] font-mono mt-1">
                                    {'x' in selectedItem
                                        ? `x ${selectedItem.x.toFixed(0)} m · y ${selectedItem.y.toFixed(0)} m`
                                        : `${(selectedItem.accessLatency * 1000).toFixed(1)} ms · ${selectedItem.accessBandwidth} Mbps`}
                                </div>
                            </div>
                            <button type="button" onClick={removeSelected} className="btn-danger-icon" aria-label="Remove selected component">
                                <Trash2 size={15} />
                            </button>
                        </div>
                    </div>
                )}

                <div className="absolute right-3 bottom-3 continuum-map-scale">
                    <MapPinPlus size={12} /> {sharedConfig.mapWidth} × {sharedConfig.mapLength} m
                </div>
            </div>
        </div>
    );
}
