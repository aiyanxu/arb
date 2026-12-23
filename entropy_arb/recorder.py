"""Automatic 1-minute orderbook data recorder.

While the bot runs (live or --record-only), both venues' actual order books
are sampled once per second and aggregated into one row per minute in a
single-file DuckDB database (logs/minutes.duckdb by default). This is the
dataset users analyze (tools/analyze.py) to choose
thresholds.midline_bps / upper_bps / lower_bps for config.yaml.

Definitions (all in bps, fees NOT included — the engine adds fees on top):

    premium    = (base_mid / hedge_mid - 1) * 1e4
                 the mid-to-mid premium of the base venue over the hedge
                 venue; its long-run center is what midline_bps hardcodes.
    sell_edge  = (base_bid / hedge_ask - 1) * 1e4
                 the EXECUTABLE premium for SELL-base/BUY-hedge; the
                 engine fires this direction when sell_edge clears
                 midline_bps + upper_bps (plus fees).
    buy_edge   = (hedge_bid / base_ask - 1) * 1e4
                 the executable premium for BUY-base/SELL-hedge; fires
                 when buy_edge clears lower_bps - midline_bps (plus fees).

Bid/ask columns are the minute's last fresh sample (close). A row is only
written for minutes with at least one sample where both books were fresh;
`samples` says how many of the ~60 seconds qualified.
"""
from __future__ import annotations

import asyncio
import logging
import math
import os
import time
from datetime import datetime, timezone
from typing import Optional

import duckdb

from .book import OrderBook

log = logging.getLogger("recorder")

# Table column order (canonical; the INSERT mirrors this exact sequence).
COLUMNS = ("minute_ts", "base_bid", "base_ask", "hedge_bid", "hedge_ask",
           "premium_open_bps", "premium_high_bps", "premium_low_bps",
           "premium_close_bps", "premium_mean_bps", "premium_std_bps",
           "sell_edge_mean_bps", "sell_edge_max_bps",
           "buy_edge_mean_bps", "buy_edge_max_bps", "samples")

# minute_ts is the primary key: re-recording a minute overwrites it, so a
# restart mid-minute never duplicates rows.
_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS minutes (
    minute_ts          TIMESTAMP PRIMARY KEY,
    base_bid           DOUBLE,
    base_ask           DOUBLE,
    hedge_bid          DOUBLE,
    hedge_ask          DOUBLE,
    premium_open_bps   DOUBLE,
    premium_high_bps   DOUBLE,
    premium_low_bps    DOUBLE,
    premium_close_bps  DOUBLE,
    premium_mean_bps   DOUBLE,
    premium_std_bps    DOUBLE,
    sell_edge_mean_bps DOUBLE,
    sell_edge_max_bps  DOUBLE,
    buy_edge_mean_bps  DOUBLE,
    buy_edge_max_bps   DOUBLE,
    samples            INTEGER
)
"""


class _MinuteAgg:
    __slots__ = ("minute", "n", "p_open", "p_high", "p_low", "p_close",
                 "p_sum", "p_sumsq", "s_sum", "s_max", "b_sum", "b_max",
                 "e_bid", "e_ask", "h_bid", "h_ask")

    def __init__(self, minute: int) -> None:
        self.minute = minute
        self.n = 0
        self.p_open = self.p_high = self.p_low = self.p_close = 0.0
        self.p_sum = self.p_sumsq = 0.0
        self.s_sum = 0.0
        self.s_max = -math.inf
        self.b_sum = 0.0
        self.b_max = -math.inf
        self.e_bid = self.e_ask = self.h_bid = self.h_ask = 0.0

    def add(self, e_bid: float, e_ask: float, h_bid: float, h_ask: float) -> None:
        e_mid = (e_bid + e_ask) / 2.0
        h_mid = (h_bid + h_ask) / 2.0
        prem = (e_mid / h_mid - 1.0) * 1e4
        sell_edge = (e_bid / h_ask - 1.0) * 1e4
        buy_edge = (h_bid / e_ask - 1.0) * 1e4
        if self.n == 0:
            self.p_open = self.p_high = self.p_low = prem
        self.n += 1
        self.p_high = max(self.p_high, prem)
        self.p_low = min(self.p_low, prem)
        self.p_close = prem
        self.p_sum += prem
        self.p_sumsq += prem * prem
        self.s_sum += sell_edge
        self.s_max = max(self.s_max, sell_edge)
        self.b_sum += buy_edge
        self.b_max = max(self.b_max, buy_edge)
        self.e_bid, self.e_ask, self.h_bid, self.h_ask = e_bid, e_ask, h_bid, h_ask

    def row(self) -> tuple:
        """One row of typed values (naive-UTC datetime + floats + int)."""
        mean = self.p_sum / self.n
        var = max(self.p_sumsq / self.n - mean * mean, 0.0)
        ts = self.minute * 60
        return (datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None),
                self.e_bid, self.e_ask, self.h_bid, self.h_ask,
                self.p_open, self.p_high, self.p_low, self.p_close,
                mean, math.sqrt(var),
                self.s_sum / self.n, self.s_max,
                self.b_sum / self.n, self.b_max,
                self.n)


class MinuteRecorder:
    def __init__(self, path: str, base_book: OrderBook, hedge_book: OrderBook,
                 staleness_sec: float, interval_sec: float = 1.0) -> None:
        self.path = path
        self.base_book = base_book
        self.hedge_book = hedge_book
        self.staleness_sec = staleness_sec
        self.interval_sec = interval_sec
        self.rows_written = 0
        self._agg: Optional[_MinuteAgg] = None
        self._con = None

    def _open(self) -> None:
        d = os.path.dirname(self.path)
        if d:
            os.makedirs(d, exist_ok=True)
        legacy = os.path.splitext(self.path)[0] + ".csv"
        if os.path.exists(legacy) and os.path.getsize(legacy) > 0:
            log.warning("%s exists from an older CSV recorder — left in place; "
                        "recording to DuckDB %s", legacy, self.path)
        self._con = duckdb.connect(self.path)
        self._con.execute(_TABLE_DDL)
        log.info("recording 1-minute orderbook data -> %s", self.path)

    def _flush_agg(self) -> None:
        if self._agg is None or self._agg.n == 0:
            self._agg = None
            return
        if self._con is None:
            self._open()
        self._con.execute(
            "INSERT OR REPLACE INTO minutes VALUES "
            f"({', '.join(['?'] * len(COLUMNS))})",
            self._agg.row())
        self.rows_written += 1
        self._agg = None

    def sample(self, now: Optional[float] = None) -> None:
        """Take one sample; call ~1/sec. Rolls the minute over as needed."""
        now = time.time() if now is None else now
        minute = int(now // 60)
        if self._agg is not None and self._agg.minute != minute:
            self._flush_agg()
        if not (self.base_book.is_fresh(self.staleness_sec)
                and self.hedge_book.is_fresh(self.staleness_sec)):
            return
        e_bid, e_ask = self.base_book.best_bid(), self.base_book.best_ask()
        h_bid, h_ask = self.hedge_book.best_bid(), self.hedge_book.best_ask()
        if None in (e_bid, e_ask, h_bid, h_ask):
            return
        if self._agg is None:
            self._agg = _MinuteAgg(minute)
        self._agg.add(e_bid, e_ask, h_bid, h_ask)

    def close(self) -> None:
        """Flush the partial minute and close the DB (call on shutdown)."""
        self._flush_agg()
        if self._con is not None:
            self._con.close()
            self._con = None

    async def run(self, stop: asyncio.Event) -> None:
        try:
            while not stop.is_set():
                try:
                    self.sample()
                except Exception:
                    log.exception("recorder sample failed")
                try:
                    await asyncio.wait_for(stop.wait(), timeout=self.interval_sec)
                except asyncio.TimeoutError:
                    pass
        finally:
            self.close()
            log.info("recorder stopped — %d minute row(s) written to %s",
                     self.rows_written, self.path)
