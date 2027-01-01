// API 回應型別（對應 FastAPI app/api.py、app/main.py 的實際回傳形狀）。

export interface Health {
  status: string;
  service: string;
  app: string;
  version: string;
  feature_marker: string;
  model_version: string;
  llm_provider: string;
  llm_degraded: boolean;
  llm_degrade_reason: string;
  data: string;
}

export interface ForecastPoint {
  date: string;
  qty: number;
  is_promo: boolean;
}

export interface DemandForecast {
  branch: string;
  sku: string;
  horizon: number;
  engine: string;
  model_version: string;
  forecast: ForecastPoint[];
  history_tail: number[];
}

export interface StockoutRisk {
  stockout_probability: number;
  risk_level: 'high' | 'medium' | 'low' | string;
  cover_days: number;
  demand_7d: number;
  drivers: string[];
  method: string;
}

export interface StockoutRiskResponse {
  branch: string;
  sku: string;
  on_hand: number;
  snapshot_date: string;
  engine: string;
  model_version: string;
  stockout_risk: StockoutRisk;
  recent_anomalies: unknown[];
}

export interface ChatSource {
  id: string;
  title: string;
  score: number;
}

export interface ChatResponse {
  provider: string;
  degraded: boolean;
  degrade_reason: string;
  action: 'answer' | 'handoff' | string;
  reason: string;
  sources: ChatSource[];
  answer: string;
}

export interface Ticket {
  id: string;
  kind: string;
  payload: Record<string, unknown>;
  status: 'pending_approval' | 'approved' | 'rejected' | string;
  requested_by: string;
  created_at: string;
  decided_by: string | null;
  decided_at: string | null;
}

export interface AuditEntry {
  at: string;
  action: string;
  ticket_id: string;
  actor: string;
  detail: string;
}

export interface TicketsResponse {
  tickets: Ticket[];
  audit_log: AuditEntry[];
}

export interface AgentResponse {
  tool: string | null;
  intent: Record<string, unknown>;
  result: unknown;
  reply: string;
}

export interface Nl2SqlResponse {
  sql: string | null;
  valid: boolean;
  reasons: string[];
  tables: string[];
  normalized?: string;
  generator?: string;
}

export interface QuarantinedRow {
  row: number;
  reasons: string[];
  raw: Record<string, unknown>;
}

export interface ImportReport {
  job_id: string;
  filename: string;
  kind: string;
  format: string;
  status: string;
  total_rows: number;
  succeeded: number;
  quarantined: QuarantinedRow[];
  quarantined_count: number;
  duplicates: number;
  duration_ms: number;
  engine: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface ExtractResponse {
  doc_type: string;
  method: string;
  provider: string;
  degraded: boolean;
  degrade_reason: string;
  fields: Record<string, string | number | null>;
  confidence: Record<string, number>;
  overall_confidence: number;
  field_errors: Record<string, string>;
  needs_review: boolean;
  queue_id: string | null;
  queue_reasons?: string[];
}

export interface ExtractQueueItem {
  queue_id: string;
  doc_type: string;
  status: string;
  reasons: string[];
  fields: Record<string, string | number | null>;
  field_errors: Record<string, string>;
  overall_confidence: number;
  raw_excerpt: string;
  created_at: string;
}
