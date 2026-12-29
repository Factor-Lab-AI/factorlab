import { describe, expect, it } from 'vitest';
import type { BookSummary, NavPoint, Plan, StartDraft, StartForm } from './types';
import {
  accountColor,
  accountIdFromResult,
  buildCommonCompare,
  buildDetailChart,
  buildStartPayload,
  canPause,
  canResume,
  canStop,
  defaultStartForm,
  deriveDraftFromBook,
  errText,
  fillRows,
  fmtDate,
  fmtDateTime,
  fmtMoney,
  fmtPct,
  fmtPrice,
  fmtQty,
  formatSymbols,
  isActiveState,
  maxDrawdown,
  modeHint,
  modeLabel,
  navPoints,
  orderRows,
  parseSymbols,
  planForDraft,
  positionRows,
  positionsValue,
  shortSha,
  stateMeta,
  traceEntries,
  validateStartForm,
  withPlanDefaults,
} from './lib';

const plans: Plan[] = [
  {
    strategy: 'momentum',
    strategy_sha: 'sha-mom',
    symbols: ['AAPL', 'MSFT'],
    start: '2024-01-01',
    end_excl: '2025-01-01',
    benchmark: 'SPY',
    fee_bps: 5,
    slippage_bps: 2,
  },
  {
    strategy: 'meanrev',
    strategy_sha: 'sha-mean',
    symbols: ['TSLA'],
    start: '2024-06-01',
    end_excl: '2024-12-31',
    benchmark: 'QQQ',
    fee_bps: 1,
    slippage_bps: 0.5,
  },
];

const validForm: StartForm = {
  name: ' Demo ',
  mode: 'replay',
  initial_cash: 100000,
  planIndex: 0,
  start: '2024-03-01',
  end_excl: '2024-09-01',
  symbolText: ' AAPL , MSFT ',
  fee_bps: 5,
  slippage_bps: 2,
};

function makeBook(over: Partial<BookSummary> = {}): BookSummary {
  return {
    account_id: 'acc-1',
    name: 'Demo',
    state: 'running',
    revision: 1,
    seq: 10,
    initial_cash: 100000,
    cash: 50000,
    nav: 1.1,
    total_return: 0.1,
    strategy: 'momentum',
    strategy_sha: 'sha-mom',
    ...over,
  };
}

describe('stateMeta', () => {
  it('maps english states case-insensitively with trim', () => {
    expect(stateMeta('running')).toEqual({ label: '运行中', tone: 'ok' });
    expect(stateMeta('  RUNNING  ')).toEqual({ label: '运行中', tone: 'ok' });
    expect(stateMeta('Paused')).toEqual({ label: '已暂停', tone: 'wait' });
    expect(stateMeta('stopped')).toEqual({ label: '已停止', tone: 'neutral' });
    expect(stateMeta('completed')).toEqual({ label: '已完成', tone: 'blue' });
    expect(stateMeta('failed')).toEqual({ label: '异常', tone: 'bad' });
    expect(stateMeta('ERROR')).toEqual({ label: '异常', tone: 'bad' });
    expect(stateMeta('created')).toEqual({ label: '待启动', tone: 'neutral' });
    expect(stateMeta('idle')).toEqual({ label: '空闲', tone: 'neutral' });
  });

  it('accepts chinese state values directly', () => {
    expect(stateMeta('运行中')).toEqual({ label: '运行中', tone: 'ok' });
    expect(stateMeta(' 已暂停 ')).toEqual({ label: '已暂停', tone: 'wait' });
    expect(stateMeta('已停止')).toEqual({ label: '已停止', tone: 'neutral' });
    expect(stateMeta('已完成')).toEqual({ label: '已完成', tone: 'blue' });
    expect(stateMeta('异常')).toEqual({ label: '异常', tone: 'bad' });
    expect(stateMeta('待启动')).toEqual({ label: '待启动', tone: 'neutral' });
    expect(stateMeta('空闲')).toEqual({ label: '空闲', tone: 'neutral' });
  });

  it('returns trimmed unknown non-empty strings as neutral', () => {
    expect(stateMeta('  custom_state ')).toEqual({ label: 'custom_state', tone: 'neutral' });
  });

  it('returns 未知 for empty, blank, null and undefined', () => {
    for (const value of ['', '   ', null, undefined]) {
      expect(stateMeta(value)).toEqual({ label: '未知', tone: 'neutral' });
    }
  });
});

describe('modeLabel and modeHint', () => {
  it('maps replay and daily', () => {
    expect(modeLabel('replay')).toBe('历史回放');
    expect(modeLabel('daily')).toBe('每日模拟');
    expect(modeHint('replay')).toBe('按历史事件顺序回放，可暂停、恢复与停止。');
    expect(modeHint('daily')).toBe('存档每日模拟，按交易日推进，不提供实时行情。');
  });

  it('returns other non-empty mode as-is and empty as dash', () => {
    expect(modeLabel('paper')).toBe('paper');
    expect(modeLabel('')).toBe('—');
    expect(modeLabel(null)).toBe('—');
    expect(modeLabel(undefined)).toBe('—');
    expect(modeHint('paper')).toBe('');
    expect(modeHint('')).toBe('');
    expect(modeHint(null)).toBe('');
    expect(modeHint(undefined)).toBe('');
  });
});

describe('state predicates', () => {
  it('isActiveState true for running and paused only', () => {
    expect(isActiveState('running')).toBe(true);
    expect(isActiveState(' PAUSED ')).toBe(true);
    expect(isActiveState('运行中')).toBe(true);
    expect(isActiveState('已暂停')).toBe(true);
    for (const value of ['stopped', 'completed', 'failed', 'created', 'idle', '未知', '', null, undefined]) {
      expect(isActiveState(value)).toBe(false);
    }
  });

  it('canPause only for running', () => {
    expect(canPause('running')).toBe(true);
    expect(canPause(' RUNNING ')).toBe(true);
    expect(canPause('运行中')).toBe(true);
    for (const value of ['paused', '已暂停', 'stopped', 'completed', 'failed', null, undefined]) {
      expect(canPause(value)).toBe(false);
    }
  });

  it('canResume only for paused', () => {
    expect(canResume('paused')).toBe(true);
    expect(canResume('Paused')).toBe(true);
    expect(canResume('已暂停')).toBe(true);
    for (const value of ['running', '运行中', 'stopped', 'completed', 'failed', null, undefined]) {
      expect(canResume(value)).toBe(false);
    }
  });

  it('canStop for running and paused', () => {
    expect(canStop('running')).toBe(true);
    expect(canStop('paused')).toBe(true);
    expect(canStop('运行中')).toBe(true);
    expect(canStop('已暂停')).toBe(true);
    for (const value of ['stopped', 'completed', 'failed', 'created', 'idle', null, undefined]) {
      expect(canStop(value)).toBe(false);
    }
  });
});

describe('number formatting', () => {
  it('fmtPct formats decimal returns with sign and zero without sign', () => {
    expect(fmtPct(0.0123)).toBe('+1.23%');
    expect(fmtPct(-0.005)).toBe('-0.50%');
    expect(fmtPct(0)).toBe('0.00%');
    expect(fmtPct(-0)).toBe('0.00%');
    expect(fmtPct(0.00001)).toBe('0.00%');
    expect(fmtPct(-0.00001)).toBe('0.00%');
    expect(fmtPct(0.12345, 1)).toBe('+12.3%');
    expect(fmtPct(0.1, 0)).toBe('+10%');
    expect(fmtPct(-0.00001, 0)).toBe('0%');
  });

  it('fmtPct returns dash for null, undefined and non-finite values', () => {
    for (const value of [null, undefined, Number.NaN, Infinity, -Infinity]) {
      expect(fmtPct(value)).toBe('—');
    }
  });

  it('fmtMoney formats with thousands separators and sign before dollar', () => {
    expect(fmtMoney(1234567.89)).toBe('$1,234,567.89');
    expect(fmtMoney(180000)).toBe('$180,000.00');
    expect(fmtMoney(-1)).toBe('-$1.00');
    expect(fmtMoney(0)).toBe('$0.00');
    expect(fmtMoney(-0.001)).toBe('$0.00');
    expect(fmtMoney(1234.6, 0)).toBe('$1,235');
    expect(fmtMoney(999.999)).toBe('$1,000.00');
  });

  it('fmtMoney returns dash for null, undefined and non-finite values', () => {
    for (const value of [null, undefined, Number.NaN, Infinity, -Infinity]) {
      expect(fmtMoney(value)).toBe('—');
    }
  });

  it('fmtPrice formats without currency symbol', () => {
    expect(fmtPrice(123.45)).toBe('123.45');
    expect(fmtPrice(1234.5)).toBe('1,234.50');
    expect(fmtPrice(-0.5)).toBe('-0.50');
    expect(fmtPrice(0)).toBe('0.00');
    expect(fmtPrice(-0.001)).toBe('0.00');
    expect(fmtPrice(1234.5678, 3)).toBe('1,234.568');
  });

  it('fmtPrice returns dash for null, undefined and non-finite values', () => {
    for (const value of [null, undefined, Number.NaN, Infinity, -Infinity]) {
      expect(fmtPrice(value)).toBe('—');
    }
  });

  it('fmtQty trims trailing zeros up to 4 decimals with thousands separators', () => {
    expect(fmtQty(100.5)).toBe('100.5');
    expect(fmtQty(100)).toBe('100');
    expect(fmtQty(100.5)).toBe('100.5');
    expect(fmtQty(1234567.8901)).toBe('1,234,567.8901');
    expect(fmtQty(1234.5)).toBe('1,234.5');
    expect(fmtQty(0.00004)).toBe('0');
    expect(fmtQty(-0.00004)).toBe('0');
    expect(fmtQty(-12.3)).toBe('-12.3');
    expect(fmtQty(1.23456)).toBe('1.2346');
  });

  it('fmtQty returns dash for null, undefined and non-finite values', () => {
    for (const value of [null, undefined, Number.NaN, Infinity, -Infinity]) {
      expect(fmtQty(value)).toBe('—');
    }
  });

  it('shortSha truncates without ellipsis and handles empty', () => {
    expect(shortSha('')).toBe('—');
    expect(shortSha(null)).toBe('—');
    expect(shortSha(undefined)).toBe('—');
    expect(shortSha('  ')).toBe('—');
    expect(shortSha('abc')).toBe('abc');
    expect(shortSha('12345678')).toBe('12345678');
    expect(shortSha('1234567890abcdef')).toBe('12345678');
    expect(shortSha('1234567890abcdef', 4)).toBe('1234');
    expect(shortSha('abcdef', 3)).toBe('abc');
  });
});

describe('time formatting', () => {
  it('fmtDate extracts the date portion purely from the string', () => {
    expect(fmtDate('2026-12-23T15:00:00Z')).toBe('2026-12-23');
    expect(fmtDate('2026-12-23')).toBe('2026-12-23');
    expect(fmtDate('')).toBe('—');
    expect(fmtDate(null)).toBe('—');
    expect(fmtDate(undefined)).toBe('—');
  });

  it('fmtDateTime formats UTC, explicit offsets, date-only and empty', () => {
    expect(fmtDateTime('2026-12-23T15:00:00Z')).toBe('2026-12-23 15:00 UTC');
    expect(fmtDateTime('2026-12-23T15:00:00.123+00:00')).toBe('2026-12-23 15:00 UTC');
    expect(fmtDateTime('2026-12-23T15:00:00+08:00')).toBe('2026-12-23 15:00 +08:00');
    expect(fmtDateTime('2026-12-23T15:00:00-05:00')).toBe('2026-12-23 15:00 -05:00');
    expect(fmtDateTime('2026-12-23T15:00:00.123Z')).toBe('2026-12-23 15:00 UTC');
    expect(fmtDateTime('2026-12-23T15:00:00')).toBe('2026-12-23 15:00');
    expect(fmtDateTime('2026-12-23')).toBe('2026-12-23');
    expect(fmtDateTime('')).toBe('—');
    expect(fmtDateTime(null)).toBe('—');
    expect(fmtDateTime(undefined)).toBe('—');
  });

  it('errText extracts readable messages', () => {
    expect(errText(new Error('boom'))).toBe('boom');
    expect(errText(new Error(''))).toBe('Error');
    const named = new Error('');
    named.name = 'ValidationError';
    expect(errText(named)).toBe('ValidationError');
    const nameless = new Error('');
    nameless.name = '';
    expect(errText(nameless)).toBe('请求失败');
    expect(errText('raw text')).toBe('raw text');
    expect(errText('')).toBe('请求失败');
    expect(errText(null)).toBe('请求失败');
    expect(errText(undefined)).toBe('请求失败');
    expect(errText(42)).toBe('42');
    expect(errText(0)).toBe('0');
    expect(errText(false)).toBe('false');
    expect(errText({ a: 1 })).toBe('[object Object]');
  });
});

describe('navPoints and drawdown', () => {
  it('filters invalid points and sorts by seq when all points have seq', () => {
    const p2: NavPoint = { seq: 2, at: '2026-01-02', nav: 102, note: 'keep' };
    const p1: NavPoint = { seq: 1, at: '2026-01-01', nav: 101 };
    const invalid: NavPoint[] = [
      { seq: 3, at: '', nav: 103 },
      { seq: 4, at: '   ', nav: 104 },
      { seq: 5, at: '2026-01-05', nav: Number.NaN },
      { seq: 6, at: '2026-01-06', nav: Infinity },
      { seq: 7, at: '2026-01-07', nav: '105' as unknown as number },
    ];
    const input = [p2, ...invalid, p1];
    const result = navPoints({ nav_history: input });
    expect(result).toEqual([p1, p2]);
    expect(result[0]).not.toBe(p1);
    expect(result[1]).not.toBe(p2);
    expect(result[1].note).toBe('keep');
    expect(input[0]).toBe(p2);
    expect(input.length).toBe(7);
  });

  it('sorts by at ascending when seq is not present on all points', () => {
    const a: NavPoint = { seq: 2, at: '2026-01-02', nav: 2 };
    const b: NavPoint = { at: '2026-01-01', nav: 1 };
    const c: NavPoint = { seq: Number.NaN, at: '2026-01-03', nav: 3 };
    const result = navPoints({ nav_history: [a, c, b] });
    expect(result.map((p) => p.at)).toEqual(['2026-01-01', '2026-01-02', '2026-01-03']);
  });

  it('falls back to a single point when history has no valid points', () => {
    expect(navPoints({ nav: 150, last_event_at: '2026-01-05' })).toEqual([{ at: '2026-01-05', nav: 150 }]);
    expect(navPoints({ nav: 150 })).toEqual([{ at: '', nav: 150 }]);
    expect(navPoints({ nav_history: [{ at: '', nav: 1 }], nav: 2, last_event_at: 'x' })).toEqual([
      { at: 'x', nav: 2 },
    ]);
    expect(navPoints({ nav: 0.5 })).toEqual([{ at: '', nav: 0.5 }]);
    expect(navPoints({ nav: null, last_event_at: 'x' })).toEqual([]);
    expect(navPoints({ nav: Number.NaN })).toEqual([]);
    expect(navPoints({})).toEqual([]);
  });

  it('maxDrawdown computes peak-to-trough drawdown ignoring invalid points', () => {
    expect(maxDrawdown([])).toBe(0);
    expect(maxDrawdown([100])).toBe(0);
    expect(maxDrawdown([100, 110, 120])).toBe(0);
    expect(maxDrawdown([100, 80, 120, 90])).toBeCloseTo(0.25, 10);
    expect(maxDrawdown([100, 50, 60])).toBeCloseTo(0.5, 10);
    expect(maxDrawdown([100, 200, 100])).toBeCloseTo(0.5, 10);
    expect(maxDrawdown([10, 9])).toBeCloseTo(0.1, 10);
    expect(maxDrawdown([0, -5, Number.NaN, Infinity, 100, 50])).toBeCloseTo(0.5, 10);
    expect(maxDrawdown([100, 0, 50])).toBeCloseTo(0.5, 10);
    expect(maxDrawdown([10, -10, Number.NaN])).toBe(0);
  });

  it('buildDetailChart returns empty shape when there are no valid points', () => {
    expect(buildDetailChart({})).toEqual({
      status: 'empty',
      axis: [],
      nav: [],
      pct: [],
      lastPct: 0,
      maxDrawdown: 0,
      benchmarkPct: null,
    });
    expect(buildDetailChart({ nav_history: [{ at: '', nav: 1 }], nav: null })).toEqual({
      status: 'empty',
      axis: [],
      nav: [],
      pct: [],
      lastPct: 0,
      maxDrawdown: 0,
      benchmarkPct: null,
    });
  });

  it('buildDetailChart treats non-positive base as empty', () => {
    const zeroBase = buildDetailChart({
      nav_history: [
        { at: '2026-01-01', nav: 0, benchmark: 1000 },
        { at: '2026-01-02', nav: 5, benchmark: 1100 },
      ],
    });
    expect(zeroBase).toEqual({
      status: 'empty',
      axis: [],
      nav: [],
      pct: [],
      lastPct: 0,
      maxDrawdown: 0,
      benchmarkPct: null,
    });
    expect(
      buildDetailChart({
        nav_history: [
          { at: '2026-01-01', nav: -1 },
          { at: '2026-01-02', nav: 5 },
        ],
      }).status,
    ).toBe('empty');
  });

  it('buildDetailChart computes normalized pct, lastPct and drawdown', () => {
    const detail = {
      nav_history: [
        { seq: 3, at: '2026-01-03', nav: 88 },
        { seq: 1, at: '2026-01-01', nav: 100 },
        { seq: 4, at: '2026-01-04', nav: 121 },
        { seq: 2, at: '2026-01-02', nav: 110 },
      ],
    };
    const chart = buildDetailChart(detail);
    expect(chart.status).toBe('ok');
    expect(chart.axis).toEqual(['2026-01-01', '2026-01-02', '2026-01-03', '2026-01-04']);
    expect(chart.nav).toEqual([100, 110, 88, 121]);
    expect(chart.pct[0]).toBe(0);
    expect(chart.pct[1]).toBeCloseTo(10, 8);
    expect(chart.pct[2]).toBeCloseTo(-12, 8);
    expect(chart.pct[3]).toBeCloseTo(21, 8);
    expect(chart.lastPct).toBeCloseTo(21, 8);
    expect(chart.maxDrawdown).toBeCloseTo(0.2, 8);
    expect(chart.benchmarkPct).toBeNull();
  });

  it('buildDetailChart supports fallback nav point', () => {
    const chart = buildDetailChart({ nav: 200, last_event_at: '2026-01-01' });
    expect(chart).toEqual({
      status: 'ok',
      axis: ['2026-01-01'],
      nav: [200],
      pct: [0],
      lastPct: 0,
      maxDrawdown: 0,
      benchmarkPct: null,
    });
  });

  it('buildDetailChart normalizes finite benchmarks from the first positive point', () => {
    const simple = buildDetailChart({
      nav_history: [
        { at: '2026-01-01', nav: 100, benchmark: 1000 },
        { at: '2026-01-02', nav: 110, benchmark: 1050 },
      ],
    });
    expect(simple.benchmarkPct).not.toBeNull();
    expect(simple.benchmarkPct?.[0]).toBe(0);
    expect(simple.benchmarkPct?.[1]).toBeCloseTo(5, 8);

    const chart = buildDetailChart({
      nav_history: [
        { seq: 1, at: '2026-01-01', nav: 100, benchmark: null },
        { seq: 2, at: '2026-01-02', nav: 101, benchmark: 0 },
        { seq: 3, at: '2026-01-03', nav: 102, benchmark: 1000 },
        { seq: 4, at: '2026-01-04', nav: 103, benchmark: 1050 },
        { seq: 5, at: '2026-01-05', nav: 104 },
        { seq: 6, at: '2026-01-06', nav: 105, benchmark: Number.NaN },
        { seq: 7, at: '2026-01-07', nav: 106, benchmark: 1100 },
      ],
    });
    expect(chart.benchmarkPct).not.toBeNull();
    const bp = chart.benchmarkPct ?? [];
    expect(bp).toHaveLength(7);
    expect(bp[0]).toBe(0);
    expect(bp[1]).toBe(0);
    expect(bp[2]).toBe(0);
    expect(bp[3]).toBeCloseTo(5, 8);
    expect(bp[4]).toBeCloseTo(5, 8);
    expect(bp[5]).toBeCloseTo(5, 8);
    expect(bp[6]).toBeCloseTo(10, 8);
  });

  it('buildDetailChart skips non-positive leading benchmarks and returns null with fewer than two finite points', () => {
    const skipped = buildDetailChart({
      nav_history: [
        { at: 't1', nav: 100, benchmark: 0 },
        { at: 't2', nav: 101, benchmark: -20 },
        { at: 't3', nav: 102, benchmark: 1000 },
        { at: 't4', nav: 103, benchmark: 1100 },
      ],
    });
    expect(skipped.benchmarkPct).not.toBeNull();
    expect(skipped.benchmarkPct?.[0]).toBe(0);
    expect(skipped.benchmarkPct?.[1]).toBe(0);
    expect(skipped.benchmarkPct?.[2]).toBe(0);
    expect(skipped.benchmarkPct?.[3]).toBeCloseTo(10, 8);

    expect(
      buildDetailChart({
        nav_history: [
          { at: 't1', nav: 100, benchmark: 0 },
          { at: 't2', nav: 101, benchmark: -20 },
        ],
      }).benchmarkPct,
    ).toBeNull();
    expect(
      buildDetailChart({
        nav_history: [
          { at: 't1', nav: 1 },
          { at: 't2', nav: 2 },
        ],
      }).benchmarkPct,
    ).toBeNull();
    expect(
      buildDetailChart({
        nav_history: [
          { at: 't1', nav: 1, benchmark: 1000 },
          { at: 't2', nav: 2, benchmark: null },
        ],
      }).benchmarkPct,
    ).toBeNull();
    expect(
      buildDetailChart({
        nav_history: [
          { at: 't1', nav: 1, benchmark: 1000 },
          { at: 't2', nav: 2, benchmark: Number.NaN },
        ],
      }).benchmarkPct,
    ).toBeNull();
  });
});

describe('compare helpers', () => {
  it('accountColor cycles palette and handles negative indexes', () => {
    const palette = ['#08776b', '#5476cc', '#c2662f', '#8a63c9', '#c65377', '#2380b2'];
    palette.forEach((color, index) => expect(accountColor(index)).toBe(color));
    expect(accountColor(6)).toBe('#08776b');
    expect(accountColor(7)).toBe('#5476cc');
    expect(accountColor(-1)).toBe('#2380b2');
    expect(accountColor(-6)).toBe('#08776b');
    expect(accountColor(-7)).toBe('#2380b2');
    expect(accountColor(-8)).toBe('#c65377');
    expect(accountColor(12)).toBe('#08776b');
  });

  it('buildCommonCompare returns empty when no valid input remains', () => {
    expect(buildCommonCompare([])).toEqual({
      status: 'empty',
      start: null,
      end: null,
      axis: [],
      lines: [],
    });
    expect(
      buildCommonCompare([
        { account_id: 'a', name: 'A', points: [] },
        { account_id: 'b', name: 'B', points: [{ at: '', nav: 1 }] },
      ]),
    ).toEqual({ status: 'empty', start: null, end: null, axis: [], lines: [] });
  });

  it('buildCommonCompare returns no-overlap when ranges are disjoint or touch at one instant', () => {
    const disjoint = buildCommonCompare([
      {
        account_id: 'a',
        name: 'A',
        points: [
          { at: '2026-01-01', nav: 100 },
          { at: '2026-01-03', nav: 110 },
        ],
      },
      {
        account_id: 'b',
        name: 'B',
        points: [
          { at: '2026-01-04', nav: 200 },
          { at: '2026-01-06', nav: 210 },
        ],
      },
    ]);
    expect(disjoint).toEqual({
      status: 'no-overlap',
      start: '2026-01-04',
      end: '2026-01-03',
      axis: [],
      lines: [],
    });

    const touching = buildCommonCompare([
      {
        account_id: 'a',
        name: 'A',
        points: [
          { at: '2026-01-01', nav: 100 },
          { at: '2026-01-03', nav: 110 },
        ],
      },
      {
        account_id: 'b',
        name: 'B',
        points: [
          { at: '2026-01-03', nav: 200 },
          { at: '2026-01-05', nav: 210 },
        ],
      },
    ]);
    expect(touching).toEqual({
      status: 'no-overlap',
      start: '2026-01-03',
      end: '2026-01-03',
      axis: [],
      lines: [],
    });
  });

  it('buildCommonCompare normalizes a single series', () => {
    const result = buildCommonCompare([
      {
        account_id: 'a',
        name: 'Solo',
        points: [
          { at: '2026-01-03', nav: 99 },
          { at: '2026-01-01', nav: 100 },
          { at: '2026-01-02', nav: 110 },
        ],
      },
    ]);
    expect(result.status).toBe('ok');
    expect(result.start).toBe('2026-01-01');
    expect(result.end).toBe('2026-01-03');
    expect(result.axis).toEqual(['2026-01-01', '2026-01-02', '2026-01-03']);
    expect(result.lines).toHaveLength(1);
    const line = result.lines[0];
    expect(line.account_id).toBe('a');
    expect(line.name).toBe('Solo');
    expect(line.color).toBe(accountColor(0));
    expect(line.values[0]).toBe(0);
    expect(line.values[1]).toBeCloseTo(10, 8);
    expect(line.values[2]).toBeCloseTo(-1, 8);
    expect(line.lastPct).toBeCloseTo(-1, 8);
    expect(line.carried).toEqual([]);
  });

  it('buildCommonCompare aligns on the common range with forward fill and base before start', () => {
    const result = buildCommonCompare([
      {
        account_id: 'a',
        name: 'A',
        points: [
          { at: '2026-01-01', nav: 100 },
          { at: '2026-01-02', nav: 110 },
          { at: '2026-01-03', nav: 120 },
          { at: '2026-01-05', nav: 132 },
        ],
      },
      {
        account_id: 'b',
        name: 'B',
        points: [
          { at: '2026-01-02', nav: 50 },
          { at: '2026-01-04', nav: 60 },
          { at: '2026-01-05', nav: 55 },
        ],
      },
    ]);
    expect(result.status).toBe('ok');
    expect(result.start).toBe('2026-01-02');
    expect(result.end).toBe('2026-01-05');
    expect(result.axis).toEqual(['2026-01-02', '2026-01-03', '2026-01-04', '2026-01-05']);
    expect(result.lines.map((l) => l.account_id)).toEqual(['a', 'b']);
    expect(result.lines[0].color).toBe(accountColor(0));
    expect(result.lines[1].color).toBe(accountColor(1));
    const a = result.lines[0];
    expect(a.values[0]).toBeCloseTo(0, 8);
    expect(a.values[1]).toBeCloseTo(100 * (120 / 110 - 1), 8);
    expect(a.values[2]).toBeCloseTo(100 * (120 / 110 - 1), 8);
    expect(a.values[3]).toBeCloseTo(20, 8);
    expect(a.lastPct).toBeCloseTo(20, 8);
    expect(a.carried).toEqual([2]);
    const b = result.lines[1];
    expect(b.values[0]).toBe(0);
    expect(b.values[1]).toBe(0);
    expect(b.values[2]).toBeCloseTo(20, 8);
    expect(b.values[3]).toBeCloseTo(10, 8);
    expect(b.lastPct).toBeCloseTo(10, 8);
    expect(b.carried).toEqual([1]);
  });

  it('buildCommonCompare uses the last point at or before start as base and drops invalid inputs before coloring', () => {
    const result = buildCommonCompare([
      { account_id: 'bad', name: 'Bad', points: [{ at: '', nav: 1 }] },
      {
        account_id: 'c',
        name: 'C',
        points: [
          { at: '2026-01-01', nav: 100 },
          { at: '2026-01-03', nav: 120 },
        ],
      },
      {
        account_id: 'd',
        name: 'D',
        points: [
          { at: '2026-01-02', nav: 200 },
          { at: '2026-01-03', nav: 220 },
        ],
      },
    ]);
    expect(result.status).toBe('ok');
    expect(result.start).toBe('2026-01-02');
    expect(result.end).toBe('2026-01-03');
    expect(result.axis).toEqual(['2026-01-02', '2026-01-03']);
    expect(result.lines.map((l) => l.account_id)).toEqual(['c', 'd']);
    expect(result.lines[0].color).toBe(accountColor(0));
    expect(result.lines[1].color).toBe(accountColor(1));
    expect(result.lines[0].values[0]).toBe(0);
    expect(result.lines[0].values[1]).toBeCloseTo(20, 8);
    expect(result.lines[1].values[0]).toBe(0);
    expect(result.lines[1].values[1]).toBeCloseTo(10, 8);
    expect(result.lines[0].carried).toEqual([0]);
    expect(result.lines[1].carried).toEqual([]);
  });

  it('buildCommonCompare repeats base for a series with only its start point in the common range', () => {
    const result = buildCommonCompare([
      {
        account_id: 'a',
        name: 'A',
        points: [
          { at: '2026-01-01', nav: 100 },
          { at: '2026-01-04', nav: 150 },
        ],
      },
      {
        account_id: 'b',
        name: 'B',
        points: [
          { at: '2026-01-02', nav: 200 },
          { at: '2026-01-05', nav: 250 },
        ],
      },
    ]);
    expect(result.status).toBe('ok');
    expect(result.start).toBe('2026-01-02');
    expect(result.end).toBe('2026-01-04');
    expect(result.axis).toEqual(['2026-01-02', '2026-01-04']);
    expect(result.lines[0].values[0]).toBe(0);
    expect(result.lines[0].values[1]).toBeCloseTo(50, 8);
    expect(result.lines[1].values).toEqual([0, 0]);
    expect(result.lines[1].lastPct).toBe(0);
    expect(result.lines[0].carried).toEqual([0]);
    expect(result.lines[1].carried).toEqual([1]);
  });

  it('buildCommonCompare marks carried indices where a series has no exact point', () => {
    const staggered = buildCommonCompare([
      {
        account_id: 'a',
        name: 'A',
        points: [
          { at: '2026-01-02', nav: 100 },
          { at: '2026-01-04', nav: 110 },
        ],
      },
      {
        account_id: 'b',
        name: 'B',
        points: [
          { at: '2026-01-02', nav: 200 },
          { at: '2026-01-03', nav: 210 },
          { at: '2026-01-04', nav: 220 },
        ],
      },
    ]);
    expect(staggered.axis).toEqual(['2026-01-02', '2026-01-03', '2026-01-04']);
    expect(staggered.lines[0].carried).toEqual([1]);
    expect(staggered.lines[1].carried).toEqual([]);

    const aligned = buildCommonCompare([
      {
        account_id: 'x',
        name: 'X',
        points: [
          { at: '2026-01-02', nav: 100 },
          { at: '2026-01-04', nav: 110 },
        ],
      },
      {
        account_id: 'y',
        name: 'Y',
        points: [
          { at: '2026-01-02', nav: 200 },
          { at: '2026-01-04', nav: 220 },
        ],
      },
    ]);
    expect(aligned.lines.map((l) => l.carried)).toEqual([[], []]);
  });
});

describe('positions, orders, fills and trace', () => {
  it('positionRows supports record input, normalizes fields and sorts by market value then sid', () => {
    const rows = positionRows({
      positions: {
        MSFT: {
          quantity: '5' as unknown as number,
          last_price: Number.NaN,
          market_value: null,
          stale: 1 as unknown as boolean,
          last_price_at: '',
        },
        AAPL: {
          quantity: 10,
          last_price: 150.5,
          market_value: 1505,
          stale: false,
          last_price_at: '2026-12-23T15:00:00Z',
        },
        ZERO: {
          quantity: Infinity,
          last_price: undefined,
          market_value: 0,
          stale: null as unknown as boolean,
          last_price_at: 123 as unknown as string,
        },
      },
    });
    expect(rows).toEqual([
      {
        sid: 'AAPL',
        quantity: 10,
        last_price: 150.5,
        market_value: 1505,
        stale: false,
        last_price_at: '2026-12-23T15:00:00Z',
      },
      { sid: 'ZERO', quantity: null, last_price: null, market_value: 0, stale: false, last_price_at: null },
      { sid: 'MSFT', quantity: null, last_price: null, market_value: null, stale: true, last_price_at: null },
    ]);
  });

  it('positionRows supports array input, skips invalid entries and breaks ties by sid', () => {
    const positions = [
      { sid: 'B', quantity: 1, last_price: 10, market_value: 100, last_price_at: 't', stale: true },
      { sid: 'A', quantity: 2, last_price: 20, market_value: 100, last_price_at: 't2', stale: false },
      { quantity: 3, market_value: 999 },
      null,
      { sid: '', market_value: 1000 },
    ];
    const rows = positionRows({ positions: positions as never });
    expect(rows.map((r) => r.sid)).toEqual(['A', 'B']);
    expect(rows[0].stale).toBe(false);
    expect(rows[1].stale).toBe(true);
    expect(positionRows({})).toEqual([]);
  });

  it('positionsValue sums finite market values only', () => {
    const rows = positionRows({
      positions: {
        A: { market_value: 100.5 },
        B: { market_value: 200 },
        C: { market_value: null },
        D: { market_value: Number.NaN },
        E: { market_value: Infinity },
      },
    });
    expect(positionsValue(rows)).toBeCloseTo(300.5, 10);
    expect(positionsValue([])).toBe(0);
  });

  it('orderRows copies and sorts by seq desc then at desc with missing values last', () => {
    const orders = [
      { order_id: 'a', seq: 1, at: '2026-01-01' },
      { order_id: 'b', seq: 3, at: '2026-01-02' },
      { order_id: 'c', seq: 3, at: '2026-01-03' },
      { order_id: 'd' },
      { order_id: 'e', seq: 2 },
    ];
    const result = orderRows({ orders });
    expect(result.map((o) => o.order_id)).toEqual(['c', 'b', 'e', 'a', 'd']);
    expect(result[0]).not.toBe(orders[2]);
    result[0].order_id = 'changed';
    expect(orders[2].order_id).toBe('c');
    const tied = orderRows({
      orders: [
        { order_id: 'x', seq: 1, at: 't' },
        { order_id: 'y', seq: 1, at: 't' },
      ],
    });
    expect(tied.map((o) => o.order_id)).toEqual(['x', 'y']);
    expect(orderRows({})).toEqual([]);
  });

  it('fillRows copies and sorts by seq desc then at desc with missing values last', () => {
    const fills = [
      { fill_id: 'a', seq: 1, at: '2026-01-01' },
      { fill_id: 'b', seq: 2, at: '2026-01-02' },
      { fill_id: 'c', seq: 2, at: '2026-01-03' },
      { fill_id: 'd' },
    ];
    const result = fillRows({ fills });
    expect(result.map((f) => f.fill_id)).toEqual(['c', 'b', 'a', 'd']);
    expect(result[1]).not.toBe(fills[1]);
    expect(fillRows({})).toEqual([]);
  });

  it('traceEntries returns sorted non-empty entries with compact stringification', () => {
    const row: Record<string, unknown> = {
      z: 0,
      a: 'text',
      skipEmpty: '',
      skipNull: null,
      skipUndefined: undefined,
      flagFalse: false,
      flagTrue: true,
      obj: { b: 2, a: 1 },
      arr: [1, 'x'],
      excluded: 'hidden',
    };
    const entries = traceEntries(row, ['excluded', 'notPresent']);
    expect(entries).toEqual([
      { key: 'a', value: 'text' },
      { key: 'arr', value: '[1,"x"]' },
      { key: 'flagFalse', value: 'false' },
      { key: 'flagTrue', value: 'true' },
      { key: 'obj', value: '{"b":2,"a":1}' },
      { key: 'z', value: '0' },
    ]);
  });

  it('traceEntries falls back to String when JSON.stringify fails', () => {
    const circular: Record<string, unknown> = { a: 1 };
    circular.self = circular;
    expect(traceEntries({ c: circular }, [])).toEqual([{ key: 'c', value: '[object Object]' }]);
    expect(traceEntries({ big: BigInt(10) }, [])).toEqual([{ key: 'big', value: '10' }]);
    expect(traceEntries({}, [])).toEqual([]);
    expect(traceEntries({ a: 1 }, ['a'])).toEqual([]);
  });
});

describe('symbol parsing and plan defaults', () => {
  it('parseSymbols splits on english/chinese commas and whitespace, trims and dedupes case-sensitively', () => {
    expect(parseSymbols('AAPL, MSFT，NVDA\tGOOG\nAMZN')).toEqual([
      'AAPL',
      'MSFT',
      'NVDA',
      'GOOG',
      'AMZN',
    ]);
    expect(parseSymbols('  , AAPL ,, aapl ，AAPL  ')).toEqual(['AAPL', 'aapl']);
    expect(parseSymbols('   ')).toEqual([]);
    expect(parseSymbols('')).toEqual([]);
  });

  it('formatSymbols trims, drops empties, dedupes and joins with comma space', () => {
    expect(formatSymbols([' AAPL ', 'MSFT', 'AAPL', '', '  ', 'aapl'])).toBe('AAPL, MSFT, aapl');
    expect(formatSymbols([])).toBe('');
  });

  it('withPlanDefaults fills plan fields without changing identity fields', () => {
    const input: StartForm = {
      name: 'Keep',
      mode: 'daily',
      initial_cash: 123,
      planIndex: 1,
      start: '2000-01-01',
      end_excl: '2000-02-01',
      symbolText: 'OLD',
      fee_bps: 99,
      slippage_bps: 88,
    };
    const result = withPlanDefaults(input, plans[0]);
    expect(result).toEqual({
      name: 'Keep',
      mode: 'daily',
      initial_cash: 123,
      planIndex: 1,
      start: '2024-01-01',
      end_excl: '2025-01-01',
      symbolText: 'AAPL, MSFT',
      fee_bps: 5,
      slippage_bps: 2,
    });
    expect(result).not.toBe(input);
    expect(input.start).toBe('2000-01-01');
    expect(withPlanDefaults(input, null)).toEqual({
      name: 'Keep',
      mode: 'daily',
      initial_cash: 123,
      planIndex: 1,
      start: '',
      end_excl: '',
      symbolText: '',
      fee_bps: 0,
      slippage_bps: 0,
    });
  });
});

describe('start form helpers', () => {
  it('validateStartForm returns no errors for valid forms', () => {
    expect(validateStartForm(validForm, plans)).toEqual([]);
    expect(validateStartForm({ ...validForm, mode: 'daily' }, plans)).toEqual([]);
    expect(validateStartForm({ ...validForm, name: 'a'.repeat(60) }, plans)).toEqual([]);
    expect(validateStartForm({ ...validForm, name: ` ${'a'.repeat(60)} ` }, plans)).toEqual([]);
    expect(
      validateStartForm(
        { ...validForm, planIndex: 1, start: '2024-07-01', end_excl: '2024-12-01', symbolText: 'TSLA' },
        plans,
      ),
    ).toEqual([]);
    expect(
      validateStartForm(
        { ...validForm, start: '2024-01-01', end_excl: '2025-01-01', symbolText: 'AAPL MSFT' },
        plans,
      ),
    ).toEqual([]);
    expect(validateStartForm({ ...validForm, fee_bps: 0, slippage_bps: 0 }, plans)).toEqual([]);
    expect(
      validateStartForm(
        { ...validForm, start: '2024-03-01T00:00:00Z', end_excl: '2024-09-01T12:00:00+08:00' },
        plans,
      ),
    ).toEqual([]);
  });

  it('validateStartForm reports individual errors', () => {
    expect(validateStartForm({ ...validForm, name: '   ' }, plans)).toEqual(['请填写账户名称']);
    expect(validateStartForm({ ...validForm, name: '' }, plans)).toEqual(['请填写账户名称']);
    expect(validateStartForm({ ...validForm, name: 'a'.repeat(61) }, plans)).toEqual([
      '账户名称不能超过 60 个字符',
    ]);
    for (const cash of [0, -1, Number.NaN, Infinity, -Infinity]) {
      expect(validateStartForm({ ...validForm, initial_cash: cash }, plans)).toEqual([
        '初始资金必须大于 0',
      ]);
    }
    expect(validateStartForm({ ...validForm, planIndex: -1 }, plans)).toEqual(['请选择可用的策略方案']);
    expect(validateStartForm({ ...validForm, planIndex: 2 }, plans)).toEqual(['请选择可用的策略方案']);
    expect(validateStartForm(validForm, [])).toEqual(['请选择可用的策略方案']);
    expect(validateStartForm({ ...validForm, mode: 'live' as unknown as StartForm['mode'] }, plans)).toEqual([
      '运行方式无效',
    ]);
  });

  it('validateStartForm returns all old errors in order', () => {
    expect(
      validateStartForm(
        {
          ...validForm,
          name: ' ',
          mode: 'live' as unknown as StartForm['mode'],
          initial_cash: -5,
          planIndex: 9,
        },
        plans,
      ),
    ).toEqual(['请填写账户名称', '初始资金必须大于 0', '请选择可用的策略方案', '运行方式无效']);
  });

  it('validateStartForm reports date errors and plan boundary errors', () => {
    for (const start of ['', '   ', '2024/01/01', '2024-1-1', 'not-a-date']) {
      expect(validateStartForm({ ...validForm, start }, plans)).toEqual(['起始日期格式无效（YYYY-MM-DD）']);
    }
    for (const end of ['', '   ', '2024.09.01', '2024-09-01abc']) {
      expect(validateStartForm({ ...validForm, end_excl: end }, plans)).toEqual([
        '结束日期格式无效（YYYY-MM-DD）',
      ]);
    }
    expect(
      validateStartForm({ ...validForm, start: '2024-06-01', end_excl: '2024-06-01' }, plans),
    ).toEqual(['起始日期必须早于结束日期（不含）']);
    expect(
      validateStartForm({ ...validForm, start: '2024-09-01', end_excl: '2024-03-01' }, plans),
    ).toEqual(['起始日期必须早于结束日期（不含）']);
    expect(validateStartForm({ ...validForm, start: '2023-12-31' }, plans)).toEqual([
      '起始日期不能早于方案区间开始',
    ]);
    expect(validateStartForm({ ...validForm, end_excl: '2025-01-02' }, plans)).toEqual([
      '结束日期不能晚于方案区间结束',
    ]);
    expect(
      validateStartForm({ ...validForm, start: '2023-01-01', end_excl: '2026-01-01' }, plans),
    ).toEqual(['起始日期不能早于方案区间开始', '结束日期不能晚于方案区间结束']);
    expect(
      validateStartForm(
        { ...validForm, start: '2020-01-01', end_excl: '2030-01-01' },
        [{ ...plans[0], start: 'invalid', end_excl: 'invalid' }],
      ),
    ).toEqual([]);
  });

  it('validateStartForm reports symbol errors and fee/slippage errors', () => {
    expect(validateStartForm({ ...validForm, symbolText: '' }, plans)).toEqual(['请至少填写一个标的']);
    expect(validateStartForm({ ...validForm, symbolText: ' ,  ， ' }, plans)).toEqual([
      '请至少填写一个标的',
    ]);
    expect(
      validateStartForm(
        { ...validForm, symbolText: 'AAPL, BAD$CODE' },
        [{ ...plans[0], symbols: [] }],
      ),
    ).toEqual(['标的代码格式无效：BAD$CODE']);
    expect(
      validateStartForm(
        { ...validForm, symbolText: 'AAPL, TSLA, NVDA, TSLA, MSFT' },
        plans,
      ),
    ).toEqual(['标的不在方案范围内：TSLA, NVDA']);
    expect(
      validateStartForm(
        { ...validForm, symbolText: 'BRK.B, A_B-1, 123.abc' },
        [{ ...plans[0], symbols: [] }],
      ),
    ).toEqual([]);
    for (const fee of [-1, -0.001, Number.NaN, Infinity, -Infinity]) {
      expect(validateStartForm({ ...validForm, fee_bps: fee }, plans)).toEqual([
        '费率必须是不小于 0 的数字',
      ]);
    }
    for (const slippage of [-1, -0.001, Number.NaN, Infinity, -Infinity]) {
      expect(validateStartForm({ ...validForm, slippage_bps: slippage }, plans)).toEqual([
        '滑点必须是不小于 0 的数字',
      ]);
    }
  });

  it('validateStartForm returns all errors across old and new checks in order', () => {
    const bad: StartForm = {
      name: '',
      mode: 'live' as unknown as StartForm['mode'],
      initial_cash: 0,
      planIndex: 0,
      start: 'bad',
      end_excl: '',
      symbolText: 'AAPL, BAD$, TSLA',
      fee_bps: -1,
      slippage_bps: Number.NaN,
    };
    expect(validateStartForm(bad, plans)).toEqual([
      '请填写账户名称',
      '初始资金必须大于 0',
      '运行方式无效',
      '起始日期格式无效（YYYY-MM-DD）',
      '结束日期格式无效（YYYY-MM-DD）',
      '标的代码格式无效：BAD$',
      '标的不在方案范围内：BAD$, TSLA',
      '费率必须是不小于 0 的数字',
      '滑点必须是不小于 0 的数字',
    ]);
  });

  it('buildStartPayload builds payload from form fields with fixed plan benchmark', () => {
    const form: StartForm = {
      ...validForm,
      name: '  My Book  ',
      mode: 'daily',
      initial_cash: 250000,
      planIndex: 0,
      start: ' 2024-03-01 ',
      end_excl: ' 2024-09-01 ',
      symbolText: 'MSFT, AAPL, MSFT',
      fee_bps: 7,
      slippage_bps: 3,
    };
    const payload = buildStartPayload(form, plans);
    expect(payload).toEqual({
      name: 'My Book',
      mode: 'daily',
      strategy: 'momentum',
      strategy_sha: 'sha-mom',
      symbols: ['MSFT', 'AAPL'],
      start: '2024-03-01',
      end_excl: '2024-09-01',
      benchmark: 'SPY',
      fee_bps: 7,
      slippage_bps: 3,
      initial_cash: 250000,
      frequency: '1d',
    });
    expect(payload?.symbols).not.toBe(plans[0].symbols);
    payload?.symbols.push('NEW');
    expect(plans[0].symbols).toEqual(['AAPL', 'MSFT']);
  });

  it('buildStartPayload returns null for invalid plan and does not validate other fields', () => {
    expect(buildStartPayload({ ...validForm, planIndex: -1 }, plans)).toBeNull();
    expect(buildStartPayload({ ...validForm, planIndex: 2 }, plans)).toBeNull();
    expect(buildStartPayload(validForm, [])).toBeNull();
    const built = buildStartPayload({ ...validForm, name: '  ', initial_cash: -5 }, plans);
    expect(built?.name).toBe('');
    expect(built?.initial_cash).toBe(-5);
  });

  it('defaultStartForm picks first plan strategy and plan defaults or safe empty defaults', () => {
    expect(defaultStartForm([])).toEqual({
      name: '新模拟盘',
      mode: 'replay',
      initial_cash: 100000,
      planIndex: -1,
      start: '',
      end_excl: '',
      symbolText: '',
      fee_bps: 0,
      slippage_bps: 0,
    });
    expect(defaultStartForm(plans)).toEqual({
      name: 'momentum 模拟',
      mode: 'replay',
      initial_cash: 100000,
      planIndex: 0,
      start: '2024-01-01',
      end_excl: '2025-01-01',
      symbolText: 'AAPL, MSFT',
      fee_bps: 5,
      slippage_bps: 2,
    });
    expect(defaultStartForm([{ ...plans[0], strategy: '' }])).toEqual({
      name: '新模拟盘',
      mode: 'replay',
      initial_cash: 100000,
      planIndex: 0,
      start: '2024-01-01',
      end_excl: '2025-01-01',
      symbolText: 'AAPL, MSFT',
      fee_bps: 5,
      slippage_bps: 2,
    });
  });
});

describe('deriveDraftFromBook, planForDraft and accountIdFromResult', () => {
  it('deriveDraftFromBook matches a plan using config fields first', () => {
    const draft = deriveDraftFromBook(
      makeBook({
        initial_cash: 50000,
        mode: 'replay',
        config: { strategy: 'meanrev', strategy_sha: 'sha-mean', initial_cash: 250000, mode: 'daily' },
      }),
      plans,
    );
    expect(draft.name).toBe('Demo 副本');
    expect(draft.mode).toBe('daily');
    expect(draft.initial_cash).toBe(250000);
    expect(draft.plan).toEqual(plans[1]);
    expect(draft.plan).not.toBe(plans[1]);
  });

  it('deriveDraftFromBook falls back to book strategy fields and defaults', () => {
    const draft = deriveDraftFromBook(makeBook(), plans);
    expect(draft.name).toBe('Demo 副本');
    expect(draft.mode).toBe('replay');
    expect(draft.initial_cash).toBe(100000);
    expect(draft.plan).toEqual(plans[0]);
    expect(draft.plan).not.toBe(plans[0]);
    expect(Object.prototype.hasOwnProperty.call(draft, 'planIndex')).toBe(false);
  });

  it('deriveDraftFromBook overrides plan copy with config params but keeps base plan fields', () => {
    const draft = deriveDraftFromBook(
      makeBook({
        initial_cash: 50000,
        config: {
          strategy: 'momentum',
          strategy_sha: 'sha-mom',
          start: '2024-03-01',
          end_excl: '2024-09-01',
          symbols: ['MSFT', 7 as unknown as string, 'NVDA'],
          benchmark: 'QQQ',
          fee_bps: 9,
          slippage_bps: 0,
        },
      }),
      plans,
    );
    expect(draft.plan).toEqual({
      strategy: 'momentum',
      strategy_sha: 'sha-mom',
      symbols: ['MSFT', 'NVDA'],
      start: '2024-03-01',
      end_excl: '2024-09-01',
      benchmark: 'SPY',
      fee_bps: 9,
      slippage_bps: 0,
    });
    expect(draft.plan).not.toBe(plans[0]);
    expect(plans[0].start).toBe('2024-01-01');
    expect(plans[0].symbols).toEqual(['AAPL', 'MSFT']);
    expect(plans[0].fee_bps).toBe(5);

    const emptySymbols = deriveDraftFromBook(makeBook({ config: { symbols: [] } }), plans);
    expect(emptySymbols.plan?.symbols).toEqual([]);

    const fallback = deriveDraftFromBook(
      makeBook({
        config: {
          start: '   ',
          end_excl: '',
          fee_bps: Number.NaN,
          slippage_bps: Infinity,
        },
      }),
      plans,
    );
    expect(fallback.plan).toEqual(plans[0]);
  });

  it('deriveDraftFromBook resolves mode and initial cash fallbacks', () => {
    expect(deriveDraftFromBook(makeBook({ mode: 'daily' }), plans).mode).toBe('daily');
    expect(deriveDraftFromBook(makeBook({ mode: 'daily', config: { mode: 'replay' } }), plans).mode).toBe(
      'replay',
    );
    expect(deriveDraftFromBook(makeBook({ config: { mode: 'other' } }), plans).mode).toBe('replay');
    expect(
      deriveDraftFromBook(makeBook({ config: { initial_cash: 0 }, initial_cash: 80000 }), plans).initial_cash,
    ).toBe(80000);
    expect(
      deriveDraftFromBook(makeBook({ config: { initial_cash: -5 }, initial_cash: 0 }), plans).initial_cash,
    ).toBe(100000);
    expect(
      deriveDraftFromBook(makeBook({ config: { initial_cash: Number.NaN }, initial_cash: Number.NaN }), plans)
        .initial_cash,
    ).toBe(100000);
    expect(
      deriveDraftFromBook(makeBook({ config: { initial_cash: Infinity }, initial_cash: 120000 }), plans)
        .initial_cash,
    ).toBe(120000);
  });

  it('deriveDraftFromBook rebuilds a plan from config when no existing plan matches', () => {
    const book = makeBook({
      strategy: 'other',
      strategy_sha: 'sha-book',
      config: {
        strategy: 'custom',
        symbols: ['TSLA', 42 as unknown as string, 'NVDA'],
        start: '2020-01-01',
        end_excl: '2021-01-01',
        benchmark: 7 as unknown as string,
        fee_bps: 3.5,
        slippage_bps: Number.NaN,
        initial_cash: 75000,
        mode: 'daily',
      },
    });
    const draft = deriveDraftFromBook(book, plans);
    expect(draft.mode).toBe('daily');
    expect(draft.initial_cash).toBe(75000);
    expect(draft.plan).toEqual({
      strategy: 'custom',
      strategy_sha: 'sha-book',
      symbols: ['TSLA', 'NVDA'],
      start: '2020-01-01',
      end_excl: '2021-01-01',
      benchmark: '',
      fee_bps: 3.5,
      slippage_bps: 0,
    });
    expect(draft.plan).not.toBeNull();
  });

  it('deriveDraftFromBook rebuilds with full config including symbols fallback and explicit sha', () => {
    const book = makeBook({
      strategy: 'other',
      strategy_sha: 'sha-book',
      config: {
        strategy: 'custom',
        strategy_sha: 'sha-custom',
        symbols: 'not-an-array' as unknown as string[],
        start: '2020-01-01',
        end_excl: '2021-01-01',
        benchmark: 'IWM',
        fee_bps: 2,
        slippage_bps: 1,
      },
    });
    const draft = deriveDraftFromBook(book, plans);
    expect(draft.plan).toEqual({
      strategy: 'custom',
      strategy_sha: 'sha-custom',
      symbols: [],
      start: '2020-01-01',
      end_excl: '2021-01-01',
      benchmark: 'IWM',
      fee_bps: 2,
      slippage_bps: 1,
    });
  });

  it('deriveDraftFromBook leaves plan null when rebuild is not possible', () => {
    const cases = [
      { start: '2020-01-01', end_excl: '2021-01-01' },
      { strategy: 'custom', start: '2020-01-01' },
      { strategy: 'custom', end_excl: '2021-01-01' },
      { strategy: '   ', start: '2020-01-01', end_excl: '2021-01-01' },
      { strategy: '', start: '2020-01-01', end_excl: '2021-01-01' },
    ];
    for (const config of cases) {
      const draft = deriveDraftFromBook(
        makeBook({ strategy: 'other', strategy_sha: 'sha-other', config }),
        plans,
      );
      expect(draft.plan).toBeNull();
    }
  });

  it('planForDraft prefers draft.plan then falls back to plans planIndex', () => {
    const plain: StartDraft = { name: 'x', mode: 'replay', initial_cash: 1, plan: plans[1] };
    expect(planForDraft(plain, plans)).toBe(plans[1]);
    expect(planForDraft(plain, [])).toBe(plans[1]);

    const indexed: StartDraft & { planIndex: number } = {
      name: 'x',
      mode: 'replay',
      initial_cash: 1,
      plan: null,
      planIndex: 1,
    };
    expect(planForDraft(indexed, plans)).toBe(plans[1]);
    const tooHigh: StartDraft & { planIndex: number } = { ...indexed, planIndex: 5 };
    const negative: StartDraft & { planIndex: number } = { ...indexed, planIndex: -1 };
    expect(planForDraft(tooHigh, plans)).toBeNull();
    expect(planForDraft(negative, plans)).toBeNull();
    expect(planForDraft(indexed, [])).toBeNull();

    const noIndex: StartDraft = { name: 'x', mode: 'replay', initial_cash: 1, plan: null };
    expect(planForDraft(noIndex, plans)).toBeNull();
  });

  it('accountIdFromResult extracts account_id in priority order and ignores invalid shapes', () => {
    expect(accountIdFromResult({ account_id: 'a1' })).toBe('a1');
    expect(accountIdFromResult({ account: { account_id: 'a2' } })).toBe('a2');
    expect(accountIdFromResult({ result: { account_id: 'a3' } })).toBe('a3');
    expect(accountIdFromResult({ receipt: { account_id: 'a4' } })).toBe('a4');
    expect(
      accountIdFromResult({
        account_id: 'top',
        account: { account_id: 'a2' },
        result: { account_id: 'a3' },
        receipt: { account_id: 'a4' },
      }),
    ).toBe('top');
    expect(
      accountIdFromResult({
        account: { account_id: 'a2' },
        result: { account_id: 'a3' },
        receipt: { account_id: 'a4' },
      }),
    ).toBe('a2');
    expect(accountIdFromResult({ result: { account_id: 'a3' }, receipt: { account_id: 'a4' } })).toBe('a3');
    expect(
      accountIdFromResult({
        account_id: '   ',
        account: { account_id: '' },
        result: { account_id: 123 },
        receipt: { account_id: 'ok' },
      }),
    ).toBe('ok');
    for (const input of [
      null,
      undefined,
      0,
      'text',
      true,
      {},
      [],
      { account_id: 5 },
      { account: null, result: null, receipt: 'nope' },
    ]) {
      expect(accountIdFromResult(input)).toBeNull();
    }
  });
});
