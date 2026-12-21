import os


class Config:
    # Overridden via env var or auto-generated per-instance secret in create_app() (never committed to Git)
    SECRET_KEY = os.environ.get('SECRET_KEY') or None
    SQLALCHEMY_DATABASE_URI = os.environ.get('SQLALCHEMY_DATABASE_URI') or 'sqlite:///site.db'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5 MB max upload size

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    REMEMBER_COOKIE_HTTPONLY = True
    # Enable Secure cookies & HSTS in HTTPS deployments (set FLASK_HTTPS_ONLY=1 on PythonAnywhere)
    _https_only = os.environ.get('FLASK_HTTPS_ONLY', '').lower() in ('1', 'true', 'yes')
    SESSION_COOKIE_SECURE = _https_only
    REMEMBER_COOKIE_SECURE = _https_only

    MAIL_SERVER = 'smtp.googlemail.com'
    MAIL_PORT = 587
    MAIL_USE_TLS = True

    MAIL_USERNAME = os.environ.get('EMAIL_USER')
    MAIL_PASSWORD = os.environ.get('EMAIL_PASS')
