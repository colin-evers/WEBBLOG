# WebBlog Codebase & Architecture Analysis

## 1. Executive Summary

**WebBlog** is a Python Flask web application tailored as an active trading journal, methodology reference, and performance log for **E-Micro Futures (MNQ)** trading on the CME. Originally derived from the standard Corey Schafer Flask application architecture, it has been substantially customized with:
- A specialized **Weekly Trade Log & Teaser** data pipeline.
- A dedicated, decoupled **PDF trade chart viewer** (`detach_viewer.html` & `embed_viewer.html`) powered by double-buffered zero-flash PDF.js with an LRU pre-render cache and 1-click in-memory Blob Native PDF toggle.
- A live **Monthly & Cumulative P&L Analytics Dashboard** (`/pnl` & `/pnl/data`) powered by `pnl_analytics.py` (stdlib-only parser + auto-invalidating cache) and Chart.js 4.
- A dual-tiered authentication system distinguishing **Guest Visitors** (`GuestUser`) from **Admin / Members** (`Admin`), with Admin-only member registration and full CSRF protection.
- A custom 935-line **Tkinter Git Automation GUI** (`git_push.py`) with automatic rollbacks for local and remote repositories.
- Deployment support for **PythonAnywhere** (`evers.pythonanywhere.com`).
- A live SQLite database (`site.db`) holding **185 trade logs** (4 users, 837 unique trading days across 44 months) actively maintained from May 2023 through December 2026.
- For full system structure, routes, and the live P&L analytics architecture, see [`ARCHITECTURE.md`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/ARCHITECTURE.md).

---

## 2. System Architecture & Component Inventory

```mermaid
graph TD
    CLI[run.py CLI / WSGI Handler] --> Factory[create_app in flaskblog/__init__.py]
    Factory --> Config[Config in flaskblog/config.py]
    Factory --> Exts[Extensions: db, bcrypt, login_manager, mail]
    Factory --> BP_Main[Blueprint: main]
    Factory --> BP_Users[Blueprint: users]
    Factory --> BP_Posts[Blueprint: posts]
    Factory --> BP_Errors[Blueprint: errors]
    
    BP_Users --> AuthViews[Guest Login / Member Login / Reset]
    BP_Posts --> PostViews[Trade Posts / PDF Detach Viewer]
    BP_Main --> PageViews[Intro / Methods / Trades / P&L / About]
    
    Exts --> DB[(SQLite: site.db)]
    PostViews --> PDFStatic[Static PDFs: /static/pdf/weekly*.pdf]
    PostViews --> ImgStatic[Static Images: /static/img/BlogPics/*]
```

### Directory & File Structure

| Component | Path | Responsibility |
| :--- | :--- | :--- |
| **Application Runner** | [`run.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/run.py) | Parses command-line flags (`-port`, `-debug`, `-fdt`, `-fdt_redirect`) and starts the server. |
| **App Factory** | [`flaskblog/__init__.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/__init__.py) | Initializes Flask extensions and registers modular blueprints. |
| **Configuration** | [`flaskblog/config.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/config.py) | Defines database URI, application secrets, and email SMTP parameters. |
| **Data Models** | [`flaskblog/models.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/models.py) | Defines `User` and `Post` database tables and token generation. |
| **Users Blueprint** | [`flaskblog/users/`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/) | Login routing, registration, profile updates (Pillow image thumbnailing), password resets. |
| **Posts Blueprint** | [`flaskblog/posts/`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/posts/) | Trade blog entries, CRUD handlers, and specialized PDF viewers. |
| **Main Blueprint** | [`flaskblog/main/`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/main/) | Informational pages (`intro`, `methods`, `trades`, `pnl`, `about`). |
| **Error Handlers** | [`flaskblog/errors/`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/errors/) | Custom Jinja2 error pages for HTTP 403, 404, and 500. |
| **Git Tooling** | [`git_push.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/git_push.py) | Custom Tkinter desktop GUI for step-by-step git staging, committing, pushing, and rollbacks. |
| **WSGI Configuration** | [`# This file contains...`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/%23%20This%20file%20contains%20the%20WSGI%20configuration%20require.py) | PythonAnywhere web service entry point loading `run.app as application`. |

---

## 3. Database Schema & Data Models

Defined in [`flaskblog/models.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/models.py):

### 3.1 `User` Model
- `id` (`Integer`, Primary Key)
- `username` (`String(20)`, Unique, Not Null)
- `email` (`String(120)`, Unique, Not Null)
- `image_file` (`String(20)`, Default: `'default.jpg'`)
- `password` (`String(60)`, Hashed with Bcrypt)
- `posts` (`relationship` back-referenced to `Post`)
- Helper methods: [`get_reset_token`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/models.py#L21-L24) and [`verify_reset_token`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/models.py#L25-L33).

### 3.2 `Post` Model
- Standard fields: `id`, `title`, `date_posted`, `content`, `user_id` (foreign key to `user.id`).
- **Extended Teaser Metadata Fields** (tailored for weekly trading cards):
  - `teaser_title` (`Text`): Title displayed on card view.
  - `teaser_details` (`Text`): Short timeframe or metadata badge.
  - `teaser_caption` (`Text`): Summary notes for the trade week.
  - `teaser_img` (`Text`): Static file path for teaser preview image.
  - `teaser_content` (`Text`): Teaser body snippet.
  - `teaser_wkid` (`Text`): Weekly identifier (e.g. `'090726'`, linking to `/static/pdf/weekly090726.pdf`).

---

## 4. Key Workflows & Features

### 4.1 Dual-Tier Authentication Flow
1. **Public/Guest & Admin Gateway (`/`)**:
   - The root index route [`index()`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/routes.py#L14-L29) renders [`frontend.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/frontend.html).
   - Accepts both `"GuestUser"` (`GuestUser@demos.com`) and `"Admin"` (`Admin@demos.com`) using case-insensitive email lookup (`func.lower`). Other accounts are redirected to `/login`.
   - `GuestUser` is explicitly blocked (`403`) on `/post/new`, `/account`, and `/register`.
2. **Member/Administrator Access (`/login` & `/register`)**:
   - [`login()`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/routes.py#L48-L65) uses case-insensitive email lookup and validates `next` redirects via `urllib.parse.urlparse()` to prevent open redirects.
   - [`register()`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/routes.py#L34-L45) is restricted to authenticated `Admin` only (`403` for non-Admin).
   - All journal pages (`/intro`, `/methods`, `/trades`, `/pnl`, `/pnl/data`, `/about`, `/post/<id>`, `/detach_viewer/<weekly_id>`, `/embed_viewer/<weekly_id>`, `/user/<username>`) require authentication.

### 4.2 Trade Inspection & Zero-Flash PDF Detach Viewer
- Posts display a Weekly KPI summary strip, `← Older Week / Newer Week →` navigation, and a `"View Trades (PDF Charts)"` button (shown only when `static/pdf/weekly<wkid>.pdf` exists on disk) in [`post.html`](file:///c:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/post.html).
- Clicking executes `myDetach()`, opening `/detach_viewer/<weekly_id>` (strictly validated against `^\d{6}$`).
- [`detach_viewer.html`](file:///c:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/detach_viewer.html) downloads the PDF once via XHR into an in-memory Blob and renders slides via double-buffered offscreen **PDF.js** canvases + an adjacent-slide LRU pre-render cache (eliminating white flashes between slides), with a 1-click **Native PDF** toggle sharing the same in-memory Blob.

### 4.3 Git Push Automation Tool (`git_push.py`)
- Standalone Tkinter desktop utility.
- Provides a 5-step guided wizard:
  1. Initial pre-check, fetch, and stash status.
  2. Staging all changes (`git add -A`).
  3. Commit message dialog and execution.
  4. Remote update (`git push origin -u <branch>`).
  5. Verification and automated rollback capability (`git reset --soft HEAD~1`, `git push --force-with-lease`).

---

## 5. Security Vulnerabilities & Critical Findings

> [!CAUTION]
> **1. Hardcoded Secrets and Credentials in Version Control *(Partially Mitigated — Dec 2026)***
> In [`flaskblog/config.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/config.py#L4-L13) and [`append.ps1`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/append.ps1#L1-L4):
> - Updated `config.py` to use `os.environ.get(...) or '<fallback>'` so environment variables now take precedence whenever set, while keeping the existing fallback values so local dev and PythonAnywhere run with zero extra WSGI configuration.
> - **Remaining follow-up:** Rotate `SECRET_KEY` and mail credentials, set them as environment variables in PythonAnywhere's WSGI file (and a git-ignored `.env` locally), and then remove the fallback literals and `append.ps1`.

> [!NOTE]
> **2. Open Redirect Vulnerability in `/login` *(Resolved — Dec 2026)***
> In [`flaskblog/users/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/routes.py#L57-L62):
> `next_page` is now validated using `urllib.parse.urlparse()` to allow only relative same-host paths (`scheme == ''`, `netloc == ''`, starting with `/` and not `//`); external URLs are discarded and redirected to `main.intro`.

> [!WARNING]
> **3. Unsanitized Content Injection (`|safe`) *(Mitigated — Dec 2026)***
> In [`flaskblog/templates/post.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/post.html#L42):
> `{{ post.content|safe }}` is intentionally retained because weekly trade posts store generated HTML tables, `<style>` blocks, and inline `<svg>` P&L charts. To prevent untrusted HTML injection via the guest account, `GuestUser` is now explicitly blocked (`abort(403)`) on `/post/new` ([`flaskblog/posts/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/posts/routes.py#L11-L15)) and `/account` ([`flaskblog/users/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/routes.py#L75-L79)).

> [!NOTE]
> **4. Global CSRF Protection, Cookie Hardening & Route Auth *(Resolved — Dec 2026)***
> - Enabled `CSRFProtect(app)` in [`flaskblog/__init__.py`](file:///c:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/__init__.py) and added `csrf_token()` to the post delete form in [`post.html`](file:///c:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/post.html).
> - Hardened session cookies (`SESSION_COOKIE_HTTPONLY = True`, `SESSION_COOKIE_SAMESITE = 'Lax'`, `REMEMBER_COOKIE_HTTPONLY = True`) and disabled `SQLALCHEMY_TRACK_MODIFICATIONS` in [`flaskblog/config.py`](file:///c:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/config.py).
> - Locked `/register` to `Admin` only, protected `/post/<id>`, `/detach_viewer/<weekly_id>`, `/embed_viewer/<weekly_id>`, and `/user/<username>` behind login, and validated `weekly_id` against `^\d{6}$`.

---

## 6. Bugs & Technical Debt

### 6.1 Runtime Crash Risk in Post Detail View *(Resolved — Dec 2026)*
In [`flaskblog/posts/routes.py:27-31`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/posts/routes.py#L27-L31), previously `if len(post.teaser_wkid) != 0:` would raise `TypeError` (HTTP 500) if `teaser_wkid` were `None`. Fixed to `weekly = post.teaser_wkid or ""`.

### 6.2 App Factory Configuration Bug *(Resolved — Dec 2026)*
In [`flaskblog/__init__.py:18-20`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/__init__.py#L18-L20), previously `app.config.from_object(Config)` ignored the `config_class` parameter. Fixed to `app.config.from_object(config_class)`.

### 6.3 Deprecated Dependencies & Breaking Changes
- **`itsdangerous.TimedJSONWebSignatureSerializer`** in [`flaskblog/models.py:2`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/models.py#L2):
  This class was removed in `itsdangerous` 2.1.0. Upgrading dependencies will break password reset tokens unless migrated to `itsdangerous.URLSafeTimedSerializer` or `pyjwt`.
- **`datetime.utcnow`** in [`flaskblog/models.py:41`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/models.py#L41):
  Deprecated in Python 3.12+. Modern code should use `datetime.now(timezone.utc)`.
- **Flask 1.1.1 / SQLAlchemy 1.3.10**:
  The environment is currently locked to 2019-era releases. Newer Flask (2.x/3.x) and SQLAlchemy (2.0) introduce breaking changes for query syntax (`Model.query.get` -> `db.session.get`).

### 6.4 Manual Authentication Checks in `main/routes.py` *(Resolved — Dec 2026)*
In [`flaskblog/main/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/main/routes.py#L10-L55), the repeated `if current_user.is_authenticated` blocks across `/intro`, `/methods`, `/trades`, `/pnl`, and `/about` were consolidated into an `@auth_required` decorator that preserves the redirect to `/` (`users.index`, the Guest gateway).

### 6.5 Template Markup Inconsistencies
- ~~[`flaskblog/templates/frontend.html:14`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/frontend.html#L14): Duplicate closing `</head>` tags.~~ **Resolved (Dec 2026)** — removed duplicate `</head>` tag.
- ~~[`flaskblog/templates/trades.html:8`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/trades.html#L8): Mismatched tag nesting (`<a ...><h3 ...>...</a></h3>`).~~ **Resolved (Dec 2026)** — fixed to `<h3 ...><a ...>...</a> <span ...>...</span></h3>`; also added `?v=<mtime>` teaser image cache-busting and `transform: translateZ(0)` on `.teaser-pic` in [`main.css`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/static/main.css#L224-L232) to prevent Chromium GIF repaint stalls inside `.intro-inner-div`.
- ~~[`flaskblog/templates/pnl.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/pnl.html): Placeholder filled with Lorem Ipsum.~~ **Resolved (Dec 2026)** — Replaced with live interactive Monthly & Cumulative P&L Dashboard powered by [`pnl_analytics.py`](file:///c:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/main/pnl_analytics.py) and Chart.js 4.
- ~~Broken HTML / mixed-content links in `layout.html`, `about.html`, `user_posts.html`, `embed_viewer.html`, and `intro.html`.~~ **Resolved (Dec 2026)** — Upgraded all fonts/links to HTTPS, fixed nested `<body>`, unclosed `<div>`, `=intro-page` typo, and unified all templates on [`theme.css`](file:///c:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/static/theme.css).
- ~~Extraneous test/scratch files: `test.html`, `test - Copy.html`, `layout.html.original`, `welcome.html`, `dummy.html`.~~ **Resolved (Dec 2026)** — Removed all unused template/draft files.

---

## 7. Prioritized Recommendations

```mermaid
graph LR
    P1[Priority 1: Urgent Fixes] --> P2[Priority 2: Stability & Hygiene]
    P2 --> P3[Priority 3: Feature Completion]
    P3 --> P4[Priority 4: Stack Modernization]
```

1. **Security & Secrets Remediation (Mostly Complete)**:
   - ~~Validate `next_page` redirects, lock `/register` to Admin, block `GuestUser` from `/post/new` and `/account`, protect `/post/*` & viewers, enable `CSRFProtect`, harden cookie flags.~~ — All completed (Dec 2026).
   - ~~Make [`flaskblog/config.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/config.py) honor env vars first (`os.environ.get(...) or ...`)~~ — Done; when ready, rotate secrets in PythonAnywhere WSGI / local `.env` and remove fallback literals and [`append.ps1`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/append.ps1).
2. **Defect Rectification & Template Unification (Completed — Dec 2026)**:
   - ~~Fix `len(post.teaser_wkid)`, `from_object(config_class)`, `SQLALCHEMY_TRACK_MODIFICATIONS = False`, Post `#316` & `#334` DB typos, `embed_viewer`/`about`/`user_posts` HTML bugs, and unify all 20 templates under `theme.css`.~~ — All completed.
3. **P&L Module & UX Features (Completed — Dec 2026)**:
   - ~~Live Chart.js `/pnl` dashboard, `/trades` Year/Month/Search filters + P&L badges, `/post/<id>` Prev/Next Week nav + KPI strip, zero-flash PDF.js viewer, and rewritten `/methods` with interactive 4-stage bracket animation.~~ — All completed.
4. **Remaining Optional Follow-Ups**:
   - Rename or relocate `# This file contains the WSGI configuration require.py`.
   - Migrate token generation away from `TimedJSONWebSignatureSerializer` when upgrading to Flask 2.x/3.x and Python 3.12+.
