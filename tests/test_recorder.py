"""Minute recorder: aggregation, rollover, DuckDB output.

Run:  python3 -m pytest tests/  (or  python3 tests/test_recorder.py)
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import duckdb

from entropy_arb.book import OrderBook  # noqa: E402
from entropy_arb.recorder import COLUMNS, MinuteRecorder  # noqa: E402


def set_book(book, bid, ask):
    book.apply_hl([[{"px": str(bid), "sz": "10"}],
                   [{"px": str(ask), "sz": "10"}]])


def read_rows(path):
    con = duckdb.connect(path, read_only=True)
    try:
        rows = con.execute(
            "SELECT * FROM minutes ORDER BY minute_ts").fetchall()
    finally:
        con.close()
    return [dict(zip(COLUMNS, r)) for r in rows]


def test_minute_aggregation_and_rollover():
    e_book, h_book = OrderBook(), OrderBook()
    path = os.path.join(tempfile.mkdtemp(), "minutes.duckdb")
    rec = MinuteRecorder(path, e_book, h_book, staleness_sec=1e9)

    t0 = 1_700_000_000.0            # 20s into a minute (boundary at ...020)
    # minute 1: base 10 bps rich, then 20 bps rich
    set_book(e_book, 100.09, 100.11)   # mid 100.10
    set_book(h_book, 99.99, 100.01)    # mid 100.00
    rec.sample(t0)
    set_book(e_book, 100.19, 100.21)   # mid 100.20
    rec.sample(t0 + 10)
    # next minute: back to 10 bps rich -> flushes minute 1
    set_book(e_book, 100.09, 100.11)
    rec.sample(t0 + 45)
    rec.close()                        # flushes the partial minute 2

    rows = read_rows(path)
    assert len(rows) == 2
    m1, m2 = rows
    assert m1["samples"] == 2 and m2["samples"] == 1
    assert abs(m1["premium_open_bps"] - 10.0) < 0.2
    assert abs(m1["premium_high_bps"] - 20.0) < 0.2
    assert abs(m1["premium_close_bps"] - 20.0) < 0.2
    assert abs(m1["premium_mean_bps"] - 15.0) < 0.2
    # executable edges: sell = bid_e/ask_h - 1, buy = bid_h/ask_e - 1
    assert abs(m2["sell_edge_max_bps"]
               - ((100.09 / 100.01 - 1) * 1e4)) < 0.05
    assert abs(m2["buy_edge_max_bps"]
               - ((99.99 / 100.11 - 1) * 1e4)) < 0.05
    # closes carry the last books, now at full float precision
    assert m2["base_bid"] == 100.09
    assert m2["hedge_ask"] == 100.01
    # minute_ts is a UTC timestamp, ordered
    assert m1["minute_ts"] < m2["minute_ts"]


def test_stale_books_are_skipped():
    e_book, h_book = OrderBook(), OrderBook()
    path = os.path.join(tempfile.mkdtemp(), "minutes.duckdb")
    rec = MinuteRecorder(path, e_book, h_book, staleness_sec=1e9)
    rec.sample(1_700_000_000.0)        # both books empty -> nothing recorded
    set_book(e_book, 100.0, 100.02)    # only one side fresh
    rec.sample(1_700_000_001.0)
    rec.close()
    assert rec.rows_written == 0
    assert not os.path.exists(path)    # no row, no database file


def test_append_across_minutes():
    e_book, h_book = OrderBook(), OrderBook()
    path = os.path.join(tempfile.mkdtemp(), "minutes.duckdb")
    set_book(e_book, 100.0, 100.02)
    set_book(h_book, 100.0, 100.02)
    for start in (1_700_000_000.0, 1_700_000_060.0):
        rec = MinuteRecorder(path, e_book, h_book, staleness_sec=1e9)
        rec.sample(start)
        rec.close()
    rows = read_rows(path)
    assert len(rows) == 2
    assert [r["samples"] for r in rows] == [1, 1]


def test_upsert_overwrites_same_minute():
    e_book, h_book = OrderBook(), OrderBook()
    path = os.path.join(tempfile.mkdtemp(), "minutes.duckdb")
    set_book(e_book, 100.0, 100.02)
    set_book(h_book, 100.0, 100.02)
    start = 1_700_000_000.0
    rec = MinuteRecorder(path, e_book, h_book, staleness_sec=1e9)
    rec.sample(start)
    rec.close()
    # restart mid-minute: the same minute_ts is overwritten, not appended
    set_book(e_book, 100.1, 100.12)
    rec2 = MinuteRecorder(path, e_book, h_book, staleness_sec=1e9)
    rec2.sample(start + 10)
    rec2.close()
    rows = read_rows(path)
    assert len(rows) == 1
    assert rows[0]["samples"] == 1
    assert rows[0]["base_bid"] == 100.1


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"{name:40s} OK")
