"""Config loading: example file, validation, CLI-selected markets.

Run:  python3 -m pytest tests/  (or  python3 tests/test_config.py)
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from entropy_arb.config import ConfigError, load_config  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
EXAMPLE = os.path.join(ROOT, "config.example.yaml")
NO_ENV = os.path.join(tempfile.gettempdir(), "entropy-arb-no-such.env")


def write_tmp(text: str) -> str:
    f = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False)
    f.write(text)
    f.close()
    return f.name


MINIMAL = """
thresholds:
  midline_bps: 5.0
  upper_bps: 4.0
  lower_bps: 3.0
"""


def load(yaml_text: str, symbol="SNDK", base="entropy", hedge="lighter-rh"):
    return load_config(write_tmp(yaml_text), NO_ENV,
                       symbol=symbol, base_venue=base, hedge_venue=hedge)


def load_sym(symbol_yaml: str, symbol="SNDK", base="entropy", hedge="lighter-rh"):
    """Load MINIMAL config with a symbol.yaml override written from text."""
    return load_config(write_tmp(MINIMAL), NO_ENV,
                       symbol_file=write_tmp(symbol_yaml),
                       symbol=symbol, base_venue=base, hedge_venue=hedge)


def test_example_config_loads():
    cfg = load_config(EXAMPLE, NO_ENV,
                      symbol="SNDK", hedge_venue="lighter-rh")
    assert cfg.symbol == "SNDK"
    assert cfg.base_venue == "entropy"
    assert cfg.base.kind == "hl" and cfg.base.hl_dex == "io"
    assert cfg.hedge_venue == "lighter-rh"
    assert cfg.hedge.kind == "lighter"
    assert cfg.hedge.lighter_profile.chain_id == 466324
    assert cfg.base.symbol == "SNDK" and cfg.hedge.symbol == "SNDK"
    assert cfg.recorder_enabled and cfg.recorder_db
    assert cfg.dashboard and cfg.log_file


def test_minimal_defaults():
    cfg = load(MINIMAL, hedge="lighter")
    assert cfg.midline_bps == 5.0 and cfg.upper_bps == 4.0 and cfg.lower_bps == 3.0
    assert cfg.base_venue == "entropy"
    assert cfg.base.kind == "hl" and cfg.base.label == "ENTROPY"
    assert cfg.hedge.label == "LIGHTER"
    assert cfg.hedge.lighter_profile.chain_id == 304
    assert cfg.take_fraction == 0.5          # defaults kick in
    assert cfg.recorder_enabled is True
    assert cfg.recorder_db == "logs/minutes.duckdb"


def test_tradexyz_hedge():
    cfg = load(MINIMAL, hedge="tradexyz")
    assert cfg.hedge.kind == "hl" and cfg.hedge.hl_dex == "xyz"
    assert cfg.hedge.label == "XYZ"


def test_base_venue():
    # base is no longer fixed to entropy — any venue can be the reference leg
    cfg = load(MINIMAL, base="tradexyz", hedge="entropy")
    assert cfg.base.kind == "hl" and cfg.base.hl_dex == "xyz"
    assert cfg.base.label == "XYZ"
    assert cfg.hedge.kind == "hl" and cfg.hedge.hl_dex == "io"
    assert cfg.hedge.label == "ENTROPY"


def test_base_equals_hedge_rejected():
    expect_error(MINIMAL, "must differ", base="lighter", hedge="lighter")


def expect_error(yaml_text: str, needle: str, **kw):
    try:
        load(yaml_text, **kw)
    except ConfigError as e:
        assert needle in str(e), f"{needle!r} not in {e}"
        return
    raise AssertionError(f"expected ConfigError containing {needle!r}")


def test_unknown_key_rejected():
    expect_error(MINIMAL + "\nthresholdz:\n  x: 1\n",
                 "unknown config key 'thresholdz'")
    expect_error(MINIMAL + "\nsizing:\n  take_fractionn: 0.5\n",
                 "sizing.take_fractionn")
    # the old entropy section was renamed to base:
    expect_error("entropy:\n  dex: io\n" + MINIMAL,
                 "unknown config key 'entropy'")
    # the old CSV recorder key was renamed to path:
    expect_error("recorder:\n  csv: logs/minutes.csv\n" + MINIMAL,
                 "unknown config key 'recorder.csv'")


def test_markets_no_longer_config_keys():
    # symbol / hedge_venue moved to --symbol / --hedge: leftovers in the
    # YAML must fail loudly, not silently override the flags
    expect_error("symbol: SNDK\n" + MINIMAL, "unknown config key 'symbol'")
    expect_error("hedge_venue: tradexyz\n" + MINIMAL,
                 "unknown config key 'hedge_venue'")


def test_bad_cli_markets():
    expect_error(MINIMAL, "--hedge", hedge="binance")
    expect_error(MINIMAL, "--base", base="binance")
    expect_error(MINIMAL, "--symbol", symbol="")


def load_markets(yaml_text: str):
    """Load config with markets resolved from the YAML (no CLI markets)."""
    return load_config(
        write_tmp(yaml_text), NO_ENV,
        symbol_file=os.path.join(tempfile.gettempdir(),
                                 "entropy-arb-no-such-symbols.yaml"))


def test_markets_from_config():
    cfg = load_markets("""
markets:
  symbol: SNDK
  base: tradexyz
  hedge: entropy
""" + MINIMAL)
    assert cfg.symbol == "SNDK"
    assert cfg.base_venue == "tradexyz" and cfg.base.hl_dex == "xyz"
    assert cfg.hedge_venue == "entropy" and cfg.hedge.hl_dex == "io"
    assert cfg.symbols["tradexyz"] == "SNDK"


def test_cli_overrides_config():
    cfg = load_config(
        write_tmp("""
markets:
  symbol: SNDK
  base: tradexyz
  hedge: entropy
""" + MINIMAL), NO_ENV,
        symbol_file=os.path.join(tempfile.gettempdir(),
                                 "entropy-arb-no-such-symbols.yaml"),
        symbol="OTHER", base_venue="entropy", hedge_venue="lighter")
    assert cfg.symbol == "OTHER"
    assert cfg.base_venue == "entropy"
    assert cfg.hedge_venue == "lighter"


def test_markets_default_base():
    cfg = load_markets("markets:\n  symbol: SNDK\n  hedge: lighter\n" + MINIMAL)
    assert cfg.base_venue == "entropy" and cfg.hedge_venue == "lighter"


def expect_markets_error(yaml_text: str, needle: str):
    try:
        load_markets(yaml_text)
    except ConfigError as e:
        assert needle in str(e), f"{needle!r} not in {e}"
        return
    raise AssertionError(f"expected ConfigError containing {needle!r}")


def test_markets_missing_pieces():
    expect_markets_error("markets:\n  symbol: SNDK\n  base: entropy\n" + MINIMAL,
                         "hedge")
    expect_markets_error("markets:\n  base: entropy\n  hedge: lighter-rh\n"
                         + MINIMAL, "symbol")
    expect_markets_error("markets:\n  symbol: SNDK\n  base: binance\n"
                         "  hedge: entropy\n" + MINIMAL, "--base")


def test_missing_thresholds():
    expect_error("recorder:\n  enabled: true\n", "thresholds.")


def test_nonpositive_band():
    expect_error("thresholds:\n"
                 "  midline_bps: 5\n  upper_bps: 0\n  lower_bps: 3\n",
                 "must be > 0")


SYMBOLS_FULL = """
SNDK:
  entropy: SNDK
  lighter: SNDK-PERP
  lighter-rh: SNDK-RH
  tradexyz: SNDK-XYZ
"""


def test_symbol_mapping_hit():
    cfg = load_sym(SYMBOLS_FULL, hedge="lighter-rh")
    assert cfg.base.symbol == "SNDK"
    assert cfg.hedge.symbol == "SNDK-RH"
    assert cfg.symbols == {"entropy": "SNDK", "lighter": "SNDK-PERP",
                           "lighter-rh": "SNDK-RH", "tradexyz": "SNDK-XYZ"}
    # the tradexyz hedge leg resolves from the same file
    cfg2 = load_sym(SYMBOLS_FULL, hedge="tradexyz")
    assert cfg2.hedge.symbol == "SNDK-XYZ"


def test_symbol_mapping_partial():
    # only the hedge venue differs; base falls back to --symbol
    cfg = load_sym("SNDK:\n  lighter-rh: SNDK-RH\n", hedge="lighter-rh")
    assert cfg.base.symbol == "SNDK"
    assert cfg.hedge.symbol == "SNDK-RH"


def test_symbol_mapping_missing_file():
    cfg = load_config(
        write_tmp(MINIMAL), NO_ENV,
        symbol_file=os.path.join(tempfile.gettempdir(),
                                 "entropy-arb-no-such-symbols.yaml"),
        symbol="SNDK", hedge_venue="lighter-rh")
    assert cfg.base.symbol == "SNDK" and cfg.hedge.symbol == "SNDK"


def test_symbol_mapping_case_sensitive():
    # lowercase key must not match --symbol SNDK
    cfg = load_sym("sndk:\n  lighter-rh: SNDK-RH\n")
    assert cfg.base.symbol == "SNDK" and cfg.hedge.symbol == "SNDK"


def expect_sym_error(symbol_yaml: str, needle: str):
    try:
        load_sym(symbol_yaml)
    except ConfigError as e:
        assert needle in str(e), f"{needle!r} not in {e}"
        return
    raise AssertionError(f"expected ConfigError containing {needle!r}")


def test_symbol_mapping_errors():
    expect_sym_error("SNDK:\n  lighter-rh: \"\"\n", "non-empty")
    expect_sym_error("SNDK:\n  binance: SNDK\n", "unknown venue key 'binance'")
    expect_sym_error("SNDK:\n  lighter-rh: 123\n", "must be a string")
    expect_sym_error("- not-a-map\n", "must be a mapping")


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"{name:40s} OK")
