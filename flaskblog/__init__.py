import json
import os
import secrets
import tempfile
from flask import Flask, request, redirect, url_for
from flask_sqlalchemy import SQLAlchemy
from flask_bcrypt import Bcrypt
from flask_login import LoginManager, current_user
from flask_mail import Mail
from flask_wtf.csrf import CSRFProtect
from flaskblog.config import Config


db = SQLAlchemy()
bcrypt = Bcrypt()
login_manager = LoginManager()
login_manager.login_view = 'users.login'
login_manager.login_message_category = 'info'
mail = Mail()
csrf = CSRFProtect()


VALID_THEMES = (
    'fintech', 'tradezella', 'koyfin', 'ibkr', 'fidelity',
    'schwab', 'stripe', 'bloomberg', 'classic'
)
VALID_STYLES = ('framed', 'open', 'dark', 'compact', 'editorial')
DEFAULT_THEME_PREFS = {'theme': 'fintech', 'style': 'compact'}


def load_site_theme(app):
    """Load persisted site-wide theme/style from instance/site_theme.json."""
    path = os.path.join(app.instance_path, 'site_theme.json')
    try:
        if os.path.isfile(path):
            with open(path, 'r', encoding='utf-8') as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                t = raw.get('theme')
                s = raw.get('style')
                return {
                    'theme': t if t in VALID_THEMES else DEFAULT_THEME_PREFS['theme'],
                    'style': s if s in VALID_STYLES else DEFAULT_THEME_PREFS['style'],
                }
    except (OSError, ValueError, TypeError):
        pass
    return dict(DEFAULT_THEME_PREFS)


def save_site_theme(app, theme, style):
    """Atomically persist site-wide theme/style to instance/site_theme.json."""
    clean = {
        'theme': theme if theme in VALID_THEMES else DEFAULT_THEME_PREFS['theme'],
        'style': style if style in VALID_STYLES else DEFAULT_THEME_PREFS['style'],
    }
    path = os.path.join(app.instance_path, 'site_theme.json')
    tmp_path = None
    try:
        os.makedirs(app.instance_path, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix='site_theme_', suffix='.tmp', dir=app.instance_path)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(clean, f, separators=(',', ':'))
        os.replace(tmp_path, path)
    except OSError:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
    return clean


def _load_or_create_secret_key(app):
    """Ensure SECRET_KEY is a strong 256-bit key persisted outside Git in instance/.secret_key."""
    if app.config.get('SECRET_KEY'):
        return
    key_path = os.path.join(app.instance_path, '.secret_key')
    try:
        if os.path.isfile(key_path):
            with open(key_path, 'r', encoding='utf-8') as f:
                saved = f.read().strip()
            if len(saved) >= 32:
                app.config['SECRET_KEY'] = saved
                return
        os.makedirs(app.instance_path, exist_ok=True)
        new_key = secrets.token_hex(32)
        with open(key_path, 'w', encoding='utf-8') as f:
            f.write(new_key)
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
        app.config['SECRET_KEY'] = new_key
    except OSError:
        app.config['SECRET_KEY'] = secrets.token_hex(32)


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)
    _load_or_create_secret_key(app)

    db.init_app(app)
    bcrypt.init_app(app)
    login_manager.init_app(app)
    mail.init_app(app)
    csrf.init_app(app)

    @app.context_processor
    def _inject_site_theme():
        prefs = load_site_theme(app)
        return {'site_theme': prefs['theme'], 'site_style': prefs['style']}

    @app.url_defaults
    def _version_static_assets(endpoint, values):
        if endpoint == 'static':
            filename = values.get('filename')
            if filename and filename.endswith(('.css', '.js')) and 'v' not in values:
                file_path = os.path.join(app.static_folder, filename)
                if os.path.isfile(file_path):
                    values['v'] = int(os.path.getmtime(file_path))

    @app.before_request
    def _protect_private_static_pdfs():
        if request.path.startswith('/static/pdf/') and not current_user.is_authenticated:
            return redirect(url_for('users.index'))

    @app.after_request
    def _apply_security_headers(response):
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
        response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
        response.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
        if app.config.get('SESSION_COOKIE_SECURE'):
            response.headers.setdefault(
                'Strict-Transport-Security',
                'max-age=31536000; includeSubDomains'
            )
        return response

    from flaskblog.users.routes import users
    from flaskblog.posts.routes import posts
    from flaskblog.main.routes import main
    from flaskblog.errors.handlers import errors
    app.register_blueprint(users)
    app.register_blueprint(posts)
    app.register_blueprint(main)
    app.register_blueprint(errors)

    return app
