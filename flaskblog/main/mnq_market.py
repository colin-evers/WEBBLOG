"""
Server-side Yahoo Finance futures OHLCV fetcher and technical indicator calculator
for the 3 Micro E-mini Index Futures (MNQ=F, MES=F, MYM=F) using Python's standard library only.
Caches daily (15-min TTL) and 15-minute intraday (3-min TTL) bars in memory and atomically on disk
with graceful stale-cache fallback if Yahoo Finance is momentarily unreachable.
"""

import json
import os
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from flask import current_app

SUPPORTED_SYMBOLS = {
    "MNQ=F": {
        "label": "MNQ",
        "name": "Micro E-mini Nasdaq-100 Continuous Futures",
        "exchange": "CME Globex",
        "point_value": 2.0,
        "slug": "mnq",
    },
    "MES=F": {
        "label": "MES",
        "name": "Micro E-mini S&P 500 Continuous Futures",
        "exchange": "CME Globex",
        "point_value": 5.0,
        "slug": "mes",
    },
    "MYM=F": {
        "label": "MYM",
        "name": "Micro E-mini Dow Jones Continuous Futures",
        "exchange": "CBOT Globex",
        "point_value": 0.5,
        "slug": "mym",
    },
}

_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
_CACHE_TTL_SECONDS = 900       # 15 minutes normal cache lifetime (daily)
_MIN_REFRESH_SECONDS = 60      # Cooldown for manual refresh button (daily)
_CACHE_15M_TTL_SECONDS = 180   # 3 minutes cache lifetime (15-min intraday)
_MIN_15M_REFRESH_SECONDS = 30  # Cooldown for manual refresh button (15-min)
_CACHE_VERSION = 2

_MEM_DAILY_CACHE = {}          # symbol -> {"fetched_at": float, "payload": dict}
_MEM_15M_CACHE = {}            # symbol -> {"fetched_at": float, "payload": dict}


def normalize_symbol(symbol):
    sym = (symbol or "MNQ=F").strip().upper()
    return sym if sym in SUPPORTED_SYMBOLS else "MNQ=F"


def _get_disk_cache_path(filename):
    try:
        return os.path.join(current_app.instance_path, filename)
    except RuntimeError:
        return None


def _load_disk_cache(filename):
    path = _get_disk_cache_path(filename)
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict) or raw.get("version") != _CACHE_VERSION:
            return None
        if not isinstance(raw.get("payload"), dict) or not raw.get("fetched_at"):
            return None
        return {"fetched_at": float(raw["fetched_at"]), "payload": raw["payload"]}
    except (OSError, ValueError, TypeError):
        return None


def _save_disk_cache(fetched_at, payload, filename):
    path = _get_disk_cache_path(filename)
    if not path:
        return
    tmp_path = None
    try:
        cache_dir = os.path.dirname(path)
        os.makedirs(cache_dir, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix="mkt_cache_", suffix=".tmp", dir=cache_dir)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(
                {"version": _CACHE_VERSION, "fetched_at": fetched_at, "payload": payload},
                f,
                separators=(",", ":"),
            )
        os.replace(tmp_path, path)
    except OSError:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def _compute_ema(bars, period):
    """Compute standard exponential moving average series aligned to bar timestamps."""
    if len(bars) < period:
        return []
    k = 2.0 / (period + 1)
    sma = sum(b["close"] for b in bars[:period]) / period
    ema = sma
    out = [{"time": bars[period - 1]["time"], "value": round(ema, 2)}]
    for b in bars[period:]:
        ema = (b["close"] - ema) * k + ema
        out.append({"time": b["time"], "value": round(ema, 2)})
    return out


def _compute_atr(bars, period=14):
    """Compute Wilder's 14-bar Average True Range (in index points)."""
    if len(bars) < period + 1:
        return None
    trs = []
    for i in range(1, len(bars)):
        hi = bars[i]["high"]
        lo = bars[i]["low"]
        prev_c = bars[i - 1]["close"]
        tr = max(hi - lo, abs(hi - prev_c), abs(lo - prev_c))
        trs.append(tr)
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = ((atr * (period - 1)) + tr) / period
    return round(atr, 2)


def _fetch_yahoo_daily(symbol):
    cfg = SUPPORTED_SYMBOLS[symbol]
    enc = urllib.parse.quote(symbol, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}?range=2y&interval=1d"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": _USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        raw = json.loads(resp.read().decode("utf-8"))

    chart = raw.get("chart") or {}
    results = chart.get("result") or []
    if not results:
        raise ValueError(f"Yahoo Finance returned empty chart result for {symbol}")

    res = results[0]
    meta = res.get("meta") or {}
    timestamps = res.get("timestamp") or []
    quote_list = (res.get("indicators") or {}).get("quote") or []
    if not timestamps or not quote_list:
        raise ValueError(f"Yahoo Finance returned no OHLCV data for {symbol}")

    q = quote_list[0]
    opens = q.get("open") or []
    highs = q.get("high") or []
    lows = q.get("low") or []
    closes = q.get("close") or []
    volumes = q.get("volume") or []

    by_date = {}
    for i, ts in enumerate(timestamps):
        if ts is None:
            continue
        o = opens[i] if i < len(opens) else None
        h = highs[i] if i < len(highs) else None
        l = lows[i] if i < len(lows) else None
        c = closes[i] if i < len(closes) else None
        v = volumes[i] if i < len(volumes) else 0
        if o is None or h is None or l is None or c is None:
            continue
        dt_str = datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")
        by_date[dt_str] = {
            "time": dt_str,
            "open": round(float(o), 2),
            "high": round(float(h), 2),
            "low": round(float(l), 2),
            "close": round(float(c), 2),
            "volume": int(v or 0),
        }

    bars = [by_date[k] for k in sorted(by_date.keys())]
    if len(bars) < 2:
        raise ValueError(f"Insufficient valid daily bars returned for {symbol}")

    ema20 = _compute_ema(bars, 20)
    ema50 = _compute_ema(bars, 50)
    ema200 = _compute_ema(bars, 200)
    atr14 = _compute_atr(bars, 14)

    latest = bars[-1]
    prev = bars[-2]
    change_pts = round(latest["close"] - prev["close"], 2)
    change_pct = round((change_pts / prev["close"]) * 100.0, 2) if prev["close"] else 0.0
    day_range = round(latest["high"] - latest["low"], 2)

    yr_slice = bars[-252:] if len(bars) >= 252 else bars
    hi_52w = round(float(meta.get("fiftyTwoWeekHigh") or max(b["high"] for b in yr_slice)), 2)
    lo_52w = round(float(meta.get("fiftyTwoWeekLow") or min(b["low"] for b in yr_slice)), 2)
    dist_52w_hi_pct = round(((latest["close"] - hi_52w) / hi_52w) * 100.0, 2) if hi_52w else 0.0

    vol_slice = [b["volume"] for b in bars[-20:] if b["volume"] > 0]
    avg_vol_20 = int(round(sum(vol_slice) / len(vol_slice))) if vol_slice else 0

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    market_ts = meta.get("regularMarketTime")
    market_time_iso = (
        datetime.fromtimestamp(int(market_ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        if market_ts
        else latest["time"]
    )

    ema200_latest = ema200[-1]["value"] if ema200 else None
    ema200_diff = round(latest["close"] - ema200_latest, 2) if ema200_latest is not None else None

    summary = {
        "symbol": symbol,
        "label": cfg["label"],
        "name": cfg["name"],
        "exchange": cfg["exchange"],
        "point_value": cfg["point_value"],
        "last_date": latest["time"],
        "last_price": latest["close"],
        "prev_close": prev["close"],
        "change_pts": change_pts,
        "change_pct": change_pct,
        "open": latest["open"],
        "high": latest["high"],
        "low": latest["low"],
        "day_range": day_range,
        "volume": latest["volume"],
        "avg_vol_20": avg_vol_20,
        "yhod": prev["high"],
        "ylod": prev["low"],
        "yhod_date": prev["time"],
        "hi_52w": hi_52w,
        "lo_52w": lo_52w,
        "dist_52w_hi_pct": dist_52w_hi_pct,
        "atr14": atr14,
        "ema20": ema20[-1]["value"] if ema20 else None,
        "ema50": ema50[-1]["value"] if ema50 else None,
        "ema200": ema200_latest,
        "ema200_diff": ema200_diff,
        "bar_count": len(bars),
        "market_time_utc": market_time_iso,
        "fetched_utc": now_iso,
        "stale": False,
        "error": None,
    }

    return {
        "interval": "1d",
        "summary": summary,
        "bars": bars,
        "ema20": ema20,
        "ema50": ema50,
        "ema200": ema200,
    }


def get_mnq_daily_data(force_refresh=False, symbol="MNQ=F"):
    """Return cached Daily futures OHLCV & indicator payload (15-min TTL, stale fallback)."""
    sym = normalize_symbol(symbol)
    cfg = SUPPORTED_SYMBOLS[sym]
    cache_file = f"{cfg['slug']}_daily_cache.json"
    now = time.time()

    entry = _MEM_DAILY_CACHE.get(sym)
    if entry is None:
        disk = _load_disk_cache(cache_file)
        if disk is not None:
            _MEM_DAILY_CACHE[sym] = disk
            entry = disk

    if entry is not None:
        age = now - entry["fetched_at"]
        if not force_refresh and age < _CACHE_TTL_SECONDS:
            return entry["payload"]
        if force_refresh and age < _MIN_REFRESH_SECONDS:
            return entry["payload"]

    try:
        payload = _fetch_yahoo_daily(sym)
        _MEM_DAILY_CACHE[sym] = {"fetched_at": now, "payload": payload}
        _save_disk_cache(now, payload, cache_file)
        return payload
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as exc:
        if entry is not None:
            stale_payload = dict(entry["payload"])
            stale_summary = dict(stale_payload.get("summary") or {})
            stale_summary["stale"] = True
            stale_summary["error"] = f"Live refresh unavailable ({exc}); displaying last cached bars."
            stale_payload["summary"] = stale_summary
            return stale_payload
        return {
            "interval": "1d",
            "summary": {
                "symbol": sym,
                "label": cfg["label"],
                "name": cfg["name"],
                "exchange": cfg["exchange"],
                "point_value": cfg["point_value"],
                "stale": True,
                "error": f"Unable to fetch {sym} daily data from Yahoo Finance: {exc}",
            },
            "bars": [],
            "ema20": [],
            "ema50": [],
            "ema200": [],
        }


def _fetch_yahoo_15m(symbol):
    cfg = SUPPORTED_SYMBOLS[symbol]
    enc = urllib.parse.quote(symbol, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}?range=1mo&interval=15m"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": _USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        raw = json.loads(resp.read().decode("utf-8"))

    chart = raw.get("chart") or {}
    results = chart.get("result") or []
    if not results:
        raise ValueError(f"Yahoo Finance returned empty 15m chart result for {symbol}")

    res = results[0]
    timestamps = res.get("timestamp") or []
    quote_list = (res.get("indicators") or {}).get("quote") or []
    if not timestamps or not quote_list:
        raise ValueError(f"Yahoo Finance returned no 15m OHLCV data for {symbol}")

    q = quote_list[0]
    opens = q.get("open") or []
    highs = q.get("high") or []
    lows = q.get("low") or []
    closes = q.get("close") or []
    volumes = q.get("volume") or []

    by_ts = {}
    for i, ts in enumerate(timestamps):
        if ts is None:
            continue
        o = opens[i] if i < len(opens) else None
        h = highs[i] if i < len(highs) else None
        l = lows[i] if i < len(lows) else None
        c = closes[i] if i < len(closes) else None
        v = volumes[i] if i < len(volumes) else 0
        if o is None or h is None or l is None or c is None:
            continue
        t_int = int(ts)
        by_ts[t_int] = {
            "time": t_int,
            "open": round(float(o), 2),
            "high": round(float(h), 2),
            "low": round(float(l), 2),
            "close": round(float(c), 2),
            "volume": int(v or 0),
        }

    bars = [by_ts[k] for k in sorted(by_ts.keys())]
    if len(bars) < 2:
        raise ValueError(f"Insufficient valid 15m bars returned for {symbol}")

    ema20 = _compute_ema(bars, 20)
    ema50 = _compute_ema(bars, 50)
    ema200 = _compute_ema(bars, 200)
    atr14 = _compute_atr(bars, 14)

    latest = bars[-1]
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    last_bar_iso = datetime.fromtimestamp(latest["time"], tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    return {
        "interval": "15m",
        "summary": {
            "symbol": symbol,
            "label": cfg["label"],
            "name": cfg["name"],
            "exchange": cfg["exchange"],
            "point_value": cfg["point_value"],
            "interval": "15m",
            "last_price": latest["close"],
            "last_bar_utc": last_bar_iso,
            "atr14": atr14,
            "ema20": ema20[-1]["value"] if ema20 else None,
            "ema50": ema50[-1]["value"] if ema50 else None,
            "ema200": ema200[-1]["value"] if ema200 else None,
            "bar_count": len(bars),
            "fetched_utc": now_iso,
            "stale": False,
            "error": None,
        },
        "bars": bars,
        "ema20": ema20,
        "ema50": ema50,
        "ema200": ema200,
    }


def get_mnq_15m_data(force_refresh=False, symbol="MNQ=F"):
    """Return cached 15-minute futures OHLCV & EMA payload (3-min TTL, stale fallback)."""
    sym = normalize_symbol(symbol)
    cfg = SUPPORTED_SYMBOLS[sym]
    cache_file = f"{cfg['slug']}_15m_cache.json"
    now = time.time()

    entry = _MEM_15M_CACHE.get(sym)
    if entry is None:
        disk = _load_disk_cache(cache_file)
        if disk is not None:
            _MEM_15M_CACHE[sym] = disk
            entry = disk

    if entry is not None:
        age = now - entry["fetched_at"]
        if not force_refresh and age < _CACHE_15M_TTL_SECONDS:
            return entry["payload"]
        if force_refresh and age < _MIN_15M_REFRESH_SECONDS:
            return entry["payload"]

    try:
        payload = _fetch_yahoo_15m(sym)
        _MEM_15M_CACHE[sym] = {"fetched_at": now, "payload": payload}
        _save_disk_cache(now, payload, cache_file)
        return payload
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as exc:
        if entry is not None:
            stale_payload = dict(entry["payload"])
            stale_summary = dict(stale_payload.get("summary") or {})
            stale_summary["stale"] = True
            stale_summary["error"] = f"Live 15m refresh unavailable ({exc}); displaying last cached bars."
            stale_payload["summary"] = stale_summary
            return stale_payload
        return {
            "interval": "15m",
            "summary": {
                "symbol": sym,
                "label": cfg["label"],
                "name": cfg["name"],
                "exchange": cfg["exchange"],
                "point_value": cfg["point_value"],
                "interval": "15m",
                "stale": True,
                "error": f"Unable to fetch {sym} 15-minute data from Yahoo Finance: {exc}",
            },
            "bars": [],
            "ema20": [],
            "ema50": [],
            "ema200": [],
        }
