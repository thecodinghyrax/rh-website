import os
from datetime import datetime, time
from email.utils import format_datetime

from flask import (
    Blueprint,
    abort,
    current_app,
    make_response,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)

from . import SITE_TIMEZONE, local_today
from .content import get_block, get_image_setting, get_setting
from .extensions import db
from .models import Announcement, Devotional, GalleryImage, Guild
from .raiderio import progress_for
from .search import DevotionalSearch, filter_options

bp = Blueprint("public", __name__)


def guilds_with_progress():
    guilds = db.session.scalars(Guild.active_ordered()).all()
    return [(g, progress_for(g)) for g in guilds]


def published_images(limit=None):
    stmt = GalleryImage.ordered().where(GalleryImage.is_published.is_(True))
    return db.session.scalars(stmt.limit(limit) if limit else stmt).all()


@bp.route("/")
def home():
    return render_template(
        "home.html",
        latest=db.session.scalars(Devotional.newest_first().limit(1)).first(),
        announcements=db.session.scalars(Announcement.active(local_today())).all(),
        guilds=guilds_with_progress(),
        intro=get_block("home_intro"),
        tagline=get_setting("tagline"),
        hero=get_image_setting("hero_image_id"),
        images=published_images(limit=6),
    )


@bp.route("/guilds")
def guilds():
    return render_template("guilds.html", guilds=guilds_with_progress(), intro=get_block("guilds_intro"))


@bp.route("/about")
def about():
    return render_template("page.html", title="About us", html=get_block("about"))


@bp.route("/join")
def join():
    return render_template("join.html", html=get_block("join"))


@bp.route("/gallery")
def gallery():
    return render_template("gallery.html", images=published_images())


@bp.route("/uploads/<path:name>")
def uploaded_file(name):
    """Local development only: images saved to instance/uploads when Azure isn't set up."""
    return send_from_directory(os.path.join(current_app.instance_path, "uploads"), name)


@bp.route("/devotionals")
def devotionals():
    search = DevotionalSearch.from_args(request.args)
    page = db.paginate(
        search.statement(),
        page=request.args.get("page", 1, type=int),
        per_page=current_app.config["DEVOTIONALS_PER_PAGE"],
        error_out=False,
    )
    return render_template("devotionals/index.html", page=page, search=search, options=filter_options())


@bp.route("/devotionals/<slug>")
def devotional(slug):
    item = db.session.scalars(Devotional.published().where(Devotional.slug == slug)).first()
    if item is None:
        abort(404)
    return render_template("devotionals/detail.html", devotional=item)


def episode_pub_date(day):
    hour, minute = current_app.config["DEVOTIONAL_START"]
    return format_datetime(datetime.combine(day, time(hour, minute), SITE_TIMEZONE))


@bp.route("/devotionals/feed.xml")
def podcast_feed():
    episodes = [d for d in db.session.scalars(Devotional.newest_first()) if d.is_mp3]
    xml = render_template(
        "feed.xml",
        episodes=episodes,
        pub_date=episode_pub_date,
        last_build=episode_pub_date(episodes[0].date) if episodes else None,
    )
    response = make_response(xml)
    response.headers["Content-Type"] = "application/rss+xml; charset=utf-8"
    response.headers["Cache-Control"] = "public, max-age=3600"
    return response


@bp.route("/sitemap.xml")
def sitemap():
    pages = [
        (url_for(f"public.{name}", _external=True), None)
        for name in ("home", "about", "guilds", "join", "devotionals", "gallery")
    ]
    for d in db.session.scalars(Devotional.newest_first()):
        pages.append((url_for("public.devotional", slug=d.slug, _external=True), d.updated_at.date()))
    response = make_response(render_template("sitemap.xml", pages=pages))
    response.headers["Content-Type"] = "application/xml; charset=utf-8"
    return response


@bp.route("/robots.txt")
def robots():
    body = f"User-agent: *\nAllow: /\nSitemap: {url_for('public.sitemap', _external=True)}\n"
    return body, 200, {"Content-Type": "text/plain; charset=utf-8"}


@bp.route("/devotional")
def legacy_devotionals():
    """The old site's URL, still linked from Discord posts and announcements."""
    return redirect(url_for("public.devotionals"), code=301)
