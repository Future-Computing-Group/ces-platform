import { FlaskConical, FolderKanban, LocateFixed } from 'lucide-react';

import type { SharedConfig } from '../../App';

interface Props {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
}

const sections = [
    { id: 'scenario-architecture', index: '01', label: 'Architecture' },
    { id: 'scenario-capacity', index: '02', label: 'Capacity' },
    { id: 'scenario-network', index: '03', label: 'Network' },
    { id: 'scenario-locations', index: '04', label: 'Locations' },
    { id: 'scenario-load-map', index: '05', label: 'Load & map' },
] as const;

function jumpToSection(id: string) {
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

export default function ExperimentIdentity({ sharedConfig, setSharedConfig }: Props) {
    const serverCount = sharedConfig.serverCount === 'Custom'
        ? sharedConfig.customServerCount
        : sharedConfig.serverCount;
    const edgeSites = sharedConfig.placement.edgeSites;
    const cloudRegions = sharedConfig.placement.cloudRegions;
    const edgeAssigned = edgeSites.reduce((sum, site) => sum + site.serverCount, 0);
    const cloudAssigned = cloudRegions.reduce((sum, region) => sum + region.serverCount, 0);
    const deviceSummary = sharedConfig.placement.devices.mode === 'uniform'
        ? 'Uniform devices'
        : `${sharedConfig.placement.devices.zones.length} device zone${sharedConfig.placement.devices.zones.length === 1 ? '' : 's'}`;
    const edgeSummary = edgeSites.length
        ? `${edgeAssigned}/${serverCount} named Edge servers`
        : `${serverCount} generated Edge servers`;
    const cloudSummary = sharedConfig.orchestration === 'EDGE_AND_CLOUD'
        ? cloudRegions.length
            ? `${cloudAssigned}/${sharedConfig.cloudConfig.count} Cloud instances`
            : `${sharedConfig.cloudConfig.count} generic Cloud instance${sharedConfig.cloudConfig.count === 1 ? '' : 's'}`
        : 'Cloud disabled';

    return (
        <section className="experiment-identity" aria-labelledby="experiment-identity-heading">
            <div className="experiment-identity-grid">
                <div>
                    <div className="scenario-card-heading mb-1.5">
                        <FlaskConical className="section-heading-icon" />
                        <h2 id="experiment-identity-heading">Experiment identity</h2>
                    </div>
                    <p className="scenario-subcopy">
                        Give the run a stable name so it can be found in history and grouped into a reproducible campaign.
                    </p>
                </div>
                <div className="experiment-identity-field">
                    <label htmlFor="experiment-name">Experiment name</label>
                    <input
                        id="experiment-name"
                        className="field-input"
                        maxLength={120}
                        value={sharedConfig.experimentName}
                        onChange={event => setSharedConfig(previous => ({
                            ...previous,
                            experimentName: event.target.value,
                        }))}
                        placeholder="Auto: topology-model-load-seed"
                        aria-describedby="experiment-name-help"
                    />
                    <small id="experiment-name-help">Blank values receive a deterministic name at submission.</small>
                </div>
                <div className="experiment-identity-field">
                    <label htmlFor="campaign-name">Campaign</label>
                    <input
                        id="campaign-name"
                        className="field-input"
                        maxLength={120}
                        value={sharedConfig.campaignName}
                        onChange={event => setSharedConfig(previous => ({
                            ...previous,
                            campaignName: event.target.value,
                        }))}
                        placeholder="Optional study or paper figure"
                        aria-describedby="campaign-name-help"
                    />
                    <small id="campaign-name-help">Used to group related seeds, policies, and sensitivity runs.</small>
                </div>
            </div>

            <div className="experiment-state-strip" aria-label="Current scenario summary">
                <span><LocateFixed aria-hidden="true" />{deviceSummary}</span>
                <span>{edgeSummary}</span>
                <span>{cloudSummary}</span>
            </div>

            <nav className="scenario-outline" aria-label="Scenario sections">
                <div className="scenario-outline-label">
                    <FolderKanban aria-hidden="true" />
                    Jump to setting
                </div>
                <div className="scenario-outline-items">
                    {sections.map(section => (
                        <button
                            key={section.id}
                            type="button"
                            aria-label={`${section.index} ${section.label}`}
                            onClick={() => jumpToSection(section.id)}
                        >
                            <span>{section.index}</span>{section.label}
                        </button>
                    ))}
                </div>
            </nav>
        </section>
    );
}
