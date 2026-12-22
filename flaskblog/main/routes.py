import os
from functools import wraps
from flask import render_template, request, Blueprint, url_for, redirect, current_app, jsonify, abort
from flask_login import current_user, login_required
from flaskblog import save_site_theme
from flaskblog.models import Post
from flaskblog.main.pnl_analytics import get_pnl_dashboard_data, get_post_weekly_stats
from flaskblog.main.mnq_market import get_mnq_daily_data, get_mnq_15m_data, normalize_symbol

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
    return render_template('intro.html', title='Intro')


@main.route("/methods")
@auth_required
def methods():
    return render_template('methods.html', title='Methods')


@main.route("/trades")
@auth_required
def trades():
    page = request.args.get('page', 1, type=int)
    selected_year = request.args.get('year', type=int)
    selected_month = request.args.get('month', type=int)
    search_query = (request.args.get('q') or '').strip()

    week_stats = get_post_weekly_stats()
    all_posts_meta = (
        Post.query.with_entities(
            Post.id, Post.date_posted, Post.title,
            Post.teaser_title, Post.teaser_details, Post.teaser_caption
        )
        .order_by(Post.date_posted.desc())
        .all()
    )

    years_set = set()
    matching_ids = []
    q_low = search_query.lower()

    for pid, dt_posted, title, t_title, t_details, t_caption in all_posts_meta:
        st = week_stats.get(pid)
        p_year = st['year'] if st else dt_posted.year
        p_month = st['month'] if st else dt_posted.month
        years_set.add(p_year)

        if selected_year and p_year != selected_year:
            continue
        if selected_month and p_month != selected_month:
            continue
        if q_low:
            haystack = " ".join(filter(None, [title, t_title, t_details, t_caption])).lower()
            if q_low not in haystack:
                continue
        matching_ids.append(pid)

    query = Post.query.filter(Post.id.in_(matching_ids)) if (selected_year or selected_month or search_query) else Post.query
    posts = query.order_by(Post.date_posted.desc()).paginate(page=page, per_page=4)

    img_versions = {}
    pdf_exists = {}
    for post in posts.items:
        if post.teaser_img and post.teaser_img.startswith('/static/'):
            rel_path = post.teaser_img.lstrip('/')
            full_path = os.path.join(current_app.root_path, rel_path)
            if os.path.exists(full_path):
                img_versions[post.id] = int(os.path.getmtime(full_path))
        wk = (post.teaser_wkid or '').strip()
        if len(wk) == 6 and wk.isdigit():
            pdf_path = os.path.join(current_app.root_path, 'static', 'pdf', f'weekly{wk}.pdf')
            pdf_exists[post.id] = os.path.exists(pdf_path)

    return render_template(
        'trades.html',
        title='Trades',
        posts=posts,
        img_versions=img_versions,
        pdf_exists=pdf_exists,
        week_stats=week_stats,
        available_years=sorted(years_set, reverse=True),
        selected_year=selected_year,
        selected_month=selected_month,
        search_query=search_query,
    )


@main.route("/pnl")
@auth_required
def pnl():
    data = get_pnl_dashboard_data()
    return render_template('pnl.html', title='P&L Analytics', pnl_data=data, summary=data['summary'])


@main.route("/pnl/data")
@auth_required
def pnl_data():
    return jsonify(get_pnl_dashboard_data())


def _get_journal_day_markers():
    pnl_data = get_pnl_dashboard_data()
    return [
        {
            "date": d["date"],
            "net": d["net"],
            "trades": d["trades"],
            "post_id": d["post_id"],
        }
        for d in pnl_data.get("days", [])
    ]


@main.route("/daily-mnq")
@auth_required
def daily_mnq():
    market_data = get_mnq_daily_data()
    return render_template(
        'daily_mnq.html',
        title='Daily MNQ',
        market_data=market_data,
        summary=market_data['summary'],
        journal_days=_get_journal_day_markers(),
    )


@main.route("/daily-mnq/data")
@auth_required
def daily_mnq_data():
    force_refresh = request.args.get('refresh', '').lower() in ('1', 'true', 'yes')
    interval = (request.args.get('interval') or '1d').strip().lower()
    symbol = normalize_symbol(request.args.get('symbol'))
    if interval == '15m':
        payload = dict(get_mnq_15m_data(force_refresh=force_refresh, symbol=symbol))
        daily_sum = (get_mnq_daily_data(symbol=symbol) or {}).get('summary') or {}
        if daily_sum.get('yhod') is not None and daily_sum.get('ylod') is not None:
            s = dict(payload.get('summary') or {})
            s['yhod'] = daily_sum['yhod']
            s['ylod'] = daily_sum['ylod']
            s['yhod_date'] = daily_sum.get('yhod_date')
            payload['summary'] = s
        return jsonify(payload)
    payload = dict(get_mnq_daily_data(force_refresh=force_refresh, symbol=symbol))
    payload['interval'] = '1d'
    payload['journal_days'] = _get_journal_day_markers()
    return jsonify(payload)


@main.route("/admin/theme", methods=["POST"])
@login_required
def admin_set_theme():
    if current_user.username != "Admin":
        abort(403)
    body = request.get_json(silent=True) or {}
    saved = save_site_theme(current_app, body.get("theme"), body.get("style"))
    return jsonify({"ok": True, "theme": saved["theme"], "style": saved["style"]})


@main.route("/about")
@auth_required
def about():
    return render_template('about.html', title='About')
