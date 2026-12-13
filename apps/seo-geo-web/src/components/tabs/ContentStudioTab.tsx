import { useCallback, useEffect, useState } from 'react';
import { ExternalLink, Save, ShieldCheck } from 'lucide-react';
import { portalApi } from '../../lib/api';
import type { DraftSummary, GeoBriefResponse, VerifyDraftResult } from '../../types/api';
import { EmptyState, ErrorBanner, LoadingSkeleton } from '../ui/StatePanels';
import { StatusBadge } from '../ui/StatusBadge';
import { GeoBriefPanel } from './GeoBriefPanel';

export function ContentStudioTab({ brandSlug }: { brandSlug: string }) {
  const [brief, setBrief] = useState<GeoBriefResponse | null>(null);
  const [drafts, setDrafts] = useState<DraftSummary[]>([]);
  const [selectedFile, setSelectedFile] = useState('');
  const [newFilename, setNewFilename] = useState('');
  const [content, setContent] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [verifying, setVerifying] = useState(false);
  const [verifyResult, setVerifyResult] = useState<VerifyDraftResult | null>(null);
  const [saving, setSaving] = useState(false);
  const [rendering, setRendering] = useState(false);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  const runVerify = useCallback(
    async (draftText: string) => {
      setVerifying(true);
      try {
        const res = await portalApi.verifyDraft(brandSlug, { content: draftText });
        setVerifyResult(res);
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Verification request failed.');
      } finally {
        setVerifying(false);
      }
    },
    [brandSlug],
  );

  const loadDraftContent = useCallback(
    async (filename: string) => {
      if (!filename) {
        setContent('');
        setVerifyResult(null);
        return;
      }
      const res = await portalApi.getDraft(brandSlug, filename);
      setSelectedFile(res.filename);
      setContent(res.content);
      setPreviewUrl(null);
      await runVerify(res.content);
    },
    [brandSlug, runVerify],
  );

  const loadInitial = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [briefRes, draftsRes] = await Promise.all([
        portalApi.getGeoBrief(brandSlug),
        portalApi.listDrafts(brandSlug),
      ]);
      setBrief(briefRes);
      setDrafts(draftsRes.drafts);
      if (draftsRes.drafts.length > 0) {
        const preferred =
          draftsRes.drafts.find((d) => d.filename.includes('smartlead')) ?? draftsRes.drafts[0];
        await loadDraftContent(preferred.filename);
      } else {
        setSelectedFile('');
        setContent('');
        setVerifyResult(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load Content Studio.');
    } finally {
      setLoading(false);
    }
  }, [brandSlug, loadDraftContent]);

  useEffect(() => {
    void loadInitial();
  }, [loadInitial]);

  useEffect(() => {
    if (!selectedFile || loading) return;
    const timer = window.setTimeout(() => {
      void runVerify(content);
    }, 450);
    return () => window.clearTimeout(timer);
  }, [content, selectedFile, loading, runVerify]);

  const handleSave = async () => {
    if (!selectedFile) return;
    setSaving(true);
    setActionError(null);
    setActionNotice(null);
    try {
      const res = await portalApi.saveDraft(brandSlug, selectedFile, content);
      setActionNotice(`Saved ${res.path} (${res.size_bytes} bytes).`);
      const list = await portalApi.listDrafts(brandSlug);
      setDrafts(list.drafts);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to save draft.');
    } finally {
      setSaving(false);
    }
  };

  const handlePreview = async () => {
    if (!selectedFile) return;
    setRendering(true);
    setActionError(null);
    try {
      const res = await portalApi.renderPreview(brandSlug, selectedFile, content);
      setPreviewUrl(res.preview_url);
      window.open(res.preview_url, '_blank', 'noopener,noreferrer');
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to render local HTML preview.');
    } finally {
      setRendering(false);
    }
  };

  const handleCreateDraft = () => {
    const raw = newFilename.trim().toLowerCase().replace(/[^a-z0-9-]+/g, '-').replace(/^-|-$/g, '');
    if (!raw) return;
    const fname = raw.endsWith('.md') ? raw : `${raw}.md`;
    setSelectedFile(fname);
    setContent(`# ${raw}\n\n- **Author:** [Founder / Editorial Lead — Name Pending]\n`);
    setNewFilename('');
    setPreviewUrl(null);
  };

  if (loading) return <LoadingSkeleton label="Loading GEO studio and drafts..." />;
  if (error) return <ErrorBanner message={error} onRetry={() => void loadInitial()} />;

  const renderStatusPill = () => {
    if (verifying) return <StatusBadge tone="info" label="Verifying Grounding..." />;
    if (!verifyResult) return <StatusBadge tone="neutral" label="Not Verified" />;
    if (verifyResult.status === 'PASS') {
      return (
        <StatusBadge
          tone="pass"
          label={`PASS: 0 Ungrounded Claims (${verifyResult.claims_checked} checked)`}
        />
      );
    }
    if (verifyResult.status === 'BLOCKED') {
      const issues =
        verifyResult.ungrounded_claims.length +
        verifyResult.placeholders.length +
        verifyResult.contradictions.length;
      const firstVal = verifyResult.ungrounded_claims[0]?.raw;
      return (
        <StatusBadge
          tone="fail"
          label={
            firstVal
              ? `BLOCKED: Ungrounded claim (${firstVal}) · ${issues} issue(s)`
              : `BLOCKED: ${issues} grounding issue(s)`
          }
        />
      );
    }
    return <StatusBadge tone="warn" label={`ERROR: ${verifyResult.error ?? 'Fail-closed'}`} />;
  };

  return (
    <div className="space-y-6">
      <GeoBriefPanel brandSlug={brandSlug} brief={brief} onBriefUpdated={setBrief} />

      <section className="space-y-4 rounded-lg border border-stone-200 bg-white p-5">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="draft-select" className="text-xs font-semibold text-stone-700">
              Draft
            </label>
            <select
              id="draft-select"
              value={selectedFile}
              onChange={(e) => void loadDraftContent(e.target.value)}
              className="rounded-md border border-stone-300 bg-white px-2.5 py-1.5 font-mono text-xs text-stone-900"
            >
              {drafts.map((d) => (
                <option key={d.filename} value={d.filename}>
                  {d.filename}
                </option>
              ))}
              {selectedFile && !drafts.some((d) => d.filename === selectedFile) ? (
                <option value={selectedFile}>{selectedFile} (unsaved)</option>
              ) : null}
            </select>
            {renderStatusPill()}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={!selectedFile || verifying}
              onClick={() => void runVerify(content)}
              className="inline-flex items-center gap-1.5 rounded-md border border-stone-300 px-3 py-1.5 text-xs font-semibold text-stone-800 hover:bg-stone-100 disabled:opacity-50"
            >
              <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
              Verify Now
            </button>
            <button
              type="button"
              disabled={!selectedFile || saving}
              onClick={() => void handleSave()}
              className="inline-flex items-center gap-1.5 rounded-md border border-stone-300 px-3 py-1.5 text-xs font-semibold text-stone-800 hover:bg-stone-100 disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" aria-hidden="true" />
              {saving ? 'Saving...' : 'Save Draft'}
            </button>
            <button
              type="button"
              disabled={!selectedFile || rendering}
              onClick={() => void handlePreview()}
              className="inline-flex items-center gap-1.5 rounded-md bg-stone-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-stone-800 disabled:opacity-50"
            >
              <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
              {rendering ? 'Rendering...' : 'Open Local HTML Preview'}
            </button>
          </div>
        </div>

        {actionError ? <ErrorBanner message={actionError} /> : null}
        {actionNotice ? (
          <div role="status" className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
            {actionNotice}
          </div>
        ) : null}
        {previewUrl ? (
          <div className="rounded-md border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-950">
            Local HTML Preview ready:{' '}
            <a href={previewUrl} target="_blank" rel="noopener noreferrer" className="font-mono font-semibold underline">
              {previewUrl}
            </a>
          </div>
        ) : null}

        {!selectedFile ? (
          <EmptyState
            title="No drafts found in tasks/drafts/"
            description="Create a new Markdown draft below to start grounding claims against verified-facts.md."
            action={
              <div className="flex gap-2">
                <input
                  aria-label="New draft slug"
                  placeholder="new-guide.md"
                  value={newFilename}
                  onChange={(e) => setNewFilename(e.target.value)}
                  className="rounded-md border border-stone-300 px-3 py-1.5 font-mono text-xs"
                />
                <button
                  type="button"
                  onClick={handleCreateDraft}
                  className="rounded-md bg-stone-900 px-3 py-1.5 text-xs font-semibold text-white"
                >
                  Create Draft
                </button>
              </div>
            }
          />
        ) : (
          <>
            <label htmlFor="draft-markdown-editor" className="sr-only">
              Draft Markdown Editor
            </label>
            <textarea
              id="draft-markdown-editor"
              rows={16}
              value={content}
              onChange={(e) => setContent(e.target.value)}
              className="w-full rounded-md border border-stone-300 bg-stone-50 p-3 font-mono text-xs leading-relaxed text-stone-900 focus:border-stone-900 focus:bg-white focus:outline-none"
            />

            {verifyResult && verifyResult.status !== 'PASS' ? (
              <div className="space-y-2 rounded-md border border-rose-200 bg-rose-50 p-3 text-xs text-rose-950">
                <p className="font-semibold">
                  Fail-Closed Verifier Diagnostics ({verifyResult.status})
                </p>
                {verifyResult.error ? <p className="font-mono">{verifyResult.error}</p> : null}
                {verifyResult.ungrounded_claims.map((item, idx) => (
                  <p key={`ug-${idx}`} className="font-mono">
                    Line {item.line} [{item.kind}] ungrounded: {item.raw} — {item.snippet}
                  </p>
                ))}
                {verifyResult.placeholders.map((item, idx) => (
                  <p key={`ph-${idx}`} className="font-mono">
                    Line {item.line} placeholder: {item.match} — {item.snippet}
                  </p>
                ))}
                {verifyResult.contradictions.map((item, idx) => (
                  <p key={`ct-${idx}`} className="font-mono">
                    Contradiction: {JSON.stringify(item)}
                  </p>
                ))}
              </div>
            ) : null}
          </>
        )}
      </section>
    </div>
  );
}
