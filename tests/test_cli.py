"""CLI: subcommand parsing and dispatch wiring.

Run:  python3 -m pytest tests/  (or  python3 tests/test_cli.py)
"""
import argparse
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from entropy_arb import analyze  # noqa: E402
from entropy_arb.book import OrderBook  # noqa: E402
from entropy_arb.cli import build_parser  # noqa: E402
from entropy_arb.recorder import MinuteRecorder  # noqa: E402


def parse(argv):
    return build_parser().parse_args(argv)


def expect_exit(argv):
    try:
        parse(argv)
    except SystemExit as e:
        assert e.code != 0, f"expected non-zero exit, got {e.code}"
        return
    raise AssertionError(f"expected SystemExit for {argv!r}")


def test_no_subcommand_errors():
    expect_exit([])


def test_unknown_subcommand_errors():
    expect_exit(["bogus"])


def test_live_parses_markets():
    a = parse(["live", "--symbol", "SNDK", "--hedge", "lighter-rh", "--cn"])
    assert a.command == "live"
    assert a.symbol == "SNDK" and a.hedge == "lighter-rh"
    assert a.base is None and a.cn is True
    assert a.no_dashboard is False


def test_record_parses():
    a = parse(["record", "--base", "tradexyz", "--no-dashboard"])
    assert a.command == "record"
    assert a.base == "tradexyz" and a.no_dashboard is True


def test_analyze_defaults():
    a = parse(["analyze"])
    assert a.command == "analyze"
    assert a.db == "logs/minutes.duckdb"
    assert a.hours == 0.0 and a.min_samples == 10 and a.fees_bps == 0.0


def test_analyze_missing_db_returns_1():
    ns = argparse.Namespace(db=os.path.join(tempfile.mkdtemp(), "nope.duckdb"),
                            hours=0.0, min_samples=10, fees_bps=0.0)
    assert analyze.run(ns) == 1


def test_analyze_load_rows():
    eb, hb = OrderBook(), OrderBook()
    path = os.path.join(tempfile.mkdtemp(), "minutes.duckdb")
    rec = MinuteRecorder(path, eb, hb, staleness_sec=1e9)
    t0 = 1_700_000_000.0
    for i in range(3):
        bid = 100.0 + 0.01 * i
        eb.apply_hl([[{"px": str(bid + 0.05), "sz": "10"}],
                     [{"px": str(bid + 0.07), "sz": "10"}]])
        hb.apply_hl([[{"px": str(bid), "sz": "10"}],
                     [{"px": str(bid + 0.02), "sz": "10"}]])
        rec.sample(t0 + i * 60)
    rec.close()
    rows = analyze.load_rows(path, hours=0.0, min_samples=0)
    assert len(rows) == 3
    assert abs(rows[0]["prem"] - 5.0) < 0.2
    # minute_ts is the minute boundary (epoch round-tripped via TIMESTAMP)
    assert rows[0]["ts"] == (t0 // 60) * 60


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"{name:40s} OK")
