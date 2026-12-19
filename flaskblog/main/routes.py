import os
from functools import wraps
from flask import render_template, request, Blueprint, url_for, redirect, current_app, jsonify
from flask_login import current_user
from flaskblog.models import Post
from flaskblog.main.pnl_analytics import get_pnl_dashboard_data

main = Blueprint('main', __name__)


def auth_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for('users.index'))
        return f(*args, **kwargs)
    return decorated_function


@main.route("/intro")
@auth_required
def intro():
    return render_template('intro.html')


@main.route("/methods")
@auth_required
def methods():
    return render_template('methods.html')


@main.route("/trades")
@auth_required
def trades():
    page = request.args.get('page', 1, type=int)
    posts = Post.query.order_by(Post.date_posted.desc()).paginate(page=page, per_page=4)
    img_versions = {}
    for post in posts.items:
        if post.teaser_img and post.teaser_img.startswith('/static/'):
            rel_path = post.teaser_img.lstrip('/')
            full_path = os.path.join(current_app.root_path, rel_path)
            if os.path.exists(full_path):
                img_versions[post.id] = int(os.path.getmtime(full_path))
    return render_template('trades.html', posts=posts, img_versions=img_versions)


@main.route("/pnl")
@auth_required
def pnl():
    data = get_pnl_dashboard_data()
    return render_template('pnl.html', pnl_data=data, summary=data['summary'])


@main.route("/pnl/data")
@auth_required
def pnl_data():
    return jsonify(get_pnl_dashboard_data())


@main.route("/about")
@auth_required
def about():
    return render_template('about.html', rp=current_app.root_path, ip=current_app.instance_path, title='About')




