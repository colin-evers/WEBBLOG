from datetime import datetime, timezone
try:
    from itsdangerous import TimedJSONWebSignatureSerializer as _LegacySerializer
except ImportError:
    _LegacySerializer = None
    from itsdangerous import URLSafeTimedSerializer as _ModernSerializer
from flask import current_app
from flaskblog import db, login_manager
from flask_login import UserMixin


def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(20), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    image_file = db.Column(db.String(20), nullable=False, default='default.jpg')
    password = db.Column(db.String(60), nullable=False)
    posts = db.relationship('Post', backref='author', lazy=True)

    def get_reset_token(self, expires_sec=1800):
        secret = current_app.config['SECRET_KEY']
        if _LegacySerializer is not None:
            s = _LegacySerializer(secret, expires_sec)
            token = s.dumps({'user_id': self.id})
            return token.decode('utf-8') if isinstance(token, bytes) else token
        s = _ModernSerializer(secret)
        return s.dumps({'user_id': self.id}, salt='password-reset')

    @staticmethod
    def verify_reset_token(token, expires_sec=1800):
        secret = current_app.config['SECRET_KEY']
        try:
            if _LegacySerializer is not None:
                s = _LegacySerializer(secret)
                user_id = s.loads(token)['user_id']
            else:
                s = _ModernSerializer(secret)
                user_id = s.loads(token, salt='password-reset', max_age=expires_sec)['user_id']
        except Exception:
            return None
        return User.query.get(user_id)

    def __repr__(self):
        return f"User('{self.username}', '{self.email}', '{self.image_file}')"


class Post(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100), nullable=False)
    date_posted = db.Column(db.DateTime, nullable=False, default=_utcnow)
    content = db.Column(db.Text, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    teaser_title = db.Column(db.Text, nullable=True)
    teaser_details = db.Column(db.Text, nullable=True)
    teaser_caption = db.Column(db.Text, nullable=True)
    teaser_img = db.Column(db.Text, nullable=True)
    teaser_content = db.Column(db.Text, nullable=True)
    teaser_wkid = db.Column(db.Text, nullable=True)

    def __repr__(self):
        return f"Post('{self.title}', '{self.date_posted}')"
