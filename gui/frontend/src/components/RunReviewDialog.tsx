import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  Copy,
  Download,
  Loader2,
  Play,
  ShieldCheck,
  X,
} from 'lucide-react';

import type { RunReview } from '../scenario/review';

interface RunReviewDialogProps {
  review: RunReview;
  isSubmitting: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}

export default function RunReviewDialog({
  review,
  isSubmitting,
  onCancel,
  onConfirm,
}: RunReviewDialogProps) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const cancelButtonRef = useRef<HTMLButtonElement>(null);
  const [copied, setCopied] = useState(false);
  const resolvedJson = useMemo(
    () => `${JSON.stringify(review.resolvedConfig, null, 2)}\n`,
    [review.resolvedConfig],
  );

  useEffect(() => {
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    cancelButtonRef.current?.focus();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !isSubmitting) {
        event.preventDefault();
        onCancel();
        return;
      }
      if (event.key !== 'Tab' || !dialogRef.current) return;
      const focusable = Array.from(dialogRef.current.querySelectorAll<HTMLElement>(
        'button:not([disabled]), details summary, [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
      ));
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [isSubmitting, onCancel]);

  const copyResolvedConfig = async () => {
    await navigator.clipboard.writeText(resolvedJson);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  };

  const downloadResolvedConfig = () => {
    const blob = new Blob([resolvedJson], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `${String(review.payload.experiment_name || 'ces-experiment')}-resolved.json`
      .replace(/[^A-Za-z0-9._-]+/g, '-');
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/65 p-3 md:p-6">
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="run-review-title"
        aria-describedby="run-review-description"
        className="flex max-h-[94vh] w-full max-w-[1120px] flex-col overflow-hidden rounded-xl border border-[var(--line-strong)] bg-[var(--surface)] shadow-2xl"
      >
        <header className="flex shrink-0 items-start justify-between gap-5 border-b border-[var(--line)] px-5 py-4 md:px-6">
          <div className="flex min-w-0 items-start gap-3">
            <div className="mt-0.5 rounded-lg border border-[var(--accent-line)] bg-[var(--accent-soft)] p-2 text-[var(--accent-strong)]">
              <ShieldCheck className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <div className="section-label mb-1">Verified pre-run review</div>
              <h2 id="run-review-title" className="text-lg font-semibold text-[var(--ink)] md:text-xl">
                Review {review.targetMode === 'remote' ? 'remote submission' : 'local experiment'}
              </h2>
              <p id="run-review-description" className="mt-1 max-w-3xl text-xs leading-5 text-[var(--ink3)]">
                CES will queue the frozen payload summarized below. The worker must reproduce the displayed configuration SHA-256 before starting the simulator.
              </p>
            </div>
          </div>
          <button
            type="button"
            aria-label="Close experiment review"
            disabled={isSubmitting}
            onClick={onCancel}
            className="rounded-md border border-[var(--line)] p-2 text-[var(--ink3)] transition-colors hover:bg-[var(--surface2)] hover:text-[var(--ink)] disabled:opacity-40"
          >
            <X className="h-4 w-4" />
          </button>
        </header>

        <div className="overflow-y-auto px-5 py-4 md:px-6 md:py-5">
          <div className="mb-4 grid gap-3 rounded-lg border border-[var(--accent-line)] bg-[var(--accent-soft)] p-4 md:grid-cols-[1fr_auto] md:items-center">
            <div className="min-w-0">
              <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-[var(--ink3)]">Verified configuration</div>
              <code className="mt-1 block break-all text-xs font-semibold text-[var(--accent-strong)]">
                {review.evidence.configSha256}
              </code>
              <div className="mt-1 text-[10px] text-[var(--ink3)]">
                Schema {review.evidence.schemaVersion} · {review.evidence.nodeCount} nodes · {review.evidence.linkCount} links · {review.evidence.canonicalization}
              </div>
            </div>
            <div className="flex gap-2">
              <button type="button" onClick={copyResolvedConfig} className="choice-button flex items-center gap-1.5 px-3 py-2 text-xs">
                {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                {copied ? 'Copied' : 'Copy JSON'}
              </button>
              <button type="button" onClick={downloadResolvedConfig} className="choice-button flex items-center gap-1.5 px-3 py-2 text-xs">
                <Download className="h-3.5 w-3.5" />
                Download
              </button>
            </div>
          </div>

          {review.warnings.length > 0 && (
            <section aria-labelledby="run-review-warnings" className="mb-4 rounded-lg border border-[color-mix(in_srgb,var(--warning)_40%,transparent)] bg-[var(--warning-bg)] p-4">
              <div className="flex items-center gap-2 text-[var(--warning-ink)]">
                <AlertTriangle className="h-4 w-4" />
                <h3 id="run-review-warnings" className="text-xs font-semibold uppercase tracking-[0.1em]">
                  Review {review.warnings.length} reproducibility warning{review.warnings.length === 1 ? '' : 's'}
                </h3>
              </div>
              <ul className="mt-2 space-y-1.5 pl-6 text-xs leading-5 text-[var(--ink2)]">
                {review.warnings.map(warning => <li key={warning.id} className="list-disc">{warning.message}</li>)}
              </ul>
            </section>
          )}

          <div className="grid gap-4 lg:grid-cols-2">
            {review.sections.map(section => (
              <section key={section.id} aria-labelledby={`review-${section.id}`} className="rounded-lg border border-[var(--line)] bg-[var(--surface2)] p-4">
                <h3 id={`review-${section.id}`} className="mb-3 text-xs font-semibold uppercase tracking-[0.1em] text-[var(--ink2)]">
                  {section.title}
                </h3>
                <dl className="space-y-2.5">
                  {section.items.map(item => (
                    <div key={item.label} className="grid gap-1 border-b border-[var(--line)] pb-2 last:border-0 last:pb-0 sm:grid-cols-[145px_1fr]">
                      <dt className="text-[10px] font-medium uppercase tracking-wide text-[var(--ink3)]">{item.label}</dt>
                      <dd className={`text-xs leading-5 text-[var(--ink)] ${item.mono ? 'break-all font-mono' : 'break-words'}`}>{item.value}</dd>
                    </div>
                  ))}
                </dl>
              </section>
            ))}
          </div>

          <details className="mt-4 rounded-lg border border-[var(--line)] bg-[var(--surface2)]">
            <summary className="cursor-pointer px-4 py-3 text-xs font-semibold text-[var(--ink2)]">
              View full resolved Java configuration ({resolvedJson.length.toLocaleString()} bytes)
            </summary>
            <div className="border-t border-[var(--line)] p-3">
              <p className="mb-2 text-[10px] leading-4 text-[var(--ink3)]">
                This canonical simulator document contains no SSH keys, access tokens, or registry passwords.
              </p>
              <pre className="max-h-80 overflow-auto rounded-md bg-[var(--bg)] p-3 text-[10px] leading-4 text-[var(--ink2)]">{resolvedJson}</pre>
            </div>
          </details>
        </div>

        <footer className="flex shrink-0 flex-col-reverse gap-3 border-t border-[var(--line)] bg-[var(--surface)] px-5 py-4 sm:flex-row sm:items-center sm:justify-between md:px-6">
          <p className="text-[10px] leading-4 text-[var(--ink3)]">
            Cancel returns to configuration without queueing a run.
          </p>
          <div className="flex gap-2 sm:justify-end">
            <button
              ref={cancelButtonRef}
              type="button"
              disabled={isSubmitting}
              onClick={onCancel}
              className="choice-button min-w-24 px-4 py-2.5 text-xs disabled:opacity-40"
            >
              Edit configuration
            </button>
            <button
              type="button"
              disabled={isSubmitting}
              onClick={onConfirm}
              className="btn-level-1 flex min-w-44 items-center justify-center gap-2 rounded-lg px-4 py-2.5 text-xs font-semibold disabled:opacity-60"
            >
              {isSubmitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-3.5 w-3.5 fill-current" />}
              {isSubmitting ? 'Submitting exact configuration…' : review.confirmationLabel}
            </button>
          </div>
        </footer>
      </div>
    </div>
  );
}
