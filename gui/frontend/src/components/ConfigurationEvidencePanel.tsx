import { useState } from 'react';
import { Check, CheckCircle2, Clipboard, FileWarning, Loader2, RefreshCw } from 'lucide-react';

import type { EvidenceState } from '../scenario/submission';

interface ConfigurationEvidencePanelProps {
  state: EvidenceState;
  onVerify: () => Promise<unknown>;
}

const ConfigurationEvidencePanel = ({ state, onVerify }: ConfigurationEvidencePanelProps) => {
  const [copied, setCopied] = useState(false);

  const copyHash = async () => {
    if (state.status !== 'valid') return;
    await navigator.clipboard.writeText(state.evidence.configSha256);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  };

  return (
    <section className="rail-section" aria-labelledby="configuration-evidence-heading">
      <div className="flex items-center justify-between gap-2 mb-3">
        <h2 id="configuration-evidence-heading" className="rail-heading">Configuration check</h2>
        <button
          type="button"
          onClick={() => void onVerify().catch(() => undefined)}
          disabled={state.status === 'checking'}
          className="evidence-verify-button"
        >
          {state.status === 'checking'
            ? <Loader2 className="w-3 h-3 animate-spin" aria-hidden="true" />
            : <RefreshCw className="w-3 h-3" aria-hidden="true" />}
          {state.status === 'checking' ? 'Checking' : 'Verify'}
        </button>
      </div>

      {state.status === 'valid' ? (
        <div className="evidence-card evidence-card-valid" role="status">
          <div className="flex items-center gap-2 font-semibold text-[13px]">
            <CheckCircle2 className="w-4 h-4" aria-hidden="true" />
            Resolved configuration valid
          </div>
          <dl className="evidence-grid">
            <div>
              <dt>Schema</dt>
              <dd>{state.evidence.schemaVersion}</dd>
            </div>
            <div>
              <dt>Topology</dt>
              <dd>{state.evidence.nodeCount} nodes · {state.evidence.linkCount} links</dd>
            </div>
          </dl>
          <div className="mt-2">
            <div className="text-[11px] uppercase tracking-wider text-[var(--ink4)]">SHA-256</div>
            <div className="flex items-center gap-1.5 mt-1">
              <code className="evidence-hash" title={state.evidence.configSha256}>
                {state.evidence.configSha256.slice(0, 16)}…
              </code>
              <button
                type="button"
                onClick={() => void copyHash()}
                className="icon-button-compact"
                aria-label="Copy resolved configuration SHA-256"
              >
                {copied
                  ? <Check className="w-3 h-3" aria-hidden="true" />
                  : <Clipboard className="w-3 h-3" aria-hidden="true" />}
              </button>
            </div>
          </div>
        </div>
      ) : state.status === 'invalid' ? (
        <div className="evidence-card evidence-card-invalid" role="alert">
          <div className="flex items-start gap-2">
            <FileWarning className="w-4 h-4 mt-0.5 shrink-0" aria-hidden="true" />
            <div>
              <div className="font-semibold text-[13px]">Configuration invalid</div>
              <p className="text-[12px] mt-1 leading-relaxed">{state.message}</p>
            </div>
          </div>
        </div>
      ) : (
        <div className="evidence-card" role="status" aria-live="polite">
          <div className="flex items-start gap-2">
            {state.status === 'checking'
              ? <Loader2 className="w-4 h-4 mt-0.5 animate-spin shrink-0" aria-hidden="true" />
              : <FileWarning className="w-4 h-4 mt-0.5 shrink-0" aria-hidden="true" />}
            <p className="text-[13px] leading-snug m-0">
              {state.status === 'checking'
                ? 'Resolving the Java-facing configuration and topology.'
                : 'Not verified since the last change. Verification also runs before submission.'}
            </p>
          </div>
        </div>
      )}
    </section>
  );
};

export default ConfigurationEvidencePanel;
