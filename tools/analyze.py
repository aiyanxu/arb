#!/usr/bin/env python3
"""Analyze recorded minute data and suggest config.yaml thresholds
(backward-compatible shim for `arb analyze`).

Reads the DuckDB database written by the built-in recorder
(logs/minutes.duckdb by default) and prints:

  * the premium distribution (midline candidates),
  * how often each candidate upper/lower band would have fired,
  * a ready-to-paste `thresholds:` snippet.

Usage:
    python3 tools/analyze.py                    # logs/minutes.duckdb
    python3 tools/analyze.py --db path.duckdb --hours 24 --min-samples 10

The logic lives in entropy_arb/analyze.py (also `arb analyze`); this file
forwards to it so the old script path keeps working.
"""
import sys

from entropy_arb.analyze import main

if __name__ == "__main__":
    sys.exit(main())
