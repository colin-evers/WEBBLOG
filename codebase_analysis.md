# WEBBLOG Codebase, Security & Performance Analysis

> **Audit Date:** December 22, 2026 &bull; **Companion Architecture Reference:** [`ARCHITECTURE.md`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/ARCHITECTURE.md) &bull; **Scope:** Full Flask application (`16` Python modules / `1,721` lines), `21` Jinja2 templates (`8,660` lines), SQLite database (`site.db`), static assets, and PythonAnywhere production configuration.

---

## 1. Executive Summary & Engineering Scorecard

**WEBBLOG** has evolved from a tutorial Flask blog into a production-ready **Micro E-mini Nasdaq-100 (MNQ) Trading Portal** hosting **185 weekly trade logs** (`839` unique trading days, `44` months, `7,133` trades, `30,137` contracts, `+$377,104.58` net P&L from May 2023 through December 2026), an interactive **UniRenko Methodology Playbook**, a **Zero-Flash PDF Slide Viewer**, a **P&L Analytics Suite**, and a live **Yahoo Finance Daily MNQ Candlestick Chart**—all with **zero additional Python dependencies** beyond the original 23-package virtualenv.

| Dimension | Rating | Current State Summary |
| :--- | :--- | :--- |
| **Application Security** | **Strong (Hardened)** | Per-instance 256-bit `SECRET_KEY`, distinct `Admin`/`GuestUser` bcrypt passwords, unused accounts deleted, global CSRF, spoof-resistant rate limiter, private `/pdf/<wkid>` serving, HTTP security headers + HSTS (`FLASK_HTTPS_ONLY=1`), anti-enumeration password reset, 5 MB upload cap. |
| **Backend Performance & Caching** | **Strong** | Atomic disk-backed P&L cache cuts cold restarts from **2,597 ms → 46.6 ms** (**55× speedup**); Daily MNQ Yahoo feed cached 15 min in RAM + disk with 60s refresh cooldown and stale-cache fallback (`25 ms` cached JSON). |
| **Frontend UX & Mobile** | **Strong** | Unified midnight-blue/steel theme across all 21 templates; `study.css` (36 KB) and global MathJax removed; `stylesheet.css` (17 KB) scoped to `post.html`; lazy loading on 20 Methods PNGs; `@media (max-width: 992px)` mobile single-scrollbar scrolling; direct `?day=YYYY-MM-DD` jump/highlight into weekly reports. |
| **Dependency & Runtime Currency** | **Needs Medium-Term Upgrade** | Pinned to 2019-era stack (`Flask 1.1.1`, `Werkzeug 0.16.0`, `Jinja2 2.10.3`, `SQLAlchemy 1.3.10`, `Pillow 6.2.1`). Mitigated today by Admin-only upload/posting allowlists and dual `itsdangerous` 1.x/2.x compat in `models.py`. |
| **Code Maintainability & Hygiene** | **Good (Moderate Template Size)** | Clean Python blueprint separation (`1,721` lines total across 16 files); however, `methods.html` (`2,238` lines), `pnl.html` (`1,848` lines), `detach_viewer.html` (`1,065` lines), and `daily_mnq.html` (`1,041` lines) bundle substantial inline CSS/JS, and ~`2.6 MB` of unused legacy static CSS/JS files remain on disk. |

---

## 2. Architecture & Data-Flow Diagrams

### 2.1 Request, Auth & Security Middleware Flow

```mermaid
flowchart TD
    Req["HTTPS Request (evers.pythonanywhere.com)"] --> PA["PythonAnywhere Edge (Force HTTPS + Static /img/ & /js/)"]
    PA --> WSGI["WSGI (FLASK_HTTPS_ONLY=1) -> run.app"]
    WSGI --> Before["before_request: Block unauthenticated /static/pdf/*"]
    Before --> CSRF["Global CSRFProtect + Flask-Login Session"]
    CSRF --> BP_U["users Blueprint (Rate-Limited /, /login, /reset_password; Admin-Only /account, /register)"]
    CSRF --> BP_M["main Blueprint (@auth_required: /intro, /methods, /trades, /pnl*, /daily-mnq*, /about)"]
    CSRF --> BP_P["posts Blueprint (@auth_required: /post/<id>, /pdf/<wkid>, /*_viewer; Admin-Only /post/new)"]
    BP_U & BP_M & BP_P --> After["after_request: nosniff, SAMEORIGIN, Referrer-Policy, Permissions-Policy, HSTS"]
    After --> Resp["HTTP Response"]
```

### 2.2 Dual-Engine 3-Tier Caching Architecture

```mermaid
flowchart LR
    subgraph PnL["P&L Analytics Engine (pnl_analytics.py)"]
        K["DB Key: (v2, count, max_id, sum_len)"] --> R1{"RAM Cache Hit?"}
        R1 -- Yes (<1ms) --> P_OUT["P&L Payload (839 days / 44 mo)"]
        R1 -- No --> D1{"instance/pnl_cache.json Match?"}
        D1 -- Yes (~47ms) --> Hydrate["Restore int post_stats keys -> RAM"] --> P_OUT
        D1 -- No --> Parse["Stdlib HTMLParser over 185 Posts (~2.6s)"] --> Atomic1["Atomic Write (mkstemp + os.replace)"] --> P_OUT
    end

    subgraph MNQ["Daily MNQ Engine (mnq_market.py)"]
        M1{"RAM / instance/mnq_daily_cache.json < 15m?"}
        M1 -- Yes (~25ms) --> M_OUT["502 Bars + EMA 20/50/200 + ATR14 + YHOD/YLOD"]
        M1 -- No --> YF["Yahoo Finance HTTPS MNQ=F (2y daily)"]
        YF -- Success --> Atomic2["Atomic Disk Cache Write"] --> M_OUT
        YF -- Error --> Stale["Graceful Stale Cache Fallback + Banner"] --> M_OUT
    end
```

### 2.3 Cross-Page Trade & Direct Day-Jump Workflow

```mermaid
flowchart LR
    PNL["/pnl TradeZella Calendar & Daily Table"] -- "/post/<id>?day=YYYY-MM-DD" --> POST["/post/<id> (post.html)"]
    MNQ["/daily-mnq Recent 20 Sessions"] -- "/post/<id>?day=YYYY-MM-DD" --> POST
    TRADES["/trades Filtered Archive"] -- "1-click Charts PDF" --> DETACH["/detach_viewer/<wkid>"]
    POST -- "Auto-Scroll + Amber Pulse Highlight" --> DAY["Exact Trading Day Table/Header"]
    POST -- "View Trades (PDF Charts)" --> DETACH
    DETACH -- "Single XHR -> In-Memory Blob" --> PDF["/pdf/<wkid> (@auth_required)"]
```

---

## 3. Security Audit: Resolved Controls & Residual Risks

### 3.1 Resolved Security & Integrity Controls (Verified Dec 2026)

| # | Vulnerability / Risk | Resolution Implemented | Files | Status |
| :--- | :--- | :--- | :--- | :--- |
| 1 | **Hardcoded Public `SECRET_KEY` in Git** | Removed public tutorial fallback; `create_app()` loads env `SECRET_KEY` or auto-generates a unique 256-bit hex secret persisted in git-ignored `instance/.secret_key` (`chmod 600`). | [`config.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/config.py), [`__init__.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/__init__.py), [`.gitignore`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/.gitignore) | **Resolved** |
| 2 | **Shared Guest/Admin Password & Leftover DB Accounts** | Separated `Admin@demos.com` and `GuestUser@demos.com` onto distinct bcrypt hashes; deleted unused 0-post legacy accounts (`CoreyMS`, `nafefe`) from `site.db`. | [`site.db`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/site.db) | **Resolved** |
| 3 | **Unauthenticated Direct Access to Static PDFs** | Added `@auth_required` `/pdf/<weekly_id>` (`^\d{6}$`) via `send_from_directory`, pointed both PDF viewers to it, added `before_request` guard on `/static/pdf/*`, and split PythonAnywhere Static Files to `/static/img/` and `/static/js/` only. | [`posts/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/posts/routes.py), [`__init__.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/__init__.py), [`detach_viewer.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/detach_viewer.html), [`embed_viewer.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/embed_viewer.html) | **Resolved** |
| 4 | **Missing HTTP Security Headers & Insecure Cookies** | Added `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy`, `Permissions-Policy`, `HttpOnly`, `SameSite=Lax`, plus `SESSION_COOKIE_SECURE`, `REMEMBER_COOKIE_SECURE`, and `Strict-Transport-Security` via `FLASK_HTTPS_ONLY=1` on PythonAnywhere WSGI. | [`config.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/config.py), [`__init__.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/__init__.py) | **Resolved** |
| 5 | **Missing Global CSRF & Unprotected `POST /delete`** | Enabled `CSRFProtect(app)` globally and added `csrf_token()` hidden field to `post.html` delete modal. | [`__init__.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/__init__.py), [`post.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/post.html) | **Resolved** |
| 6 | **Open Redirect on `/login?next=`** | Validated `next_page` via `urllib.parse.urlparse()` rejecting external schemes, hosts, or protocol-relative `//` URLs. | [`users/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/routes.py) | **Resolved** |
| 7 | **Permissive Denylist on Write Routes & Stored XSS Surface** | Switched `/post/new`, `/account`, and `/register` to strict `current_user.username == "Admin"` allowlist and locked `Admin` username against accidental rename in `/account`. | [`posts/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/posts/routes.py), [`users/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/routes.py) | **Resolved** |
| 8 | **Brute-Force Login Attacks & `X-Forwarded-For` Spoofing** | Added zero-dep sliding-window rate limiter (`10` attempts / `5 min` → HTTP `429`) on `/`, `/login`, and `/reset_password`; reads `X-Real-IP` or rightmost proxy-appended `X-Forwarded-For` entry. | [`users/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/routes.py) | **Resolved** |
| 9 | **Email Enumeration on `/reset_password`** | Removed `"no account with that email"` validator error; endpoint always returns identical generic confirmation flash and safely skips SMTP if `EMAIL_USER`/`EMAIL_PASS` are unset. | [`users/forms.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/forms.py), [`users/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/routes.py) | **Resolved** |
| 10 | **Unbounded File Uploads** | Added `MAX_CONTENT_LENGTH = 5 * 1024 * 1024` (5 MB) in `Config`. | [`config.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/config.py) | **Resolved** |
| 11 | **Dummy SMTP Credentials & Unused Path Variables** | Removed hardcoded Gmail fallback credentials from `config.py` and unused `rp`/`ip` path kwargs from `/about`. | [`config.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/config.py), [`main/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/main/routes.py) | **Resolved** |
| 12 | **Path Traversal on PDF Viewers & `itsdangerous` 2.x Breakage** | Enforced `^\d{6}$` regex on `weekly_id`; added dual `itsdangerous` 1.x/2.x serializer compatibility and timezone-safe `_utcnow()` in `models.py`. | [`posts/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/posts/routes.py), [`models.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/models.py) | **Resolved** |

### 3.2 Remaining Residual Risks & Honest Caveats

> [!WARNING]
> **1. Outdated 2019-Era Pinned Python Dependencies ([`requirements.txt`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/requirements.txt))**
> The virtualenv currently runs `Flask 1.1.1`, `Werkzeug 0.16.0`, `Jinja2 2.10.3`, `SQLAlchemy 1.3.10`, and `Pillow 6.2.1`. These versions have historical CVEs (notably Pillow image-decoder vulnerabilities). Immediate exploitability is low because image uploads (`/account`) and HTML posting (`/post/new`) are strictly restricted to authenticated `Admin`, and `models.py` is already forward-compatible with `itsdangerous 2.x`—but upgrading to Python 3.11+ and Flask 3.x / SQLAlchemy 2.x / Pillow 10+ on a fresh PythonAnywhere virtualenv is the #1 medium-term security upgrade.

> [!NOTE]
> **2. Intentional `{{ post.content|safe }}` Rendering ([`post.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/post.html#L371))**
> Weekly posts store raw HTML trade tables exported from Excel/reporting scripts, requiring Jinja's `|safe` filter. Because `/post/new`, `/post/<id>/update`, and `/post/<id>/delete` are restricted strictly to `Admin`, the trust boundary is properly contained—never grant posting rights to untrusted users without adding an HTML sanitizer (`bleach`/`nh3`).

> [!NOTE]
> **3. Per-Worker In-Memory Rate Limiter Scope**
> `_FAILED_LOGINS` in `flaskblog/users/routes.py` is process-local RAM. On a single-worker or low-worker PythonAnywhere deployment (1–2 workers), this provides strong practical brute-force friction (effective limit 10–20 attempts / 5 min) with zero external dependencies (no Redis required).

> [!NOTE]
> **4. Content-Security-Policy (CSP) Header & External CDNs**
> Standard hardening headers are in place, while a strict `Content-Security-Policy` header is intentionally omitted for now because several templates (`methods.html`, `pnl.html`, `daily_mnq.html`, `detach_viewer.html`) use inline `<script>`/`<style>` blocks and CDN libraries (`Bootstrap 4`, `Chart.js 4`, `Lightweight Charts 4.2`, `PDF.js 3.11`, `Google Fonts`). Extracting inline JS to static `.js` files is the clean prerequisite before enforcing a strict CSP.

---

## 4. Performance, Caching & Storage Analysis

### 4.1 Measured Latency & Payload Benchmarks

| Operation / Page | Before Hardening | Current (Measured) | Improvement Mechanism |
| :--- | :--- | :--- | :--- |
| **Cold-Start P&L Analytics Load** | `~2,597 ms` (full HTML parse of 185 posts on every worker restart) | **`46.6 ms`** (fresh process cold read from `instance/pnl_cache.json`) | **~55× faster** via atomic disk JSON cache keyed on `(v2, count, max_id, sum_len)` |
| **Warm P&L Analytics Load** | `< 1 ms` (RAM cache) | **`< 1 ms`** (RAM cache) | Unchanged; auto-invalidates on any `Post` insert/update/delete |
| **Daily MNQ JSON (`/daily-mnq/data`)** | N/A (new feature) | **`~25 ms`** cached (`~2.8 s` cold Yahoo fetch) | 15-min RAM + disk cache (`instance/mnq_daily_cache.json`) + 60s refresh throttle |
| **Global Page CSS/JS Overhead** | `study.css` (`36.1 KB`) + `stylesheet.css` (`17.0 KB`) + MathJax 2.7.0 CDN on every page | **Saved `53.1 KB` local CSS + external MathJax boot** on 19 of 20 pages | Retired `study.css` (migrated `.hero-header` into `theme.css`), removed MathJax, scoped `stylesheet.css` exclusively to `post.html` |
| **Methods Page Image Fetch (`/methods`)** | Eager fetch of all 20 PNGs (`25.7 MB`) on page load | **Lazy-loaded on demand** (`loading="lazy" decoding="async"`) + all 5 sections collapsed by default | Eliminates initial bandwidth burst without altering PNG quality |
| **Detached PDF Slide Transitions** | Visible white flash on every slide change | **0 white/blank frames** verified across 211 frames | Double-buffered offscreen canvas swap + `#0f172a` stage + adjacent-slide LRU pre-render cache + single-download Blob |

### 4.2 Disk Storage & Quota Footprint
PythonAnywhere currently shows **`12.2 GB / 15.0 GB` (81% quota used)**, driven primarily by the raw PDF archive:

| Directory / File | Count | Size on Disk | Tracked in Git? | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `flaskblog/static/pdf/` | `125` files | **`7,946.67 MB` (7.95 GB)** | No (`.gitignore`) | High-resolution trade chart PDFs (~64 MB avg); largest driver of PythonAnywhere disk quota. |
| `flaskblog/static/img/BlogPics/` | `185` files | `78.29 MB` | Yes | Weekly teaser thumbnails/GIFs. |
| `flaskblog/static/img/MethodsV2/` | `21` files | `25.69 MB` | Yes | Full-resolution UniRenko screenshots & labeled diagrams (lazy-loaded). |
| `flaskblog/site.db` | `1` file | `11.35 MB` | Yes | SQLite DB containing 185 weekly HTML trade ledgers + 2 users. |
| `flaskblog/static/js/` (unused legacy) | `6` files | `2.46 MB` | Yes | Legacy `pdf.js` (`756 KB`), `pdf.worker.js` (`1.71 MB`), `jquery.min.js`, `outofview.js`, `picturefill.min.js`, `tether.min.js`—none loaded by templates. |

---

## 5. Codebase Complexity, Technical Debt & Hygiene Audit

### 5.1 Module Size & Complexity Inventory
- **Backend Python (`1,721` lines across 16 files in `flaskblog/` + `38` lines in `run.py`):** Clean, modular, easy to navigate. Largest files are `pnl_analytics.py` (`560` lines), `mnq_market.py` (`278` lines), `users/routes.py` (`216` lines), `posts/routes.py` (`160` lines), and `main/routes.py` (`152` lines).
- **Templates (`8,660` lines across 21 HTML files):** Four feature-rich pages account for `71%` of total template volume:
  - [`methods.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/methods.html) — `2,238` lines
  - [`pnl.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/pnl.html) — `1,848` lines
  - [`detach_viewer.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/detach_viewer.html) — `1,065` lines
  - [`daily_mnq.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/daily_mnq.html) — `1,041` lines

### 5.2 Identified Technical Debt (Low-Risk Cleanup Candidates)
1. **Unused Legacy Static Files Still on Disk (~`10.4 MB`):**
   - `flaskblog/static/study.css` (`36 KB`) and `flaskblog/static/login.css` (`2.7 KB`) — no longer referenced by any template.
   - `flaskblog/static/js/pdf.js` (`756 KB`), `pdf.worker.js` (`1.71 MB`), `jquery.min.js` (`87 KB`), `tether.min.js` (`25 KB`), `picturefill.min.js` (`12 KB`), `outofview.js` (`2.8 KB`) — superseded by CDN PDF.js 3.11 and Bootstrap 4 CDN.
   - `flaskblog/static/videoplayback2.mp4` (`7.9 MB` on PythonAnywhere) and root `requirements2.txt` / `append.ps1` — unreferenced legacy artifacts.
2. **UTF-8 BOM in `requirements.txt`:** Line 1 of `requirements.txt` starts with a UTF-8 byte order mark (`\ufeffbcrypt==3.1.7`), which can occasionally cause `pip install -r requirements.txt` errors on strict Linux shells unless re-saved as plain UTF-8 (without BOM).
3. **Inline CSS/JS in Large Templates:** Extracting the `<style>` and `<script>` blocks from `pnl.html`, `daily_mnq.html`, `detach_viewer.html`, and `methods.html` into dedicated `static/css/` and `static/js/` modules would improve browser caching across reloads and enable a strict Content-Security-Policy header.
4. **No Persistent `tests/` Directory:** Verification scripts were run thoroughly during development in scratch folders (passing `-W error::UserWarning` + live desktop/mobile headless Chrome suites), but formalizing a small `tests/` suite in the repo would guard future edits automatically.
5. **SQLite Binary Tracked in Git (`site.db`):** Works cleanly for a single-author journal, though care is required never to edit posts directly on PythonAnywhere while also editing `site.db` locally (always treat local `site.db` as the single source of truth before pushing).

---

## 6. Prioritized Next-Horizon Roadmap

| Priority | Action Item | Effort | Impact |
| :--- | :--- | :--- | :--- |
| **P1 (Quick Win)** | Re-save `requirements.txt` as UTF-8 without BOM; archive/delete unused legacy static files (`study.css`, `login.css`, old `static/js/pdf*.js`, `requirements2.txt`, `append.ps1`). | ~10 min | Cleaner repo, ~`2.5 MB` smaller Git checkout, reliable `pip install -r`. |
| **P2 (Quota Hygiene)** | Monitor PythonAnywhere `15 GB` disk quota (currently `81%` / `12.2 GB` used); archive oldest 2023 PDFs off-server or expand quota before adding another ~45 weeks of PDFs. | Ongoing | Prevents sudden PythonAnywhere disk-full errors during `git pull` or cache writes. |
| **P3 (Medium Term)** | Build a fresh Python 3.11+ virtualenv on PythonAnywhere with **Flask 3.x, Werkzeug 3.x, SQLAlchemy 2.x, Flask-Login 0.6+, Pillow 10+** (note `models.py` already supports `itsdangerous 2.x`!). | 1–2 hrs | Eliminates all 2019-era dependency CVEs and secures multi-year PythonAnywhere runtime support. |
| **P4 (Polish)** | Extract inline JS/CSS from `pnl.html` / `daily_mnq.html` / `methods.html` into static assets, add a strict `Content-Security-Policy` header, and promote the scratch verification scripts into a `tests/` suite. | 2–3 hrs | Browser-cached JS/CSS, defense-in-depth CSP against XSS, one-command regression testing. |
