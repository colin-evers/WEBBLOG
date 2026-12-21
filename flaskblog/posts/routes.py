import os
import re
from flask import (render_template, url_for, flash,
                   redirect, request, abort, Blueprint, current_app, send_from_directory)
from flask_login import current_user, login_required
from sqlalchemy import and_, or_
from flaskblog import db
from flaskblog.models import Post
from flaskblog.posts.forms import PostForm
from flaskblog.main.routes import auth_required
from flaskblog.main.pnl_analytics import get_post_weekly_stats

posts = Blueprint('posts', __name__)

_WEEKLY_ID_RE = re.compile(r"^\d{6}$")


@posts.route("/post/new", methods=['GET', 'POST'])
@login_required
def new_post():
    if current_user.username != "Admin":
        abort(403)
    form = PostForm()
    if form.validate_on_submit():
        post = Post(
            title=form.title.data,
            content=form.content.data,
            author=current_user,
            teaser_title=form.teaser_title.data,
            teaser_details=form.teaser_details.data,
            teaser_caption=form.teaser_caption.data,
            teaser_img=form.teaser_img.data,
            teaser_content=form.teaser_content.data,
            teaser_wkid=form.teaser_wkid.data,
        )
        db.session.add(post)
        db.session.commit()
        flash('Your post has been created!', 'success')
        return redirect(url_for('posts.post', post_id=post.id))
    return render_template('create_post.html', title='New Post',
                           form=form, legend='New Post')


@posts.route("/post/<int:post_id>")
@auth_required
def post(post_id):
    post = Post.query.get_or_404(post_id)
    weekly = post.teaser_wkid or ""
    has_pdf = bool(
        weekly
        and _WEEKLY_ID_RE.match(weekly)
        and os.path.exists(
            os.path.join(current_app.root_path, "static", "pdf", f"weekly{weekly}.pdf")
        )
    )
    week_stats = get_post_weekly_stats().get(post.id)

    prev_post = (
        Post.query.filter(
            or_(
                Post.date_posted < post.date_posted,
                and_(Post.date_posted == post.date_posted, Post.id < post.id),
            )
        )
        .order_by(Post.date_posted.desc(), Post.id.desc())
        .first()
    )
    next_post = (
        Post.query.filter(
            or_(
                Post.date_posted > post.date_posted,
                and_(Post.date_posted == post.date_posted, Post.id > post.id),
            )
        )
        .order_by(Post.date_posted.asc(), Post.id.asc())
        .first()
    )

    return render_template(
        'post.html',
        weekly=weekly,
        has_pdf=has_pdf,
        title=post.title,
        post=post,
        week_stats=week_stats,
        prev_post=prev_post,
        next_post=next_post,
    )


@posts.route("/embed_viewer/<weekly_id>")
@auth_required
def embed_viewer(weekly_id):
    if not _WEEKLY_ID_RE.match(weekly_id):
        abort(404)
    return render_template('embed_viewer.html', weekly=weekly_id, title=f"Charts — weekly{weekly_id}")


@posts.route("/detach_viewer/<weekly_id>")
@auth_required
def detach_viewer(weekly_id):
    if not _WEEKLY_ID_RE.match(weekly_id):
        abort(404)
    return render_template('detach_viewer.html', weekly=weekly_id, title=f"Charts — weekly{weekly_id}")


@posts.route("/pdf/<weekly_id>")
@auth_required
def serve_pdf(weekly_id):
    if not _WEEKLY_ID_RE.match(weekly_id):
        abort(404)
    pdf_dir = os.path.join(current_app.root_path, "static", "pdf")
    filename = f"weekly{weekly_id}.pdf"
    if not os.path.isfile(os.path.join(pdf_dir, filename)):
        abort(404)
    return send_from_directory(pdf_dir, filename, mimetype="application/pdf")


@posts.route("/post/<int:post_id>/update", methods=['GET', 'POST'])
@login_required
def update_post(post_id):
    post = Post.query.get_or_404(post_id)
    if post.author != current_user:
        abort(403)
    form = PostForm()
    if form.validate_on_submit():
        post.title = form.title.data
        post.content = form.content.data
        post.teaser_title = form.teaser_title.data
        post.teaser_details = form.teaser_details.data
        post.teaser_caption = form.teaser_caption.data
        post.teaser_img = form.teaser_img.data
        post.teaser_content = form.teaser_content.data
        post.teaser_wkid = form.teaser_wkid.data
        db.session.commit()
        flash('Your post has been updated!', 'success')
        return redirect(url_for('posts.post', post_id=post.id))
    elif request.method == 'GET':
        form.title.data = post.title
        form.content.data = post.content
        form.teaser_title.data = post.teaser_title
        form.teaser_details.data = post.teaser_details
        form.teaser_caption.data = post.teaser_caption
        form.teaser_img.data = post.teaser_img
        form.teaser_content.data = post.teaser_content
        form.teaser_wkid.data = post.teaser_wkid
    return render_template('create_post.html', title='Update Post',
                           form=form, legend='Update Post')


@posts.route("/post/<int:post_id>/delete", methods=['POST'])
@login_required
def delete_post(post_id):
    post = Post.query.get_or_404(post_id)
    if post.author != current_user:
        abort(403)
    db.session.delete(post)
    db.session.commit()
    flash('Your post has been deleted!', 'success')
    return redirect(url_for('main.trades'))
