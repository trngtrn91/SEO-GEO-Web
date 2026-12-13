export type TabId = 'entity' | 'audit' | 'facts' | 'studio' | 'gate';

export interface DefaultAuthor {
  name: string;
  role: string;
  bio_url: string;
  same_as: string[];
}

export interface EntityProfile {
  legal_entity: string;
  jurisdiction: string;
  about_url: string;
  contact_url: string;
  contact_email: string;
  organization_same_as: string[];
  default_author: DefaultAuthor;
}

export interface BrandKit {
  schema_version: string;
  brand_slug: string;
  brand_name: string;
  domain: string;
  target_region: 'US' | 'VN' | string;
  primary_language: 'en-US' | 'vi-VN' | string;
  currency_default: string;
  cms: string;
  author_placeholder: string;
  entity_profile: EntityProfile;
  knowledge_dir: string;
  raw_dir: string;
  verified_facts_path: string;
  brand_voice_path: string;
  created_at: string;
}

export interface BrandRecord {
  brand_slug: string;
  brand_kit: BrandKit;
  entity_gaps: string[];
  active_facts_count: number;
  has_audit: boolean;
  has_purge_manifest: boolean;
}

export interface BrandsResponse {
  ok: true;
  default_brand: string | null;
  brands: BrandRecord[];
}

export interface TrustCheck {
  check: string;
  status: 'PASS' | 'FAIL' | string;
  detail: string;
}

export interface TrustRouteAudit {
  url: string;
  status: number | null;
  emails: string[];
  same_as_links?: string[];
  same_as_count?: number;
  placeholders: string[];
  schema_types: string[];
  error: string;
}

export interface AuditSummary {
  domain: string;
  generated_at: string;
  discovery_mode: string;
  metrics: {
    sitemaps_parsed: number;
    total_urls: number;
    post_count: number;
    page_count: number;
    taxonomy_count: number;
    cluster_count: number;
    high_priority_clusters: number;
    glossary_count: number;
    vs_count: number;
    sampled_pages: number;
    pages_with_placeholders: number;
    anonymous_bylines: number;
    entity_trust_passed?: number;
    entity_trust_total?: number;
    error_count: number;
  };
  entity_trust_score: {
    passed: number;
    total: number;
    percent: number;
  };
  entity_gaps: string[];
  entity_trust_checks: TrustCheck[];
  trust_audits?: TrustRouteAudit[];
  top_clusters: Array<{
    topic: string;
    count: number;
    vs_count: number;
    priority: string;
    sample_urls: string[];
  }>;
  errors: string[];
}

export type PurgeBucket = 'KEEP_AND_REBUILD' | 'REDIRECT_301' | 'NOINDEX_PRUNE' | 'TRUST_FIX';

export interface PurgeUrlItem {
  url: string;
  slug: string;
  kind: string;
  bucket: PurgeBucket;
  cluster: string;
  target_url: string | null;
  trust_fixes: string[];
  reason: string;
}

export interface PurgeManifest {
  schema_version: string;
  domain: string;
  generated_at: string;
  total_urls: number;
  counts_by_bucket: Record<PurgeBucket, number>;
  counts_by_cluster: Record<string, number>;
  urls: PurgeUrlItem[];
}

export interface AuditResponse {
  ok: true;
  brand_slug: string;
  domain: string;
  has_audit: boolean;
  audit: AuditSummary | null;
  has_purge_manifest: boolean;
  purge_manifest: PurgeManifest | null;
  purge_error: string | null;
  purge_exit_code: number | null;
  paths: {
    audit_md: string;
    manifest_json: string;
  };
}

export interface VerifiedFact {
  fact_id: string;
  category_key: string;
  claim: string;
  source: string;
  verified_date: string;
  freshness_days: number;
  days_old: number | null;
  is_stale: boolean;
}

export interface CandidateFact {
  fact_id: string;
  category_key: string;
  claim: string;
  source: string;
  verified_date: string;
  freshness_days: number;
  needs_confirmation: boolean;
}

export interface FactsResponse {
  ok: true;
  brand_slug: string;
  active_facts: VerifiedFact[];
  candidates: CandidateFact[];
  raw_files: string[];
  verified_facts_path: string;
  extracted_facts_path: string;
}

export interface GeoBriefResponse {
  ok: true;
  brand_slug: string;
  exists: boolean;
  path: string;
  markdown: string;
  entity_gaps: string[];
  jsonld: Record<string, unknown> | null;
}

export interface DraftSummary {
  filename: string;
  title: string;
  size_bytes: number;
  updated_at: string;
  guide_slug: string;
}

export interface VerifyDraftResult {
  ok: true;
  status: 'PASS' | 'BLOCKED' | 'ERROR';
  exit_code: number;
  error: string | null;
  verified_entries_count: number;
  claims_checked: number;
  ungrounded_claims: Array<{
    line: number;
    kind: string;
    value: string;
    raw: string;
    snippet: string;
  }>;
  contradictions: Array<Record<string, unknown>>;
  placeholders: Array<{
    line: number;
    match: string;
    snippet: string;
  }>;
}

export interface PreviewResponse {
  ok: true;
  brand_slug: string;
  filename: string;
  guide_slug: string;
  preview_url: string;
  output_file: string;
}

export interface GateResponse {
  ok: true;
  brand_slug: string;
  approval: {
    exists: boolean;
    path: string;
    approval_id: string | null;
    status: string;
    sections: Record<string, string>;
    raw_markdown: string;
  };
  wp_sync_dry_run: {
    available: boolean;
    mode: 'dry-run';
    manifest_path: string;
    site_url?: string;
    reason?: string;
    total_ops: number;
    counts_by_bucket: Record<string, number>;
    counts_by_type: Record<string, number>;
    wp_env_status: string;
    sample_operations: Array<{
      op_type: string;
      bucket: string;
      url: string;
      slug: string;
      kind: string;
      method: string;
      endpoint: string;
      payload: Record<string, unknown>;
    }>;
    stdout_summary?: string[];
  };
}

export interface IngestUrlSummary {
  brand: string;
  brand_name: string;
  domain: string;
  region: string;
  language: string;
  entity_fields_found: string[];
  entity_gaps_remaining: string[];
  facts_verified: number;
  facts_pending: number;
  urls_discovered: number;
  entity_trust_score: {
    passed: number;
    total: number;
    percent: number;
  };
  audit_report: string;
  purge_plan: string | null;
  geo_brief: string;
  topic: string;
  warnings: string[];
}

export interface IngestUrlResponse {
  ok: true;
  ingest: IngestUrlSummary;
  brand: BrandRecord;
  brands: BrandRecord[];
}
