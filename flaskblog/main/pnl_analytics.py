"""
Server-side P&L analytics parser for WEBBLOG.
Extracts daily, monthly, annual, and weekday trade metrics directly from Post.content
in site.db using Python's standard library only (zero external dependencies).
"""

import json
import os
import re
import tempfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from flask import current_app
from sqlalchemy import func

from flaskblog import db
from flaskblog.models import Post

_STYLE_RE = re.compile(r"<style\b[^>]*>.*?</style>", re.IGNORECASE | re.DOTALL)
_COMMA_DEC_RE = re.compile(r"^\d+,\d{1,2}$")
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_LONG_DATE_RE = re.compile(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})")
_SLASH_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b")
_TIME_HOUR_RE = re.compile(r"^(\d{1,2}):\d{2}(?::\d{2})?$")

# Bump whenever analytics payload structure or parsing rules change
_CACHE_VERSION = 6

# In-memory cache invalidated automatically whenever posts are added, edited, or deleted
_CACHE_KEY = None
_CACHE_PAYLOAD = None


def _get_disk_cache_path():
    try:
        return os.path.join(current_app.instance_path, "pnl_cache.json")
    except RuntimeError:
        return None


def _load_disk_cache(expected_key):
    path = _get_disk_cache_path()
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            return None
        if raw.get("key") != list(expected_key):
            return None
        payload = raw.get("payload")
        if not isinstance(payload, dict) or "post_stats" not in payload:
            return None
        # JSON object keys are strings; restore integer post_id keys for template lookups
        payload["post_stats"] = {
            int(k): v for k, v in payload["post_stats"].items()
        }
        return payload
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _save_disk_cache(key, payload):
    path = _get_disk_cache_path()
    if not path:
        return
    tmp_path = None
    try:
        cache_dir = os.path.dirname(path)
        os.makedirs(cache_dir, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix="pnl_cache_", suffix=".tmp", dir=cache_dir)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"key": list(key), "payload": payload}, f, separators=(",", ":"))
        os.replace(tmp_path, path)
    except OSError:
        # Gracefully ignore write failures on read-only filesystems
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def _parse_money(val):
    if val is None:
        return None
    s = str(val).strip()
    if not s or s in ("-", "--", "N/A"):
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1].strip()
    elif s.startswith("-"):
        neg = True
        s = s[1:].strip()
    s = s.replace("$", "").replace(" ", "")
    if not s:
        return None
    # Repair Excel comma-as-decimal typos (e.g., "365,50" -> "365.50")
    if "," in s and "." not in s and _COMMA_DEC_RE.match(s):
        s = s.replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        num = float(s)
        return -num if neg else num
    except ValueError:
        return None


def _parse_date_info(s):
    """Return (last_date, is_range) parsed from a session title or table date cell."""
    s = " ".join(s.split()).strip()
    m = _ISO_DATE_RE.findall(s)
    if m:
        parsed = []
        for tok in m:
            try:
                parsed.append(datetime.strptime(tok, "%Y-%m-%d").date())
            except ValueError:
                pass
        if parsed:
            return parsed[-1], (len(parsed) >= 2 and parsed[-1] != parsed[0])
    m2 = _LONG_DATE_RE.search(s)
    if m2:
        for fmt in ("%B %d, %Y", "%b %d, %Y"):
            try:
                return (
                    datetime.strptime(
                        f"{m2.group(1)} {m2.group(2)}, {m2.group(3)}", fmt
                    ).date(),
                    False,
                )
            except ValueError:
                pass
    m3 = _SLASH_DATE_RE.search(s)
    if m3:
        try:
            yr = int(m3.group(3))
            if yr < 100:
                yr += 2000
            return date(yr, int(m3.group(1)), int(m3.group(2))), False
        except ValueError:
            pass
    return None, False


def _parse_date_str(s):
    d, _ = _parse_date_info(s)
    return d


def _parse_time_hour(s):
    if not s:
        return None
    m = _TIME_HOUR_RE.match(s.strip())
    if not m:
        return None
    hr = int(m.group(1))
    return hr if 0 <= hr <= 23 else None


def _resolve_globex_trade_date(raw_date, is_date_range, trades):
    """Map a session's calendar date + trade open times to its CME Globex trading day.

    CME Globex sessions begin at 18:00 EST (6:00 PM) the prior evening for the
    following trading day:
      - Range titles ('YYYY-MM-DD to YYYY-MM-DD') already crossed midnight, so
        the end date is the trading day.
      - Single-date evening sessions whose trades start at >= 18:00 EST (or any
        Sunday session) belong to the following calendar trading day (+1 day).
      - Single-date premarket/RTH sessions starting before 18:00 EST stay on raw_date.
    """
    if raw_date is None:
        return None
    if is_date_range:
        return raw_date
    first_hr = None
    for t in trades:
        if t.get("open_hour") is not None:
            first_hr = t["open_hour"]
            break
    if (first_hr is not None and first_hr >= 18) or raw_date.weekday() == 6:
        return raw_date + timedelta(days=1)
    return raw_date


def _parse_wkid(wkid):
    if wkid and len(wkid) == 6 and wkid.isdigit():
        try:
            return datetime.strptime(wkid, "%m%d%y").date()
        except ValueError:
            return None
    return None


class _PostTableParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.events = []
        self.in_session_title = False
        self.session_buf = []
        self.in_tr = False
        self.in_cell = False
        self.cur_row = []
        self.cur_cell = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t == "div":
            for k, v in attrs:
                if k == "class" and v and "session-title" in v:
                    self.in_session_title = True
                    self.session_buf = []
                    break
        elif t == "tr":
            self.in_tr = True
            self.cur_row = []
        elif t in ("td", "th") and self.in_tr:
            self.in_cell = True
            self.cur_cell = []

    def handle_endtag(self, tag):
        t = tag.lower()
        if t == "div" and self.in_session_title:
            self.in_session_title = False
            txt = " ".join("".join(self.session_buf).split())
            if txt:
                self.events.append(("session_title", txt))
        elif t in ("td", "th") and self.in_cell:
            self.in_cell = False
            txt = " ".join("".join(self.cur_cell).split())
            self.cur_row.append(txt)
        elif t == "tr" and self.in_tr:
            self.in_tr = False
            if any(c for c in self.cur_row):
                self.events.append(("row", self.cur_row))

    def handle_data(self, data):
        if self.in_session_title:
            self.session_buf.append(data)
        elif self.in_cell:
            self.cur_cell.append(data)


def _compute_cache_key():
    row = db.session.query(
        func.count(Post.id),
        func.max(Post.id),
        func.sum(func.length(Post.content)),
    ).first()
    if not row:
        return (_CACHE_VERSION, 0, 0, 0)
    return (_CACHE_VERSION, int(row[0] or 0), int(row[1] or 0), int(row[2] or 0))


def _parse_all_days():
    posts = (
        db.session.query(Post.id, Post.title, Post.teaser_wkid, Post.content)
        .order_by(Post.id.asc())
        .all()
    )

    raw_days = []
    for pid, title, wkid, content in posts:
        if not content:
            continue
        wk_dt = _parse_wkid(wkid)
        cleaned = _STYLE_RE.sub("", content)
        parser = _PostTableParser()
        parser.feed(cleaned)

        # Collect each independent session with its raw header date before applying
        # CME Globex 18:00 EST trading-day assignment once trade open times are parsed.
        ordered_sessions = []  # list of [raw_date, is_date_range, [trades]]
        cur_date = None
        cur_is_range = False
        col_map = None

        for ev_type, payload in parser.events:
            if ev_type == "session_title":
                d, is_rng = _parse_date_info(payload)
                if d:
                    cur_date = d
                    cur_is_range = is_rng
                    ordered_sessions.append([cur_date, cur_is_range, []])
                continue

            row = payload
            upper = [c.upper() for c in row]
            if "NET" in upper and ("ENTRY" in upper or "NO#" in upper):
                col_map = {}
                for idx, h in enumerate(upper):
                    if h in ("NO#", "QTY", "CONTRACTS"):
                        col_map["qty"] = idx
                    elif h in ("OPEN TIME", "TIME", "ENTRY TIME"):
                        col_map["time"] = idx
                    elif h == "ENTRY":
                        col_map["entry"] = idx
                    elif h == "NET":
                        col_map["net"] = idx
                    elif h == "RATIO":
                        col_map["ratio"] = idx
                    elif h in ("PK EQUITY", "PEAK EQUITY"):
                        col_map["peak"] = idx
                    elif h in ("DRAW DWN", "DRAWDOWN"):
                        col_map["dd"] = idx
                # If a new table header starts after trades were already recorded for the
                # current session (e.g. a second session or omitted date row), start a new session
                if ordered_sessions and ordered_sessions[-1][2]:
                    ordered_sessions.append([cur_date, cur_is_range, []])
                continue

            if row and row[0]:
                d, is_rng = _parse_date_info(row[0])
                if d:
                    cur_date = d
                    cur_is_range = is_rng
                    if not ordered_sessions or ordered_sessions[-1][0] != cur_date or ordered_sessions[-1][2]:
                        ordered_sessions.append([cur_date, cur_is_range, []])
                    if len(row) <= 3:
                        continue

            if not col_map or "net" not in col_map or "entry" not in col_map:
                continue
            if len(row) <= max(col_map["net"], col_map["entry"]):
                continue

            entry_val = row[col_map["entry"]].strip().upper()
            net_val = _parse_money(row[col_map["net"]])
            if entry_val in ("L", "S") and net_val is not None and cur_date is not None:
                if not ordered_sessions:
                    ordered_sessions.append([cur_date, cur_is_range, []])
                qty = 0
                if "qty" in col_map and col_map["qty"] < len(row):
                    try:
                        qty = int(float(row[col_map["qty"]].replace(",", "")))
                    except ValueError:
                        qty = 0
                open_hour = (
                    _parse_time_hour(row[col_map["time"]])
                    if ("time" in col_map and col_map["time"] < len(row))
                    else None
                )
                ratio = None
                if "ratio" in col_map and col_map["ratio"] < len(row):
                    try:
                        ratio = float(row[col_map["ratio"]])
                    except ValueError:
                        ratio = None
                peak = (
                    _parse_money(row[col_map["peak"]])
                    if ("peak" in col_map and col_map["peak"] < len(row))
                    else None
                )
                dd = (
                    _parse_money(row[col_map["dd"]])
                    if ("dd" in col_map and col_map["dd"] < len(row))
                    else None
                )
                ordered_sessions[-1][2].append(
                    {
                        "qty": qty,
                        "open_hour": open_hour,
                        "entry": entry_val,
                        "cum_net": net_val,
                        "ratio": ratio,
                        "peak": peak,
                        "dd": dd,
                    }
                )

        # Convert each non-empty session to its CME Globex trading day and group adjacent entries
        ordered_days = []  # list of [trade_date, [ [session_trades], ... ]]
        for raw_d, is_rng, trades in ordered_sessions:
            if not trades or raw_d is None:
                continue
            trade_d = _resolve_globex_trade_date(raw_d, is_rng, trades)
            if not ordered_days or ordered_days[-1][0] != trade_d:
                ordered_days.append([trade_d, [trades]])
            else:
                ordered_days[-1][1].append(trades)

        # Repair isolated single-day date typos inside a post (e.g. Oct 13 -> Aug 12 -> Oct 15 => Oct 14)
        for i in range(len(ordered_days)):
            d_cur = ordered_days[i][0]
            if wk_dt and abs((d_cur - wk_dt).days) > 10:
                prev_ok = i > 0 and abs((ordered_days[i - 1][0] - wk_dt).days) <= 7
                next_ok = (
                    i + 1 < len(ordered_days)
                    and abs((ordered_days[i + 1][0] - wk_dt).days) <= 7
                )
                if prev_ok and next_ok:
                    if (ordered_days[i + 1][0] - ordered_days[i - 1][0]).days == 2:
                        ordered_days[i][0] = ordered_days[i - 1][0] + timedelta(days=1)

        # Merge any non-adjacent sessions on the same date within the SAME post
        post_sessions_by_date = {}
        for d_obj, sessions in ordered_days:
            non_empty = [s for s in sessions if s]
            if not non_empty:
                continue
            post_sessions_by_date.setdefault(d_obj, []).extend(non_empty)

        for d_obj, sessions in post_sessions_by_date.items():
            raw_days.append((d_obj, pid, title or "", wkid or "", wk_dt, sessions))

    # Deduplicate by date across different posts, preferring the post whose teaser_wkid matches the date
    by_date = {}
    for item in raw_days:
        d_obj, pid, title, wkid, wk_dt, sessions = item
        dist = abs((d_obj - wk_dt).days) if wk_dt else 999
        if d_obj not in by_date or dist < by_date[d_obj][0]:
            by_date[d_obj] = (dist, item)

    days_list = []
    running_equity = 0.0
    peak_running = 0.0
    for d_obj in sorted(by_date.keys()):
        _, (_, pid, title, wkid, _, sessions) = by_date[d_obj]
        day_net = round(sum(s[-1]["cum_net"] for s in sessions), 2)
        running_equity = round(running_equity + day_net, 2)
        if running_equity > peak_running:
            peak_running = running_equity
        equity_dd = round(running_equity - peak_running, 2)

        tlist = [t for s in sessions for t in s]
        # Compute combined intraday peak across sequential same-day sessions
        day_peak = 0.0
        sess_offset = 0.0
        for s in sessions:
            s_peaks = [t["peak"] for t in s if t["peak"] is not None]
            s_best = max(s_peaks) if s_peaks else max(0.0, s[-1]["cum_net"])
            if sess_offset + s_best > day_peak:
                day_peak = sess_offset + s_best
            sess_offset += s[-1]["cum_net"]
        if day_net > day_peak:
            day_peak = day_net

        dds = [t["dd"] for t in tlist if t["dd"] is not None]
        ratios = [t["ratio"] for t in tlist if t["ratio"] is not None]
        longs = sum(1 for t in tlist if t["entry"] == "L")
        shorts = sum(1 for t in tlist if t["entry"] == "S")
        contracts = sum(t["qty"] for t in tlist)

        days_list.append(
            {
                "date": d_obj.isoformat(),
                "ym": d_obj.strftime("%Y-%m"),
                "year": d_obj.year,
                "month": d_obj.month,
                "dow": d_obj.weekday(),  # 0=Mon .. 6=Sun
                "dow_name": d_obj.strftime("%a"),
                "post_id": pid,
                "post_title": title,
                "wkid": wkid,
                "trades": len(tlist),
                "contracts": contracts,
                "longs": longs,
                "shorts": shorts,
                "net": day_net,
                "cum_equity": running_equity,
                "equity_dd": equity_dd,
                "peak_equity": round(day_peak, 2),
                "intraday_dd": round(min(dds), 2) if dds else 0.0,
                "ratio": round(ratios[-1], 4) if ratios else None,
            }
        )

    return days_list


def _build_dashboard_payload(days_list):
    # Monthly aggregation
    monthly_map = defaultdict(list)
    for d in days_list:
        monthly_map[d["ym"]].append(d)

    months = []
    cum_pnl = 0.0
    peak_cum = 0.0
    max_monthly_dd = 0.0
    years_set = set()

    for ym in sorted(monthly_map.keys()):
        drows = monthly_map[ym]
        yr = drows[0]["year"]
        mo = drows[0]["month"]
        years_set.add(yr)

        net = round(sum(x["net"] for x in drows), 2)
        cum_pnl = round(cum_pnl + net, 2)
        if cum_pnl > peak_cum:
            peak_cum = cum_pnl
        dd = round(cum_pnl - peak_cum, 2)
        if dd < max_monthly_dd:
            max_monthly_dd = dd

        win_days = sum(1 for x in drows if x["net"] > 0)
        loss_days = sum(1 for x in drows if x["net"] < 0)
        flat_days = len(drows) - win_days - loss_days
        gross_win = round(sum(x["net"] for x in drows if x["net"] > 0), 2)
        gross_loss = round(sum(x["net"] for x in drows if x["net"] < 0), 2)
        trades = sum(x["trades"] for x in drows)
        contracts = sum(x["contracts"] for x in drows)
        longs = sum(x["longs"] for x in drows)
        shorts = sum(x["shorts"] for x in drows)
        best_day = max(drows, key=lambda x: x["net"])
        worst_day = min(drows, key=lambda x: x["net"])
        worst_intraday = round(min(x["intraday_dd"] for x in drows), 2)

        dt_label = datetime(yr, mo, 1).strftime("%b %Y")
        months.append(
            {
                "ym": ym,
                "label": dt_label,
                "year": yr,
                "month": mo,
                "days": len(drows),
                "win_days": win_days,
                "loss_days": loss_days,
                "flat_days": flat_days,
                "day_win_rate": round((win_days / len(drows)) * 100.0, 1) if drows else 0.0,
                "trades": trades,
                "contracts": contracts,
                "longs": longs,
                "shorts": shorts,
                "net": net,
                "cum_net": cum_pnl,
                "cum_dd": dd,
                "avg_day": round(net / len(drows), 2) if drows else 0.0,
                "gross_win": gross_win,
                "gross_loss": gross_loss,
                "best_day_net": best_day["net"],
                "best_day_date": best_day["date"],
                "worst_day_net": worst_day["net"],
                "worst_day_date": worst_day["date"],
                "worst_intraday_dd": worst_intraday,
            }
        )

    years = sorted(years_set)

    # All-time headline KPIs (used for initial server-rendered hero before JS hydrates)
    total_net = round(sum(m["net"] for m in months), 2)
    win_months = sum(1 for m in months if m["net"] > 0)
    total_days = len(days_list)
    total_win_days = sum(1 for d in days_list if d["net"] > 0)
    total_trades = sum(d["trades"] for d in days_list)
    total_contracts = sum(d["contracts"] for d in days_list)
    gross_day_win = sum(d["net"] for d in days_list if d["net"] > 0)
    gross_day_loss = abs(sum(d["net"] for d in days_list if d["net"] < 0))
    profit_factor = round(gross_day_win / gross_day_loss, 2) if gross_day_loss > 0 else None
    best_month = max(months, key=lambda m: m["net"]) if months else None
    latest_month = months[-1]["ym"] if months else ""
    date_start = days_list[0]["date"] if days_list else ""
    date_end = days_list[-1]["date"] if days_list else ""

    summary = {
        "total_net": total_net,
        "total_months": len(months),
        "win_months": win_months,
        "month_win_rate": round((win_months / len(months)) * 100.0, 1) if months else 0.0,
        "total_days": total_days,
        "win_days": total_win_days,
        "day_win_rate": round((total_win_days / total_days) * 100.0, 1) if total_days else 0.0,
        "total_trades": total_trades,
        "total_contracts": total_contracts,
        "avg_month": round(total_net / len(months), 2) if months else 0.0,
        "avg_day": round(total_net / total_days, 2) if total_days else 0.0,
        "profit_factor": profit_factor,
        "max_monthly_dd": max_monthly_dd,
        "best_month_label": best_month["label"] if best_month else "--",
        "best_month_net": best_month["net"] if best_month else 0.0,
        "date_start": date_start,
        "date_end": date_end,
        "latest_month": latest_month,
    }

    # Per-post weekly summary stats (for /trades badges & /post/<id> KPI strip)
    post_map = defaultdict(list)
    for d in days_list:
        post_map[d["post_id"]].append(d)

    post_stats = {}
    for pid, drows in post_map.items():
        w_net = round(sum(x["net"] for x in drows), 2)
        w_days = len(drows)
        w_win = sum(1 for x in drows if x["net"] > 0)
        w_loss = sum(1 for x in drows if x["net"] < 0)
        w_trades = sum(x["trades"] for x in drows)
        w_contracts = sum(x["contracts"] for x in drows)
        w_best = round(max(x["net"] for x in drows), 2)
        w_worst = round(min(x["net"] for x in drows), 2)
        w_dd = round(min(x["intraday_dd"] for x in drows), 2)
        # Assign post to the majority month/year of its trading days (using last day tie-break)
        last_d = drows[-1]
        # Build cumulative daily equity points (starting from 0) for inline SVG sparkline on /trades
        spark_pts = [0.0]
        run_w = 0.0
        for x in drows:
            run_w = round(run_w + x["net"], 2)
            spark_pts.append(run_w)

        post_stats[pid] = {
            "net": w_net,
            "days": w_days,
            "win_days": w_win,
            "loss_days": w_loss,
            "day_win_rate": round((w_win / w_days) * 100.0, 1) if w_days else 0.0,
            "trades": w_trades,
            "contracts": w_contracts,
            "best_day": w_best,
            "worst_day": w_worst,
            "worst_intraday_dd": w_dd,
            "year": last_d["year"],
            "month": last_d["month"],
            "ym": last_d["ym"],
            "date_start": drows[0]["date"],
            "date_end": last_d["date"],
            "spark": spark_pts,
        }

    return {
        "summary": summary,
        "years": years,
        "months": months,
        "days": days_list,
        "post_stats": post_stats,
    }


def get_pnl_dashboard_data():
    """Return cached P&L analytics payload (RAM -> disk JSON -> DB parse), auto-invalidating on Post edits."""
    global _CACHE_KEY, _CACHE_PAYLOAD
    key = _compute_cache_key()
    if _CACHE_PAYLOAD is not None and _CACHE_KEY == key:
        return _CACHE_PAYLOAD

    disk_payload = _load_disk_cache(key)
    if disk_payload is not None:
        _CACHE_KEY = key
        _CACHE_PAYLOAD = disk_payload
        return disk_payload

    days_list = _parse_all_days()
    payload = _build_dashboard_payload(days_list)
    _CACHE_KEY = key
    _CACHE_PAYLOAD = payload
    _save_disk_cache(key, payload)
    return payload


def get_post_weekly_stats():
    """Return cached per-post weekly P&L summary dictionary keyed by post.id."""
    return get_pnl_dashboard_data().get("post_stats", {})
