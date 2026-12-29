export interface Plan {
  initial_cash?: number;
  strategy: string;
  strategy_sha: string;
  symbols: string[];
  start: string;
  end_excl: string;
  benchmark: string;
  fee_bps: number;
  slippage_bps: number;
}

export interface SimulationConfig {
  strategy?: string;
  strategy_sha?: string;
  symbols?: string[];
  start?: string;
  end_excl?: string;
  benchmark?: string;
  fee_bps?: number;
  slippage_bps?: number;
  mode?: string;
  frequency?: string;
  initial_cash?: number;
  name?: string;
  [key: string]: unknown;
}

export interface BookSummary {
  pending_control?: { action: 'pause' | 'resume' | 'stop'; command_id: string; expected_revision: number };
  tick_error?: string;
  fault?: {code: string};
  account_id: string;
  name: string;
  state: string;
  revision: number;
  mode?: string;
  seq: number;
  event_count?: number;
  initial_cash: number;
  cash: number;
  nav: number | null;
  total_return: number | null;
  strategy: string;
  strategy_sha: string;
  last_event_at?: string | null;
  config?: SimulationConfig;
  [key: string]: unknown;
}

export interface NavPoint {
  seq?: number;
  at: string;
  nav: number;
  cash?: number;
  positions_value?: number;
  pending_value?: number;
  benchmark?: number | null;
  stale?: unknown;
  unresolved_pending?: boolean;
  gross_exposure?: number | null;
  [key: string]: unknown;
}

export interface Position {
  sid?: string;
  quantity?: number | null;
  last_price?: number | null;
  market_value?: number | null;
  last_price_at?: string | null;
  stale?: boolean;
  [key: string]: unknown;
}

export interface OrderRow {
  order_id?: string;
  seq?: number;
  at?: string;
  sid?: string;
  side?: string;
  quantity?: number;
  requested_quantity?: number;
  filled_quantity?: number;
  cancelled_quantity?: number;
  status?: string;
  reason?: string | null;
  target_at?: string | null;
  target_id?: string | null;
  [key: string]: unknown;
}

export interface FillRow {
  fill_id?: string;
  order_id?: string;
  seq?: number;
  at?: string;
  sid?: string;
  side?: string;
  quantity?: number;
  price?: number;
  fill_price?: number;
  fee?: number;
  slippage?: number;
  notional?: number;
  target_at?: string | null;
  target_id?: string | null;
  [key: string]: unknown;
}

export interface BookDetail extends BookSummary {
  positions?: Record<string, Position> | Position[];
  nav_history?: NavPoint[];
  orders?: OrderRow[];
  fills?: FillRow[];
}

export interface StartForm {
  name: string;
  mode: 'replay' | 'daily';
  initial_cash: number;
  planIndex: number;
  start: string;
  end_excl: string;
  symbolText: string;
  fee_bps: number;
  slippage_bps: number;
}

export interface StartPayload {
  name: string;
  mode: 'replay' | 'daily';
  strategy: string;
  strategy_sha: string;
  symbols: string[];
  start: string;
  end_excl: string;
  benchmark: string;
  fee_bps: number;
  slippage_bps: number;
  initial_cash: number;
  frequency: '1d';
}

export interface ChartSeries {
  name: string;
  color: string;
  values: number[];
  dashed?: boolean;
  markerIndices?: number[];
}

export interface StartDraft {
  name: string;
  mode: 'replay' | 'daily';
  initial_cash: number;
  plan: Plan | null;
}
