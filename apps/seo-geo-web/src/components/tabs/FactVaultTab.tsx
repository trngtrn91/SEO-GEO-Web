import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Check, Sparkles } from 'lucide-react';
import { portalApi } from '../../lib/api';
import type { CandidateFact, FactsResponse } from '../../types/api';
import { EmptyState, ErrorBanner, LoadingSkeleton } from '../ui/StatePanels';
import { StatusBadge } from '../ui/StatusBadge';

export function FactVaultTab({ brandSlug }: { brandSlug: string }) {
  const [data, setData] = useState<FactsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [rawNotes, setRawNotes] = useState('');
  const [noteFilename, setNoteFilename] = useState('');
  const [extracting, setExtracting] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  const [edits, setEdits] = useState<Record<string, { source: string; date: string }>>({});
  const [promotingId, setPromotingId] = useState<string | null>(null);

  const loadFacts = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await portalApi.getFacts(brandSlug);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load verified facts.');
    } finally {
      setLoading(false);
    }
  }, [brandSlug]);

  useEffect(() => {
    void loadFacts();
    setActionError(null);
    setActionNotice(null);
  }, [loadFacts]);

  const handleExtract = async (e: FormEvent) => {
    e.preventDefault();
    setExtracting(true);
    setActionError(null);
    setActionNotice(null);
    try {
      const res = await portalApi.extractFacts(brandSlug, {
        raw_notes: rawNotes.trim() || undefined,
        filename: noteFilename.trim() || undefined,
      });
      setData(res.state);
      setRawNotes('');
      setActionNotice(
        `Extracted ${res.total} candidate(s): ${res.sourced} sourced, ${res.needs_confirmation} flagged [Needs confirmation].`,
      );
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Extraction failed.');
    } finally {
      setExtracting(false);
    }
  };

  const handlePromote = async (cand: CandidateFact) => {
    const edited = edits[cand.fact_id];
    const source = (edited?.source ?? cand.source).trim();
    const verifiedDate = (edited?.date ?? cand.verified_date).trim();

    setPromotingId(cand.fact_id);
    setActionError(null);
    setActionNotice(null);
    try {
      const res = await portalApi.promoteFact(brandSlug, {
        fact_id: cand.fact_id,
        category_key: cand.category_key,
        claim: cand.claim,
        source,
        verified_date: verifiedDate,
        freshness_days: cand.freshness_days || 30,
      });
      setData(res.state);
      setActionNotice(`Promoted ${cand.fact_id} to verified-facts.md.`);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Promotion rejected.');
    } finally {
      setPromotingId(null);
    }
  };

  if (loading) return <LoadingSkeleton label="Loading verified fact vault..." />;
  if (error) return <ErrorBanner message={error} onRetry={() => void loadFacts()} />;
  if (!data) return null;

  return (
    <div className="space-y-6">
      {actionError ? <ErrorBanner title="Fact vault gate blocked" message={actionError} /> : null}
      {actionNotice ? (
        <div role="status" className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-900">
          {actionNotice}
        </div>
      ) : null}

      <section className="rounded-lg border border-stone-200 bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-stone-900">
              Active Verified Facts ({data.active_facts.length})
            </h2>
            <p className="text-xs text-stone-600">
              Ledger: <code className="rounded bg-stone-100 px-1.5 py-0.5">{data.verified_facts_path}</code>
            </p>
          </div>
          <StatusBadge
            tone={data.active_facts.length > 0 ? 'pass' : 'fail'}
            label={data.active_facts.length > 0 ? 'Grounding Ready' : '0 Active Facts (Fail-Closed)'}
          />
        </div>

        {data.active_facts.length === 0 ? (
          <div className="mt-4">
            <EmptyState
              title="No active verified facts yet"
              description="Extract candidate facts from raw founder notes below and promote sourced rows with YYYY-MM-DD dates."
            />
          </div>
        ) : (
          <div className="mt-4 overflow-x-auto rounded-md border border-stone-200">
            <table className="min-w-full divide-y divide-stone-200 text-left text-xs">
              <thead className="bg-stone-50 text-stone-700">
                <tr>
                  <th className="px-3 py-2 font-semibold">Fact ID</th>
                  <th className="px-3 py-2 font-semibold">Category / Key</th>
                  <th className="px-3 py-2 font-semibold">Verified Claim</th>
                  <th className="px-3 py-2 font-semibold">Source</th>
                  <th className="px-3 py-2 font-semibold">Verified Date</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100 bg-white">
                {data.active_facts.map((fact) => (
                  <tr key={fact.fact_id}>
                    <td className="px-3 py-2 align-top font-mono font-semibold text-stone-900">
                      {fact.fact_id}
                    </td>
                    <td className="px-3 py-2 align-top font-medium text-stone-800">{fact.category_key}</td>
                    <td className="max-w-md px-3 py-2 align-top text-stone-700">{fact.claim}</td>
                    <td className="max-w-xs break-all px-3 py-2 align-top font-mono text-stone-600">
                      {fact.source}
                    </td>
                    <td className="px-3 py-2 align-top whitespace-nowrap">
                      <span className="font-mono text-stone-800">{fact.verified_date}</span>
                      {fact.is_stale ? (
                        <span className="ml-1.5 text-[11px] font-semibold text-amber-700">(Stale)</span>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="rounded-lg border border-stone-200 bg-white p-5">
        <h3 className="text-sm font-semibold text-stone-900">Extract Candidate Facts (Raw Founder Notes)</h3>
        <p className="mt-0.5 text-xs text-stone-600">
          Paste notes with <code>Source: https://...</code> and <code>Verified Date: YYYY-MM-DD</code>, or leave blank to scan existing{' '}
          <span className="font-mono">{data.raw_files.length}</span> file(s) in <code>memory/raw/{brandSlug}/</code>.
        </p>

        <form onSubmit={handleExtract} className="mt-3 space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="sm:col-span-2">
              <label htmlFor="raw-notes-input" className="sr-only">
                Raw founder notes
              </label>
              <textarea
                id="raw-notes-input"
                rows={4}
                placeholder={'## Pricing Notes\nSource: https://example.com/pricing\nVerified Date: 2026-12-13\n- Starter Plan: $49/month for 2,000 credits.'}
                value={rawNotes}
                onChange={(e) => setRawNotes(e.target.value)}
                className="w-full rounded-md border border-stone-300 px-3 py-2 font-mono text-xs focus:border-stone-900 focus:outline-none"
              />
            </div>
            <div className="flex flex-col justify-between gap-2">
              <div>
                <label htmlFor="raw-note-filename" className="block text-xs font-semibold text-stone-700">
                  Optional Note Filename
                </label>
                <input
                  id="raw-note-filename"
                  placeholder="pricing-notes.md"
                  value={noteFilename}
                  onChange={(e) => setNoteFilename(e.target.value)}
                  className="mt-1 w-full rounded-md border border-stone-300 px-2.5 py-1.5 font-mono text-xs focus:border-stone-900 focus:outline-none"
                />
              </div>
              <button
                type="submit"
                disabled={extracting}
                className="inline-flex items-center justify-center gap-1.5 rounded-md bg-stone-900 px-3 py-2 text-xs font-semibold text-white hover:bg-stone-800 disabled:opacity-50"
              >
                <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                {extracting ? 'Extracting...' : 'Extract Candidate Facts'}
              </button>
            </div>
          </div>
        </form>

        {data.candidates.length > 0 ? (
          <div className="mt-5 space-y-3">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-stone-600">
              Staged Candidates ({data.candidates.length})
            </h4>
            {data.candidates.map((cand) => {
              const edited = edits[cand.fact_id] ?? {
                source: cand.source,
                date: cand.verified_date,
              };
              return (
                <div
                  key={cand.fact_id}
                  className="space-y-2 rounded-md border border-stone-200 bg-stone-50 p-3 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="font-mono font-bold text-stone-900">{cand.fact_id}</span>
                      <span className="text-stone-700">{cand.category_key}</span>
                    </div>
                    <StatusBadge
                      tone={cand.needs_confirmation ? 'warn' : 'pass'}
                      label={cand.needs_confirmation ? 'Needs Confirmation' : 'Sourced'}
                    />
                  </div>
                  <p className="text-sm text-stone-900">{cand.claim}</p>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-12">
                    <input
                      aria-label={`Source for ${cand.fact_id}`}
                      value={edited.source}
                      onChange={(e) =>
                        setEdits((prev) => ({
                          ...prev,
                          [cand.fact_id]: { ...edited, source: e.target.value },
                        }))
                      }
                      className="rounded border border-stone-300 bg-white px-2 py-1.5 font-mono text-xs sm:col-span-6"
                    />
                    <input
                      aria-label={`Verified Date for ${cand.fact_id}`}
                      placeholder="YYYY-MM-DD"
                      value={edited.date}
                      onChange={(e) =>
                        setEdits((prev) => ({
                          ...prev,
                          [cand.fact_id]: { ...edited, date: e.target.value },
                        }))
                      }
                      className="rounded border border-stone-300 bg-white px-2 py-1.5 font-mono text-xs sm:col-span-3"
                    />
                    <button
                      type="button"
                      disabled={promotingId === cand.fact_id}
                      onClick={() => void handlePromote(cand)}
                      className="inline-flex items-center justify-center gap-1 rounded bg-emerald-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-50 sm:col-span-3"
                    >
                      <Check className="h-3.5 w-3.5" aria-hidden="true" />
                      {promotingId === cand.fact_id ? 'Promoting...' : 'Verify & Promote'}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        ) : null}
      </section>
    </div>
  );
}
