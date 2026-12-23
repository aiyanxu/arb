"""Configuration: strategy from a YAML file, credentials from .env, market
selection (symbol + base/hedge venues) from the command line or config.yaml.

The split is deliberate: config.yaml holds the strategy (thresholds, sizing,
risk) and MAY also name the markets under a `markets:` section; .env holds
only secrets. Markets can be given on the command line (--symbol, --base,
--hedge) or in `markets:` — command-line flags win, config fills in the rest.
Every YAML key is validated against the schema below, so a typo is an error
rather than a setting that silently does nothing.

Threshold model (fixed numbers the user derives from recorded minute data):

    premium_bps = (base_price / hedge_price - 1) * 10_000

    SELL base / BUY hedge  fires when the executable premium
        (base bid over hedge ask) >= midline_bps + upper_bps
    BUY base / SELL hedge  fires when the executable premium
        (base ask under hedge bid) <= midline_bps - lower_bps

    Both hurdles are net of both venues' taker fees, so a full round trip
    nets >= (upper_bps + lower_bps) after fees by construction.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Dict, Optional

import yaml
from dotenv import load_dotenv

HL_API_URL = "https://api.hyperliquid.xyz"
HL_WS_URL = "wss://api.hyperliquid.xyz/ws"   # official ws — the only HL feed used

VENUES = ("entropy", "lighter", "lighter-rh", "tradexyz")

# symbol.yaml venue keys == venue identities.
SYMBOL_VENUE_KEYS = VENUES

# Venue identity -> intrinsic properties. The dex name / Lighter profile are
# part of the venue's identity, not config: entropy IS the "io" builder dex on
# Hyperliquid, trade.xyz IS the "xyz" dex, lighter-rh IS the Robinhood chain.
VENUE_SPECS = {
    "entropy":    {"kind": "hl", "label": "ENTROPY", "hl_dex": "io",
                   "fee_bps": 0.0, "orders_per_min": 120},
    "tradexyz":   {"kind": "hl", "label": "XYZ", "hl_dex": "xyz",
                   "fee_bps": 1.0, "orders_per_min": 120},
    "lighter":    {"kind": "lighter", "label": "LIGHTER",
                   "lighter_profile": "lighter",
                   "fee_bps": 0.0, "orders_per_min": 30},
    "lighter-rh": {"kind": "lighter", "label": "RH",
                   "lighter_profile": "lighter-rh",
                   "fee_bps": 0.0, "orders_per_min": 30},
}


@dataclass(frozen=True)
class LighterProfile:
    name: str
    api_url: str
    ws_url: str
    chain_id: int


# Endpoint profiles for the two supported zkLighter deployments (these match
# lighter-python's lighter.endpoint_profiles, duplicated here so --record-only
# data collection works without the SDK installed).
LIGHTER_PROFILES: Dict[str, LighterProfile] = {
    "lighter": LighterProfile(
        "mainnet", "https://mainnet.zklighter.elliot.ai",
        "wss://mainnet.zklighter.elliot.ai/stream", 304),
    "lighter-rh": LighterProfile(
        "robinhood", "https://api.rh.lighter.xyz",
        "wss://api.rh.lighter.xyz/stream", 466324),
}


@dataclass
class LighterCreds:
    account_index: Optional[int]
    api_key_index: Optional[int]
    api_private_key: Optional[str]

    @property
    def complete(self) -> bool:
        return (self.account_index is not None and self.api_key_index is not None
                and bool(self.api_private_key))


@dataclass
class HLCreds:
    private_key: Optional[str]
    account_address: Optional[str]

    @property
    def complete(self) -> bool:
        return bool(self.private_key)


@dataclass
class VenueConf:
    key: str                  # venue identity: "entropy" | "lighter" | ...
    kind: str                 # "hl" | "lighter"
    label: str                # human name for logs, e.g. "ENTROPY", "RH"
    symbol: str
    fee_bps: float
    cap_usd: float
    orders_per_min: int
    # hl
    hl_dex: str = ""
    hl_creds: Optional[HLCreds] = None
    # lighter
    lighter_profile: Optional[LighterProfile] = None
    lighter_creds: Optional[LighterCreds] = None


@dataclass
class Config:
    symbol: str
    base_venue: str
    hedge_venue: str
    symbols: Dict[str, str]      # venue_key -> resolved ticker (see symbol.yaml)
    base: VenueConf
    hedge: VenueConf
    # thresholds (the whole signal)
    midline_bps: float
    upper_bps: float
    lower_bps: float
    # sizing
    take_fraction: float
    max_order_notional: float
    min_order_notional: float
    # inventory ladder
    inventory_scale_bps: float
    inventory_floor_frac: float
    # execution
    premium_persist_sec: float
    cooldown_sec: float
    settle_timeout_sec: float
    leg_slippage_bps: float
    hedge_slippage_bps: float
    net_tolerance_base: float
    max_consecutive_errors: int
    rate_limit_pause_sec: float
    staleness_sec: float
    reconcile_sec: float
    venue_probe_sec: float
    http_keepalive_sec: float
    # recorder
    recorder_enabled: bool
    recorder_db: str
    # logging
    log_level: str
    status_interval_sec: float
    trades_csv: str
    dashboard: bool
    log_file: str
    # runtime
    hl_api_url: str = HL_API_URL
    hl_ws_url: str = HL_WS_URL

    @property
    def creds_complete(self) -> bool:
        for v in (self.base, self.hedge):
            if v.kind == "hl" and not (v.hl_creds and v.hl_creds.complete):
                return False
            if v.kind == "lighter" and not (v.lighter_creds
                                            and v.lighter_creds.complete):
                return False
        return True


# ----------------------------------------------------------------- YAML layer

# Schema: nested dict of key -> type (or nested dict). Unknown keys are errors.
_SCHEMA: Dict[str, Any] = {
    "markets": {
        "symbol": str,
        "base": str,
        "hedge": str,
    },
    "thresholds": {
        "midline_bps": float,
        "upper_bps": float,
        "lower_bps": float,
    },
    "base": {
        "taker_fee_bps": float,
        "max_position_usd": float,
        "max_orders_per_min": int,
    },
    "hedge": {
        "taker_fee_bps": float,
        "max_position_usd": float,
        "max_orders_per_min": int,
    },
    "sizing": {
        "take_fraction": float,
        "max_order_notional_usd": float,
        "min_order_notional_usd": float,
    },
    "inventory": {
        "scale_bps": float,
        "floor_frac": float,
    },
    "execution": {
        "premium_persist_sec": float,
        "cooldown_sec": float,
        "settle_timeout_sec": float,
        "leg_slippage_bps": float,
        "hedge_slippage_bps": float,
        "net_tolerance_base": float,
        "max_consecutive_errors": int,
        "rate_limit_pause_sec": float,
        "staleness_sec": float,
        "reconcile_sec": float,
        "venue_probe_sec": float,
        "http_keepalive_sec": float,
    },
    "recorder": {
        "enabled": bool,
        "path": str,
    },
    "logging": {
        "level": str,
        "status_interval_sec": float,
        "trades_csv": str,
        "dashboard": bool,
        "file": str,
    },
}


class ConfigError(ValueError):
    pass


def _validate(node: Any, schema: Dict[str, Any], path: str = "") -> None:
    if not isinstance(node, dict):
        raise ConfigError(f"'{path or '<root>'}' must be a mapping")
    for key, val in node.items():
        here = f"{path}.{key}" if path else str(key)
        if key not in schema:
            raise ConfigError(f"unknown config key '{here}' "
                              f"(valid: {', '.join(sorted(schema))})")
        want = schema[key]
        if isinstance(want, dict):
            _validate(val, want, here)
        elif want is float:
            if not isinstance(val, (int, float)) or isinstance(val, bool):
                raise ConfigError(f"'{here}' must be a number, got {val!r}")
        elif want is int:
            if not isinstance(val, int) or isinstance(val, bool):
                raise ConfigError(f"'{here}' must be an integer, got {val!r}")
        elif want is bool:
            if not isinstance(val, bool):
                raise ConfigError(f"'{here}' must be true/false, got {val!r}")
        elif want is str:
            if not isinstance(val, str):
                raise ConfigError(f"'{here}' must be a string, got {val!r}")


def _get(d: dict, section: str, key: str, default):
    return (d.get(section) or {}).get(key, default)


# ------------------------------------------------------------------ env layer

def _env_s(name: str) -> Optional[str]:
    v = os.getenv(name)
    return v.strip() if v not in (None, "") else None


def _env_i(name: str) -> Optional[int]:
    v = os.getenv(name)
    return int(v) if v not in (None, "") else None


# -------------------------------------------------------------------- loading

def _load_symbols(symbol_file: str) -> Dict[str, Dict[str, str]]:
    """Load symbol.yaml: canonical --symbol -> {venue_key: ticker}.

    A missing file is not an error — every venue then uses --symbol verbatim.
    Keys are case-sensitive and must equal --symbol exactly.
    """
    try:
        with open(symbol_file) as fh:
            raw = yaml.safe_load(fh)
    except FileNotFoundError:
        return {}
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ConfigError(f"symbol file '{symbol_file}' must be a mapping, "
                          f"got {type(raw).__name__!r}")
    out: Dict[str, Dict[str, str]] = {}
    for sym, mapping in raw.items():
        if not isinstance(sym, str) or not sym.strip():
            raise ConfigError(f"symbol file '{symbol_file}': symbol key must "
                              f"be a non-empty string, got {sym!r}")
        if not isinstance(mapping, dict):
            raise ConfigError(f"symbol file '{symbol_file}': {sym!r} must map "
                              f"to a dict of venue -> ticker")
        per: Dict[str, str] = {}
        for venue_key, val in mapping.items():
            if venue_key not in SYMBOL_VENUE_KEYS:
                raise ConfigError(
                    f"symbol file '{symbol_file}': {sym!r} has unknown venue "
                    f"key {venue_key!r} (valid: {list(SYMBOL_VENUE_KEYS)})")
            if not isinstance(val, str):
                raise ConfigError(f"symbol file '{symbol_file}': "
                                  f"{sym}.{venue_key} must be a string, got "
                                  f"{val!r}")
            ticker = val.strip()
            if not ticker:
                raise ConfigError(f"symbol file '{symbol_file}': "
                                  f"{sym}.{venue_key} must be a non-empty "
                                  f"string")
            per[venue_key] = ticker
        out[sym] = per
    return out


def _hl_creds(venue_key: str) -> HLCreds:
    if venue_key == "tradexyz":
        return HLCreds(
            _env_s("HL_PRIVATE_KEY_XYZ") or _env_s("HL_PRIVATE_KEY"),
            _env_s("HL_ACCOUNT_ADDRESS_XYZ") or _env_s("HL_ACCOUNT_ADDRESS"))
    return HLCreds(_env_s("HL_PRIVATE_KEY"), _env_s("HL_ACCOUNT_ADDRESS"))


def _lighter_creds(venue_key: str) -> LighterCreds:
    suffix = "_RH" if venue_key == "lighter-rh" else ""
    return LighterCreds(
        _env_i(f"LIGHTER{suffix}_ACCOUNT_INDEX") or _env_i("LIGHTER_ACCOUNT_INDEX"),
        _env_i(f"LIGHTER{suffix}_API_KEY_INDEX") or _env_i("LIGHTER_API_KEY_INDEX"),
        _env_s(f"LIGHTER{suffix}_API_PRIVATE_KEY") or _env_s("LIGHTER_API_PRIVATE_KEY"))


def _make_venue_conf(role: str, venue_key: str, symbol: str,
                     raw: Dict[str, Any]) -> VenueConf:
    """Build one leg's VenueConf from its venue identity + role section."""
    spec = VENUE_SPECS[venue_key]
    kwargs: Dict[str, Any] = {}
    if spec["kind"] == "hl":
        kwargs["hl_dex"] = spec["hl_dex"]
        kwargs["hl_creds"] = _hl_creds(venue_key)
    else:
        kwargs["lighter_profile"] = LIGHTER_PROFILES[spec["lighter_profile"]]
        kwargs["lighter_creds"] = _lighter_creds(venue_key)
    return VenueConf(
        key=venue_key, kind=spec["kind"], label=spec["label"], symbol=symbol,
        fee_bps=float(_get(raw, role, "taker_fee_bps", spec["fee_bps"])),
        cap_usd=float(_get(raw, role, "max_position_usd", 1000.0)),
        orders_per_min=int(_get(raw, role, "max_orders_per_min",
                                spec["orders_per_min"])),
        **kwargs)


def load_config(config_file: str = "config.yaml", env_file: str = ".env",
                symbol_file: str = "symbol.yaml", *,
                symbol: Optional[str] = None,
                base_venue: Optional[str] = None,
                hedge_venue: Optional[str] = None) -> Config:
    load_dotenv(env_file)
    try:
        with open(config_file) as fh:
            raw = yaml.safe_load(fh) or {}
    except FileNotFoundError:
        raise ConfigError(
            f"config file '{config_file}' not found — copy config.example.yaml "
            f"to config.yaml and edit it / 未找到配置文件，请先复制 "
            f"config.example.yaml 为 config.yaml 并修改")
    _validate(raw, _SCHEMA)

    # Markets resolve CLI-first, config-second, default last: an explicit
    # --symbol/--base/--hedge beats the same key under `markets:`.
    markets = raw.get("markets") or {}
    symbol = (symbol or "").strip() or str(markets.get("symbol") or "").strip()
    base_venue = (base_venue or "").strip() \
        or str(markets.get("base") or "").strip() or "entropy"
    hedge_venue = (hedge_venue or "").strip() \
        or str(markets.get("hedge") or "").strip()

    if not symbol:
        raise ConfigError("symbol is required — pass --symbol or set "
                          "markets.symbol in config.yaml, e.g. SNDK / "
                          "必须用 --symbol 或 config.yaml 的 markets.symbol "
                          "指定交易品种")
    for flag, v in (("--base", base_venue), ("--hedge", hedge_venue)):
        if v not in VENUES:
            raise ConfigError(
                f"{flag} (or markets.{flag[2:]}) must be one of {list(VENUES)}, "
                f"got {v!r} / {flag}（或 markets.{flag[2:]}）必须是 "
                f"{list(VENUES)} 之一")
    if not hedge_venue:
        raise ConfigError("hedge venue is required — pass --hedge or set "
                          "markets.hedge in config.yaml / 必须用 --hedge 或 "
                          "config.yaml 的 markets.hedge 指定对冲腿")
    if base_venue == hedge_venue:
        raise ConfigError(
            "--base and --hedge must differ / --base 与 --hedge 必须不同")

    symbols_raw = _load_symbols(symbol_file)
    symbols = {k: (symbols_raw.get(symbol) or {}).get(k) or symbol
               for k in SYMBOL_VENUE_KEYS}

    thr = raw.get("thresholds") or {}
    for k in ("midline_bps", "upper_bps", "lower_bps"):
        if k not in thr:
            raise ConfigError(f"'thresholds.{k}' is required — derive it from "
                              f"recorded minute data / 必须填写，请用采集的分钟"
                              f"数据计算后填入")
    upper, lower = float(thr["upper_bps"]), float(thr["lower_bps"])
    if upper <= 0 or lower <= 0:
        raise ConfigError("thresholds.upper_bps and lower_bps must be > 0 "
                          "(the round trip nets upper+lower bps after fees)")

    take_fraction = float(_get(raw, "sizing", "take_fraction", 0.5))
    if not 0.0 < take_fraction <= 1.0:
        raise ConfigError("sizing.take_fraction must be in (0, 1] — taking "
                          "more than the profitable depth loses money on the "
                          "tail / 必须在 (0, 1] 之间")

    base = _make_venue_conf("base", base_venue, symbols[base_venue], raw)
    hedge = _make_venue_conf("hedge", hedge_venue, symbols[hedge_venue], raw)

    return Config(
        symbol=symbol,
        base_venue=base_venue,
        hedge_venue=hedge_venue,
        symbols=symbols,
        base=base,
        hedge=hedge,
        midline_bps=float(thr["midline_bps"]),
        upper_bps=upper,
        lower_bps=lower,
        take_fraction=take_fraction,
        max_order_notional=float(_get(raw, "sizing", "max_order_notional_usd", 500.0)),
        min_order_notional=float(_get(raw, "sizing", "min_order_notional_usd", 10.0)),
        inventory_scale_bps=float(_get(raw, "inventory", "scale_bps", 10.0)),
        inventory_floor_frac=float(_get(raw, "inventory", "floor_frac", 0.5)),
        premium_persist_sec=float(_get(raw, "execution", "premium_persist_sec", 0.3)),
        cooldown_sec=float(_get(raw, "execution", "cooldown_sec", 0.0)),
        settle_timeout_sec=float(_get(raw, "execution", "settle_timeout_sec", 5.0)),
        leg_slippage_bps=float(_get(raw, "execution", "leg_slippage_bps", 50.0)),
        hedge_slippage_bps=float(_get(raw, "execution", "hedge_slippage_bps", 20.0)),
        net_tolerance_base=float(_get(raw, "execution", "net_tolerance_base", 0.001)),
        max_consecutive_errors=int(_get(raw, "execution", "max_consecutive_errors", 3)),
        rate_limit_pause_sec=float(_get(raw, "execution", "rate_limit_pause_sec", 10.0)),
        staleness_sec=float(_get(raw, "execution", "staleness_sec", 10.0)),
        reconcile_sec=float(_get(raw, "execution", "reconcile_sec", 15.0)),
        venue_probe_sec=float(_get(raw, "execution", "venue_probe_sec", 30.0)),
        http_keepalive_sec=float(_get(raw, "execution", "http_keepalive_sec", 10.0)),
        recorder_enabled=bool(_get(raw, "recorder", "enabled", True)),
        recorder_db=_get(raw, "recorder", "path", "logs/minutes.duckdb"),
        log_level=str(_get(raw, "logging", "level", "INFO")).upper(),
        status_interval_sec=float(_get(raw, "logging", "status_interval_sec", 30.0)),
        trades_csv=_get(raw, "logging", "trades_csv", "logs/trades.csv"),
        dashboard=bool(_get(raw, "logging", "dashboard", True)),
        log_file=_get(raw, "logging", "file", "logs/engine.log"),
    )
