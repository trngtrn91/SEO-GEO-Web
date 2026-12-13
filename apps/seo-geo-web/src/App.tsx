import { useCallback, useEffect, useState } from 'react';
import { portalApi } from './lib/api';
import type { BrandRecord, IngestUrlResponse, TabId } from './types/api';
import { AutoPullHeroBar } from './components/AutoPullHeroBar';
import { HeaderBar } from './components/HeaderBar';
import { NewBrandModal } from './components/NewBrandModal';
import { EntitySetupTab } from './components/tabs/EntitySetupTab';
import { SiteAuditTab } from './components/tabs/SiteAuditTab';
import { FactVaultTab } from './components/tabs/FactVaultTab';
import { ContentStudioTab } from './components/tabs/ContentStudioTab';
import { GateSyncTab } from './components/tabs/GateSyncTab';

export function App() {
  const [brands, setBrands] = useState<BrandRecord[]>([]);
  const [selectedBrand, setSelectedBrand] = useState<string>('growthhacksuite');
  const [activeTab, setActiveTab] = useState<TabId>('entity');
  const [apiOnline, setApiOnline] = useState<boolean | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [newBrandOpen, setNewBrandOpen] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  const loadBrands = useCallback(async (preferredSlug?: string) => {
    setLoading(true);
    setError(null);
    try {
      await portalApi.health();
      setApiOnline(true);
      const res = await portalApi.listBrands();
      setBrands(res.brands);
      setSelectedBrand((prev) => {
        const target = preferredSlug ?? prev;
        if (target && res.brands.some((b) => b.brand_slug === target)) return target;
        return res.default_brand ?? res.brands[0]?.brand_slug ?? '';
      });
    } catch (err) {
      setApiOnline(false);
      setError(err instanceof Error ? err.message : 'Failed to connect to local API bridge.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadBrands();
  }, [loadBrands]);

  const currentBrand = brands.find((b) => b.brand_slug === selectedBrand) ?? null;

  const handleBrandUpdated = (updated: BrandRecord) => {
    setBrands((prev) => prev.map((b) => (b.brand_slug === updated.brand_slug ? updated : b)));
  };

  const handleIngested = (res: IngestUrlResponse) => {
    setBrands(res.brands);
    setSelectedBrand(res.ingest.brand);
    setRefreshKey((k) => k + 1);
  };

  return (
    <div className="min-h-screen bg-stone-50 text-stone-900">
      <HeaderBar
        brands={brands}
        selectedBrand={selectedBrand}
        activeTab={activeTab}
        apiOnline={apiOnline}
        onSelectBrand={setSelectedBrand}
        onSelectTab={setActiveTab}
        onOpenNewBrand={() => setNewBrandOpen(true)}
      />

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
        <AutoPullHeroBar onIngested={handleIngested} />

        <div
          id={`panel-${activeTab}`}
          role="tabpanel"
          aria-labelledby={`tab-${activeTab}`}
        >
          {activeTab === 'entity' ? (
            <EntitySetupTab
              key={`entity-${selectedBrand}-${refreshKey}`}
              brand={currentBrand}
              loading={loading}
              error={error}
              onRetry={() => void loadBrands()}
              onBrandUpdated={handleBrandUpdated}
              onOpenNewBrand={() => setNewBrandOpen(true)}
            />
          ) : null}
          {activeTab === 'audit' && selectedBrand ? (
            <SiteAuditTab key={`audit-${selectedBrand}-${refreshKey}`} brandSlug={selectedBrand} />
          ) : null}
          {activeTab === 'facts' && selectedBrand ? (
            <FactVaultTab key={`facts-${selectedBrand}-${refreshKey}`} brandSlug={selectedBrand} />
          ) : null}
          {activeTab === 'studio' && selectedBrand ? (
            <ContentStudioTab key={`studio-${selectedBrand}-${refreshKey}`} brandSlug={selectedBrand} />
          ) : null}
          {activeTab === 'gate' && selectedBrand ? (
            <GateSyncTab key={`gate-${selectedBrand}-${refreshKey}`} brandSlug={selectedBrand} />
          ) : null}
        </div>
      </main>

      <NewBrandModal
        isOpen={newBrandOpen}
        onClose={() => setNewBrandOpen(false)}
        onCreated={(slug) => void loadBrands(slug)}
      />
    </div>
  );
}

export default App;
