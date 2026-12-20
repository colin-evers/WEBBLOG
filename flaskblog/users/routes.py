from urllib.parse import urlparse
from flask import render_template, url_for, flash, redirect, request, abort, Blueprint
from flask_login import login_user, current_user, logout_user, login_required
from sqlalchemy import func
from flaskblog import db, bcrypt
from flaskblog.models import User, Post
from flaskblog.users.forms import (RegistrationForm, LoginForm, UpdateAccountForm,
                                   RequestResetForm, ResetPasswordForm)
from flaskblog.users.utils import save_picture, send_reset_email
from flaskblog.main.pnl_analytics import get_post_weekly_stats

users = Blueprint('users', __name__)


@users.route("/", methods=['GET', 'POST'])
def index():
    if current_user.is_authenticated:
        return redirect(url_for('main.intro'))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter(func.lower(User.email) == form.email.data.strip().lower()).first()
        if user and bcrypt.check_password_hash(user.password, form.password.data):
            if user.username in ("GuestUser", "Admin"):
                login_user(user, remember=form.remember.data)
                return redirect(url_for('main.intro'))
            else:
                flash('Incorrect Guest Id. Please check email', 'danger')
        else:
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
        user = User.query.filter(func.lower(User.email) == form.email.data.strip().lower()).first()
        if user and bcrypt.check_password_hash(user.password, form.password.data):
            login_user(user, remember=form.remember.data)
            next_page = request.args.get('next')
            if next_page:
                parsed = urlparse(next_page)
                if parsed.scheme or parsed.netloc or not next_page.startswith('/') or next_page.startswith('//'):
                    next_page = None
            return redirect(next_page) if next_page else redirect(url_for('main.intro'))
        else:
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
    if current_user.username == "GuestUser":
        abort(403)
    form = UpdateAccountForm()
    if form.validate_on_submit():
        if form.picture.data:
            picture_file = save_picture(form.picture.data)
            current_user.image_file = picture_file
        current_user.username = form.username.data
        current_user.email = form.email.data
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
        user = User.query.filter(func.lower(User.email) == form.email.data.strip().lower()).first()
        send_reset_email(user)
        flash('An email has been sent with instructions to reset your password.', 'info')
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
