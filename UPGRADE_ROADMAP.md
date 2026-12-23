# WEBBLOG — Architecture Review & Upgrade Roadmap

> **Review Date:** 2026-12-23  
> **Baseline Snapshot:** Python `3.9.13` • Flask `1.1.1` • SQLAlchemy `1.3.10` • Werkzeug `0.16.0` • Jinja2 `2.10.3` • Pillow `6.2.1`  
> **Data & Test Baseline:** `185` posts • `44` months (`2023-05` → `2026-12`) • `855` CME Globex–aligned trading days (`$404,585.82` total net) • `20/20` unit tests passing (`3.5s`)  
> **Disk Footprint:** `flaskblog/site.db` (`11.9 MB`) • `flaskblog/static/` (`8.08 GB` total: `7.96 GB` PDFs, `78.3 MB` BlogPics, `25.0 MB` MethodsV2 PNGs, `13.4 MB` `stocks.jpg`)

---

## 1. Current Strengths (Keep & Protect)

- **Clean Application Factory & Blueprint Separation:** `create_app()` in `flaskblog/__init__.py` cleanly registers `main`, `posts`, `users`, and `errors` blueprints.
- **Zero-Dependency Analytics & Market Engines:**
  - `flaskblog/main/pnl_analytics.py`: Stdlib `HTMLParser` with CME Globex `18:00` EST trading-day rollover, RAM → atomic disk cache (`instance/pnl_cache.json`), and automatic cache invalidation.
  - `flaskblog/main/mnq_market.py`: Dual-TTL (`15m` daily / `3m` intraday 15m) Yahoo Finance fetcher for `MNQ=F`, `MES=F`, `MYM=F` with EMA/ATR calculation and graceful stale-cache fallback.
- **Strong Baseline Security Controls:**
  - Auto-generated 256-bit `SECRET_KEY` persisted outside Git in `instance/.secret_key`.
  - Global `CSRFProtect`, `HttpOnly` + `SameSite=Lax` cookies, opt-in HTTPS/HSTS (`FLASK_HTTPS_ONLY=1`).
  - Security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`).
  - Authenticated `/pdf/<weekly_id>` with strict `^\d{6}$` traversal guard, safe `next` redirect check, anti-enumeration password reset, spoof-resistant login rate limiter, and Admin-only RBAC on write routes.
- **Unified Design-Token Theming:** `flaskblog/static/theme.css` supports 9 palettes × 5 styles persisted atomically server-side, enforced by automated template checks in `tests/test_routes_and_pnl.py`.
- **High-Signal Regression Suite:** 20 unit tests (`tests/test_auth_security.py`, `tests/test_routes_and_pnl.py`) covering auth, RBAC, CSRF, XFF rate-limit spoofing, PDF path traversal, Globex rollover, multi-symbol endpoints, and palette compliance.

---

## 2. Weaknesses, Risks & Technical Debt

### P0 — High Priority

1. **EOL Dependency Stack (`requirements.txt`, `layout.html`)**
   - Currently pinned to 2019–2020 releases: `Flask==1.1.1`, `Werkzeug==0.16.0`, `Jinja2==2.10.3`, `SQLAlchemy==1.3.10`, `Pillow==6.2.1`, `certifi==2019.9.11`, plus CDN `Bootstrap 4.0.0` and `jQuery 3.2.1`.
   - **Risk:** Known CVEs in Pillow 6.2.1, Werkzeug 0.16, Jinja2 2.10, and jQuery 3.2.1; outdated `certifi` CA root bundle risks outbound HTTPS failures.

2. **Raw HTML-as-Database (`Post.content`) + `{{ post.content|safe }}` (`flaskblog/templates/post.html:371`)**
   - All 4 years of trade logs live solely inside `11.9 MB` of raw Excel/report HTML blobs parsed dynamically by `HTMLParser`. Formatting quirks (e.g., `2/15/24`, `i849`, duplicated/misdated tables) can silently skew analytics until manually audited.
   - `|safe` trusts Admin-submitted HTML unconditionally with no sanitizer and no `Content-Security-Policy` header.

3. **Static PDF Proxy Bypass Risk (`flaskblog/__init__.py:123-126`)**
   - `_protect_private_static_pdfs()` guards `/static/pdf/` in Flask's `before_request`, **but** on Nginx/PythonAnywhere where `/static/` is served directly by the web server, direct hits to `/static/pdf/weeklyXXXXXX.pdf` bypass Flask completely.
   - **Fix:** Relocate PDFs outside `flaskblog/static/` (e.g., `instance/private_pdfs/` or `flaskblog/private_pdf/`) and serve exclusively through `/pdf/<weekly_id>`.

---

### P1 — Medium Priority (Performance, Reliability & Auth Hygiene)

4. **Heavy Static Media Bloat (`8.08 GB` inside `flaskblog/static/`)**
   - `flaskblog/static/img/stocks.jpg` is **13.36 MB** (referenced in `flaskblog/static/main.css`) — resizing/compressing to WebP/JPEG (~250 KB) saves ~13 MB on load.
   - `flaskblog/static/img/MethodsV2/` (22 PNGs = **25.0 MB**) and `BlogPics/` (185 JPEGs = **78.3 MB**) can be converted to WebP for ~60–75% smaller payloads.
   - `flaskblog/static/pdf/` holds **7.96 GB** (125 files, ~64 MB avg) inside the app tree; consider keeping outside the deploy tree or moving to private object storage (Cloudflare R2 / S3) with signed URLs or `X-Sendfile`.

5. **Same-Length Edit Cache Blindspot (`flaskblog/main/pnl_analytics.py:197-205`)**
   - `_compute_cache_key()` uses `(COUNT(id), MAX(id), SUM(LENGTH(content)))`. An in-place edit that preserves character length (e.g., `500.00` → `600.00`) will not bust the cache automatically.
   - **Fix:** Add an explicit `invalidate_pnl_cache()` called from `new_post`, `update_post`, and `delete_post` (and/or add `Post.updated_at`).

6. **Auth, Email & Upload Rough Edges**
   - **Hardcoded username RBAC:** `current_user.username == "Admin"` / `"GuestUser"` is repeated across `main/routes.py`, `posts/routes.py`, `users/routes.py`, and `layout.html`. Replace with an explicit `role` column / `User.is_admin` property in `flaskblog/models.py`.
   - **Password reset (`flaskblog/users/utils.py:24-34`):** Hardcoded `sender='noreply@demo.com'` (fails SPF/DMARC) instead of `MAIL_USERNAME`; reset tokens remain valid for 30 min even after the password changes (include a short slice of `user.password` in the serializer salt to make tokens single-use).
   - **Avatar upload (`save_picture` in `flaskblog/users/utils.py:10-21`):** Uses the uploaded filename extension verbatim and leaves orphaned old avatar files on disk; validate via Pillow and force safe `.jpg`/`.png` output + delete old non-default avatar.
   - **CSRF on logout:** `/logout` is currently a `GET` route (`flaskblog/users/routes.py:136`); consider switching to `POST` with CSRF token.
   - **Multi-worker state:** `_FAILED_LOGINS` rate limiter and RAM caches (`_CACHE_PAYLOAD`, `_MEM_*_CACHE`) are per-process; fine on single-worker PythonAnywhere/local dev, but need SQLite/Redis backing if scaled to multi-worker Gunicorn.

---

### P2 — Maintainability & Code Quality

7. **Per-Request Disk I/O & Missing Database Indexes**
   - `load_site_theme(app)` (`flaskblog/__init__.py:109-112`) reads `instance/site_theme.json` from disk on every request; cache in RAM and re-read only when `os.path.getmtime` changes.
   - `post` table has zero secondary indexes (`sqlite_master` shows only `user` unique auto-indexes). Add indexes on `post(date_posted)` and `post(user_id)`.

8. **Monolithic Inline Templates & Duplicated Cache Helpers**
   - Large inline CSS/JS blocks in `methods.html` (`136 KB`), `pnl.html` (`69 KB`), `daily_mnq.html` (`47 KB`), and `detach_viewer.html` (`39 KB`) prevent browser JS caching and strict CSP adoption.
   - Atomic JSON cache read/write logic is duplicated across `__init__.py`, `pnl_analytics.py`, and `mnq_market.py` — extract into a shared `flaskblog/cache_utils.py`.
   - Fix `ResourceWarning: unclosed file` in `tests/test_auth_security.py:108-111` by closing `resp.close()` after asserting `resp.data`.
   - Note: `Post 314` (`052625`, 4th Week of May 2025) still contains a duplicate paste of `Post 311` (`May 5–9, 2025`, deduplicated safely by `pnl_analytics.py`); replace via Update Post if the original `May 26–30, 2025` table is recovered.

---

## 3. Prioritized Upgrade Checklist

### Tier 1 — Quick Wins (~30 min, High ROI, Zero Risk)
- [ ] Resize & compress `flaskblog/static/img/stocks.jpg` (`13.4 MB` → `~250 KB`) and convert `MethodsV2/` PNGs (`25 MB`) to WebP.
- [ ] Add `invalidate_pnl_cache()` in `pnl_analytics.py` and invoke it in `new_post`, `update_post`, and `delete_post`.
- [ ] Cache `site_theme.json` in memory with `mtime` check in `flaskblog/__init__.py`.
- [ ] Add SQLite indexes on `post(date_posted)` and `post(user_id)`.
- [ ] Fix `send_reset_email()` sender (`current_app.config.get('MAIL_USERNAME')`) and bind reset token salt to `user.password` hash for one-time use.
- [ ] Close `resp.close()` in `test_authenticated_pdf_route_and_path_traversal_guard` to eliminate the `ResourceWarning`.
- [ ] Harden `save_picture()` to force `.jpg`/`.png` output and remove replaced custom avatars.

### Tier 2 — Security & Production Hardening (~2–3 hrs)
- [ ] Move `flaskblog/static/pdf/` outside `static/` (e.g., `instance/private_pdfs/`) and serve strictly via `/pdf/<weekly_id>` (update `tests/test_auth_security.py` accordingly).
- [ ] Upgrade dependency stack in a clean venv (`Flask 3.x`, `Werkzeug 3.x`, `Jinja2 3.x`, `SQLAlchemy 2.x`, `Flask-SQLAlchemy 3.x`, `Pillow 10+`, `certifi`, `Flask-Login`, `Flask-WTF`, `bcrypt`) and verify all 20+ tests pass.
- [ ] Add `role` column / `is_admin` property on `User` and replace hardcoded `username == "Admin"` checks.
- [ ] Add a `Content-Security-Policy` (CSP) header in `_apply_security_headers()`.
- [ ] Extract shared atomic JSON cache helpers into `flaskblog/cache_utils.py`.

### Tier 3 — Strategic Architecture (~1 day)
- [ ] Introduce a normalized `trade_session` SQLite table synced automatically whenever a `Post` is created/updated/deleted (keeps HTML report display intact while eliminating 11.9 MB HTML re-parsing and enabling instant SQL queries/audits).
- [ ] Extract inline JS/CSS from `pnl.html` and `daily_mnq.html` into versioned `flaskblog/static/js/` & `flaskblog/static/css/` assets to enable strict CSP and long-lived browser caching.
- [ ] Evaluate moving the `7.96 GB` PDF archive to private object storage (Cloudflare R2 / S3) if deploying remotely.

---

## 4. Verification Commands (When Revisiting)

```powershell
# Run full test suite (from C:\Users\colin\Documents\GitHub\WEBBLOG)
C:\Users\colin\Envs\WebBlog\Scripts\python.exe -m unittest discover -s tests -v

# Rebuild & verify P&L cache
C:\Users\colin\Envs\WebBlog\Scripts\python.exe -c "from flaskblog import create_app; from flaskblog.main.pnl_analytics import get_pnl_dashboard_data; app=create_app(); app.app_context().push(); d=get_pnl_dashboard_data(); print(d['summary'])"
```
