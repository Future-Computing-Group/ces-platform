import { useEffect, useMemo, useState } from 'react';
import axios from 'axios';
import { Network, Settings, Terminal } from 'lucide-react';
import type { ComputeTarget, SharedConfig, TargetCheckResult } from '../App';
import { BACKEND_URL } from '../config';
import {
    resolveRuntimeArtifactFields,
    type SystemDefaults,
} from '../scenario/submission';
import {
    createComputeTarget,
    executionEnvironment,
    executionEnvironmentLabel,
    normalizeTargetEnvironment,
    type ExecutionEnvironment,
} from '../computeTargets';

interface ComputeConfigProps {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
    systemDefaults: SystemDefaults | null;
}

export default function ComputeConfig({ sharedConfig, setSharedConfig, systemDefaults }: ComputeConfigProps) {
    const [selectedTargetId, setSelectedTargetId] = useState(
        sharedConfig.selectedTargetId || sharedConfig.computeTargets?.[0]?.id || ''
    );
    const [checking, setChecking] = useState(false);

    const targets = useMemo(() => sharedConfig.computeTargets || [], [sharedConfig.computeTargets]);
    const checkMap = sharedConfig.targetCheckResults || {};

    useEffect(() => {
        const fromShared = sharedConfig.selectedTargetId || targets[0]?.id || '';
        if (fromShared && fromShared !== selectedTargetId) {
            setSelectedTargetId(fromShared);
        }
    }, [sharedConfig.selectedTargetId, selectedTargetId, targets]);

    const selectedTarget = useMemo(
        () => targets.find(t => t.id === selectedTargetId) || targets[0],
        [targets, selectedTargetId]
    );

    const syncLegacyFields = (target: ComputeTarget) => ({
        bastionHost: target.bastionHost,
        bastionPort: target.bastionPort,
        bastionUser: target.bastionUser,
        targetHost: target.targetHost,
        targetUser: target.targetUser,
        sshKeyPath: target.sshKeyPath,
        remoteDir: target.remoteDir,
        dockerImage: target.dockerImage,
        useSudo: target.useSudo,
        containerRuntime: target.containerRuntime,
        containerImage: target.containerImage,
        containerDigest: target.containerDigest,
        remoteScheduler: target.remoteScheduler,
        detachRemoteDispatch: target.detachRemoteDispatch,
        slurmResourceMode: target.slurmResourceMode,
        slurmAccount: target.slurmAccount,
        slurmPartition: target.slurmPartition,
        slurmGresGpu: target.slurmGresGpu,
        slurmNvmeGb: target.slurmNvmeGb,
        slurmTime: target.slurmTime,
        slurmCpus: target.slurmCpus,
        slurmMemMb: target.slurmMemMb,
        slurmWorkdir: target.slurmWorkdir,
        slurmUseLocalScratch: target.slurmUseLocalScratch,
        slurmScratchEnvironment: target.slurmScratchEnvironment,
        apptainerSifPath: target.apptainerSifPath,
        apptainerSifSha256: target.apptainerSifSha256,
        apptainerCacheDir: target.apptainerCacheDir,
        apptainerTmpDir: target.apptainerTmpDir,
        apptainerExecutable: target.apptainerExecutable,
        apptainerAuthfile: target.apptainerAuthfile,
        runtimeArtifactCacheDir: target.runtimeArtifactCacheDir,
        runtimeArtifactAllowMutable: target.runtimeArtifactAllowMutable,
        runtimeArtifactMode: target.runtimeArtifactMode,
    });

    const selectTarget = (id: string) => {
        const next = targets.find(t => t.id === id);
        setSelectedTargetId(id);
        setSharedConfig(prev => ({
            ...prev,
            selectedTargetId: id,
            ...(next ? syncLegacyFields(next) : {}),
        }));
    };

    const updateTarget = (patch: Partial<ComputeTarget>) => {
        if (!selectedTarget) return;
        setSharedConfig(prev => {
            const updatedTargets = (prev.computeTargets || []).map(t =>
                t.id === selectedTarget.id ? { ...t, ...patch } : t
            );
            const updatedSelected = updatedTargets.find(t => t.id === selectedTarget.id);
            return {
                ...prev,
                computeTargets: updatedTargets,
                targetCheckResults: Object.fromEntries(
                    Object.entries(prev.targetCheckResults || {}).filter(([id]) => id !== selectedTarget.id),
                ),
                ...(updatedSelected ? syncLegacyFields(updatedSelected) : {}),
            };
        });
    };

    const addTarget = (environment: ExecutionEnvironment) => {
        const next = createComputeTarget(
            environment,
            (sharedConfig.computeTargets?.length || 0) + 1,
            systemDefaults?.defaultDockerImage,
        );
        const nextTargets = [...(sharedConfig.computeTargets || []), next];
        setSelectedTargetId(next.id);
        setSharedConfig(prev => ({
            ...prev,
            computeTargets: nextTargets,
            selectedTargetId: next.id,
            ...syncLegacyFields(next),
        }));
    };

    const setExecutionEnvironment = (environment: ExecutionEnvironment) => {
        if (!selectedTarget) return;
        const normalized = normalizeTargetEnvironment(selectedTarget, environment);
        updateTarget(normalized);
    };

    const removeSelectedTarget = () => {
        if (!selectedTarget || targets.length <= 1) return;
        const remaining = targets.filter(t => t.id !== selectedTarget.id);
        const fallback = remaining[0];
        if (!fallback) return;
        setSelectedTargetId(fallback.id);
        setSharedConfig(prev => ({
            ...prev,
            computeTargets: remaining,
            selectedTargetId: fallback.id,
            ...syncLegacyFields(fallback),
        }));
    };

    const persistCheckResult = (
        targetId: string,
        result: TargetCheckResult,
        checkedTarget: ComputeTarget,
    ) => {
        setSharedConfig(prev => {
            const currentTarget = (prev.computeTargets || []).find(target => target.id === targetId);
            if (!currentTarget || JSON.stringify(currentTarget) !== JSON.stringify(checkedTarget)) {
                return prev;
            }
            return {
                ...prev,
                targetCheckResults: { ...(prev.targetCheckResults || {}), [targetId]: result },
            };
        });
    };

    const CHECK_TIMEOUT_MS = 90000;

    const checkTarget = async () => {
        if (!selectedTarget) return;
        const checkedTarget = selectedTarget;
        const runtimeFields = resolveRuntimeArtifactFields(checkedTarget, systemDefaults);
        setChecking(true);
        try {
            const resp = await axios.post(`${BACKEND_URL}/api/targets/check`, {
                name: selectedTarget.name,
                mode: selectedTarget.mode,
                access_method: selectedTarget.accessMethod,
                bastion_host: selectedTarget.bastionHost || null,
                bastion_port: selectedTarget.bastionPort,
                bastion_user: selectedTarget.bastionUser || null,
                target_host: selectedTarget.targetHost || null,
                target_user: selectedTarget.targetUser || null,
                ssh_key_path: selectedTarget.sshKeyPath || null,
                remote_dir: selectedTarget.remoteDir || null,
                use_ssh_config: selectedTarget.useSshConfigHost ?? false,
                docker_image: runtimeFields.docker_image || null,
                container_image: runtimeFields.container_image || null,
                container_digest: runtimeFields.container_digest,
                use_sudo: selectedTarget.useSudo ?? (selectedTarget.mode === 'remote'),
                container_runtime: selectedTarget.containerRuntime || 'docker',
                remote_scheduler: selectedTarget.remoteScheduler || 'direct',
                apptainer_sif_path: runtimeFields.apptainer_sif_path || null,
                apptainer_sif_sha256: runtimeFields.apptainer_sif_sha256,
                runtime_artifact_cache_dir: runtimeFields.runtime_artifact_cache_dir || null,
                runtime_artifact_allow_mutable: selectedTarget.runtimeArtifactAllowMutable ?? false,
                apptainer_authfile: selectedTarget.apptainerAuthfile || null,
                apptainer_executable: selectedTarget.apptainerExecutable || null,
            }, { timeout: CHECK_TIMEOUT_MS });
            persistCheckResult(checkedTarget.id, resp.data.data, checkedTarget);
        } catch (e: any) {
            const msg = e?.code === 'ECONNABORTED'
                ? 'Request timed out. Backend may be slow or unreachable.'
                : (e?.response?.data?.message || e?.message || 'Failed to check target');
            persistCheckResult(checkedTarget.id, {
                reachable: false,
                status: 'offline',
                message: msg,
            }, checkedTarget);
        } finally {
            setChecking(false);
        }
    };

    const checkAllTargets = async () => {
        if (targets.length === 0) return;
        setChecking(true);
        for (const t of targets) {
            const runtimeFields = resolveRuntimeArtifactFields(t, systemDefaults);
            try {
                const resp = await axios.post(`${BACKEND_URL}/api/targets/check`, {
                    name: t.name,
                    mode: t.mode,
                    access_method: t.accessMethod,
                    bastion_host: t.bastionHost || null,
                    bastion_port: t.bastionPort,
                    bastion_user: t.bastionUser || null,
                    target_host: t.targetHost || null,
                    target_user: t.targetUser || null,
                    ssh_key_path: t.sshKeyPath || null,
                    remote_dir: t.remoteDir || null,
                    use_ssh_config: t.useSshConfigHost ?? false,
                    docker_image: runtimeFields.docker_image || null,
                    container_image: runtimeFields.container_image || null,
                    container_digest: runtimeFields.container_digest,
                    use_sudo: t.useSudo ?? (t.mode === 'remote'),
                    container_runtime: t.containerRuntime || 'docker',
                    remote_scheduler: t.remoteScheduler || 'direct',
                    apptainer_sif_path: runtimeFields.apptainer_sif_path || null,
                    apptainer_sif_sha256: runtimeFields.apptainer_sif_sha256,
                    runtime_artifact_cache_dir: runtimeFields.runtime_artifact_cache_dir || null,
                    runtime_artifact_allow_mutable: t.runtimeArtifactAllowMutable ?? false,
                    apptainer_authfile: t.apptainerAuthfile || null,
                    apptainer_executable: t.apptainerExecutable || null,
                }, { timeout: CHECK_TIMEOUT_MS });
                persistCheckResult(t.id, resp.data.data, t);
            } catch (e: any) {
                const msg = e?.code === 'ECONNABORTED'
                    ? 'Request timed out. Backend may be slow or unreachable.'
                    : (e?.response?.data?.message || e?.message || 'Failed to check target');
                persistCheckResult(t.id, {
                    reachable: false,
                    status: 'offline',
                    message: msg,
                }, t);
            }
        }
        setChecking(false);
    };

    const selectedCheck = selectedTarget ? checkMap[selectedTarget.id] : undefined;
    const selectedEnvironment = executionEnvironment(selectedTarget);
    const resolvedRuntime = selectedTarget
        ? resolveRuntimeArtifactFields(selectedTarget, systemDefaults)
        : null;
    const slurmAutoPreview = useMemo(() => {
        const serverCount = sharedConfig.serverCount === 'Custom' ? sharedConfig.customServerCount : Number(sharedConfig.serverCount || 20);
        const deviceCount = Number(sharedConfig.deviceCount || 1000);
        const iterations = Number(sharedConfig.iterations || 1);
        const model = sharedConfig.pricingModel || 'Stackelberg';
        const isDdpg = model === 'DDPG';
        const cpus = isDdpg ? (serverCount >= 100 ? 8 : 4) : (serverCount >= 100 || deviceCount >= 3000 ? 4 : 2);
        const memMb = isDdpg ? (serverCount >= 100 ? 65536 : 32768) : (serverCount >= 100 || deviceCount >= 3000 ? 32768 : 16384);
        const isRoihu = (selectedTarget?.targetHost || '').toLowerCase().includes('roihu');
        const nvmeGb = isRoihu ? 0 : (isDdpg ? 50 : 20);
        const time = isDdpg
            ? (serverCount >= 100 || iterations >= 80 ? '24:00:00' : '12:00:00')
            : (serverCount >= 100 || deviceCount >= 3000 ? '08:00:00' : '04:00:00');
        return { cpus, memMb, nvmeGb, time };
    }, [sharedConfig.serverCount, sharedConfig.customServerCount, sharedConfig.deviceCount, sharedConfig.iterations, sharedConfig.pricingModel, selectedTarget?.targetHost]);

    const inputClasses = "field-input w-full px-3 py-2 text-sm";
    const labelClasses = "text-[var(--ink2)] text-[11px] mb-1.5 block uppercase tracking-tight font-semibold";

    return (
        <div className="space-y-6 max-w-5xl mx-auto">
            <div className="flex justify-between items-end mb-2">
                <div>
                    <h1 className="text-2xl font-semibold text-[var(--ink)]">Compute Targets</h1>
                    <p className="text-sm text-[var(--ink2)] mt-1">Manage local and remote environments for running simulations.</p>
                </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                {/* Left: Profiles List */}
                <div className="lg:col-span-1 space-y-4">
                    <div className="premium-card !p-0 overflow-hidden">
                        <div className="p-4 border-b border-[var(--line)] flex justify-between items-center bg-[var(--surface2)]">
                            <h3 className="section-label">Profiles</h3>
                            <div className="grid grid-cols-3 gap-1.5">
                                <button
                                    onClick={() => addTarget('local')}
                                    className="px-2 h-7 flex items-center justify-center rounded-md btn-level-3 text-[10px] font-semibold"
                                    aria-label="Add local target"
                                    title="Add Local"
                                >
                                    Local
                                </button>
                                <button
                                    onClick={() => addTarget('remote-docker')}
                                    className="px-2 h-7 flex items-center justify-center rounded-md btn-level-3 text-[10px] font-semibold"
                                    aria-label="Add remote Docker target"
                                    title="Add Remote"
                                >
                                    Remote
                                </button>
                                <button
                                    onClick={() => addTarget('hpc-slurm')}
                                    className="px-2 h-7 flex items-center justify-center rounded-md btn-level-3 text-[10px] font-semibold"
                                    aria-label="Add HPC Slurm target"
                                    title="Add Slurm"
                                >
                                    HPC
                                </button>
                            </div>
                        </div>
                        <div className="divide-y divide-[var(--line)] max-h-[500px] overflow-y-auto no-scrollbar">
                            {targets.map(t => {
                                const st = checkMap[t.id];
                                const isActive = selectedTargetId === t.id;
                                return (
                                    <button
                                        key={t.id}
                                        onClick={() => selectTarget(t.id)}
                                        className={`w-full text-left p-4 transition-all relative ${isActive ? 'bg-[var(--accent-soft)]' : 'hover:bg-[var(--surface2)]'}`}
                                    >
                                        {isActive && <div className="absolute left-0 top-0 bottom-0 w-1 bg-[var(--accent-strong)]" />}
                                        <div className="flex items-center justify-between mb-1">
                                            <div className={`text-sm font-medium ${isActive ? 'text-[var(--ink)]' : 'text-[var(--ink2)]'}`}>{t.name}</div>
                                            {st && (
                                                <div className={`w-2 h-2 rounded-full ${st.reachable ? 'bg-[var(--accent-strong)] shadow-[0_0_8px_rgba(0,174,239,0.35)]' : 'bg-red-500'}`} />
                                            )}
                                        </div>
                                        <div className="text-[11px] text-[#b0ada8] font-mono flex items-center gap-1.5">
                                            <span className="opacity-60">{executionEnvironmentLabel(t)}</span>
                                            {t.mode === 'remote' && <span className="opacity-50">·</span>}
                                            {t.mode === 'remote' && <span className="truncate">{t.targetHost || 'unconfigured'}</span>}
                                        </div>
                                    </button>
                                );
                            })}
                        </div>
                        <div className="p-4 bg-[var(--surface2)] border-t border-[var(--line)]">
                            <button
                                onClick={checkAllTargets}
                                disabled={checking || targets.length === 0}
                                className="w-full py-2 btn-level-2 text-[11px] font-bold uppercase tracking-widest rounded-md"
                            >
                                {checking ? 'Probing All...' : 'Check All Reachability'}
                            </button>
                        </div>
                    </div>
                </div>

                {/* Right: Selected Profile Editor */}
                <div className="lg:col-span-2 space-y-6">
                    {!selectedTarget ? (
                        <div className="premium-card flex flex-col items-center justify-center py-20 border-dashed">
                            <div className="text-[#b0ada8] text-sm italic">Select a profile from the left to begin configuration</div>
                        </div>
                    ) : (
                        <>
                            <div className="premium-card">
                                <div className="flex items-center justify-between mb-6 pb-2 border-b border-[var(--line)]">
                                    <div className="text-sm font-semibold text-[var(--ink)] flex items-center gap-2">
                                        <Settings className="section-heading-icon" />
                                        General Configuration
                                    </div>
                                    <div className="flex gap-3">
                                        <button
                                            onClick={checkTarget}
                                            disabled={checking}
                                            className="px-3 py-1.5 text-[11px] rounded-md btn-level-2 font-bold uppercase tracking-widest"
                                        >
                                            {checking ? 'Probing...' : 'Check Now'}
                                        </button>
                                        <button
                                            onClick={removeSelectedTarget}
                                            disabled={targets.length <= 1}
                                            className="px-3 py-1.5 text-[11px] rounded-md btn-level-3-destructive font-bold uppercase tracking-widest"
                                        >
                                            Delete
                                        </button>
                                    </div>
                                </div>

                                <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                                    <div>
                                        <label className={labelClasses}>Profile Name</label>
                                        <input
                                            type="text"
                                            value={selectedTarget.name}
                                            onChange={(e) => updateTarget({ name: e.target.value })}
                                            className={inputClasses}
                                            placeholder="e.g. Lambda Labs Cluster"
                                        />
                                    </div>
                                    <div>
                                        <label className={labelClasses}>Execution Environment</label>
                                        <div className="field-panel grid grid-cols-3 p-1 gap-1 min-h-[38px] segmented-control">
                                            {([
                                                ['local', 'Local'],
                                                ['remote-docker', 'Remote'],
                                                ['hpc-slurm', 'HPC'],
                                            ] as const).map(([environment, label]) => (
                                                <button
                                                    key={environment}
                                                    onClick={() => setExecutionEnvironment(environment)}
                                                    className={`flex items-center justify-center px-1 text-[10px] font-bold uppercase tracking-wider rounded transition-all segmented-item ${selectedEnvironment === environment
                                                        ? 'active shadow-sm'
                                                        : 'text-[#b0ada8] hover:text-[#6b6862]'
                                                        }`}
                                                >
                                                    {label}
                                                </button>
                                            ))}
                                        </div>
                                        <p className="mt-1.5 text-[10px] text-[var(--ink3)]">{executionEnvironmentLabel(selectedTarget)}</p>
                                    </div>
                                </div>
                            </div>

                            <div className="premium-card">
                                <div className="text-sm font-semibold text-[var(--ink)] mb-4 flex items-center gap-2">
                                    <Settings className="section-heading-icon" />
                                    Publication Evidence Gate
                                </div>
                                <label className="flex items-start gap-3 cursor-pointer">
                                    <input
                                        type="checkbox"
                                        checked={sharedConfig.publicationEvidenceRequired ?? false}
                                        onChange={(e) => setSharedConfig(prev => ({
                                            ...prev,
                                            publicationEvidenceRequired: e.target.checked,
                                        }))}
                                        className="range-input w-4 h-4 mt-0.5 rounded border-[var(--line)]"
                                    />
                                    <span>
                                        <span className="block text-[12px] text-[var(--ink)] font-medium">Require publication-grade evidence</span>
                                        <span className="block mt-1 text-[11px] text-[var(--ink3)] leading-relaxed">
                                            Fails closed on dirty source, mutable or incomplete runtime identity, missing remote receipt, queue evidence, provenance, or result synchronization.
                                        </span>
                                    </span>
                                </label>
                                {selectedTarget.mode === 'local' && (
                                    <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mt-6 pt-6 border-t border-[var(--line)]">
                                        <div>
                                            <label className={labelClasses}>Local Docker Image</label>
                                            <input type="text" value={selectedTarget.dockerImage || ''} onChange={(e) => updateTarget({ dockerImage: e.target.value })} placeholder={systemDefaults?.defaultDockerImage || 'ces-sim:latest'} className={`${inputClasses} font-mono`} />
                                        </div>
                                        <div>
                                            <label className={labelClasses}>Local Image Digest</label>
                                            <input type="text" value={selectedTarget.containerDigest || ''} onChange={(e) => updateTarget({ containerDigest: e.target.value })} placeholder="sha256:..." className={`${inputClasses} font-mono`} />
                                        </div>
                                    </div>
                                )}
                            </div>

                            {selectedTarget.mode === 'remote' && (
                                <>
                                <div className="premium-card">
                                    <div className="text-sm font-semibold text-[var(--ink)] mb-6 flex items-center gap-2">
                                        <Network className="section-heading-icon" />
                                        SSH & Connectivity
                                    </div>

                                    <div className="field-panel p-4 mb-6">
                                        <label className="flex items-center gap-3 cursor-pointer">
                                            <input
                                                type="checkbox"
                                                checked={selectedTarget.useSshConfigHost ?? false}
                                                onChange={(e) => updateTarget({ useSshConfigHost: e.target.checked })}
                                                className="range-input w-4 h-4 rounded border-[var(--line)]"
                                            />
                                            <span className="text-[12px] text-[var(--ink)] font-medium">Use ~/.ssh/config host aliases</span>
                                        </label>
                                    </div>

                                    <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                                        <div className="md:col-span-2">
                                            <label className={labelClasses}>
                                                {selectedTarget.useSshConfigHost ? 'SSH Host Alias' : 'Hostname or IP Address'}
                                            </label>
                                            <input
                                                type="text"
                                                value={selectedTarget.targetHost}
                                                onChange={(e) => updateTarget({ targetHost: e.target.value })}
                                                placeholder={selectedTarget.useSshConfigHost ? 'e.g. my-server' : '192.168.1.10'}
                                                className={`${inputClasses} font-mono`}
                                            />
                                        </div>

                                        {!selectedTarget.useSshConfigHost && (
                                            <>
                                                <div>
                                                    <label className={labelClasses}>Username</label>
                                                    <input type="text" value={selectedTarget.targetUser} onChange={(e) => updateTarget({ targetUser: e.target.value })} className={inputClasses} placeholder="ubuntu" />
                                                </div>
                                                <div>
                                                    <label className={labelClasses}>Identity Key Path</label>
                                                    <input type="text" value={selectedTarget.sshKeyPath} onChange={(e) => updateTarget({ sshKeyPath: e.target.value })} className={`${inputClasses} font-mono`} />
                                                </div>
                                            </>
                                        )}
                                    </div>

                                    {(selectedTarget.targetHost || '').toLowerCase().includes('roihu') && (
                                        <div className="mt-4 field-panel p-4 text-[12px] leading-relaxed text-[var(--ink2)]">
                                            Roihu requires a signed SSH certificate next to the identity key as
                                            <span className="font-mono"> &lt;key&gt;-cert.pub</span>. CSC certificates expire after 24 hours;
                                            run the target readiness check after every renewal and before submitting a batch.
                                        </div>
                                    )}

                                    {!selectedTarget.useSshConfigHost && (
                                        <div className="mt-8 pt-6 border-t border-[var(--line)]">
                                            <div className="section-label mb-4">Jump Host / Bastion (Optional)</div>
                                            <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                                                <div>
                                                    <label className={labelClasses}>Bastion Host</label>
                                                    <input type="text" value={selectedTarget.bastionHost} onChange={(e) => updateTarget({ bastionHost: e.target.value })} className={inputClasses} />
                                                </div>
                                                <div>
                                                    <label className={labelClasses}>Port</label>
                                                    <input type="number" value={selectedTarget.bastionPort} onChange={(e) => updateTarget({ bastionPort: parseInt(e.target.value) || 22 })} className={inputClasses} />
                                                </div>
                                                <div>
                                                    <label className={labelClasses}>User</label>
                                                    <input type="text" value={selectedTarget.bastionUser} onChange={(e) => updateTarget({ bastionUser: e.target.value })} className={inputClasses} />
                                                </div>
                                            </div>
                                        </div>
                                    )}

                                    <div className="mt-8 pt-6 border-t border-[var(--line)] space-y-6">
                                        <div>
                                            <label className={labelClasses}>Remote Root Directory</label>
                                            <input type="text" value={selectedTarget.remoteDir} onChange={(e) => updateTarget({ remoteDir: e.target.value })} placeholder="/home/ubuntu/simulations" className={`${inputClasses} font-mono`} />
                                        </div>

                                        <div className="field-panel p-4">
                                            <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
                                                <div>
                                                    <div className="section-label">Runtime artifact</div>
                                                    <p className="mt-1 text-[11px] leading-relaxed text-[var(--ink3)]">
                                                        Automatic mode uses the backend-managed release and reuses the target cache.
                                                    </p>
                                                </div>
                                                <div className="segmented-control flex h-[36px] min-w-[210px] gap-1 p-1">
                                                    {(['auto', 'manual'] as const).map(mode => (
                                                        <button
                                                            key={mode}
                                                            type="button"
                                                            onClick={() => updateTarget({ runtimeArtifactMode: mode })}
                                                            className={`segmented-item flex-1 rounded text-[10px] font-bold uppercase tracking-wider ${(selectedTarget.runtimeArtifactMode || 'auto') === mode ? 'active shadow-sm' : 'text-[var(--ink3)]'}`}
                                                        >
                                                            {mode === 'auto' ? 'Automatic' : 'Advanced'}
                                                        </button>
                                                    ))}
                                                </div>
                                            </div>
                                            {(selectedTarget.runtimeArtifactMode || 'auto') === 'auto' && resolvedRuntime && (
                                                <div className="mt-4 rounded-md border border-[var(--line)] bg-[var(--surface)] p-3">
                                                    <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--ink3)]">
                                                        System-managed runtime
                                                    </div>
                                                    <div className="mt-1 break-all font-mono text-[11px] text-[var(--ink)]">
                                                        {selectedEnvironment === 'remote-docker'
                                                            ? resolvedRuntime.container_image
                                                            : (resolvedRuntime.container_image || resolvedRuntime.apptainer_sif_path || 'Configure a backend runtime release')}
                                                    </div>
                                                    <p className="mt-2 text-[11px] leading-relaxed text-[var(--ink3)]">
                                                        {selectedEnvironment === 'remote-docker'
                                                            ? 'A cached Docker image is reused; otherwise CES pulls it before the run.'
                                                            : resolvedRuntime.container_image
                                                                ? 'CES materializes the source into the shared content-addressed SIF cache only when absent.'
                                                                : 'CES uses the centrally named SIF under this target’s images directory and verifies availability during the target check.'}
                                                    </p>
                                                </div>
                                            )}
                                        </div>

                                        {selectedEnvironment === 'remote-docker'
                                            && (selectedTarget.runtimeArtifactMode || 'auto') === 'auto' && (
                                            <label className="flex items-center gap-2 cursor-pointer group">
                                                <input
                                                    type="checkbox"
                                                    checked={selectedTarget.useSudo ?? false}
                                                    onChange={(e) => updateTarget({ useSudo: e.target.checked })}
                                                    className="range-input w-4 h-4 rounded border-[var(--line)]"
                                                />
                                                <span className="text-[12px] text-[var(--ink2)] group-hover:text-[var(--ink)] transition-all font-medium">Use passwordless sudo for Docker</span>
                                            </label>
                                        )}

                                        {(selectedTarget.runtimeArtifactMode || 'auto') === 'manual' && (selectedEnvironment === 'remote-docker' ? (
                                            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                                                <div>
                                                    <label className={labelClasses}>Docker Image</label>
                                                    <input type="text" value={selectedTarget.dockerImage || ''} onChange={(e) => updateTarget({ dockerImage: e.target.value })} placeholder={systemDefaults?.defaultDockerImage || "ces-sim:latest"} className={`${inputClasses} font-mono`} />
                                                    <p className="mt-2 text-[11px] text-[var(--ink3)] leading-relaxed">CES checks the daemon cache and pulls this image automatically when it is absent.</p>
                                                </div>
                                                <div>
                                                    <label className={labelClasses}>Image Digest (Recommended)</label>
                                                    <input type="text" value={selectedTarget.containerDigest || ''} onChange={(e) => updateTarget({ containerDigest: e.target.value })} placeholder="sha256:..." className={`${inputClasses} font-mono`} />
                                                    <p className="mt-2 text-[11px] text-[var(--ink3)] leading-relaxed">A complete digest pins the exact release and is recorded in provenance.</p>
                                                </div>
                                                <div className="flex flex-col">
                                                    <label className={labelClasses}>Runtime Privilege</label>
                                                    <div className="flex-1 flex items-center gap-6">
                                                        <label className="flex items-center gap-2 cursor-pointer group">
                                                            <input
                                                                type="checkbox"
                                                                checked={selectedTarget.useSudo ?? (selectedTarget.mode === 'remote')}
                                                                onChange={(e) => updateTarget({ useSudo: e.target.checked })}
                                                                className="range-input w-4 h-4 rounded border-[var(--line)]"
                                                            />
                                                            <span className="text-[12px] text-[var(--ink2)] group-hover:text-[var(--ink)] transition-all font-medium">Use passwordless sudo for Docker</span>
                                                        </label>
                                                    </div>
                                                    <p className="mt-2 text-[11px] text-[var(--ink3)] leading-relaxed">
                                                        Password prompts are disabled. Use rootless Docker, docker-group access, passwordless sudo for Docker only, Apptainer, or a constrained SSH runner account.
                                                    </p>
                                                </div>
                                            </div>
                                        ) : (
                                            <div className="space-y-6">
                                                <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                                                    <div>
                                                        <label className={labelClasses}>Immutable Container Source</label>
                                                        <input type="text" value={selectedTarget.containerImage || ''} onChange={(e) => updateTarget({ containerImage: e.target.value })} placeholder="docker://ghcr.io/org/ces-sim@sha256:..." className={`${inputClasses} font-mono`} />
                                                        <p className="mt-2 text-[11px] text-[var(--ink3)] leading-relaxed">CES materializes this source once into the shared target cache. Use a digest-pinned docker:// source or an oras:// SIF.</p>
                                                    </div>
                                                    <div>
                                                        <label className={labelClasses}>Expected SIF SHA-256 (Required for Publication)</label>
                                                        <input type="text" value={selectedTarget.apptainerSifSha256 || ''} onChange={(e) => updateTarget({ apptainerSifSha256: e.target.value })} placeholder="sha256:..." className={`${inputClasses} font-mono`} />
                                                    </div>
                                                    <div>
                                                        <label className={labelClasses}>Pre-staged SIF (Fallback)</label>
                                                        <input type="text" value={selectedTarget.apptainerSifPath || ''} onChange={(e) => updateTarget({ apptainerSifPath: e.target.value })} placeholder="/scratch/project/.../existing.sif" className={`${inputClasses} font-mono`} />
                                                        <p className="mt-2 text-[11px] text-[var(--ink3)] leading-relaxed">Used only when no container source is set. New deployments should use the automatic shared cache.</p>
                                                    </div>
                                                    <div>
                                                        <label className={labelClasses}>Shared Runtime Artifact Cache</label>
                                                        <input type="text" value={selectedTarget.runtimeArtifactCacheDir || ''} onChange={(e) => updateTarget({ runtimeArtifactCacheDir: e.target.value })} placeholder="/scratch/project/.../.ces/runtime-artifacts" className={`${inputClasses} font-mono`} />
                                                    </div>
                                                    <div>
                                                        <label className={labelClasses}>Apptainer Command</label>
                                                        <input type="text" value={selectedTarget.apptainerExecutable || ''} onChange={(e) => updateTarget({ apptainerExecutable: e.target.value })} placeholder="apptainer" className={`${inputClasses} font-mono`} />
                                                    </div>
                                                    <div>
                                                        <label className={labelClasses}>Registry Auth File (Optional)</label>
                                                        <input type="text" value={selectedTarget.apptainerAuthfile || ''} onChange={(e) => updateTarget({ apptainerAuthfile: e.target.value })} placeholder="/scratch/project/.../.secrets/apptainer-auth.json" className={`${inputClasses} font-mono`} />
                                                        <p className="mt-2 text-[11px] text-[var(--ink3)] leading-relaxed">Credentials stay on the target and are never written into a CES job script.</p>
                                                    </div>
                                                    <div className="flex items-end">
                                                        <label className="flex items-center gap-2 cursor-pointer group pb-2">
                                                            <input
                                                                type="checkbox"
                                                                checked={selectedTarget.detachRemoteDispatch ?? true}
                                                                onChange={(e) => updateTarget({ detachRemoteDispatch: e.target.checked })}
                                                                className="range-input w-4 h-4 rounded border-[var(--line)]"
                                                            />
                                                            <span className="text-[12px] text-[var(--ink2)] group-hover:text-[var(--ink)] transition-all font-medium">Release worker after sbatch</span>
                                                        </label>
                                                    </div>
                                                    <div>
                                                        <label className={labelClasses}>Apptainer Cache Dir</label>
                                                        <input type="text" value={selectedTarget.apptainerCacheDir || ''} onChange={(e) => updateTarget({ apptainerCacheDir: e.target.value })} placeholder="/scratch/project/ces/.apptainer-cache" className={`${inputClasses} font-mono`} />
                                                    </div>
                                                    <div>
                                                        <label className={labelClasses}>Apptainer Tmp Dir</label>
                                                        <input type="text" value={selectedTarget.apptainerTmpDir || ''} onChange={(e) => updateTarget({ apptainerTmpDir: e.target.value })} placeholder="/scratch/project/ces/.apptainer-tmp" className={`${inputClasses} font-mono`} />
                                                    </div>
                                                    <div className="flex items-end">
                                                        <label className="flex items-center gap-2 cursor-pointer group pb-2">
                                                            <input
                                                                type="checkbox"
                                                                checked={selectedTarget.runtimeArtifactAllowMutable ?? false}
                                                                onChange={(e) => updateTarget({ runtimeArtifactAllowMutable: e.target.checked })}
                                                                className="range-input w-4 h-4 rounded border-[var(--line)]"
                                                            />
                                                            <span className="text-[12px] text-[var(--ink2)] group-hover:text-[var(--ink)] transition-all font-medium">Allow mutable source for development</span>
                                                        </label>
                                                    </div>
                                                </div>
                                            </div>
                                        ))}
                                    </div>
                                </div>
                                {selectedEnvironment === 'hpc-slurm' && (
                                    <div className="premium-card">
                                        <div className="text-sm font-semibold text-[var(--ink)] mb-6 flex items-center gap-2">
                                            <Terminal className="section-heading-icon" />
                                            Slurm Scheduler
                                        </div>

                                        <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                                            <div>
                                                <label className={labelClasses}>Account</label>
                                                <input type="text" value={selectedTarget.slurmAccount || ''} onChange={(e) => updateTarget({ slurmAccount: e.target.value })} placeholder="project_0000000" className={inputClasses} />
                                            </div>
                                            <div>
                                                <label className={labelClasses}>Partition</label>
                                                <input type="text" value={selectedTarget.slurmPartition || ''} onChange={(e) => updateTarget({ slurmPartition: e.target.value })} placeholder="gpu" className={inputClasses} />
                                            </div>
                                            <div>
                                                <label className={labelClasses}>GPU / GRES</label>
                                                <input type="text" value={selectedTarget.slurmGresGpu ?? ''} onChange={(e) => updateTarget({ slurmGresGpu: e.target.value })} placeholder="v100:1 or empty for CPU" className={inputClasses} />
                                            </div>
                                            <div className="md:col-span-2">
                                                <label className={labelClasses}>Slurm Workdir</label>
                                                <input type="text" value={selectedTarget.slurmWorkdir || ''} onChange={(e) => updateTarget({ slurmWorkdir: e.target.value })} placeholder="Defaults to remote root directory" className={`${inputClasses} font-mono`} />
                                            </div>
                                            <div className="flex items-end">
                                                <label className="flex items-center gap-2 cursor-pointer group pb-2">
                                                    <input
                                                        type="checkbox"
                                                        checked={selectedTarget.slurmUseLocalScratch ?? true}
                                                        onChange={(e) => updateTarget({ slurmUseLocalScratch: e.target.checked })}
                                                        className="range-input w-4 h-4 rounded border-[var(--line)]"
                                                    />
                                                    <span className="text-[12px] text-[var(--ink2)] group-hover:text-[var(--ink)] transition-all font-medium">Use node local scratch</span>
                                                </label>
                                            </div>
                                            <div>
                                                <label className={labelClasses}>Scratch environment</label>
                                                <select
                                                    value={selectedTarget.slurmScratchEnvironment || 'auto'}
                                                    onChange={(e) => updateTarget({ slurmScratchEnvironment: e.target.value as ComputeTarget['slurmScratchEnvironment'] })}
                                                    className={inputClasses}
                                                >
                                                    <option value="auto">Auto by host</option>
                                                    <option value="tmpdir">$TMPDIR (Roihu)</option>
                                                    <option value="local_scratch">$LOCAL_SCRATCH (legacy)</option>
                                                    <option value="shared">Shared storage only</option>
                                                </select>
                                            </div>
                                        </div>

                                        <div className="mt-8 pt-6 border-t border-[var(--line)]">
                                            <div className="flex items-center justify-between gap-4 mb-5">
                                                <div>
                                                    <div className="section-label">Scheduler Resources</div>
                                                    <p className="mt-1 text-[11px] text-[var(--ink3)]">Auto mode sizes CPU, memory, NVMe, and walltime from the submitted workload. Switch to manual for exact Slurm requests.</p>
                                                </div>
                                                <div className="field-panel flex p-1 gap-1 h-[36px] segmented-control min-w-[180px]">
                                                    {(['auto', 'manual'] as const).map(mode => (
                                                        <button
                                                            key={mode}
                                                            onClick={() => updateTarget({ slurmResourceMode: mode })}
                                                            className={`flex-1 flex items-center justify-center text-[10px] font-bold uppercase tracking-widest rounded transition-all segmented-item ${(selectedTarget.slurmResourceMode || 'auto') === mode ? 'active shadow-sm' : 'text-[#b0ada8] hover:text-[#6b6862]'}`}
                                                        >
                                                            {mode}
                                                        </button>
                                                    ))}
                                                </div>
                                            </div>

                                            {(selectedTarget.slurmResourceMode || 'auto') === 'auto' ? (
                                                <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                                                    <div className="field-panel p-3">
                                                        <div className="text-[10px] text-[var(--ink3)] font-bold uppercase tracking-widest">CPU</div>
                                                        <div className="text-sm font-mono text-[var(--ink)] mt-1">{slurmAutoPreview.cpus}</div>
                                                    </div>
                                                    <div className="field-panel p-3">
                                                        <div className="text-[10px] text-[var(--ink3)] font-bold uppercase tracking-widest">Memory</div>
                                                        <div className="text-sm font-mono text-[var(--ink)] mt-1">{Math.round(slurmAutoPreview.memMb / 1024)} GB</div>
                                                    </div>
                                                    <div className="field-panel p-3">
                                                        <div className="text-[10px] text-[var(--ink3)] font-bold uppercase tracking-widest">NVMe</div>
                                                        <div className="text-sm font-mono text-[var(--ink)] mt-1">{slurmAutoPreview.nvmeGb} GB</div>
                                                    </div>
                                                    <div className="field-panel p-3">
                                                        <div className="text-[10px] text-[var(--ink3)] font-bold uppercase tracking-widest">Walltime</div>
                                                        <div className="text-sm font-mono text-[var(--ink)] mt-1">{slurmAutoPreview.time}</div>
                                                    </div>
                                                </div>
                                            ) : (
                                                <div className="grid grid-cols-1 md:grid-cols-4 gap-6">
                                                    <div>
                                                        <label className={labelClasses}>CPUs</label>
                                                        <input type="number" value={selectedTarget.slurmCpus || 1} onChange={(e) => updateTarget({ slurmCpus: parseInt(e.target.value) || 1 })} className={inputClasses} />
                                                    </div>
                                                    <div>
                                                        <label className={labelClasses}>Memory MB</label>
                                                        <input type="number" value={selectedTarget.slurmMemMb || 8192} onChange={(e) => updateTarget({ slurmMemMb: parseInt(e.target.value) || 8192 })} className={inputClasses} />
                                                    </div>
                                                    <div>
                                                        <label className={labelClasses}>NVMe GB</label>
                                                        <input type="number" value={selectedTarget.slurmNvmeGb || 0} onChange={(e) => updateTarget({ slurmNvmeGb: parseInt(e.target.value) || 0 })} className={inputClasses} />
                                                    </div>
                                                    <div>
                                                        <label className={labelClasses}>Walltime</label>
                                                        <input type="text" value={selectedTarget.slurmTime || '08:00:00'} onChange={(e) => updateTarget({ slurmTime: e.target.value })} className={`${inputClasses} font-mono`} />
                                                    </div>
                                                </div>
                                            )}
                                        </div>
                                    </div>
                                )}
                                </>
                            )}

                            {selectedCheck && (
                                <div className={`premium-card border-l-4 ${selectedCheck.reachable ? 'border-l-[var(--accent)]' : 'border-l-red-500'}`}>
                                    <div className="flex items-center justify-between mb-4">
                                        <div className="flex items-center gap-3">
                                            <div className={`text-xs font-bold uppercase tracking-widest ${selectedCheck.reachable ? 'text-[var(--accent)]' : 'text-red-500'}`}>
                                                {selectedCheck.reachable ? 'Online & Ready' : 'System Offline'}
                                            </div>
                                            {selectedCheck.message && <div className="text-[11px] text-[#b0ada8] italic truncate max-w-sm">{selectedCheck.message}</div>}
                                        </div>
                                    </div>

                                    {selectedCheck.specs && selectedCheck.reachable && (
                                        <div className="grid grid-cols-2 lg:grid-cols-4 gap-6 pt-2">
                                            <div className="space-y-1">
                                                <div className="text-[10px] text-[#b0ada8] font-bold uppercase tracking-widest">Hostname</div>
                                                <div className="text-xs font-mono text-[var(--ink)]">{selectedCheck.specs.hostname || '--'}</div>
                                            </div>
                                            <div className="space-y-1">
                                                <div className="text-[10px] text-[#b0ada8] font-bold uppercase tracking-widest">Processing</div>
                                                <div className="text-xs text-[var(--ink)]">{selectedCheck.specs.cpu_cores ?? '--'} Physical Cores</div>
                                            </div>
                                            <div className="space-y-1">
                                                <div className="text-[10px] text-[#b0ada8] font-bold uppercase tracking-widest">Memory</div>
                                                <div className="text-xs text-[var(--ink)]">{selectedCheck.specs.memory_bytes ? `${(selectedCheck.specs.memory_bytes / (1024 ** 3)).toFixed(1)} GB Available` : '--'}</div>
                                            </div>
                                            <div className="space-y-1">
                                                <div className="text-[10px] text-[#b0ada8] font-bold uppercase tracking-widest">Environment</div>
                                                <div className="text-[10px] font-mono text-[var(--accent)]">
                                                    {selectedCheck.specs.remote_scheduler === 'slurm'
                                                        ? `Slurm ${selectedCheck.specs.slurm_sbatch && selectedCheck.specs.slurm_sbatch !== 'not-installed' ? 'ready' : 'missing'}`
                                                        : (selectedCheck.specs.docker?.split(' ')[1] || 'Ready')}
                                                </div>
                                                {selectedCheck.specs.remote_scheduler === 'slurm' && (
                                                    <div className="text-[10px] text-[var(--ink3)] font-mono truncate">
                                                        {selectedCheck.specs.apptainer || 'Apptainer unknown'}
                                                    </div>
                                                )}
                                                {selectedTarget.mode === 'remote' && selectedCheck.specs.image_found && (
                                                    <div className="text-[10px] text-[var(--ink3)]">
                                                        Runtime cache: {selectedCheck.specs.image_found === 'yes' ? 'cached' : selectedCheck.specs.image_found === 'no' ? 'will materialize on first run' : 'resolved at submission'}
                                                    </div>
                                                )}
                                            </div>
                                        </div>
                                    )}
                                </div>
                            )}
                        </>
                    )}
                </div>
            </div>
        </div>
    );
}
