import { useEffect, useState, type FormEvent } from 'react';
import { Save } from 'lucide-react';
import { portalApi } from '../../lib/api';
import type { BrandRecord } from '../../types/api';
import { EmptyState, ErrorBanner, LoadingSkeleton } from '../ui/StatePanels';
import { StatusBadge } from '../ui/StatusBadge';

interface EntitySetupTabProps {
  brand: BrandRecord | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  onBrandUpdated: (brand: BrandRecord) => void;
  onOpenNewBrand: () => void;
}

function splitLines(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean);
}

export function EntitySetupTab({
  brand,
  loading,
  error,
  onRetry,
  onBrandUpdated,
  onOpenNewBrand,
}: EntitySetupTabProps) {
  const [brandName, setBrandName] = useState('');
  const [domain, setDomain] = useState('');
  const [region, setRegion] = useState<'US' | 'VN'>('US');
  const [language, setLanguage] = useState<'en-US' | 'vi-VN'>('en-US');
  const [legalEntity, setLegalEntity] = useState('');
  const [jurisdiction, setJurisdiction] = useState('');
  const [contactEmail, setContactEmail] = useState('');
  const [aboutUrl, setAboutUrl] = useState('');
  const [contactUrl, setContactUrl] = useState('');
  const [authorName, setAuthorName] = useState('');
  const [authorRole, setAuthorRole] = useState('');
  const [authorBioUrl, setAuthorBioUrl] = useState('');
  const [orgSameAs, setOrgSameAs] = useState('');
  const [authorSameAs, setAuthorSameAs] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveNotice, setSaveNotice] = useState<string | null>(null);

  useEffect(() => {
    if (!brand) return;
    const kit = brand.brand_kit;
    const ep = kit.entity_profile;
    setBrandName(kit.brand_name);
    setDomain(kit.domain);
    setRegion(kit.target_region === 'VN' ? 'VN' : 'US');
    setLanguage(kit.primary_language === 'vi-VN' ? 'vi-VN' : 'en-US');
    setLegalEntity(ep.legal_entity);
    setJurisdiction(ep.jurisdiction);
    setContactEmail(ep.contact_email);
    setAboutUrl(ep.about_url);
    setContactUrl(ep.contact_url);
    setAuthorName(ep.default_author.name);
    setAuthorRole(ep.default_author.role);
    setAuthorBioUrl(ep.default_author.bio_url);
    setOrgSameAs(ep.organization_same_as.join('\n'));
    setAuthorSameAs(ep.default_author.same_as.join('\n'));
    setSaveError(null);
    setSaveNotice(null);
  }, [brand]);

  if (loading) return <LoadingSkeleton label="Loading brand entity profile..." />;
  if (error) return <ErrorBanner message={error} onRetry={onRetry} />;
  if (!brand) {
    return (
      <EmptyState
        title="No brands configured"
        description="Onboard your first brand to scaffold brand-kit.json, brand-voice.md, and verified-facts.md."
        action={
          <button
            type="button"
            onClick={onOpenNewBrand}
            className="rounded-md bg-stone-900 px-4 py-2 text-xs font-semibold text-white hover:bg-stone-800"
          >
            + Onboard Brand
          </button>
        }
      />
    );
  }

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setSaveError(null);
    setSaveNotice(null);
    try {
      const res = await portalApi.initOrUpdateBrand({
        brand_slug: brand.brand_slug,
        brand_name: brandName.trim(),
        domain: domain.trim(),
        region,
        primary_language: language,
        entity_profile: {
          legal_entity: legalEntity.trim(),
          jurisdiction: jurisdiction.trim(),
          contact_email: contactEmail.trim(),
          about_url: aboutUrl.trim(),
          contact_url: contactUrl.trim(),
          organization_same_as: splitLines(orgSameAs),
          default_author: {
            name: authorName.trim(),
            role: authorRole.trim(),
            bio_url: authorBioUrl.trim(),
            same_as: splitLines(authorSameAs),
          },
        },
      });
      onBrandUpdated(res.brand);
      setSaveNotice(`Saved ${res.brand.brand_kit.knowledge_dir}/brand-kit.json`);
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : 'Failed to save entity profile.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      <section className="rounded-lg border border-stone-200 bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-stone-900">Entity &amp; E-E-A-T Readiness</h2>
            <p className="text-xs text-stone-600">
              File: <code className="rounded bg-stone-100 px-1.5 py-0.5">{brand.brand_kit.knowledge_dir}/brand-kit.json</code>
            </p>
          </div>
          {brand.entity_gaps.length === 0 ? (
            <StatusBadge tone="pass" label="0 Entity Gaps" />
          ) : (
            <StatusBadge tone="warn" label={`${brand.entity_gaps.length} Entity Gap(s)`} />
          )}
        </div>

        {brand.entity_gaps.length > 0 ? (
          <ul className="mt-3 space-y-1.5 rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">
            {brand.entity_gaps.map((gap) => (
              <li key={gap} className="font-mono">
                {gap}
              </li>
            ))}
          </ul>
        ) : null}
      </section>

      <form onSubmit={handleSubmit} className="space-y-6 rounded-lg border border-stone-200 bg-white p-5">
        {saveError ? <ErrorBanner title="Failed to update brand-kit.json" message={saveError} /> : null}
        {saveNotice ? (
          <div role="status" className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-900">
            {saveNotice}
          </div>
        ) : null}

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div>
            <label htmlFor="entity-brand-name" className="block text-xs font-semibold text-stone-700">
              Brand Name
            </label>
            <input
              id="entity-brand-name"
              required
              value={brandName}
              onChange={(e) => setBrandName(e.target.value)}
              className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 text-sm focus:border-stone-900 focus:outline-none"
            />
          </div>
          <div>
            <label htmlFor="entity-domain" className="block text-xs font-semibold text-stone-700">
              Primary Domain
            </label>
            <input
              id="entity-domain"
              required
              value={domain}
              onChange={(e) => setDomain(e.target.value)}
              className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 font-mono text-sm focus:border-stone-900 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="entity-region" className="block text-xs font-semibold text-stone-700">
              Target Region
            </label>
            <select
              id="entity-region"
              value={region}
              onChange={(e) => setRegion(e.target.value as 'US' | 'VN')}
              className="mt-1 w-full rounded-md border border-stone-300 bg-white px-3 py-2 text-sm focus:border-stone-900 focus:outline-none"
            >
              <option value="US">US (USD)</option>
              <option value="VN">VN (VND)</option>
            </select>
          </div>
          <div>
            <label htmlFor="entity-language" className="block text-xs font-semibold text-stone-700">
              Primary Language
            </label>
            <select
              id="entity-language"
              value={language}
              onChange={(e) => setLanguage(e.target.value as 'en-US' | 'vi-VN')}
              className="mt-1 w-full rounded-md border border-stone-300 bg-white px-3 py-2 text-sm focus:border-stone-900 focus:outline-none"
            >
              <option value="en-US">en-US</option>
              <option value="vi-VN">vi-VN</option>
            </select>
          </div>

          <div>
            <label htmlFor="entity-legal" className="block text-xs font-semibold text-stone-700">
              Legal Entity
            </label>
            <input
              id="entity-legal"
              value={legalEntity}
              onChange={(e) => setLegalEntity(e.target.value)}
              className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 text-sm focus:border-stone-900 focus:outline-none"
            />
          </div>
          <div>
            <label htmlFor="entity-jurisdiction" className="block text-xs font-semibold text-stone-700">
              Jurisdiction
            </label>
            <input
              id="entity-jurisdiction"
              value={jurisdiction}
              onChange={(e) => setJurisdiction(e.target.value)}
              className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 text-sm focus:border-stone-900 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="entity-email" className="block text-xs font-semibold text-stone-700">
              Branded Contact Email
            </label>
            <input
              id="entity-email"
              value={contactEmail}
              onChange={(e) => setContactEmail(e.target.value)}
              className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 font-mono text-sm focus:border-stone-900 focus:outline-none"
            />
          </div>
          <div>
            <label htmlFor="entity-about-url" className="block text-xs font-semibold text-stone-700">
              About URL
            </label>
            <input
              id="entity-about-url"
              value={aboutUrl}
              onChange={(e) => setAboutUrl(e.target.value)}
              className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 font-mono text-sm focus:border-stone-900 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="entity-contact-url" className="block text-xs font-semibold text-stone-700">
              Contact URL
            </label>
            <input
              id="entity-contact-url"
              value={contactUrl}
              onChange={(e) => setContactUrl(e.target.value)}
              className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 font-mono text-sm focus:border-stone-900 focus:outline-none"
            />
          </div>
          <div>
            <label htmlFor="entity-author-name" className="block text-xs font-semibold text-stone-700">
              Default Author Name
            </label>
            <input
              id="entity-author-name"
              value={authorName}
              onChange={(e) => setAuthorName(e.target.value)}
              className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 text-sm focus:border-stone-900 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="entity-author-role" className="block text-xs font-semibold text-stone-700">
              Default Author Role
            </label>
            <input
              id="entity-author-role"
              value={authorRole}
              onChange={(e) => setAuthorRole(e.target.value)}
              className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 text-sm focus:border-stone-900 focus:outline-none"
            />
          </div>
          <div>
            <label htmlFor="entity-author-bio" className="block text-xs font-semibold text-stone-700">
              Author Bio URL
            </label>
            <input
              id="entity-author-bio"
              value={authorBioUrl}
              onChange={(e) => setAuthorBioUrl(e.target.value)}
              className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 font-mono text-sm focus:border-stone-900 focus:outline-none"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div>
            <label htmlFor="entity-org-sameas" className="block text-xs font-semibold text-stone-700">
              Organization <code>sameAs</code> Links (one URL per line)
            </label>
            <textarea
              id="entity-org-sameas"
              rows={3}
              placeholder="https://www.linkedin.com/company/..."
              value={orgSameAs}
              onChange={(e) => setOrgSameAs(e.target.value)}
              className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 font-mono text-xs focus:border-stone-900 focus:outline-none"
            />
          </div>
          <div>
            <label htmlFor="entity-author-sameas" className="block text-xs font-semibold text-stone-700">
              Author <code>sameAs</code> Links (one URL per line)
            </label>
            <textarea
              id="entity-author-sameas"
              rows={3}
              placeholder="https://www.linkedin.com/in/..."
              value={authorSameAs}
              onChange={(e) => setAuthorSameAs(e.target.value)}
              className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 font-mono text-xs focus:border-stone-900 focus:outline-none"
            />
          </div>
        </div>

        <div className="flex justify-end border-t border-stone-100 pt-4">
          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-2 rounded-md bg-stone-900 px-4 py-2 text-xs font-semibold text-white hover:bg-stone-800 disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" aria-hidden="true" />
            {saving ? 'Saving to brand-kit.json...' : 'Save Entity Profile'}
          </button>
        </div>
      </form>
    </div>
  );
}
