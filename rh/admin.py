"""Admin pages: devotionals, announcements and admins. Every route needs a login."""

from datetime import date

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required

from . import local_today
from .admin_forms import (
    AdminForm,
    AnnouncementForm,
    DevotionalForm,
    default_devotional_title,
    most_recent_monday,
    parse_tag_names,
)
from .extensions import db
from .models import Admin, Announcement, Devotional, Tag
from .search import DevotionalSearch
from .storage import audio_upload_target, uploads_enabled
from .tagging import suggest_tags

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.before_request
@login_required
def require_login():
    """Runs before every admin route; login_required redirects anonymous visitors."""


def owner_required():
    if not current_user.is_owner:
        abort(403)


@bp.route("/")
def dashboard():
    recent = db.session.scalars(
        db.select(Devotional).order_by(Devotional.date.desc(), Devotional.id.desc()).limit(5)
    ).all()
    announcements = db.session.scalars(Announcement.active(local_today())).all()
    counts = {
        "devotionals": db.session.scalar(db.select(db.func.count(Devotional.id))),
        "untagged": db.session.scalar(db.select(db.func.count(Devotional.id)).where(~Devotional.tags.any())),
        "no_leader": db.session.scalar(db.select(db.func.count(Devotional.id)).where(Devotional.leader.is_(None))),
    }
    return render_template("admin/dashboard.html", recent=recent, announcements=announcements, counts=counts)


# --- Devotionals -----------------------------------------------------------


@bp.route("/devotionals")
def devotionals():
    search = DevotionalSearch.from_args(request.args, include_unpublished=True)
    stmt = search.statement()
    missing = request.args.get("missing", "")
    if missing == "tags":
        stmt = stmt.where(~Devotional.tags.any())
    elif missing == "leader":
        stmt = stmt.where(Devotional.leader.is_(None))
    elif missing == "drafts":
        stmt = stmt.where(Devotional.is_published.is_(False))
    page = db.paginate(stmt, page=request.args.get("page", 1, type=int), per_page=25, error_out=False)
    return render_template("admin/devotionals.html", page=page, search=search, missing=missing)


def known_leaders():
    return db.session.scalars(
        db.select(Devotional.leader).where(Devotional.leader.is_not(None))
        .group_by(Devotional.leader).order_by(db.func.count(Devotional.id).desc())
    ).all()


def devotional_form_page(form, devotional=None):
    return render_template(
        "admin/devotional_form.html",
        form=form,
        devotional=devotional,
        leaders=known_leaders(),
        all_tags=db.session.scalars(db.select(Tag.name).order_by(Tag.name)).all(),
        uploads_enabled=uploads_enabled(),
        max_audio_mb=current_app.config["MAX_AUDIO_MB"],
    )


def save_devotional(form, devotional):
    day = form.date.data
    if devotional.slug is None or devotional.date != day:
        devotional.slug = Devotional.unique_slug(day, exclude_id=devotional.id)
    devotional.date = day
    devotional.title = (form.title.data or "").strip() or default_devotional_title(day)
    devotional.leader = (form.leader.data or "").strip() or None
    devotional.scripture = (form.scripture.data or "").strip() or None
    devotional.description = (form.description.data or "").strip()
    new_url = form.audio_url.data.strip()
    if new_url != devotional.audio_url:
        devotional.audio_bytes = None  # unknown until the upload tells us
    devotional.audio_url = new_url
    if form.audio_bytes.data:
        devotional.audio_bytes = int(form.audio_bytes.data)
    devotional.is_published = form.is_published.data
    devotional.tags = [Tag.get_or_create(name) for name in parse_tag_names(form.tags.data)]


@bp.route("/devotionals/new", methods=["GET", "POST"])
def new_devotional():
    form = DevotionalForm()
    if request.method == "GET":
        form.date.data = most_recent_monday(local_today())
    if form.validate_on_submit():
        devotional = Devotional()
        save_devotional(form, devotional)
        db.session.add(devotional)
        db.session.commit()
        flash(f"Added “{devotional.title}”.", "success")
        return redirect(url_for("admin.devotionals"))
    return devotional_form_page(form)


@bp.route("/devotionals/<int:devotional_id>/edit", methods=["GET", "POST"])
def edit_devotional(devotional_id):
    devotional = db.get_or_404(Devotional, devotional_id)
    form = DevotionalForm(obj=devotional)
    if request.method == "GET":
        form.tags.data = ", ".join(t.name for t in devotional.tags)
        form.audio_bytes.data = devotional.audio_bytes or ""
    if form.validate_on_submit():
        save_devotional(form, devotional)
        db.session.commit()
        flash(f"Saved “{devotional.title}”.", "success")
        return redirect(url_for("admin.devotionals"))
    return devotional_form_page(form, devotional)


@bp.route("/devotionals/<int:devotional_id>/delete", methods=["POST"])
def delete_devotional(devotional_id):
    devotional = db.get_or_404(Devotional, devotional_id)
    db.session.delete(devotional)
    db.session.commit()
    flash(f"Deleted “{devotional.title}”. The audio file is still in Azure if you need it.", "success")
    return redirect(url_for("admin.devotionals"))


@bp.route("/devotionals/upload-url", methods=["POST"])
def devotional_upload_url():
    """Sign a one-file upload URL for the browser. CSRF token comes in a header."""
    if not uploads_enabled():
        return jsonify(error="Audio uploads aren't set up yet. Paste the file's link instead."), 400
    data = request.get_json(silent=True) or {}
    try:
        day = date.fromisoformat(str(data.get("date", "")))
        size = int(data.get("size", 0))
    except ValueError:
        return jsonify(error="Pick the devotional's date first."), 400
    if not 0 < size <= current_app.config["MAX_AUDIO_MB"] * 1024 * 1024:
        return jsonify(error=f"Recordings must be under {current_app.config['MAX_AUDIO_MB']} MB."), 400
    target = audio_upload_target(day)
    return jsonify(upload_url=target.upload_url, public_url=target.public_url)


@bp.route("/devotionals/suggest-tags", methods=["POST"])
def devotional_suggest_tags():
    data = request.get_json(silent=True) or {}
    text = f"{data.get('title', '')}\n{data.get('description', '')}"
    return jsonify(tags=[name for name, _ in suggest_tags(text)])


# --- Announcements ---------------------------------------------------------


def ordered_announcements():
    return db.session.scalars(db.select(Announcement).order_by(Announcement.sort_order, Announcement.id.desc())).all()


@bp.route("/announcements")
def announcements():
    return render_template("admin/announcements.html", announcements=ordered_announcements(), today=local_today())


def save_announcement(form, announcement):
    form.populate_obj(announcement)
    announcement.title = announcement.title.strip()
    announcement.body = (announcement.body or "").strip()
    announcement.link_url = (announcement.link_url or "").strip() or None
    announcement.link_label = (announcement.link_label or "").strip() or None


@bp.route("/announcements/new", methods=["GET", "POST"])
def new_announcement():
    form = AnnouncementForm()
    if form.validate_on_submit():
        announcement = Announcement()
        save_announcement(form, announcement)
        # New announcements go to the top.
        announcement.sort_order = min((a.sort_order for a in ordered_announcements()), default=1) - 1
        db.session.add(announcement)
        db.session.commit()
        flash(f"Added “{announcement.title}”.", "success")
        return redirect(url_for("admin.announcements"))
    return render_template("admin/announcement_form.html", form=form, announcement=None)


@bp.route("/announcements/<int:announcement_id>/edit", methods=["GET", "POST"])
def edit_announcement(announcement_id):
    announcement = db.get_or_404(Announcement, announcement_id)
    form = AnnouncementForm(obj=announcement)
    if form.validate_on_submit():
        save_announcement(form, announcement)
        db.session.commit()
        flash(f"Saved “{announcement.title}”.", "success")
        return redirect(url_for("admin.announcements"))
    return render_template("admin/announcement_form.html", form=form, announcement=announcement)


@bp.route("/announcements/<int:announcement_id>/move", methods=["POST"])
def move_announcement(announcement_id):
    items = ordered_announcements()
    index = next((i for i, a in enumerate(items) if a.id == announcement_id), None)
    if index is None:
        abort(404)
    other = index - 1 if request.form.get("direction") == "up" else index + 1
    if 0 <= other < len(items):
        items[index], items[other] = items[other], items[index]
        for position, item in enumerate(items):
            item.sort_order = position
        db.session.commit()
    return redirect(url_for("admin.announcements"))


@bp.route("/announcements/<int:announcement_id>/delete", methods=["POST"])
def delete_announcement(announcement_id):
    announcement = db.get_or_404(Announcement, announcement_id)
    db.session.delete(announcement)
    db.session.commit()
    flash(f"Deleted “{announcement.title}”.", "success")
    return redirect(url_for("admin.announcements"))


# --- Admins ----------------------------------------------------------------


@bp.route("/admins", methods=["GET", "POST"])
def admins():
    form = AdminForm()
    if form.validate_on_submit():
        owner_required()
        discord_id = form.discord_id.data.strip()
        if db.session.scalars(db.select(Admin).where(Admin.discord_id == discord_id)).first():
            form.discord_id.errors.append("That Discord account is already an admin.")
        else:
            admin = Admin(discord_id=discord_id, name=form.name.data.strip(), is_owner=form.is_owner.data)
            db.session.add(admin)
            db.session.commit()
            flash(f"{admin.name} can now log in with Discord.", "success")
            return redirect(url_for("admin.admins"))
    everyone = db.session.scalars(db.select(Admin).order_by(Admin.is_active.desc(), Admin.name)).all()
    return render_template("admin/admins.html", admins=everyone, form=form)


def active_owner_count():
    return db.session.scalar(
        db.select(db.func.count(Admin.id)).where(Admin.is_owner.is_(True), Admin.is_active.is_(True))
    )


@bp.route("/admins/<int:admin_id>/toggle", methods=["POST"])
def toggle_admin(admin_id):
    owner_required()
    admin = db.get_or_404(Admin, admin_id)
    if admin.id == current_user.id:
        flash("You can't deactivate yourself.", "error")
    elif admin.is_active and admin.is_owner and active_owner_count() <= 1:
        flash("There must always be at least one active owner.", "error")
    else:
        admin.is_active = not admin.is_active
        db.session.commit()
        flash(f"{admin.name} is now {'active' if admin.is_active else 'deactivated'}.", "success")
    return redirect(url_for("admin.admins"))


@bp.route("/admins/<int:admin_id>/delete", methods=["POST"])
def delete_admin(admin_id):
    owner_required()
    admin = db.get_or_404(Admin, admin_id)
    if admin.id == current_user.id:
        flash("You can't remove yourself.", "error")
    elif admin.is_owner and admin.is_active and active_owner_count() <= 1:
        flash("There must always be at least one active owner.", "error")
    else:
        db.session.delete(admin)
        db.session.commit()
        flash(f"Removed {admin.name}.", "success")
    return redirect(url_for("admin.admins"))
