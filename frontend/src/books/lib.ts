import type {
  BookDetail,
  BookSummary,
  FillRow,
  NavPoint,
  OrderRow,
  Plan,
  Position,
  SimulationConfig,
  StartDraft,
  StartForm,
  StartPayload,
} from './types';

export type Tone = 'ok' | 'wait' | 'bad' | 'blue' | 'neutral';

export interface DetailChart {
  status: 'ok' | 'empty';
  axis: string[];
  nav: number[];
  pct: number[];
  lastPct: number;
  maxDrawdown: number;
  benchmarkPct: number[] | null;
}

export interface CompareInput {
  account_id: string;
  name: string;
  points: NavPoint[];
}

export interface CompareLine {
  account_id: string;
  name: string;
  color: string;
  values: number[];
  lastPct: number;
  carried: number[];
}

export interface CommonCompare {
  status: 'ok' | 'empty' | 'no-overlap';
  start: string | null;
  end: string | null;
  axis: string[];
  lines: CompareLine[];
}

export interface PositionRow {
  sid: string;
  quantity: number | null;
  last_price: number | null;
  market_value: number | null;
  stale: boolean;
  last_price_at: string | null;
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function compareStr(a: string, b: string): number {
  if (a < b) return -1;
  if (a > b) return 1;
  return 0;
}

const STATE_META: Record<string, { label: string; tone: Tone }> = {
  running: { label: '运行中', tone: 'ok' },
  运行中: { label: '运行中', tone: 'ok' },
  paused: { label: '已暂停', tone: 'wait' },
  已暂停: { label: '已暂停', tone: 'wait' },
  stopped: { label: '已停止', tone: 'neutral' },
  已停止: { label: '已停止', tone: 'neutral' },
  completed: { label: '已完成', tone: 'blue' },
  已完成: { label: '已完成', tone: 'blue' },
  failed: { label: '异常', tone: 'bad' },
  error: { label: '异常', tone: 'bad' },
  异常: { label: '异常', tone: 'bad' },
  created: { label: '待启动', tone: 'neutral' },
  待启动: { label: '待启动', tone: 'neutral' },
  idle: { label: '空闲', tone: 'neutral' },
  空闲: { label: '空闲', tone: 'neutral' },
};

export function stateMeta(state: string | null | undefined): { label: string; tone: Tone } {
  const raw = typeof state === 'string' ? state.trim() : '';
  if (!raw) return { label: '未知', tone: 'neutral' };
  const meta = STATE_META[raw.toLowerCase()];
  if (meta) return { label: meta.label, tone: meta.tone };
  return { label: raw, tone: 'neutral' };
}

function normalizedMode(mode: string | null | undefined): string {
  return typeof mode === 'string' ? mode.trim() : '';
}

export function modeLabel(mode: string | null | undefined): string {
  const m = normalizedMode(mode);
  if (!m) return '—';
  if (m === 'replay') return '历史回放';
  if (m === 'daily') return '每日模拟';
  return m;
}

export function modeHint(mode: string | null | undefined): string {
  const m = normalizedMode(mode);
  if (m === 'replay') return '按历史事件顺序回放，可暂停、恢复与停止。';
  if (m === 'daily') return '存档每日模拟，按交易日推进，不提供实时行情。';
  return '';
}

export function isActiveState(state: string | null | undefined): boolean {
  const label = stateMeta(state).label;
  return label === '运行中' || label === '已暂停';
}

export function canPause(state: string | null | undefined): boolean {
  return stateMeta(state).label === '运行中';
}

export function canResume(state: string | null | undefined): boolean {
  return stateMeta(state).label === '已暂停';
}

export function canStop(state: string | null | undefined): boolean {
  return isActiveState(state);
}

function groupThousands(intPart: string): string {
  return intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
}

function fixedParts(
  value: number,
  digits: number,
): { negative: boolean; intPart: string; frac: string } {
  const fixed = Math.abs(value).toFixed(digits);
  const [intPart, frac = ''] = fixed.split('.');
  const negative = value < 0 && /[1-9]/.test(fixed);
  return { negative, intPart, frac };
}

export function fmtPct(value: number | null | undefined, digits = 2): string {
  if (!isFiniteNumber(value)) return '—';
  const scaled = value * 100;
  if (!Number.isFinite(scaled)) return '—';
  const fixed = scaled.toFixed(digits);
  if (/^-?0(?:\.0+)?$/.test(fixed)) return `${(0).toFixed(digits)}%`;
  if (fixed.startsWith('-')) return `${fixed}%`;
  return `+${fixed}%`;
}

export function fmtMoney(value: number | null | undefined, digits = 2): string {
  if (!isFiniteNumber(value)) return '—';
  const { negative, intPart, frac } = fixedParts(value, digits);
  const body = digits > 0 ? `${groupThousands(intPart)}.${frac}` : groupThousands(intPart);
  return `${negative ? '-' : ''}$${body}`;
}

export function fmtPrice(value: number | null | undefined, digits = 2): string {
  if (!isFiniteNumber(value)) return '—';
  const { negative, intPart, frac } = fixedParts(value, digits);
  const body = digits > 0 ? `${groupThousands(intPart)}.${frac}` : groupThousands(intPart);
  return `${negative ? '-' : ''}${body}`;
}

export function fmtQty(value: number | null | undefined): string {
  if (!isFiniteNumber(value)) return '—';
  const fixed = Math.abs(value).toFixed(4);
  const [intPart, rawFrac = ''] = fixed.split('.');
  const frac = rawFrac.replace(/0+$/, '');
  const negative = value < 0 && /[1-9]/.test(intPart + frac);
  const body = frac ? `${groupThousands(intPart)}.${frac}` : groupThousands(intPart);
  return `${negative ? '-' : ''}${body}`;
}

export function shortSha(sha: string | null | undefined, n = 8): string {
  if (typeof sha !== 'string' || sha.trim() === '') return '—';
  if (sha.length <= n) return sha;
  return sha.slice(0, n);
}

export function fmtDate(value: string | null | undefined): string {
  const s = typeof value === 'string' ? value.trim() : '';
  if (!s) return '—';
  const match = /^(\d{4}-\d{2}-\d{2})(?:$|[T\s])/.exec(s);
  if (match) return match[1];
  return s;
}

export function fmtDateTime(value: string | null | undefined): string {
  const s = typeof value === 'string' ? value.trim() : '';
  if (!s) return '—';
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return s;
  const match = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(?::\d{2}(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$/.exec(s);
  if (!match) return s;
  const [, date, hm, tz] = match;
  if (!tz) return `${date} ${hm}`;
  if (tz === 'Z' || /^[+-]0{2}:?0{2}$/.test(tz)) return `${date} ${hm} UTC`;
  const offset = /^[+-]\d{4}$/.test(tz) ? `${tz.slice(0, 3)}:${tz.slice(3)}` : tz;
  return `${date} ${hm} ${offset}`;
}

export function errText(err: unknown): string {
  if (err instanceof Error) {
    if (err.message) return err.message;
    if (err.name) return err.name;
    return '请求失败';
  }
  if (typeof err === 'string') return err.length > 0 ? err : '请求失败';
  if (err === null || err === undefined) return '请求失败';
  const text = String(err);
  return text ? text : '请求失败';
}

interface NavDetailLike {
  nav_history?: NavPoint[];
  nav?: number | null;
  last_event_at?: string | null;
}

export function navPoints(detail: NavDetailLike): NavPoint[] {
  const history: NavPoint[] = detail && Array.isArray(detail.nav_history) ? detail.nav_history : [];
  const valid: NavPoint[] = [];
  for (const point of history) {
    if (
      point &&
      typeof point === 'object' &&
      isFiniteNumber(point.nav) &&
      typeof point.at === 'string' &&
      point.at.trim() !== ''
    ) {
      valid.push({ ...point });
    }
  }
  if (valid.length > 0) {
    if (valid.every((p) => isFiniteNumber(p.seq))) {
      valid.sort((a, b) => (a.seq ?? 0) - (b.seq ?? 0));
    } else {
      valid.sort((a, b) => compareStr(a.at, b.at));
    }
    return valid;
  }
  const nav = detail ? detail.nav : null;
  if (isFiniteNumber(nav)) {
    return [{ at: detail.last_event_at ?? '', nav }];
  }
  return [];
}

export function maxDrawdown(values: number[]): number {
  let peak: number | null = null;
  let maxDd = 0;
  for (const value of values) {
    if (!isFiniteNumber(value) || value <= 0) continue;
    if (peak === null) {
      peak = value;
      continue;
    }
    if (value > peak) {
      peak = value;
    } else {
      const dd = (peak - value) / peak;
      if (dd > maxDd) maxDd = dd;
    }
  }
  return maxDd;
}

const EMPTY_CHART = (): DetailChart => ({
  status: 'empty',
  axis: [],
  nav: [],
  pct: [],
  lastPct: 0,
  maxDrawdown: 0,
  benchmarkPct: null,
});

function computeBenchmarkPct(points: NavPoint[]): number[] | null {
  let finiteCount = 0;
  let baseIndex = -1;
  for (let i = 0; i < points.length; i += 1) {
    const benchmark = points[i].benchmark;
    if (isFiniteNumber(benchmark)) {
      finiteCount += 1;
      if (baseIndex < 0 && benchmark > 0) baseIndex = i;
    }
  }
  if (baseIndex < 0 || finiteCount < 2) return null;
  const base = points[baseIndex].benchmark;
  if (!isFiniteNumber(base)) return null;
  const result: number[] = [];
  let last = 0;
  for (let i = 0; i < points.length; i += 1) {
    if (i < baseIndex) {
      result.push(0);
      continue;
    }
    const benchmark = points[i].benchmark;
    if (isFiniteNumber(benchmark)) {
      last = 100 * (benchmark / base - 1);
    }
    result.push(last);
  }
  return result;
}

export function buildDetailChart(detail: NavDetailLike): DetailChart {
  const points = navPoints(detail);
  if (points.length === 0) return EMPTY_CHART();
  const base = points[0].nav;
  if (!(base > 0)) return EMPTY_CHART();
  const axis = points.map((p) => p.at);
  const nav = points.map((p) => p.nav);
  const pct = nav.map((value) => 100 * (value / base - 1));
  const lastPct = pct[pct.length - 1];
  return {
    status: 'ok',
    axis,
    nav,
    pct,
    lastPct,
    maxDrawdown: maxDrawdown(nav),
    benchmarkPct: computeBenchmarkPct(points),
  };
}

const PALETTE = ['#08776b', '#5476cc', '#c2662f', '#8a63c9', '#c65377', '#2380b2'];

export function accountColor(index: number): string {
  if (!Number.isFinite(index)) return PALETTE[0];
  const len = PALETTE.length;
  const i = ((Math.trunc(index) % len) + len) % len;
  return PALETTE[i];
}

interface NormalizedSeries {
  account_id: string;
  name: string;
  points: NavPoint[];
}

export function buildCommonCompare(inputs: CompareInput[]): CommonCompare {
  const list = Array.isArray(inputs) ? inputs : [];
  const series: NormalizedSeries[] = [];
  for (const input of list) {
    if (!input || typeof input !== 'object') continue;
    const points = navPoints({ nav_history: input.points });
    if (points.length === 0) continue;
    series.push({ account_id: input.account_id, name: input.name, points });
  }
  if (series.length === 0) {
    return { status: 'empty', start: null, end: null, axis: [], lines: [] };
  }
  let start = series[0].points[0].at;
  let end = series[0].points[series[0].points.length - 1].at;
  for (const s of series) {
    const first = s.points[0].at;
    const last = s.points[s.points.length - 1].at;
    if (first > start) start = first;
    if (last < end) end = last;
  }
  if (start >= end) {
    return { status: 'no-overlap', start, end, axis: [], lines: [] };
  }
  const axisSet = new Set<string>();
  for (const s of series) {
    for (const point of s.points) {
      if (point.at >= start && point.at <= end) axisSet.add(point.at);
    }
  }
  const axis = Array.from(axisSet).sort();
  const lines: CompareLine[] = series.map((s, index) => {
    let base: number | null = null;
    for (const point of s.points) {
      if (point.at <= start) base = point.nav;
    }
    const baseNav = base ?? s.points[0].nav;
    const values = axis.map((time) => {
      let nav: number | null = null;
      for (const point of s.points) {
        if (point.at <= time) nav = point.nav;
      }
      const current = nav ?? baseNav;
      return 100 * (current / baseNav - 1);
    });
    const lastPct = values.length > 0 ? values[values.length - 1] : 0;
    const exact = new Set(s.points.map((point) => point.at));
    const carried: number[] = [];
    for (let i = 0; i < axis.length; i += 1) {
      if (!exact.has(axis[i])) carried.push(i);
    }
    return {
      account_id: s.account_id,
      name: s.name,
      color: accountColor(index),
      values,
      lastPct,
      carried,
    };
  });
  return { status: 'ok', start, end, axis, lines };
}

function finiteOrNull(value: unknown): number | null {
  return isFiniteNumber(value) ? value : null;
}

function nonEmptyStringOrNull(value: unknown): string | null {
  return typeof value === 'string' && value.trim() !== '' ? value : null;
}

export function positionRows(detail: Pick<BookDetail, 'positions'>): PositionRow[] {
  const raw = detail ? detail.positions : undefined;
  const rows: PositionRow[] = [];
  const addRow = (sid: unknown, pos: unknown): void => {
    if (typeof sid !== 'string' || sid.trim() === '') return;
    if (!pos || typeof pos !== 'object') return;
    const p = pos as Position;
    rows.push({
      sid,
      quantity: finiteOrNull(p.quantity),
      last_price: finiteOrNull(p.last_price),
      market_value: finiteOrNull(p.market_value),
      stale: Boolean(p.stale),
      last_price_at: nonEmptyStringOrNull(p.last_price_at),
    });
  };
  if (Array.isArray(raw)) {
    for (const item of raw) {
      if (!item || typeof item !== 'object') continue;
      addRow((item as Position).sid, item);
    }
  } else if (raw && typeof raw === 'object') {
    for (const [sid, pos] of Object.entries(raw)) addRow(sid, pos);
  }
  rows.sort((a, b) => {
    if (a.market_value === null && b.market_value === null) return compareStr(a.sid, b.sid);
    if (a.market_value === null) return 1;
    if (b.market_value === null) return -1;
    if (a.market_value !== b.market_value) return b.market_value - a.market_value;
    return compareStr(a.sid, b.sid);
  });
  return rows;
}

export function positionsValue(rows: PositionRow[]): number {
  let sum = 0;
  for (const row of rows) {
    const value = row.market_value;
    if (isFiniteNumber(value)) sum += value;
  }
  return sum;
}

function seqOf(row: { seq?: number }): number {
  return isFiniteNumber(row.seq) ? row.seq : -Infinity;
}

function atOf(row: { at?: string }): string {
  return typeof row.at === 'string' ? row.at : '';
}

function compareRowsDesc(a: { seq?: number; at?: string }, b: { seq?: number; at?: string }): number {
  const sa = seqOf(a);
  const sb = seqOf(b);
  if (sa !== sb) return sb - sa;
  const ta = atOf(a);
  const tb = atOf(b);
  if (ta !== tb) return ta < tb ? 1 : -1;
  return 0;
}

export function orderRows(detail: Pick<BookDetail, 'orders'>): OrderRow[] {
  const raw = detail ? detail.orders : undefined;
  if (!Array.isArray(raw)) return [];
  const rows: OrderRow[] = raw
    .filter((row) => row !== null && row !== undefined && typeof row === 'object')
    .map((row) => ({ ...row }));
  rows.sort(compareRowsDesc);
  return rows;
}

export function fillRows(detail: Pick<BookDetail, 'fills'>): FillRow[] {
  const raw = detail ? detail.fills : undefined;
  if (!Array.isArray(raw)) return [];
  const rows: FillRow[] = raw
    .filter((row) => row !== null && row !== undefined && typeof row === 'object')
    .map((row) => ({ ...row }));
  rows.sort(compareRowsDesc);
  return rows;
}

export function traceEntries(
  row: Record<string, unknown>,
  exclude: string[],
): { key: string; value: string }[] {
  const excluded = new Set(Array.isArray(exclude) ? exclude : []);
  const keys = Object.keys(row ?? {})
    .filter((key) => !excluded.has(key))
    .sort();
  const entries: { key: string; value: string }[] = [];
  for (const key of keys) {
    const value = row[key];
    if (value === null || value === undefined || value === '') continue;
    let text: string;
    if (typeof value === 'string') {
      text = value;
    } else if (typeof value === 'number' || typeof value === 'boolean') {
      text = String(value);
    } else if (typeof value === 'object') {
      try {
        const json = JSON.stringify(value);
        text = json === undefined ? String(value) : json;
      } catch {
        text = String(value);
      }
    } else {
      text = String(value);
    }
    entries.push({ key, value: text });
  }
  return entries;
}

export function parseSymbols(text: string): string[] {
  const source = typeof text === 'string' ? text : '';
  const seen = new Set<string>();
  const result: string[] = [];
  for (const part of source.split(/[,\uFF0C\s]+/)) {
    const token = part.trim();
    if (!token || seen.has(token)) continue;
    seen.add(token);
    result.push(token);
  }
  return result;
}

export function formatSymbols(symbols: string[]): string {
  const list = Array.isArray(symbols) ? symbols : [];
  const seen = new Set<string>();
  const result: string[] = [];
  for (const raw of list) {
    if (typeof raw !== 'string') continue;
    const token = raw.trim();
    if (!token || seen.has(token)) continue;
    seen.add(token);
    result.push(token);
  }
  return result.join(', ');
}

export function withPlanDefaults(form: StartForm, plan: Plan | null): StartForm {
  if (!plan) {
    return {
      name: form.name,
      mode: form.mode,
      initial_cash: form.initial_cash,
      planIndex: form.planIndex,
      start: '',
      end_excl: '',
      symbolText: '',
      fee_bps: 0,
      slippage_bps: 0,
    };
  }
  return {
    name: form.name,
    mode: form.mode,
    initial_cash: form.initial_cash,
    planIndex: form.planIndex,
    start: plan.start,
    end_excl: plan.end_excl,
    symbolText: formatSymbols(plan.symbols),
    fee_bps: plan.fee_bps,
    slippage_bps: plan.slippage_bps,
  };
}

function parseDateMs(value: string): number | null {
  const s = typeof value === 'string' ? value.trim() : '';
  if (!s) return null;
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) {
    const ms = Date.parse(`${s}T00:00:00Z`);
    return Number.isFinite(ms) ? ms : null;
  }
  if (s.includes('T')) {
    const ms = Date.parse(s);
    return Number.isFinite(ms) ? ms : null;
  }
  return null;
}

export function validateStartForm(form: StartForm, plans: Plan[]): string[] {
  const errors: string[] = [];
  const name = typeof form.name === 'string' ? form.name.trim() : '';
  if (!name) {
    errors.push('请填写账户名称');
  } else if (name.length > 60) {
    errors.push('账户名称不能超过 60 个字符');
  }
  if (!isFiniteNumber(form.initial_cash) || form.initial_cash <= 0) {
    errors.push('初始资金必须大于 0');
  }
  const plan = Array.isArray(plans) ? plans[form.planIndex] : undefined;
  if (!plan) errors.push('请选择可用的策略方案');
  if (form.mode !== 'replay' && form.mode !== 'daily') errors.push('运行方式无效');

  const startMs = parseDateMs(form.start);
  const endMs = parseDateMs(form.end_excl);
  if (startMs === null) errors.push('起始日期格式无效（YYYY-MM-DD）');
  if (endMs === null) errors.push('结束日期格式无效（YYYY-MM-DD）');
  if (startMs !== null && endMs !== null) {
    if (startMs >= endMs) errors.push('起始日期必须早于结束日期（不含）');
    if (plan) {
      const planStartMs = parseDateMs(plan.start);
      if (planStartMs !== null && startMs < planStartMs) errors.push('起始日期不能早于方案区间开始');
      const planEndMs = parseDateMs(plan.end_excl);
      if (planEndMs !== null && endMs > planEndMs) errors.push('结束日期不能晚于方案区间结束');
    }
  }

  const symbols = parseSymbols(form.symbolText);
  if (symbols.length === 0) {
    errors.push('请至少填写一个标的');
  } else {
    const invalid = symbols.find((token) => !/^[A-Za-z0-9][A-Za-z0-9._-]*$/.test(token));
    if (invalid !== undefined) errors.push(`标的代码格式无效：${invalid}`);
    if (plan && Array.isArray(plan.symbols) && plan.symbols.length > 0) {
      const allowed = new Set(plan.symbols);
      const outside: string[] = [];
      for (const token of symbols) {
        if (!allowed.has(token) && !outside.includes(token)) outside.push(token);
      }
      if (outside.length > 0) errors.push(`标的不在方案范围内：${outside.join(', ')}`);
    }
  }

  if (!isFiniteNumber(form.fee_bps) || form.fee_bps < 0) {
    errors.push('费率必须是不小于 0 的数字');
  }
  if (!isFiniteNumber(form.slippage_bps) || form.slippage_bps < 0) {
    errors.push('滑点必须是不小于 0 的数字');
  }
  return errors;
}

export function buildStartPayload(form: StartForm, plans: Plan[]): StartPayload | null {
  const plan = Array.isArray(plans) ? plans[form.planIndex] : undefined;
  if (!plan) return null;
  return {
    name: (form.name ?? '').trim(),
    mode: form.mode,
    strategy: plan.strategy,
    strategy_sha: plan.strategy_sha,
    symbols: parseSymbols(form.symbolText),
    start: typeof form.start === 'string' ? form.start.trim() : '',
    end_excl: typeof form.end_excl === 'string' ? form.end_excl.trim() : '',
    benchmark: plan.benchmark,
    fee_bps: form.fee_bps,
    slippage_bps: form.slippage_bps,
    initial_cash: form.initial_cash,
    frequency: '1d',
  };
}

/** Display long release keys without changing the id submitted to the ledger. */
export function strategyLabel(key: string): string {
  return key.replace(/^strategy\/([^/]+)\/([a-f0-9]{12})[a-f0-9]{52}$/, '$1 · $2');
}

export function defaultStartForm(plans: Plan[]): StartForm {
  const list = Array.isArray(plans) ? plans : [];
  const first = list[0] ?? null;
  const strategy = first && typeof first.strategy === 'string' ? first.strategy : '';
  const base: StartForm = {
    name: strategy ? `${strategyLabel(strategy).slice(0, 57)} 模拟` : '新模拟盘',
    mode: 'replay',
    initial_cash: positiveFiniteOrNull(first?.initial_cash) ?? 100000,
    planIndex: list.length > 0 ? 0 : -1,
    start: '',
    end_excl: '',
    symbolText: '',
    fee_bps: 0,
    slippage_bps: 0,
  };
  return withPlanDefaults(base, first);
}

function positiveFiniteOrNull(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : null;
}

function nonEmptyString(value: unknown): value is string {
  return typeof value === 'string' && value.trim() !== '';
}

function rebuildPlanFromConfig(config: SimulationConfig, strategySha: string): Plan | null {
  if (!nonEmptyString(config.strategy) || !nonEmptyString(config.start) || !nonEmptyString(config.end_excl)) {
    return null;
  }
  const symbols = Array.isArray(config.symbols)
    ? config.symbols.filter((item): item is string => typeof item === 'string')
    : [];
  const benchmark = typeof config.benchmark === 'string' ? config.benchmark : '';
  const feeBps = isFiniteNumber(config.fee_bps) ? config.fee_bps : 0;
  const slippageBps = isFiniteNumber(config.slippage_bps) ? config.slippage_bps : 0;
  return {
    strategy: config.strategy,
    strategy_sha: strategySha,
    symbols: [...symbols],
    start: config.start,
    end_excl: config.end_excl,
    benchmark,
    fee_bps: feeBps,
    slippage_bps: slippageBps,
  };
}

export function deriveDraftFromBook(book: BookSummary, plans: Plan[]): StartDraft {
  const config: SimulationConfig =
    book.config && typeof book.config === 'object' ? book.config : {};
  const modeSource = config.mode || book.mode;
  const mode: StartDraft['mode'] = modeSource === 'daily' ? 'daily' : 'replay';
  const initialCash =
    positiveFiniteOrNull(config.initial_cash) ?? positiveFiniteOrNull(book.initial_cash) ?? 100000;
  const strategy =
    typeof config.strategy === 'string' && config.strategy ? config.strategy : book.strategy || '';
  const strategySha =
    typeof config.strategy_sha === 'string' && config.strategy_sha
      ? config.strategy_sha
      : book.strategy_sha || '';
  const list = Array.isArray(plans) ? plans : [];
  let matchedIndex = -1;
  for (let i = 0; i < list.length; i += 1) {
    const candidate = list[i];
    if (candidate && candidate.strategy === strategy && candidate.strategy_sha === strategySha) {
      matchedIndex = i;
      break;
    }
  }
  let basePlan: Plan | null = null;
  if (matchedIndex >= 0) {
    basePlan = list[matchedIndex];
  } else {
    basePlan = rebuildPlanFromConfig(config, strategySha);
  }
  let plan: Plan | null = null;
  if (basePlan) {
    const start =
      typeof config.start === 'string' && config.start.trim() !== '' ? config.start : basePlan.start;
    const endExcl =
      typeof config.end_excl === 'string' && config.end_excl.trim() !== ''
        ? config.end_excl
        : basePlan.end_excl;
    const symbols = Array.isArray(config.symbols)
      ? config.symbols.filter((item): item is string => typeof item === 'string')
      : [...basePlan.symbols];
    const feeBps = isFiniteNumber(config.fee_bps) ? config.fee_bps : basePlan.fee_bps;
    const slippageBps = isFiniteNumber(config.slippage_bps)
      ? config.slippage_bps
      : basePlan.slippage_bps;
    plan = {
      strategy: basePlan.strategy,
      strategy_sha: basePlan.strategy_sha,
      symbols,
      start,
      end_excl: endExcl,
      benchmark: basePlan.benchmark,
      fee_bps: feeBps,
      slippage_bps: slippageBps,
    };
  }
  const draft: StartDraft = {
    name: `${book.name} 副本`,
    mode,
    initial_cash: initialCash,
    plan,
  };
  return draft;
}

export function planForDraft(draft: StartDraft, plans: Plan[]): Plan | null {
  if (draft.plan) return draft.plan;
  const planIndex = (draft as StartDraft & { planIndex?: unknown }).planIndex;
  if (typeof planIndex === 'number' && Array.isArray(plans)) {
    return plans[planIndex] ?? null;
  }
  return null;
}

function extractAccountId(value: unknown): string | null {
  if (!value || typeof value !== 'object') return null;
  const id = (value as Record<string, unknown>).account_id;
  return typeof id === 'string' && id.trim() !== '' ? id : null;
}

export function accountIdFromResult(result: unknown): string | null {
  if (!result || typeof result !== 'object') return null;
  const obj = result as Record<string, unknown>;
  return (
    extractAccountId(obj) ??
    extractAccountId(obj.account) ??
    extractAccountId(obj.result) ??
    extractAccountId(obj.receipt)
  );
}
