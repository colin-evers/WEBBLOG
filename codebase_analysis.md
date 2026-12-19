# WebBlog Codebase & Architecture Analysis

## 1. Executive Summary

**WebBlog** is a Python Flask web application tailored as an active trading journal, methodology reference, and performance log for **E-Micro Futures (MNQ)** trading on the CME. Originally derived from the standard Corey Schafer Flask application architecture, it has been substantially customized with:
- A specialized **Weekly Trade Log & Teaser** data pipeline.
- A dedicated, decoupled **PDF trade chart viewer** (`detach_viewer.html` & `embed_viewer.html`) with dynamic browser-specific zoom/fit parameters.
- A dual-tiered authentication system distinguishing **Guest Visitors** from **Members / Authors**.
- A custom 935-line **Tkinter Git Automation GUI** (`git_push.py`) with automatic rollbacks for local and remote repositories.
- Deployment support for **PythonAnywhere** (`evers.pythonanywhere.com`).
- A live SQLite database (`site.db`) holding **185 trade logs** (4 users) actively maintained from May 2023 through December 2026.
- For full system structure, routes, and the proposed P&L chart-caching design, see [`ARCHITECTURE.md`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/ARCHITECTURE.md).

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
1. **Public/Guest Access Gateway (`/`)**:
   - The root index route [`index()`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/routes.py#L13-L28) renders [`frontend.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/frontend.html).
   - If an authenticated user enters, they are forwarded to `/intro`.
   - The login form specifically verifies if the user is `"GuestUser"`. If valid, it logs in as the guest and redirects to `/intro`. Other accounts are rejected here with `"Incorrect Guest Id"`. `GuestUser` is explicitly blocked (`403`) from `/post/new` and `/account`.
2. **Member/Administrator Access (`/login`)**:
   - The standard [`login()`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/routes.py#L48-L65) route allows full member/admin authentication and validates `next` redirects with `urllib.parse.urlparse()` to prevent open redirects.
   - If a `GuestUser` visits `/login`, they are permitted to log in as a member.

### 4.2 Trade Inspection & PDF Detach Viewer
- Posts contain a `"View Trades"` trigger in [`post.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/post.html#L18-L38).
- Clicking executes `myDetach()`, which opens a popup window pointing to `/detach_viewer/<weekly_id>`.
- [`detach_viewer.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/detach_viewer.html) implements a custom JavaScript controller:
  - Fetches the weekly PDF via XHR with progress tracking (`0% - 100%`).
  - Detects browser engine (e.g. Microsoft Edge vs Chromium) to append `#view=FitV` or `#view=Fit`.
  - Embeds the PDF in a full-viewport element once loaded and provides a retry mechanism on failure.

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
- [`flaskblog/templates/pnl.html`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/templates/pnl.html): Page is a placeholder filled with Lorem Ipsum; does not yet implement the server-side static chart caching specification outlined in [`ARCHITECTURE.md`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/ARCHITECTURE.md).
- ~~Extraneous test files in `templates/`: `test.html`, `test - Copy.html`, and `layout.html.original`.~~ **Resolved (Dec 2026)** — removed unused template files.

---

## 7. Prioritized Recommendations

```mermaid
graph LR
    P1[Priority 1: Urgent Fixes] --> P2[Priority 2: Stability & Hygiene]
    P2 --> P3[Priority 3: Feature Completion]
    P3 --> P4[Priority 4: Stack Modernization]
```

1. **Security & Secrets Remediation (In Progress)**:
   - ~~Validate `next_page` redirects in [`users/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/users/routes.py)~~ — Fixed via `urllib.parse.urlparse`.
   - ~~Block `GuestUser` from `/post/new` and `/account`~~ — Fixed (`abort(403)`).
   - ~~Make [`flaskblog/config.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/config.py) honor env vars first (`os.environ.get(...) or ...`)~~ — Done; when ready, rotate secrets in PythonAnywhere WSGI / local `.env` and remove fallback literals and [`append.ps1`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/append.ps1).
2. **Defect Rectification (Completed — Dec 2026)**:
   - ~~Fix `len(post.teaser_wkid)` in [`flaskblog/posts/routes.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/posts/routes.py)~~ — Fixed (`weekly = post.teaser_wkid or ""`).
   - ~~Change `app.config.from_object(Config)` to `app.config.from_object(config_class)` in [`flaskblog/__init__.py`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/flaskblog/__init__.py)~~ — Fixed.
3. **Repository & Template Cleanup**:
   - ~~Remove unused test templates (`test.html`, `test - Copy.html`, `layout.html.original`).~~ — Removed.
   - ~~Fix duplicate `</head>` tag in `frontend.html` (`trades.html` tag nesting is already fixed).~~ — Both fixed.
   - Rename or relocate `# This file contains the WSGI configuration require.py`.
4. **P&L Module Implementation**:
   - Implement the static chart caching pipeline specified in [`ARCHITECTURE.md`](file:///C:/Users/colin/Documents/GitHub/WEBBLOG/ARCHITECTURE.md) for daily, weekly, and monthly performance visualizations.
5. **Modernization & Upgrade Path**:
   - Migrate token generation away from `TimedJSONWebSignatureSerializer` to prepare for Flask 2.x/3.x and Python 3.12+ compatibility.
