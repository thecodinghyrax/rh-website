from flask import Blueprint, abort, current_app, redirect, render_template, request, url_for

from . import local_today
from .extensions import db
from .models import Announcement, Devotional

bp = Blueprint("public", __name__)


@bp.route("/")
def home():
    latest = db.session.scalars(Devotional.newest_first().limit(1)).first()
    announcements = db.session.scalars(Announcement.active(local_today())).all()
    return render_template("home.html", latest=latest, announcements=announcements)


@bp.route("/devotionals")
def devotionals():
    page = db.paginate(
        Devotional.newest_first(),
        page=request.args.get("page", 1, type=int),
        per_page=current_app.config["DEVOTIONALS_PER_PAGE"],
        error_out=False,
    )
    return render_template("devotionals/index.html", page=page)


@bp.route("/devotionals/<slug>")
def devotional(slug):
    item = db.session.scalars(Devotional.published().where(Devotional.slug == slug)).first()
    if item is None:
        abort(404)
    return render_template("devotionals/detail.html", devotional=item)


@bp.route("/devotional")
def legacy_devotionals():
    """The old site's URL, still linked from Discord posts and announcements."""
    return redirect(url_for("public.devotionals"), code=301)
