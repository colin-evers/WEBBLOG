import time
from collections import defaultdict
from urllib.parse import urlparse
from flask import render_template, url_for, flash, redirect, request, abort, Blueprint, current_app
from flask_login import login_user, current_user, logout_user, login_required
from sqlalchemy import func
from flaskblog import db, bcrypt
from flaskblog.models import User, Post
from flaskblog.users.forms import (RegistrationForm, LoginForm, UpdateAccountForm,
                                   RequestResetForm, ResetPasswordForm)
from flaskblog.users.utils import save_picture, send_reset_email
from flaskblog.main.pnl_analytics import get_post_weekly_stats

users = Blueprint('users', __name__)

# Lightweight in-memory sliding-window rate limiter for login endpoints (zero external deps)
_LOGIN_WINDOW_SECONDS = 300
_LOGIN_MAX_ATTEMPTS = 10
_FAILED_LOGINS = defaultdict(list)


def _client_ip():
    # Use proxy-supplied X-Real-IP or rightmost X-Forwarded-For entry to prevent client header spoofing
    real_ip = (request.headers.get('X-Real-IP') or '').strip()
    if real_ip:
        return real_ip
    forwarded = request.headers.get('X-Forwarded-For', '')
    if forwarded:
        return forwarded.split(',')[-1].strip()
    return request.remote_addr or 'unknown'


def _prune_attempts(ip, now):
    cutoff = now - _LOGIN_WINDOW_SECONDS
    recent = [ts for ts in _FAILED_LOGINS.get(ip, ()) if ts > cutoff]
    if recent:
        _FAILED_LOGINS[ip] = recent
    else:
        _FAILED_LOGINS.pop(ip, None)
    return recent


def _is_rate_limited(ip):
    return len(_prune_attempts(ip, time.monotonic())) >= _LOGIN_MAX_ATTEMPTS


def _record_failed_login(ip):
    now = time.monotonic()
    recent = _prune_attempts(ip, now)
    recent.append(now)
    _FAILED_LOGINS[ip] = recent
    # Bound memory if many distinct IPs probe over long uptime
    if len(_FAILED_LOGINS) > 2000:
        cutoff = now - _LOGIN_WINDOW_SECONDS
        for stale_ip in list(_FAILED_LOGINS.keys()):
            kept = [ts for ts in _FAILED_LOGINS[stale_ip] if ts > cutoff]
            if kept:
                _FAILED_LOGINS[stale_ip] = kept
            else:
                _FAILED_LOGINS.pop(stale_ip, None)


def _clear_failed_logins(ip):
    _FAILED_LOGINS.pop(ip, None)


@users.route("/", methods=['GET', 'POST'])
def index():
    if current_user.is_authenticated:
        return redirect(url_for('main.intro'))
    form = LoginForm()
    if form.validate_on_submit():
        ip = _client_ip()
        if _is_rate_limited(ip):
            flash('Too many failed login attempts. Please wait 5 minutes and try again.', 'danger')
            return render_template('frontend.html', title='Login', form=form), 429
        user = User.query.filter(func.lower(User.email) == form.email.data.strip().lower()).first()
        if user and bcrypt.check_password_hash(user.password, form.password.data):
            if user.username in ("GuestUser", "Admin"):
                _clear_failed_logins(ip)
                login_user(user, remember=form.remember.data)
                return redirect(url_for('main.intro'))
            else:
                _record_failed_login(ip)
                flash('Incorrect Guest Id. Please check email', 'danger')
        else:
            _record_failed_login(ip)
            flash('Login Unsuccessful. Please check email and password', 'danger')
    return render_template('frontend.html', title='Login', form=form)




@users.route("/register", methods=['GET', 'POST'])
@login_required
def register():
    if current_user.username != "Admin":
        abort(403)
    form = RegistrationForm()
    if form.validate_on_submit():
        hashed_password = bcrypt.generate_password_hash(form.password.data).decode('utf-8')
        user = User(username=form.username.data, email=form.email.data, password=hashed_password)
        db.session.add(user)
        db.session.commit()
        flash('Member account has been created!', 'success')
        return redirect(url_for('main.intro'))
    return render_template('register.html', title='Register Member', form=form)


@users.route("/login", methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated and current_user.username != "GuestUser":
        return redirect(url_for('main.intro'))
    form = LoginForm()
    if form.validate_on_submit():
        ip = _client_ip()
        if _is_rate_limited(ip):
            flash('Too many failed login attempts. Please wait 5 minutes and try again.', 'danger')
            return render_template('login.html', title='Login', form=form), 429
        user = User.query.filter(func.lower(User.email) == form.email.data.strip().lower()).first()
        if user and bcrypt.check_password_hash(user.password, form.password.data):
            _clear_failed_logins(ip)
            login_user(user, remember=form.remember.data)
            next_page = request.args.get('next')
            if next_page:
                parsed = urlparse(next_page)
                if parsed.scheme or parsed.netloc or not next_page.startswith('/') or next_page.startswith('//'):
                    next_page = None
            return redirect(next_page) if next_page else redirect(url_for('main.intro'))
        else:
            _record_failed_login(ip)
            flash('Login Unsuccessful. Please check email and password', 'danger')
    return render_template('login.html', title='Login', form=form)


@users.route("/logout")
def logout():
    logout_user()
    #return redirect(url_for('main.intro'))
    return redirect(url_for('users.index'))


@users.route("/account", methods=['GET', 'POST'])
@login_required
def account():
    if current_user.username != "Admin":
        abort(403)
    form = UpdateAccountForm()
    if form.validate_on_submit():
        if form.picture.data:
            picture_file = save_picture(form.picture.data)
            current_user.image_file = picture_file
        # Preserve Admin role username so role checks remain intact
        current_user.email = form.email.data.strip()
        db.session.commit()
        flash('Your account has been updated!', 'success')
        return redirect(url_for('users.account'))
    elif request.method == 'GET':
        form.username.data = current_user.username
        form.email.data = current_user.email
    image_file = url_for('static', filename='profile_pics/' + current_user.image_file)
    return render_template('account.html', title='Account',
                           image_file=image_file, form=form)


@users.route("/user/<string:username>")
def user_posts(username):
    if not current_user.is_authenticated:
        return redirect(url_for('users.index'))
    page = request.args.get('page', 1, type=int)
    user = User.query.filter_by(username=username).first_or_404()
    posts = Post.query.filter_by(author=user)\
        .order_by(Post.date_posted.desc())\
        .paginate(page=page, per_page=6)
    return render_template('user_posts.html', title=f'Posts by {user.username}', posts=posts, user=user, week_stats=get_post_weekly_stats())


@users.route("/reset_password", methods=['GET', 'POST'])
def reset_request():
    if current_user.is_authenticated and current_user.username != "GuestUser":
        return redirect(url_for('main.intro'))
    form = RequestResetForm()
    if form.validate_on_submit():
        ip = _client_ip()
        if _is_rate_limited(ip):
            flash('Too many requests. Please wait 5 minutes and try again.', 'danger')
            return render_template('reset_request.html', title='Reset Password', form=form), 429
        _record_failed_login(ip)
        user = User.query.filter(func.lower(User.email) == form.email.data.strip().lower()).first()
        if user is not None and current_app.config.get('MAIL_USERNAME') and current_app.config.get('MAIL_PASSWORD'):
            try:
                send_reset_email(user)
            except Exception:
                pass
        # Always return a generic message to prevent account/email enumeration
        flash('If an account with that email exists, password reset instructions have been sent.', 'info')
        return redirect(url_for('users.login'))
    return render_template('reset_request.html', title='Reset Password', form=form)


@users.route("/reset_password/<token>", methods=['GET', 'POST'])
def reset_token(token):
    if current_user.is_authenticated and current_user.username != "GuestUser":
        return redirect(url_for('main.intro'))
    user = User.verify_reset_token(token)
    if user is None:
        flash('That is an invalid or expired token', 'warning')
        return redirect(url_for('users.reset_request'))
    form = ResetPasswordForm()
    if form.validate_on_submit():
        hashed_password = bcrypt.generate_password_hash(form.password.data).decode('utf-8')
        user.password = hashed_password
        db.session.commit()
        flash('Your password has been updated! You are now able to log in', 'success')
        return redirect(url_for('users.login'))
    return render_template('reset_token.html', title='Reset Password', form=form)
