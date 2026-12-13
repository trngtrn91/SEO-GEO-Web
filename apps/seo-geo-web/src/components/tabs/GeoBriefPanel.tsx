import { useState, type FormEvent } from 'react';
import { Compass } from 'lucide-react';
import { portalApi } from '../../lib/api';
import type { GeoBriefResponse } from '../../types/api';
import { ErrorBanner } from '../ui/StatePanels';
import { StatusBadge } from '../ui/StatusBadge';

interface GeoBriefPanelProps {
  brandSlug: string;
  brief: GeoBriefResponse | null;
  onBriefUpdated: (brief: GeoBriefResponse) => void;
}

export function GeoBriefPanel({ brandSlug, brief, onBriefUpdated }: GeoBriefPanelProps) {
  const [topic, setTopic] = useState('');
  const [canonicalSlug, setCanonicalSlug] = useState('');
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);

  const handleGenerate = async (e: FormEvent) => {
    e.preventDefault();
    if (!topic.trim()) return;
    setGenerating(true);
    setError(null);
    try {
      const res = await portalApi.generateGeoBrief(
        brandSlug,
        topic.trim(),
        canonicalSlug.trim() || undefined,
      );
      onBriefUpdated(res);
      setExpanded(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to generate GEO brief.');
    } finally {
      setGenerating(false);
    }
  };

  return (
    <section className="space-y-4 rounded-lg border border-stone-200 bg-white p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-stone-900">GEO &amp; SERP Brief Generator</h2>
          <p className="text-xs text-stone-600">
            Target brief: <code className="rounded bg-stone-100 px-1.5 py-0.5">{brief?.path ?? `tasks/geo-brief-${brandSlug}.md`}</code>
          </p>
        </div>
        {brief?.exists ? (
          <StatusBadge
            tone={brief.entity_gaps.length === 0 ? 'pass' : 'warn'}
            label={
              brief.entity_gaps.length === 0
                ? 'Entity Ready'
                : `${brief.entity_gaps.length} Entity Gap(s)`
            }
          />
        ) : null}
      </div>

      {error ? <ErrorBanner title="GEO brief generation failed" message={error} /> : null}

      <form onSubmit={handleGenerate} className="grid grid-cols-1 gap-3 sm:grid-cols-12">
        <div className="sm:col-span-6">
          <label htmlFor="geo-topic" className="block text-xs font-semibold text-stone-700">
            Buying-Intent Topic
          </label>
          <input
            id="geo-topic"
            required
            placeholder="Smartlead pricing and limits 2026"
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 text-sm focus:border-stone-900 focus:outline-none"
          />
        </div>
        <div className="sm:col-span-3">
          <label htmlFor="geo-canonical-slug" className="block text-xs font-semibold text-stone-700">
            Canonical Slug (optional)
          </label>
          <input
            id="geo-canonical-slug"
            placeholder="smartlead"
            value={canonicalSlug}
            onChange={(e) => setCanonicalSlug(e.target.value)}
            className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 font-mono text-sm focus:border-stone-900 focus:outline-none"
          />
        </div>
        <div className="flex items-end sm:col-span-3">
          <button
            type="submit"
            disabled={generating}
            className="inline-flex w-full items-center justify-center gap-2 rounded-md bg-stone-900 px-4 py-2 text-xs font-semibold text-white hover:bg-stone-800 disabled:opacity-50"
          >
            <Compass className="h-3.5 w-3.5" aria-hidden="true" />
            {generating ? 'Probing GEO...' : 'Generate GEO Brief'}
          </button>
        </div>
      </form>

      {brief?.exists ? (
        <div className="space-y-2 border-t border-stone-100 pt-3">
          <button
            type="button"
            onClick={() => setExpanded((prev) => !prev)}
            className="text-xs font-semibold text-stone-700 underline hover:text-stone-900"
          >
            {expanded ? 'Hide Brief & JSON-LD Skeleton' : 'Show Brief & JSON-LD Skeleton'}
          </button>
          {expanded ? (
            <pre className="max-h-72 overflow-auto rounded-md border border-stone-200 bg-stone-50 p-3 font-mono text-xs text-stone-800">
              {brief.markdown}
            </pre>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
