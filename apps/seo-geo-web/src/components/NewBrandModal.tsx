import { useState, type FormEvent } from 'react';
import { portalApi } from '../lib/api';
import { Modal } from './ui/Modal';
import { ErrorBanner } from './ui/StatePanels';

interface NewBrandModalProps {
  isOpen: boolean;
  onClose: () => void;
  onCreated: (slug: string) => void;
}

export function NewBrandModal({ isOpen, onClose, onCreated }: NewBrandModalProps) {
  const [brandSlug, setBrandSlug] = useState('');
  const [brandName, setBrandName] = useState('');
  const [domain, setDomain] = useState('');
  const [region, setRegion] = useState<'US' | 'VN'>('US');
  const [language, setLanguage] = useState<'en-US' | 'vi-VN'>('en-US');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleRegionChange = (nextRegion: 'US' | 'VN') => {
    setRegion(nextRegion);
    setLanguage(nextRegion === 'VN' ? 'vi-VN' : 'en-US');
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const res = await portalApi.initOrUpdateBrand({
        brand_slug: brandSlug.trim(),
        brand_name: brandName.trim() || undefined,
        domain: domain.trim(),
        region,
        primary_language: language,
      });
      setBrandSlug('');
      setBrandName('');
      setDomain('');
      onCreated(res.brand.brand_slug);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to initialize brand.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal isOpen={isOpen} title="Onboard New Brand (Local Workspace)" onClose={onClose}>
      <form onSubmit={handleSubmit} className="space-y-4">
        {error ? <ErrorBanner title="Brand initialization blocked" message={error} /> : null}

        <div>
          <label htmlFor="new-brand-slug" className="block text-xs font-semibold text-stone-700">
            Brand Slug (lowercase, digits, hyphens)
          </label>
          <input
            id="new-brand-slug"
            required
            pattern="[a-z0-9][a-z0-9-]*"
            placeholder="acme-saas"
            value={brandSlug}
            onChange={(e) => setBrandSlug(e.target.value)}
            className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 font-mono text-sm text-stone-900 focus:border-stone-900 focus:outline-none"
          />
        </div>

        <div>
          <label htmlFor="new-brand-name" className="block text-xs font-semibold text-stone-700">
            Brand Display Name
          </label>
          <input
            id="new-brand-name"
            placeholder="Acme SaaS"
            value={brandName}
            onChange={(e) => setBrandName(e.target.value)}
            className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 text-sm text-stone-900 focus:border-stone-900 focus:outline-none"
          />
        </div>

        <div>
          <label htmlFor="new-brand-domain" className="block text-xs font-semibold text-stone-700">
            Primary Domain URL
          </label>
          <input
            id="new-brand-domain"
            required
            placeholder="https://acmesaas.com"
            value={domain}
            onChange={(e) => setDomain(e.target.value)}
            className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2 font-mono text-sm text-stone-900 focus:border-stone-900 focus:outline-none"
          />
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label htmlFor="new-brand-region" className="block text-xs font-semibold text-stone-700">
              Target Region
            </label>
            <select
              id="new-brand-region"
              value={region}
              onChange={(e) => handleRegionChange(e.target.value as 'US' | 'VN')}
              className="mt-1 w-full rounded-md border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900 focus:border-stone-900 focus:outline-none"
            >
              <option value="US">US (USD)</option>
              <option value="VN">VN (VND)</option>
            </select>
          </div>
          <div>
            <label htmlFor="new-brand-lang" className="block text-xs font-semibold text-stone-700">
              Primary Language
            </label>
            <select
              id="new-brand-lang"
              value={language}
              onChange={(e) => setLanguage(e.target.value as 'en-US' | 'vi-VN')}
              className="mt-1 w-full rounded-md border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900 focus:border-stone-900 focus:outline-none"
            >
              <option value="en-US">en-US</option>
              <option value="vi-VN">vi-VN</option>
            </select>
          </div>
        </div>

        <div className="flex justify-end gap-2 pt-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-md border border-stone-300 px-3 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-100"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting}
            className="rounded-md bg-stone-900 px-4 py-2 text-xs font-semibold text-white hover:bg-stone-800 disabled:opacity-50"
          >
            {submitting ? 'Creating...' : 'Initialize Brand'}
          </button>
        </div>
      </form>
    </Modal>
  );
}
