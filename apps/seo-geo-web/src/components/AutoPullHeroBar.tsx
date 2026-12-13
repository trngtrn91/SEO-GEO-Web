import { useEffect, useState, type FormEvent } from 'react';
import { CheckCircle2, Globe, Loader2 } from 'lucide-react';
import { portalApi } from '../lib/api';
import type { IngestUrlResponse } from '../types/api';
import { ErrorBanner } from './ui/StatePanels';
import { StatusBadge } from './ui/StatusBadge';

const PROGRESS_STEPS = [
  '1. Crawling Pages',
  '2. Extracting Entity & Facts',
  '3. Auditing E-E-A-T & Sitemap',
  '4. Generating GEO Brief',
];

interface AutoPullHeroBarProps {
  onIngested: (res: IngestUrlResponse) => void;
}

export function AutoPullHeroBar({ onIngested }: AutoPullHeroBarProps) {
  const [url, setUrl] = useState('');
  const [running, setRunning] = useState(false);
  const [activeStep, setActiveStep] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [lastResult, setLastResult] = useState<IngestUrlResponse['ingest'] | null>(null);

  useEffect(() => {
    if (!running) return;
    setActiveStep(0);
    const timers = [
      window.setTimeout(() => setActiveStep(1), 2200),
      window.setTimeout(() => setActiveStep(2), 5000),
      window.setTimeout(() => setActiveStep(3), 9000),
    ];
    return () => timers.forEach((t) => window.clearTimeout(t));
  }, [running]);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const trimmed = url.trim();
    if (!trimmed) return;
    setRunning(true);
    setError(null);
    setLastResult(null);
    try {
      const res = await portalApi.ingestUrl(trimmed);
      setActiveStep(PROGRESS_STEPS.length);
      setLastResult(res.ingest);
      onIngested(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Auto-pull ingest failed.');
    } finally {
      setRunning(false);
    }
  };

  return (
    <section
      aria-label="Auto-Pull Website"
      className="mb-6 rounded-xl border border-stone-200 bg-white p-4 shadow-xs sm:p-5"
    >
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Globe className="h-4 w-4 shrink-0 text-stone-700" aria-hidden="true" />
            <p className="text-xs font-medium text-stone-700 sm:text-sm">
              Paste any live website URL (e.g., <code>https://example.com</code>) to auto-pull entity profile, E-E-A-T audit, pricing facts, and GEO brief
            </p>
          </div>
          {lastResult ? (
            <StatusBadge tone="pass" label={`Loaded: ${lastResult.brand}`} />
          ) : null}
        </div>

        <form onSubmit={handleSubmit} className="flex flex-col gap-2 sm:flex-row">
          <label htmlFor="autopull-url-input" className="sr-only">
            Website URL to auto-pull
          </label>
          <input
            id="autopull-url-input"
            type="text"
            required
            placeholder="https://example.com"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            disabled={running}
            className="w-full flex-1 rounded-md border border-stone-300 bg-stone-50 px-3 py-2 font-mono text-sm text-stone-900 placeholder:text-stone-400 focus:border-stone-900 focus:bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-900 disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={running || !url.trim()}
            className="inline-flex shrink-0 items-center justify-center gap-2 rounded-md bg-stone-900 px-4 py-2 text-xs font-semibold text-white hover:bg-stone-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-900 focus-visible:ring-offset-1 disabled:opacity-50"
          >
            {running ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                Auto-Pulling Site...
              </>
            ) : (
              'Auto-Pull Site'
            )}
          </button>
        </form>

        {running || lastResult ? (
          <div
            role="status"
            aria-live="polite"
            className="grid grid-cols-1 gap-2 pt-1 sm:grid-cols-2 lg:grid-cols-4"
          >
            {PROGRESS_STEPS.map((label, idx) => {
              const isDone = lastResult !== null || idx < activeStep;
              const isCurrent = running && idx === activeStep;
              return (
                <div
                  key={label}
                  className={`flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-xs font-medium ${
                    isDone
                      ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                      : isCurrent
                        ? 'border-stone-900 bg-stone-100 text-stone-900'
                        : 'border-stone-200 bg-stone-50 text-stone-500'
                  }`}
                >
                  {isDone ? (
                    <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-700" aria-hidden="true" />
                  ) : isCurrent ? (
                    <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-stone-900" aria-hidden="true" />
                  ) : (
                    <span className="h-2 w-2 shrink-0 rounded-full bg-stone-300" aria-hidden="true" />
                  )}
                  <span className="truncate">{label}</span>
                </div>
              );
            })}
          </div>
        ) : null}

        {lastResult ? (
          <div className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-950">
            <span className="font-semibold">{lastResult.brand_name}</span> (
            <code className="font-mono">{lastResult.brand}</code>) · Entity fields found:{' '}
            <span className="font-mono">{lastResult.entity_fields_found.length}</span> · Verified facts:{' '}
            <span className="font-mono">{lastResult.facts_verified}</span> (pending:{' '}
            <span className="font-mono">{lastResult.facts_pending}</span>) · URLs discovered:{' '}
            <span className="font-mono">{lastResult.urls_discovered}</span> · Trust:{' '}
            <span className="font-mono">
              {lastResult.entity_trust_score.passed}/{lastResult.entity_trust_score.total}
            </span>
          </div>
        ) : null}

        {error ? <ErrorBanner title="Auto-Pull failed" message={error} /> : null}
      </div>
    </section>
  );
}
