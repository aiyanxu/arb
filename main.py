#!/usr/bin/env python3
"""entropy-arb entry point (legacy flat CLI).

    # collect minute data only — no strategy, no credentials needed
    python3 main.py --record-only --symbol SNDK --hedge lighter-rh

    # LIVE trading: real orders, real money (needs .env credentials)
    python3 main.py --symbol SNDK --hedge lighter-rh

Markets can be given on the command line (--symbol/--base/--hedge) or in
config.yaml under `markets:`; command-line flags win over the config values,
and missing pieces fall back to config (base defaults to entropy).

The subcommand CLI is `arb` (live / record / analyze, see entropy_arb/cli.py);
this file is the flat backward-compatible wrapper around the same run logic,
so `python3 main.py …` keeps working unchanged.
"""
import argparse
import sys

from entropy_arb.cli import run_bot
from entropy_arb.config import VENUES


def main() -> int:
    p = argparse.ArgumentParser(
        description="Two-venue LIVE arbitrage: a base vs hedge venue picked "
                    "from entropy / Lighter mainnet / Lighter Robinhood / "
                    "trade.xyz. Without --record-only, real orders are sent.")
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
    p.add_argument("--record-only", action="store_true",
                   help="only collect minute data, run no strategy, send no "
                        "orders (needs no credentials)")
    p.add_argument("--cn", action="store_true",
                   help="display the dashboard in Chinese / 仪表盘使用中文")
    disp = p.add_mutually_exclusive_group()
    disp.add_argument("--dashboard", action="store_true",
                      help="force the Rich dashboard even without a tty")
    disp.add_argument("--no-dashboard", action="store_true",
                      help="plain console logs instead of the dashboard")
    args = p.parse_args()
    return run_bot(args, record_only=args.record_only)


if __name__ == "__main__":
    sys.exit(main())
