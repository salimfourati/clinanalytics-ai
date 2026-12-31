export type JsonValue = null | boolean | number | string | JsonValue[] | { [key: string]: JsonValue };
export interface Session {
  session_id: string;
  expires_in_seconds: number;
  max_turns: number;
}
export interface SqlResult {
  sql: string;
  columns: string[];
  rows: JsonValue[][];
  truncated: boolean;
  returned_count: number;
}
export interface Chart {
  kind: 'bar' | 'line' | 'histogram' | 'scatter' | 'box';
  title: string;
  scope_notice: string | null;
  figure: { data: Record<string, unknown>[]; layout: Record<string, unknown> };
  points: number;
}
export interface Analytics {
  status: string;
  summary: string;
  statistics: Record<string, JsonValue> | null;
  chart: Chart | null;
  warnings: string[];
}
export interface Source {
  id: string;
  title: string;
  category: string;
  similarity: number | null;
}
export interface ChatResponse {
  request_id: string;
  session_id: string;
  // Outcome and status are different: outcome is execution, status is the model's decision.
  outcome: string;
  status: string | null;
  answer: string;
  explanation: string | null;
  result: SqlResult | null;
  analytics: Analytics | null;
  sources: Source[];
  steps: string[];
  model_calls: number | null;
  latency_s: number;
  audit_written: boolean;
  turns_remaining: number;
}
export interface Turn {
  id: string;
  question: string;
  response?: ChatResponse;
  error?: string;
}
