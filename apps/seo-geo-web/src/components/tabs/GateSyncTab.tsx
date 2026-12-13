import { useCallback, useEffect, useState } from 'react';
import { Lock } from 'lucide-react';
import { portalApi } from '../../lib/api';
import type { GateResponse } from '../../types/api';
import { EmptyState, ErrorBanner, LoadingSkeleton } from '../ui/StatePanels';
import { StatusBadge } from '../ui/StatusBadge';

export function GateSyncTab({ brandSlug }: { brandSlug: string }) {
  const [data, setData] = useState<GateResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [bucketFilter, setBucketFilter] = useState<string>('ALL');

  const loadGate = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await portalApi.getGate(brandSlug);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load approval gate & dry-run sync.');
    } finally {
      setLoading(false);
    }
  }, [brandSlug]);

  useEffect(() => {
    void loadGate();
  }, [loadGate]);

  if (loading) return <LoadingSkeleton label="Loading approval gate and WordPress dry-run preview..." />;
  if (error) return <ErrorBanner message={error} onRetry={() => void loadGate()} />;
  if (!data) return null;

  const { approval, wp_sync_dry_run: dryRun } = data;
  const filteredOps = dryRun.sample_operations.filter(
    (op) => bucketFilter === 'ALL' || op.bucket === bucketFilter,
  );

  return (
    <div className="space-y-6">
      <div
        role="note"
        className="flex items-center gap-2.5 rounded-lg border border-stone-300 bg-stone-100 px-4 py-3 text-xs font-medium text-stone-800"
      >
        <Lock className="h-4 w-4 shrink-0 text-stone-700" aria-hidden="true" />
        <span>
          <strong>STRICT READ-ONLY / DRY-RUN MODE:</strong> Local portal never runs{' '}
          <code>wp_sync.py --execute</code> or sends live CMS/SMTP mutations.
        </span>
      </div>

      <section className="space-y-4 rounded-lg border border-stone-200 bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-stone-900">Approval Gate (`approvals/pending.md`)</h2>
            <p className="font-mono text-xs text-stone-600">
              Approval ID: {approval.approval_id ?? 'None'}
            </p>
          </div>
          <StatusBadge
            tone={
              approval.status === 'APPROVED'
                ? 'pass'
                : approval.status === 'MISSING'
                  ? 'fail'
                  : 'warn'
            }
            label={`Status: ${approval.status}`}
          />
        </div>

        {!approval.exists ? (
          <EmptyState
            title="No approvals/pending.md found"
            description="Create approvals/pending.md before gating a release or external WordPress sync."
          />
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {Object.entries(approval.sections).map(([heading, body]) => (
              <div key={heading} className="rounded-md border border-stone-200 bg-stone-50 p-3">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-stone-700">
                  {heading}
                </h3>
                <pre className="mt-1.5 max-h-48 overflow-auto whitespace-pre-wrap font-mono text-xs text-stone-800">
                  {body}
                </pre>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="space-y-4 rounded-lg border border-stone-200 bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-stone-900">
              WordPress Sync Dry-Run Preview (`wp_sync.py --dry-run`)
            </h2>
            <p className="text-xs text-stone-600">
              Manifest: <code className="rounded bg-stone-100 px-1.5 py-0.5">{dryRun.manifest_path}</code> · Env:{' '}
              <span className="font-mono">{dryRun.wp_env_status}</span>
            </p>
          </div>
          <StatusBadge
            tone={dryRun.available ? 'info' : 'neutral'}
            label={`${dryRun.total_ops} Queued Ops (Dry-Run)`}
          />
        </div>

        {!dryRun.available ? (
          <EmptyState
            title="No dry-run payloads for this brand"
            description={dryRun.reason ?? 'Generate a purge manifest in Site Audit first.'}
          />
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2">
              {['ALL', ...Object.keys(dryRun.counts_by_bucket)].map((b) => (
                <button
                  key={b}
                  type="button"
                  onClick={() => setBucketFilter(b)}
                  className={`rounded-md border px-2.5 py-1 text-xs font-semibold ${
                    bucketFilter === b
                      ? 'border-stone-900 bg-stone-900 text-white'
                      : 'border-stone-300 bg-white text-stone-700 hover:bg-stone-100'
                  }`}
                >
                  {b === 'ALL' ? `ALL (${dryRun.total_ops})` : `${b} (${dryRun.counts_by_bucket[b]})`}
                </button>
              ))}
            </div>

            <div className="space-y-3">
              {filteredOps.slice(0, 12).map((op, idx) => (
                <div key={`${op.op_type}-${op.slug}-${idx}`} className="rounded-md border border-stone-200 bg-stone-50 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <span className="font-mono font-semibold text-stone-900">
                      {op.method} {op.endpoint}
                    </span>
                    <StatusBadge tone="neutral" label={`${op.bucket} · ${op.op_type}`} />
                  </div>
                  <pre className="mt-2 overflow-x-auto rounded border border-stone-200 bg-white p-2 font-mono text-[11px] text-stone-800">
                    {JSON.stringify(op.payload, null, 2)}
                  </pre>
                </div>
              ))}
            </div>
          </>
        )}
      </section>
    </div>
  );
}
