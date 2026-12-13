import { useCallback, useEffect, useMemo, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { portalApi } from '../../lib/api';
import type { AuditResponse, PurgeBucket } from '../../types/api';
import { EmptyState, ErrorBanner, LoadingSkeleton } from '../ui/StatePanels';
import { StatusBadge } from '../ui/StatusBadge';

const BUCKETS: Array<{ id: PurgeBucket; label: string; tone: 'pass' | 'info' | 'warn' | 'fail' }> = [
  { id: 'KEEP_AND_REBUILD', label: 'KEEP_AND_REBUILD', tone: 'pass' },
  { id: 'REDIRECT_301', label: 'REDIRECT_301', tone: 'info' },
  { id: 'NOINDEX_PRUNE', label: 'NOINDEX_PRUNE', tone: 'warn' },
  { id: 'TRUST_FIX', label: 'TRUST_FIX', tone: 'fail' },
];

export function SiteAuditTab({ brandSlug }: { brandSlug: string }) {
  const [data, setData] = useState<AuditResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [bucketFilter, setBucketFilter] = useState<PurgeBucket | 'ALL'>('ALL');
  const [search, setSearch] = useState('');

  const loadAudit = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await portalApi.getAudit(brandSlug);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load site audit.');
    } finally {
      setLoading(false);
    }
  }, [brandSlug]);

  useEffect(() => {
    void loadAudit();
  }, [loadAudit]);

  const handleRunFreshAudit = async () => {
    setRunning(true);
    setError(null);
    try {
      const res = await portalApi.runFreshAudit(brandSlug);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Fresh audit failed.');
    } finally {
      setRunning(false);
    }
  };

  const filteredUrls = useMemo(() => {
    const urls = data?.purge_manifest?.urls ?? [];
    const q = search.trim().toLowerCase();
    return urls.filter((item) => {
      if (bucketFilter !== 'ALL' && item.bucket !== bucketFilter) return false;
      if (!q) return true;
      return (
        item.url.toLowerCase().includes(q) ||
        item.cluster.toLowerCase().includes(q) ||
        (item.target_url ?? '').toLowerCase().includes(q)
      );
    });
  }, [data, bucketFilter, search]);

  if (loading) return <LoadingSkeleton label="Loading site audit and purge plan..." />;
  if (error && !data) return <ErrorBanner message={error} onRetry={() => void loadAudit()} />;
  if (!data || (!data.has_audit && !data.has_purge_manifest)) {
    return (
      <EmptyState
        title={`No site audit yet for ${brandSlug}`}
        description="Run a read-only audit to evaluate the 6-point Domain Entity Trust Scorecard and classify sitemap URLs."
        action={
          <button
            type="button"
            disabled={running}
            onClick={() => void handleRunFreshAudit()}
            className="inline-flex items-center gap-2 rounded-md bg-stone-900 px-4 py-2 text-xs font-semibold text-white hover:bg-stone-800 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${running ? 'animate-spin' : ''}`} aria-hidden="true" />
            {running ? 'Running Fresh Audit...' : 'Run Fresh Audit'}
          </button>
        }
      />
    );
  }

  const audit = data.audit;
  const manifest = data.purge_manifest;

  return (
    <div className="space-y-6">
      {error ? <ErrorBanner message={error} onRetry={() => void loadAudit()} /> : null}

      <section className="flex flex-col gap-3 rounded-lg border border-stone-200 bg-white p-5 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-base font-semibold text-stone-900">Site &amp; E-E-A-T Audit — {data.domain}</h2>
          <p className="mt-0.5 text-xs text-stone-600">
            Generated: <span className="font-mono">{audit?.generated_at ?? '—'}</span> · URLs:{' '}
            <span className="font-mono">{audit?.metrics.total_urls ?? manifest?.total_urls ?? 0}</span> · Clusters:{' '}
            <span className="font-mono">{audit?.metrics.cluster_count ?? 0}</span> · Glossary:{' '}
            <span className="font-mono">{audit?.metrics.glossary_count ?? 0}</span>
          </p>
        </div>
        <button
          type="button"
          disabled={running}
          onClick={() => void handleRunFreshAudit()}
          className="inline-flex shrink-0 items-center gap-2 rounded-md bg-stone-900 px-4 py-2 text-xs font-semibold text-white hover:bg-stone-800 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${running ? 'animate-spin' : ''}`} aria-hidden="true" />
          {running ? 'Running Fresh Audit...' : 'Run Fresh Audit'}
        </button>
      </section>

      {audit ? (
        <section className="rounded-lg border border-stone-200 bg-white p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-stone-900">Domain Entity &amp; Trust Scorecard</h3>
            <StatusBadge
              tone={audit.entity_trust_score.passed === audit.entity_trust_score.total ? 'pass' : 'warn'}
              label={`${audit.entity_trust_score.passed}/${audit.entity_trust_score.total} (${audit.entity_trust_score.percent}%)`}
            />
          </div>

          <div className="mt-4 divide-y divide-stone-100 border-t border-stone-100">
            {audit.entity_trust_checks.map((chk) => (
              <div key={chk.check} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <p className="text-sm font-medium text-stone-900">{chk.check}</p>
                  <p className="text-xs text-stone-600">{chk.detail}</p>
                </div>
                <StatusBadge tone={chk.status === 'PASS' ? 'pass' : 'fail'} label={chk.status} />
              </div>
            ))}
          </div>
        </section>
      ) : null}

      {data.purge_error ? (
        <ErrorBanner title="Purge plan unavailable for this domain" message={data.purge_error} />
      ) : null}

      {manifest ? (
        <section className="space-y-4 rounded-lg border border-stone-200 bg-white p-5">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <h3 className="text-sm font-semibold text-stone-900">
              URL Purge Breakdown ({manifest.total_urls} URLs)
            </h3>
            <div className="flex items-center gap-2">
              <input
                type="search"
                aria-label="Filter URLs"
                placeholder="Search URL or cluster..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="w-full rounded-md border border-stone-300 px-3 py-1.5 text-xs focus:border-stone-900 focus:outline-none sm:w-64"
              />
              {bucketFilter !== 'ALL' ? (
                <button
                  type="button"
                  onClick={() => setBucketFilter('ALL')}
                  className="rounded-md border border-stone-300 px-2.5 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-100"
                >
                  All
                </button>
              ) : null}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {BUCKETS.map((b) => {
              const selected = bucketFilter === b.id;
              return (
                <button
                  key={b.id}
                  type="button"
                  onClick={() => setBucketFilter(selected ? 'ALL' : b.id)}
                  className={`flex flex-col items-start gap-2 rounded-lg border p-3 text-left transition ${
                    selected
                      ? 'border-stone-900 bg-stone-50 ring-1 ring-stone-900'
                      : 'border-stone-200 bg-white hover:border-stone-300'
                  }`}
                >
                  <StatusBadge tone={b.tone} label={b.label} />
                  <span className="font-mono text-2xl font-bold text-stone-900">
                    {manifest.counts_by_bucket[b.id] ?? 0}
                  </span>
                </button>
              );
            })}
          </div>

          <div className="overflow-x-auto rounded-md border border-stone-200">
            <table className="min-w-full divide-y divide-stone-200 text-left text-xs">
              <thead className="bg-stone-50 text-stone-700">
                <tr>
                  <th className="px-3 py-2 font-semibold">Bucket</th>
                  <th className="px-3 py-2 font-semibold">URL</th>
                  <th className="px-3 py-2 font-semibold">Cluster</th>
                  <th className="px-3 py-2 font-semibold">301 Target / Fixes</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100 bg-white">
                {filteredUrls.slice(0, 100).map((item) => {
                  const tone = BUCKETS.find((b) => b.id === item.bucket)?.tone ?? 'neutral';
                  return (
                    <tr key={item.url}>
                      <td className="px-3 py-2 align-top">
                        <StatusBadge tone={tone} label={item.bucket} />
                      </td>
                      <td className="max-w-xs break-all px-3 py-2 align-top font-mono text-stone-900">
                        {item.url}
                      </td>
                      <td className="px-3 py-2 align-top font-mono text-stone-700">{item.cluster}</td>
                      <td className="max-w-xs break-all px-3 py-2 align-top font-mono text-stone-600">
                        {item.target_url ?? (item.trust_fixes.length ? item.trust_fixes.join(', ') : '—')}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {filteredUrls.length > 100 ? (
            <p className="text-xs text-stone-500">
              Showing first 100 of {filteredUrls.length} matching URLs. Use search or bucket cards to narrow.
            </p>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
