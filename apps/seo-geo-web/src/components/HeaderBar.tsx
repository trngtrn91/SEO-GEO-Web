import {
  Database,
  FileText,
  Lock,
  Plus,
  SearchCheck,
  ShieldCheck,
} from 'lucide-react';
import type { BrandRecord, TabId } from '../types/api';
import { StatusBadge } from './ui/StatusBadge';

export const TABS: Array<{ id: TabId; label: string; shortLabel: string; icon: typeof ShieldCheck }> = [
  { id: 'entity', label: 'Entity & Trust Setup', shortLabel: 'Entity Setup', icon: ShieldCheck },
  { id: 'audit', label: 'Site & E-E-A-T Audit', shortLabel: 'Site Audit', icon: SearchCheck },
  { id: 'facts', label: 'Grounded Fact Vault', shortLabel: 'Fact Vault', icon: Database },
  { id: 'studio', label: 'SEO + GEO Content Studio', shortLabel: 'Content Studio', icon: FileText },
  { id: 'gate', label: 'Gate & Sync Preview', shortLabel: 'Gate & Sync', icon: Lock },
];

interface HeaderBarProps {
  brands: BrandRecord[];
  selectedBrand: string;
  activeTab: TabId;
  apiOnline: boolean | null;
  onSelectBrand: (slug: string) => void;
  onSelectTab: (tab: TabId) => void;
  onOpenNewBrand: () => void;
}

export function HeaderBar({
  brands,
  selectedBrand,
  activeTab,
  apiOnline,
  onSelectBrand,
  onSelectTab,
  onOpenNewBrand,
}: HeaderBarProps) {
  return (
    <header className="sticky top-0 z-30 border-b border-stone-200 bg-white">
      <div className="mx-auto max-w-7xl px-4 sm:px-6">
        <div className="flex flex-col gap-3 py-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-base font-bold tracking-tight text-stone-900 sm:text-lg">
              AIOS SEO &amp; GEO Local Portal
            </h1>
            {apiOnline === true ? (
              <StatusBadge tone="pass" label="127.0.0.1:8000 Local" />
            ) : apiOnline === false ? (
              <StatusBadge tone="fail" label="Local API Offline" />
            ) : (
              <StatusBadge tone="neutral" label="Connecting..." />
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="brand-switcher" className="text-xs font-medium text-stone-600">
              Brand
            </label>
            <select
              id="brand-switcher"
              value={selectedBrand}
              onChange={(e) => onSelectBrand(e.target.value)}
              disabled={brands.length === 0}
              className="rounded-md border border-stone-300 bg-white px-2.5 py-1.5 text-sm font-medium text-stone-900 focus:border-stone-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-900"
            >
              {brands.length === 0 ? (
                <option value="">No brands</option>
              ) : (
                brands.map((b) => (
                  <option key={b.brand_slug} value={b.brand_slug}>
                    {b.brand_kit.brand_name} ({b.brand_slug})
                  </option>
                ))
              )}
            </select>

            <button
              type="button"
              onClick={onOpenNewBrand}
              className="inline-flex items-center gap-1.5 rounded-md bg-stone-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-stone-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-900 focus-visible:ring-offset-1"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              New Brand
            </button>
          </div>
        </div>

        <nav aria-label="Portal sections" className="-mb-px flex gap-1 overflow-x-auto">
          <div role="tablist" aria-label="SEO and GEO views" className="flex gap-1">
            {TABS.map((tab) => {
              const Icon = tab.icon;
              const isActive = tab.id === activeTab;
              return (
                <button
                  key={tab.id}
                  id={`tab-${tab.id}`}
                  role="tab"
                  type="button"
                  aria-selected={isActive}
                  aria-controls={`panel-${tab.id}`}
                  onClick={() => onSelectTab(tab.id)}
                  className={`inline-flex shrink-0 items-center gap-2 border-b-2 px-3 py-2.5 text-sm font-medium whitespace-nowrap transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-900 ${
                    isActive
                      ? 'border-stone-900 text-stone-900'
                      : 'border-transparent text-stone-600 hover:border-stone-300 hover:text-stone-900'
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span className="hidden md:inline">{tab.label}</span>
                  <span className="md:hidden">{tab.shortLabel}</span>
                </button>
              );
            })}
          </div>
        </nav>
      </div>
    </header>
  );
}
