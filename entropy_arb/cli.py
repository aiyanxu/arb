"""entropy-arb command-line interface — the `arb` console script.

Subcommands:

    arb live       run the strategy (Rich dashboard by default; --no-dashboard
                   for plain logs). Sends real orders — needs .env credentials.
    arb record     collect minute data only; no strategy, no credentials.
    arb analyze    suggest thresholds from the recorded DuckDB data.

Markets can be given on the command line (--symbol/--base/--hedge) or in
config.yaml under `markets:`; command-line flags win over the config values.

python3 main.py is a thin shim that forwards to main() here, so the old
`python3 main.py …` usage keeps working unchanged.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import signal
import sys

from . import analyze
from .config import VENUES, ConfigError, load_config
from .engine import Engine


def setup_logging(level: str, log_file: str = None,
                  extra_handler: logging.Handler = None) -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, level, logging.INFO))
    fmt = logging.Formatter(
        "%(asctime)s.%(msecs)03d %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S")
    if log_file:
        d = os.path.dirname(log_file)
        if d:
            os.makedirs(d, exist_ok=True)
        h = logging.FileHandler(log_file)
    else:
        h = logging.StreamHandler()
    h.setFormatter(fmt)
    root.addHandler(h)
    if extra_handler is not None:
        root.addHandler(extra_handler)
    logging.getLogger("websockets").setLevel(logging.WARNING)


async def amain(cfg, record_only: bool, use_dashboard: bool, force_tty: bool,
                log_buffer, lang: str) -> None:
    eng = Engine(cfg, record_only=record_only)
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, eng.request_stop)
    if not use_dashboard:
        await eng.run()
        return
    from .dashboard import Dashboard
    dash = Dashboard(eng, log_buffer, cfg.log_file, force_terminal=force_tty,
                     lang=lang)
    dash_task = asyncio.create_task(dash.run(), name="dashboard")
    try:
        await eng.run()
    finally:
        eng.request_stop()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(dash_task, timeout=5)
        if not dash_task.done():
            dash_task.cancel()


def _add_market_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--symbol", default=None,
                   help="symbol traded on both venues, e.g. SNDK (defaults to "
                        "markets.symbol) / 两个交易所共同交易的品种（缺省取 "
                        "markets.symbol）")
    p.add_argument("--base", default=None, choices=VENUES, metavar="VENUE",
                   help=f"base venue, one of: {', '.join(VENUES)} (defaults to "
                        f"markets.base, then entropy) / 基准腿（缺省取 "
                        f"markets.base，再缺省 entropy），四选一")
    p.add_argument("--hedge", default=None, choices=VENUES, metavar="VENUE",
                   help=f"hedge venue, one of: {', '.join(VENUES)} (defaults "
                        f"to markets.hedge) / 对冲腿（缺省取 markets.hedge），"
                        f"四选一")
    p.add_argument("--config", default="config.yaml",
                   help="strategy config (default: config.yaml)")
    p.add_argument("--symbols", default="symbol.yaml",
                   help="per-venue symbol mapping (default: symbol.yaml)")
    p.add_argument("--env-file", default=".env",
                   help="credentials file (default: .env)")


def _add_run_args(p: argparse.ArgumentParser) -> None:
    _add_market_args(p)
    p.add_argument("--cn", action="store_true",
                   help="display the dashboard in Chinese / 仪表盘使用中文")
    disp = p.add_mutually_exclusive_group()
    disp.add_argument("--dashboard", action="store_true",
                      help="force the Rich dashboard even without a tty")
    disp.add_argument("--no-dashboard", action="store_true",
                      help="plain console logs instead of the dashboard")


def run_bot(args, record_only: bool) -> int:
    try:
        cfg = load_config(args.config, args.env_file,
                          symbol_file=args.symbols,
                          symbol=args.symbol, base_venue=args.base,
                          hedge_venue=args.hedge)
    except ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        return 2

    use_dashboard = (cfg.dashboard or args.dashboard) and not args.no_dashboard
    force_tty = args.dashboard
    if use_dashboard and not (sys.stdout.isatty() or force_tty):
        use_dashboard = False

    log_buffer = None
    if use_dashboard:
        try:
            from .dashboard import BufferLogHandler
        except ImportError:
            print("`rich` is not installed — falling back to plain logs "
                  "(uv sync)", file=sys.stderr)
            use_dashboard = False
    if use_dashboard:
        log_buffer = BufferLogHandler()
        setup_logging(cfg.log_level, log_file=cfg.log_file,
                      extra_handler=log_buffer)
    else:
        setup_logging(cfg.log_level)

    try:
        asyncio.run(amain(cfg, record_only=record_only,
                          use_dashboard=use_dashboard, force_tty=force_tty,
                          log_buffer=log_buffer,
                          lang="zh" if args.cn else "en"))
    except RuntimeError as e:
        # startup failures (missing credentials, market not found, venue
        # unreachable) — a clean message, not a traceback
        print(f"startup error: {e}", file=sys.stderr)
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="arb",
        description="Two-venue perp arbitrage CLI: run the strategy (live), "
                    "collect minute data (record), or suggest thresholds "
                    "(analyze).")
    sub = p.add_subparsers(dest="command", required=True)

    live = sub.add_parser("live",
                          help="run the strategy; sends real orders "
                               "(needs .env credentials)")
    _add_run_args(live)

    rec = sub.add_parser("record",
                         help="collect minute data only; no strategy, "
                              "no credentials")
    _add_run_args(rec)

    an = sub.add_parser("analyze",
                        help="suggest thresholds from the recorded DuckDB data")
    analyze.add_arguments(an)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "analyze":
        return analyze.run(args)
    return run_bot(args, record_only=(args.command == "record"))
