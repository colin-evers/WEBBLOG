import os


class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY') or '5791628bb0b13ce0c676dfde280ba245'
    SQLALCHEMY_DATABASE_URI = os.environ.get('SQLALCHEMY_DATABASE_URI') or 'sqlite:///site.db'
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    REMEMBER_COOKIE_HTTPONLY = True
    # Enable Secure cookies in HTTPS deployments (e.g. set FLASK_HTTPS_ONLY=1 on PythonAnywhere)
    _https_only = os.environ.get('FLASK_HTTPS_ONLY', '').lower() in ('1', 'true', 'yes')
    SESSION_COOKIE_SECURE = _https_only
    REMEMBER_COOKIE_SECURE = _https_only

    MAIL_SERVER = 'smtp.googlemail.com'
    MAIL_PORT = 587
    MAIL_USE_TLS = True

    MAIL_USERNAME = os.environ.get('EMAIL_USER') or 'developmenttest1234abcd@gmail.com'
    MAIL_PASSWORD = os.environ.get('EMAIL_PASS') or '1234ABCD'
