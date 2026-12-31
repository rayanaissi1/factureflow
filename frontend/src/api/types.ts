export type InvoiceStatus =
  | "RECEIVED"
  | "PROCESSING"
  | "AWAITING_REVIEW"
  | "FAILED"
  | "APPROVED"
  | "REJECTED"
  | "CORRECTION_REQUESTED";

export type Decision = "APPROVE" | "REJECT" | "REQUEST_CORRECTION";
export type RecommendedAction = Decision | "ESCALATE";
export type Role = "ACCOUNTANT" | "MANAGER";

export interface User {
  username: string;
  full_name: string;
  role: Role;
}

export interface InvoiceSummary {
  id: string;
  status: InvoiceStatus;
  filename: string;
  created_at: string;
  supplier_name: string | null;
  invoice_number: string | null;
  issue_date: string | null;
  total: string | null;
  anomaly_count: number;
  recommended_action: RecommendedAction | null;
}

export interface InvoicePage {
  items: InvoiceSummary[];
  total: number;
}

/** Les montants restent des chaînes : un `number` perdrait la précision décimale. */
export interface InvoiceLine {
  reference: string | null;
  description: string;
  quantity: string;
  unit_price: string;
  vat_rate: string;
  line_total: string;
}

export interface Extraction {
  language: "fr" | "ar";
  invoice_number: string | null;
  supplier_name: string | null;
  supplier_ice: string | null;
  supplier_rib: string | null;
  issue_date: string | null;
  due_date: string | null;
  po_number: string | null;
  currency: string;
  lines: InvoiceLine[];
  subtotal: string | null;
  vat_total: string | null;
  total: string | null;
  notes: string | null;
}

export interface Anomaly {
  code: string;
  severity: "BLOCKING" | "WARNING";
  message: string;
  expected: string | null;
  actual: string | null;
  impact: string | null;
}

export interface Recommendation {
  action: RecommendedAction;
  summary: string;
  root_cause: string;
  evidence: { source: string; finding: string }[];
  email_draft: { subject: string; body: string } | null;
  origin: "RULES" | "AGENT" | "FALLBACK";
  guardrail_notes: string[];
  /** Action voulue par l'agent, si un garde-fou l'a remplacée. */
  overridden_action?: RecommendedAction | null;
}

export interface TraceStep {
  tool: string;
  arguments: Record<string, unknown>;
  result: string;
  failed: boolean;
}

export interface AuditEvent {
  at: string;
  actor: string;
  action: string;
  details: Record<string, unknown>;
}

export interface LlmCall {
  step: string;
  model: string;
  input_tokens: number;
  output_tokens: number;
  latency_ms: number;
  cost_usd: string | null;
}

export interface InvoiceDetail extends InvoiceSummary {
  content_type: string | null;
  uploaded_by: string;
  processed_at: string | null;
  error: string | null;
  extraction: Extraction | null;
  extraction_source: string | null;
  corrected_fields: string[];
  anomalies: Anomaly[];
  recommendation: Recommendation | null;
  agent_trace: TraceStep[];
  decided_by: string | null;
  decided_at: string | null;
  decision_comment: string | null;
  history: AuditEvent[];
  llm_calls: LlmCall[];
}

export interface Metrics {
  by_status: Partial<Record<InvoiceStatus, number>>;
  anomalies_by_code: Record<string, number>;
  decided: number;
  agreement_rate: number | null;
  untouched_rate: number | null;
  median_processing_seconds: number | null;
  llm_cost_usd: string;
  llm_calls_without_price: number;
  contested_amount: string;
}
