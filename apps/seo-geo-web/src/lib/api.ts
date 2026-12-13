import type {
  AuditResponse,
  BrandRecord,
  BrandsResponse,
  DraftSummary,
  EntityProfile,
  FactsResponse,
  GateResponse,
  GeoBriefResponse,
  IngestUrlResponse,
  PreviewResponse,
  VerifyDraftResult,
} from '../types/api';

export const API_BASE =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, '') ||
  'http://127.0.0.1:8000';

export class ApiRequestError extends Error {
  status: number;
  code: string;

  constructor(message: string, status: number, code = 'request_failed') {
    super(message);
    this.name = 'ApiRequestError';
    this.status = status;
    this.code = code;
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_BASE}${path}`;
  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...(init?.headers ?? {}),
      },
    });
  } catch (err) {
    throw new ApiRequestError(
      `Local API unreachable at ${API_BASE} (${err instanceof Error ? err.message : 'network error'}).`,
      0,
      'network_unreachable',
    );
  }

  let data: Record<string, unknown>;
  try {
    data = (await response.json()) as Record<string, unknown>;
  } catch {
    throw new ApiRequestError(
      `API returned non-JSON response (HTTP ${response.status}).`,
      response.status,
      'invalid_json',
    );
  }

  if (!response.ok || data.ok === false) {
    const msg =
      typeof data.error === 'string' && data.error
        ? data.error
        : `Request failed with HTTP ${response.status}`;
    const code = typeof data.code === 'string' ? data.code : 'api_error';
    throw new ApiRequestError(msg, response.status, code);
  }

  return data as unknown as T;
}

export const portalApi = {
  health: () =>
    apiFetch<{ ok: true; service: string; repo_root: string; python: string; timestamp: string }>(
      '/api/health',
    ),

  listBrands: () => apiFetch<BrandsResponse>('/api/brands'),

  initOrUpdateBrand: (payload: {
    brand_slug: string;
    domain: string;
    region: string;
    primary_language: string;
    brand_name?: string;
    cms?: string;
    entity_profile?: Partial<EntityProfile>;
  }) =>
    apiFetch<{ ok: true; brand: BrandRecord; stdout: string }>('/api/brands/init', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getAudit: (slug: string) =>
    apiFetch<AuditResponse>(`/api/brands/${encodeURIComponent(slug)}/audit`),

  runFreshAudit: (slug: string, samplePages = 25, timeout = 15) =>
    apiFetch<AuditResponse>(`/api/brands/${encodeURIComponent(slug)}/audit`, {
      method: 'POST',
      body: JSON.stringify({ sample_pages: samplePages, timeout }),
    }),

  getFacts: (slug: string) =>
    apiFetch<FactsResponse>(`/api/brands/${encodeURIComponent(slug)}/facts`),

  extractFacts: (
    slug: string,
    payload: { raw_notes?: string; filename?: string; freshness_days?: number },
  ) =>
    apiFetch<{
      ok: true;
      saved_raw_file: string | null;
      total: number;
      sourced: number;
      needs_confirmation: number;
      state: FactsResponse;
    }>(`/api/brands/${encodeURIComponent(slug)}/facts/extract`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  promoteFact: (
    slug: string,
    payload: {
      fact_id?: string;
      category_key: string;
      claim: string;
      source: string;
      verified_date: string;
      freshness_days: number;
    },
  ) =>
    apiFetch<{ ok: true; state: FactsResponse }>(
      `/api/brands/${encodeURIComponent(slug)}/facts/promote`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    ),

  getGeoBrief: (slug: string) =>
    apiFetch<GeoBriefResponse>(`/api/brands/${encodeURIComponent(slug)}/geo-brief`),

  generateGeoBrief: (slug: string, topic: string, canonicalSlug?: string) =>
    apiFetch<GeoBriefResponse>(`/api/brands/${encodeURIComponent(slug)}/geo-brief`, {
      method: 'POST',
      body: JSON.stringify({ topic, canonical_slug: canonicalSlug || undefined }),
    }),

  listDrafts: (slug: string) =>
    apiFetch<{ ok: true; drafts: DraftSummary[] }>(
      `/api/brands/${encodeURIComponent(slug)}/drafts`,
    ),

  getDraft: (slug: string, filename: string) =>
    apiFetch<{ ok: true; filename: string; guide_slug: string; content: string }>(
      `/api/brands/${encodeURIComponent(slug)}/drafts/${encodeURIComponent(filename)}`,
    ),

  saveDraft: (slug: string, filename: string, content: string) =>
    apiFetch<{ ok: true; filename: string; path: string; size_bytes: number }>(
      `/api/brands/${encodeURIComponent(slug)}/drafts`,
      {
        method: 'POST',
        body: JSON.stringify({ filename, content }),
      },
    ),

  verifyDraft: (slug: string, payload: { content?: string; filename?: string }) =>
    apiFetch<VerifyDraftResult>(`/api/brands/${encodeURIComponent(slug)}/verify-draft`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  renderPreview: (slug: string, filename: string, content?: string, guideSlug?: string) =>
    apiFetch<PreviewResponse>(`/api/brands/${encodeURIComponent(slug)}/preview`, {
      method: 'POST',
      body: JSON.stringify({ filename, content, guide_slug: guideSlug }),
    }),

  getGate: (slug: string) =>
    apiFetch<GateResponse>(`/api/brands/${encodeURIComponent(slug)}/gate`),

  ingestUrl: (url: string, brand?: string) =>
    apiFetch<IngestUrlResponse>('/api/ingest-url', {
      method: 'POST',
      body: JSON.stringify({ url, brand: brand || undefined }),
    }),
};
