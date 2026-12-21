import os
import secrets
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
