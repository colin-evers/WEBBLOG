# WEBBLOG Codebase, Security & Performance Analysis

> **Audit Date:** December 22, 2026 &bull; **Companion Architecture Reference:** [`ARCHITECTURE.md`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/ARCHITECTURE.md) &bull; **Scope:** Full Flask application (`16` Python modules / `1,953` lines), `21` Jinja2 templates (`9,595` lines), `20` automated unit/security tests (`441` lines), SQLite database (`site.db`), static assets, and PythonAnywhere production configuration.

---

## 1. Executive Summary & Engineering Scorecard

**WEBBLOG** has evolved from a tutorial Flask blog into a production-ready **Micro E-mini Futures Trading Portal** hosting **185 weekly trade logs** (`839` unique trading days, `44` months, `7,133` trades, `30,137` contracts, `+$377,104.58` net P&L from May 2023 through December 2026), an interactive **UniRenko Methodology Playbook**, a **Zero-Flash PDF Slide Viewer**, a **P&L Analytics Suite**, a live **3-Index Daily & 15-Minute Futures Candlestick Chart (`MNQ=F` | `MES=F` | `MYM=F`)**, and an **Admin-controlled global Theme & Style system**—all with **zero additional Python dependencies** beyond the original 23-package virtualenv and backed by a **20-test stdlib `unittest` suite**.

| Dimension | Rating | Current State Summary |
| :--- | :--- | :--- |
| **Application Security** | **Strong (Hardened)** | Per-instance 256-bit `SECRET_KEY`, distinct `Admin`/`GuestUser` bcrypt passwords, unused accounts deleted, global CSRF (including `/post/<id>/delete` and `/admin/theme`), spoof-resistant rate limiter, private `/pdf/<wkid>` serving, HTTP security headers + HSTS (`FLASK_HTTPS_ONLY=1`), anti-enumeration password reset, 5 MB upload cap. |
| **Backend Performance & Caching** | **Strong** | Atomic disk-backed P&L cache cuts cold restarts from **2,597 ms → 46.6 ms** (**55× speedup**); Yahoo Finance 3-index Daily (15m TTL) and 15-minute intraday (3m TTL) feeds cached independently in RAM + atomic disk JSON with 60s refresh cooldown and graceful stale-cache fallback. |
| **Frontend UX, Theming & Mobile** | **Strong** | All 21 templates unified on `:root` CSS tokens in `theme.css` (`9` real-world portal color schemes × `5` visual styles, default `Compact Pro + Cobalt Fintech`) with Admin-only server-side global persistence (`instance/site_theme.json`) and automatic `?v=<mtime>` static cache-busting; lazy loading on 20 Methods PNGs; `@media (max-width: 992px)` mobile scrolling; direct `?day=YYYY-MM-DD` jump/highlight into weekly reports. |
| **Testing & Repo Hygiene** | **Strong** | `20/20` stdlib `unittest` security & functional regression tests passing under `-W error::UserWarning`; `18.90 MB` of dead static/vendor files completely removed (`0` unreferenced static assets remain); UTF-8 BOM stripped from `requirements.txt`. |
| **Dependency & Runtime Currency** | **Needs Medium-Term Upgrade** | Pinned to 2019-era stack (`Flask 1.1.1`, `Werkzeug 0.16.0`, `Jinja2 2.10.3`, `SQLAlchemy 1.3.10`, `Pillow 6.2.1`). Mitigated today by Admin-only upload/posting allowlists and dual `itsdangerous` 1.x/2.x compat in `models.py`. |

---

## 2. Architecture & Data-Flow Diagrams

### 2.1 Request, Auth, Theme & Security Middleware Flow

```mermaid
flowchart TD
    Req["HTTPS Request (evers.pythonanywhere.com)"] --> PA["PythonAnywhere Edge (Force HTTPS + Static /img/ & /js/)"]
    PA --> WSGI["WSGI (FLASK_HTTPS_ONLY=1) -> run.app"]
    WSGI --> Before["before_request: Block unauthenticated /static/pdf/*"]
    Before --> Ctx["context_processor: Inject site_theme & site_style + ?v=mtime URLs"]
    Ctx --> CSRF["Global CSRFProtect + Flask-Login Session"]
    CSRF --> BP_U["users Blueprint (Rate-Limited /, /login, /reset_password; Admin-Only /account, /register)"]
    CSRF --> BP_M["main Blueprint (@auth_required: /intro, /methods, /trades, /pnl*, /daily-mnq*, /about; Admin-Only POST /admin/theme)"]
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

    subgraph MKT["3-Index Market Engine (mnq_market.py)"]
        SYM["normalize_symbol: MNQ=F | MES=F | MYM=F"] --> M1{"RAM / instance/{sym}_{1d,15m}_cache.json Fresh?"}
        M1 -- Yes (~25ms) --> M_OUT["Daily (2y) or 15m (1mo ET) + EMA 20/50/200 + ATR14 + YHOD/YLOD"]
        M1 -- No --> YF["Yahoo Finance HTTPS API (15m Daily TTL / 3m 15m TTL)"]
        YF -- Success --> Atomic2["Atomic Disk Cache Write"] --> M_OUT
        YF -- Error --> Stale["Graceful Stale Cache Fallback + Banner"] --> M_OUT
    end
```

### 2.3 Cross-Page Trade & Direct Day-Jump Workflow

```mermaid
flowchart LR
    PNL["/pnl TradeZella Calendar & Daily Table"] -- "/post/<id>?day=YYYY-MM-DD" --> POST["/post/<id> (post.html)"]
    MNQ["/daily-mnq (MNQ/MES/MYM) Recent 20 Sessions"] -- "/post/<id>?day=YYYY-MM-DD" --> POST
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
| 5 | **Missing Global CSRF & Unprotected `POST` Mutations** | Enabled `CSRFProtect(app)` globally, added `csrf_token()` hidden field to `post.html` delete modal, and required `X-CSRFToken` on `POST /admin/theme`. | [`__init__.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/__init__.py), [`post.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/post.html), [`layout.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/layout.html) | **Resolved** |
| 6 | **Open Redirect on `/login?next=`** | Validated `next_page` via `urllib.parse.urlparse()` rejecting external schemes, hosts, or protocol-relative `//` URLs. | [`users/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/routes.py) | **Resolved** |
| 7 | **Permissive Denylist on Write/Admin Routes** | Enforced strict `current_user.username == "Admin"` allowlist on `/post/new`, `/account`, `/register`, and `/admin/theme`; locked `Admin` username against accidental rename in `/account`. | [`posts/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/posts/routes.py), [`users/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/routes.py), [`main/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/main/routes.py) | **Resolved** |
| 8 | **Brute-Force Login Attacks & `X-Forwarded-For` Spoofing** | Added zero-dep sliding-window rate limiter (`10` attempts / `5 min` → HTTP `429`) on `/`, `/login`, and `/reset_password`; reads `X-Real-IP` or rightmost proxy-appended `X-Forwarded-For` entry. | [`users/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/routes.py) | **Resolved** |
| 9 | **Email Enumeration on `/reset_password`** | Removed `"no account with that email"` validator error; endpoint always returns identical generic confirmation flash and safely skips SMTP if `EMAIL_USER`/`EMAIL_PASS` are unset. | [`users/forms.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/forms.py), [`users/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/routes.py) | **Resolved** |
| 10 | **Unbounded File Uploads** | Added `MAX_CONTENT_LENGTH = 5 * 1024 * 1024` (5 MB) in `Config`. | [`config.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/config.py) | **Resolved** |
| 11 | **Dummy SMTP Credentials & Query-Param Injection** | Removed hardcoded Gmail fallback credentials from `config.py`; enforced strict `SUPPORTED_SYMBOLS` allowlist (`normalize_symbol()`) on `/daily-mnq/data?symbol=`. | [`config.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/config.py), [`main/mnq_market.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/main/mnq_market.py) | **Resolved** |
| 12 | **Path Traversal on PDF Viewers & `itsdangerous` 2.x Breakage** | Enforced `^\d{6}$` regex on `weekly_id`; added dual `itsdangerous` 1.x/2.x serializer compatibility and timezone-safe `_utcnow()` in `models.py`. | [`posts/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/posts/routes.py), [`models.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/models.py) | **Resolved** |

### 3.2 Remaining Residual Risks & Honest Caveats

> [!WARNING]
> **1. Outdated 2019-Era Pinned Python Dependencies ([`requirements.txt`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/requirements.txt))**
> The virtualenv currently runs `Flask 1.1.1`, `Werkzeug 0.16.0`, `Jinja2 2.10.3`, `SQLAlchemy 1.3.10`, and `Pillow 6.2.1`. These versions have historical CVEs (notably Pillow image-decoder vulnerabilities). Immediate exploitability is low because image uploads (`/account`) and HTML posting (`/post/new`) are strictly restricted to authenticated `Admin`, and `models.py` is already forward-compatible with `itsdangerous 2.x`—but upgrading to Python 3.11+ and Flask 3.x / SQLAlchemy 2.x / Pillow 10+ on a fresh PythonAnywhere virtualenv remains the #1 medium-term security upgrade.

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
| **Warm P&L Analytics Load** | `< 1 ms` (RAM cache) | **`< 1 ms`** (RAM cache) | Auto-invalidates on any `Post` insert/update/delete |
| **3-Index Market JSON (`/daily-mnq/data`)** | N/A (new feature) | **`~25 ms`** cached (`~2.8 s` cold Yahoo fetch) | Per-symbol RAM + atomic disk cache (`15m` Daily / `3m` 15m TTL) + client `dataCache` + 60s refresh throttle |
| **Global Page CSS/JS Overhead** | `study.css` (`36.1 KB`) + `stylesheet.css` (`17.0 KB`) + MathJax 2.7.0 CDN on every page | **Saved `53.1 KB` CSS + external MathJax boot** on 19 of 20 pages; `?v=<mtime>` cache-busting | Deleted `study.css`, removed MathJax, scoped `stylesheet.css` exclusively to `post.html` |
| **Methods Page Image Fetch (`/methods`)** | Eager fetch of all 20 PNGs (`24.1 MB`) on page load | **Lazy-loaded on demand** (`loading="lazy" decoding="async"`) + all 5 sections collapsed by default | Eliminates initial bandwidth burst without altering PNG quality |
| **Detached PDF Slide Transitions** | Visible white flash on every slide change | **0 white/blank frames** verified across 211 frames | Double-buffered offscreen canvas swap + `#0f172a` stage + adjacent-slide LRU pre-render cache + single-download Blob |

### 4.2 Disk Storage & Quota Footprint
PythonAnywhere currently shows **`~81%` quota used (`12.2 GB / 15.0 GB`)**, driven primarily by the raw PDF archive (`18.90 MB` of dead legacy static assets have been removed from Git):

| Directory / File | Count | Size on Disk | Tracked in Git? | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `flaskblog/static/pdf/` | `125` files | **`7,946.67 MB` (7.95 GB)** | No (`.gitignore`) | High-resolution trade chart PDFs (~64 MB avg); primary driver of PythonAnywhere disk quota. |
| `flaskblog/static/img/BlogPics/` | `185` files | `78.29 MB` | Yes | Weekly teaser thumbnails/GIFs. |
| `flaskblog/static/img/MethodsV2/` | `20` files | `24.09 MB` | Yes | Full-resolution UniRenko screenshots & labeled diagrams (lazy-loaded). |
| `flaskblog/site.db` | `1` file | `11.35 MB` | Yes | SQLite DB containing 185 weekly HTML trade ledgers + 2 users. |
| `flaskblog/static/js/` | `1` file | `< 0.01 MB` | Yes | `modalpics.js` only (all dead vendor JS/sourcemaps removed). |
| `flaskblog/static/profile_pics/` | `2` files | `0.01 MB` | Yes | Active user avatars only. |

---

## 5. Codebase Complexity, Automated Testing & Hygiene Audit

### 5.1 Module Size & Complexity Inventory
- **Backend Python (`1,953` lines across 16 files in `flaskblog/` + `38` lines in `run.py`):** Clean, modular blueprint architecture. Largest modules: `pnl_analytics.py` (`560` lines), `mnq_market.py` (`458` lines), `users/routes.py` (`216` lines), `main/routes.py` (`176` lines), `posts/routes.py` (`160` lines), and `__init__.py` (`150` lines).
- **Templates (`9,595` lines across 21 HTML files):** Four rich interactive workspaces account for `68%` of template lines:
  - [`methods.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/methods.html) — `2,238` lines
  - [`pnl.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/pnl.html) — `1,871` lines
  - [`daily_mnq.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/daily_mnq.html) — `1,304` lines
  - [`detach_viewer.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/detach_viewer.html) — `1,066` lines
- **Master Stylesheet:** [`theme.css`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/static/theme.css) (`1,353` lines) centralizes all 9 color schemes, 5 visual styles, mobile responsive overrides, and print tear-sheet rules.
- **Automated Regression Suite (`tests/`, `441` lines, `20/20` passing under `-W error::UserWarning`):**
  - [`tests/test_auth_security.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/tests/test_auth_security.py) (`12` tests): unauthenticated redirects, RBAC (`GuestUser` vs `Admin`), CSRF on delete, security headers + HSTS, rate limiter XFF spoofing defense, anti-enumeration reset, reset token round-trip, authenticated PDF + path traversal guard, expected DB accounts, `SECRET_KEY` & config hardening, Admin-only theme switcher & global persistence.
  - [`tests/test_routes_and_pnl.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/tests/test_routes_and_pnl.py) (`8` tests): frontpage & 404, authenticated route asset scoping, Methods collapsible cards & lazy images, P&L data + disk cache, Daily MNQ & 3-index symbol normalization (`MNQ=F`/`MES=F`/`MYM=F`/invalid fallback), 15m intraday endpoint + YHOD/YLOD attachment, authenticated PDF viewers, and all-21-template CSS token conformity.

### 5.2 Recently Completed Hygiene Wins
- Removed **`18.90 MB`** of verified dead static/legacy files (`videoplayback2.mp4`, `study.css`, `login.css`, legacy `static/js/pdf*.js*`, `jquery.min.js`, `tether.min.js`, `picturefill.min.js`, `outofview.js`, `img/SetUps/*`, `img/roc0038.jpg`, unused `MethodsV2/trade03_shakeout_absorption.png`, unused profile pic, `requirements2.txt`, `append.ps1`). Zero unreferenced static files remain.
- Stripped UTF-8 BOM from [`requirements.txt`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/requirements.txt).
- Promoted verification checks into the persistent [`tests/`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/tests/) unittest suite.

### 5.3 Remaining Technical Debt
1. **Inline CSS/JS in Large Templates:** Extracting the `<style>` and `<script>` blocks from `pnl.html`, `daily_mnq.html`, `detach_viewer.html`, and `methods.html` into dedicated static modules would enable browser caching across reloads and make a strict `Content-Security-Policy` header feasible.
2. **SQLite Binary Tracked in Git (`site.db`):** Works cleanly for a single-author journal, provided local `site.db` is always treated as the single source of truth (never edit posts directly on PythonAnywhere while also editing `site.db` locally).

---

## 6. Prioritized Next-Horizon Roadmap

| Priority | Action Item | Effort | Impact |
| :--- | :--- | :--- | :--- |
| **P1 (Quota Hygiene)** | Monitor PythonAnywhere `15 GB` disk quota (currently `~81%` / `12.2 GB` used); archive oldest 2023 PDFs off-server or expand quota before adding another ~45 weeks of PDFs. | Ongoing | Prevents sudden PythonAnywhere disk-full errors during `git pull` or cache writes. |
| **P2 (Medium Term)** | Build a fresh Python 3.11+ virtualenv on PythonAnywhere with **Flask 3.x, Werkzeug 3.x, SQLAlchemy 2.x, Flask-Login 0.6+, Pillow 10+** (`models.py` already supports `itsdangerous 2.x`, and `tests/` will verify the migration automatically). | 1–2 hrs | Eliminates all 2019-era dependency CVEs and secures multi-year PythonAnywhere runtime support. |
| **P3 (Polish & CSP)** | Extract inline JS/CSS from `pnl.html`, `daily_mnq.html`, `detach_viewer.html`, and `methods.html` into static assets and enforce a strict `Content-Security-Policy` header. | 2–3 hrs | Browser-cached JS/CSS and defense-in-depth CSP against XSS. |
