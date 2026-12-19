"""Admin pages for guilds, page text, the gallery and site settings."""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from flask_wtf import FlaskForm
from wtforms import SelectField, StringField
from wtforms.validators import Length, Optional

from .admin import bp
from .admin_forms import (
    ContentBlockForm,
    GalleryImageForm,
    GalleryUploadForm,
    GuildForm,
    GuildLinkForm,
    RaidTeamForm,
    web_url,
)
from .content import BLOCKS, BLOCKS_BY_KEY, SETTINGS, clean_html, get_block, get_setting, save_block, save_setting
from .extensions import db
from .images import ImageError, process_image, save_image
from .models import GalleryImage, Guild, GuildLink, RaidTeam
from .raiderio import progress_for, refresh


def image_choices():
    images = db.session.scalars(GalleryImage.ordered()).all()
    return [("", "No picture")] + [(str(i.id), i.caption or f"Picture #{i.id}") for i in images]


def reorder(items, item_id, direction):
    """Swap an item with its neighbour and renumber sort_order. Returns False if not found."""
    index = next((i for i, item in enumerate(items) if item.id == item_id), None)
    if index is None:
        return False
    other = index - 1 if direction == "up" else index + 1
    if 0 <= other < len(items):
        items[index], items[other] = items[other], items[index]
        for position, item in enumerate(items):
            item.sort_order = position
        db.session.commit()
    return True


# --- Guilds ------------------------------------------------------------------


def all_guilds():
    return db.session.scalars(db.select(Guild).order_by(Guild.sort_order, Guild.id)).all()


@bp.route("/guilds")
def guilds():
    return render_template("admin/guilds.html", guilds=all_guilds())


def guild_form_page(form, guild=None):
    progress = progress_for(guild, auto_refresh=False) if guild else None
    return render_template("admin/guild_form.html", form=form, guild=guild, progress=progress)


def save_guild(form, guild):
    description = form.description.data
    form.populate_obj(guild)
    guild.description = clean_html(description)
    guild.image_id = int(form.image_id.data) if (form.image_id.data or "").isdigit() else None
    for attr in ("realm", "ruleset", "gm", "tagline", "recruiting", "raiderio_realm", "raiderio_name"):
        value = (getattr(guild, attr) or "").strip()
        setattr(guild, attr, value or (None if attr not in ("realm", "tagline") else ""))
    if not guild.raiderio_realm:
        guild.raiderio_data = guild.raiderio_fetched_at = None


@bp.route("/guilds/new", methods=["GET", "POST"])
def new_guild():
    form = GuildForm()
    form.image_id.choices = image_choices()
    if form.validate_on_submit():
        guild = Guild(sort_order=len(all_guilds()))
        save_guild(form, guild)
        db.session.add(guild)
        db.session.commit()
        flash(f"Added {guild.name}. Now add its raid teams and links below.", "success")
        return redirect(url_for("admin.edit_guild", guild_id=guild.id))
    return guild_form_page(form)


@bp.route("/guilds/<int:guild_id>/edit", methods=["GET", "POST"])
def edit_guild(guild_id):
    guild = db.get_or_404(Guild, guild_id)
    form = GuildForm(obj=guild)
    form.image_id.choices = image_choices()
    if request.method == "GET":
        form.image_id.data = str(guild.image_id or "")
    if form.validate_on_submit():
        realm_before = guild.raiderio_realm, guild.raiderio_name
        save_guild(form, guild)
        if (guild.raiderio_realm, guild.raiderio_name) != realm_before:
            guild.raiderio_fetched_at = None  # look it up again on next view
        db.session.commit()
        flash(f"Saved {guild.name}.", "success")
        return redirect(url_for("admin.edit_guild", guild_id=guild.id))
    return guild_form_page(form, guild)


@bp.route("/guilds/<int:guild_id>/move", methods=["POST"])
def move_guild(guild_id):
    if not reorder(all_guilds(), guild_id, request.form.get("direction")):
        abort(404)
    return redirect(url_for("admin.guilds"))


@bp.route("/guilds/<int:guild_id>/delete", methods=["POST"])
def delete_guild(guild_id):
    guild = db.get_or_404(Guild, guild_id)
    db.session.delete(guild)
    db.session.commit()
    flash(f"Deleted {guild.name}.", "success")
    return redirect(url_for("admin.guilds"))


@bp.route("/guilds/<int:guild_id>/raiderio", methods=["POST"])
def refresh_raiderio(guild_id):
    guild = db.get_or_404(Guild, guild_id)
    if not guild.raiderio_realm:
        flash("Set the Raider.IO realm first.", "error")
    elif refresh(guild):
        flash("Raider.IO progress updated.", "success")
    else:
        flash("Raider.IO didn't answer, or couldn't find that guild. Check the realm and name.", "error")
    return redirect(url_for("admin.edit_guild", guild_id=guild.id))


# --- Raid teams and links (shown on the guild's edit page) --------------------


@bp.route("/guilds/<int:guild_id>/teams/new", methods=["GET", "POST"])
@bp.route("/teams/<int:team_id>/edit", methods=["GET", "POST"])
def edit_team(guild_id=None, team_id=None):
    team = db.get_or_404(RaidTeam, team_id) if team_id else None
    guild = team.guild if team else db.get_or_404(Guild, guild_id)
    form = RaidTeamForm(obj=team)
    if form.validate_on_submit():
        if team is None:
            team = RaidTeam(guild=guild, sort_order=len(guild.raid_teams))
            db.session.add(team)
        form.populate_obj(team)
        db.session.commit()
        flash(f"Saved {team.name}.", "success")
        return redirect(url_for("admin.edit_guild", guild_id=guild.id))
    return render_template("admin/simple_form.html", form=form, guild=guild,
                           heading=f"{'Edit' if team else 'Add'} raid team · {guild.name}")


@bp.route("/teams/<int:team_id>/delete", methods=["POST"])
def delete_team(team_id):
    team = db.get_or_404(RaidTeam, team_id)
    guild_id = team.guild_id
    db.session.delete(team)
    db.session.commit()
    flash(f"Removed {team.name}.", "success")
    return redirect(url_for("admin.edit_guild", guild_id=guild_id))


@bp.route("/guilds/<int:guild_id>/links/new", methods=["GET", "POST"])
@bp.route("/links/<int:link_id>/edit", methods=["GET", "POST"])
def edit_link(guild_id=None, link_id=None):
    link = db.get_or_404(GuildLink, link_id) if link_id else None
    guild = link.guild if link else db.get_or_404(Guild, guild_id)
    form = GuildLinkForm(obj=link)
    if form.validate_on_submit():
        if link is None:
            link = GuildLink(guild=guild, sort_order=len(guild.links))
            db.session.add(link)
        form.populate_obj(link)
        link.url = link.url.strip()
        db.session.commit()
        flash(f"Saved the {link.label} link.", "success")
        return redirect(url_for("admin.edit_guild", guild_id=guild.id))
    return render_template("admin/simple_form.html", form=form, guild=guild,
                           heading=f"{'Edit' if link else 'Add'} link · {guild.name}")


@bp.route("/links/<int:link_id>/delete", methods=["POST"])
def delete_link(link_id):
    link = db.get_or_404(GuildLink, link_id)
    guild_id = link.guild_id
    db.session.delete(link)
    db.session.commit()
    flash(f"Removed the {link.label} link.", "success")
    return redirect(url_for("admin.edit_guild", guild_id=guild_id))


# --- Page text -----------------------------------------------------------------


@bp.route("/pages")
def pages():
    return render_template("admin/pages.html", blocks=BLOCKS)


@bp.route("/pages/<key>", methods=["GET", "POST"])
def edit_page(key):
    block = BLOCKS_BY_KEY.get(key) or abort(404)
    form = ContentBlockForm()
    if request.method == "GET":
        form.html.data = get_block(key)
    if form.validate_on_submit():
        save_block(key, form.html.data, current_user.name)
        db.session.commit()
        flash(f"Saved “{block.label}”.", "success")
        return redirect(url_for("admin.pages"))
    return render_template("admin/page_form.html", form=form, block=block)


@bp.route("/pages/<key>/reset", methods=["POST"])
def reset_page(key):
    block = BLOCKS_BY_KEY.get(key) or abort(404)
    save_block(key, block.default, current_user.name)
    db.session.commit()
    flash(f"“{block.label}” is back to the original text.", "success")
    return redirect(url_for("admin.edit_page", key=key))


# --- Gallery -------------------------------------------------------------------


def ordered_images():
    return db.session.scalars(GalleryImage.ordered()).all()


@bp.route("/gallery", methods=["GET", "POST"])
def gallery():
    form = GalleryUploadForm()
    if form.validate_on_submit():
        added, problems = 0, []
        top = min((i.sort_order for i in ordered_images()), default=0)
        for upload in form.images.data:
            if not upload or not upload.filename:
                continue
            try:
                processed = process_image(upload.stream)
                url, thumb_url = save_image(processed)
            except ImageError as exc:
                problems.append(f"{upload.filename}: {exc}")
                continue
            top -= 1
            db.session.add(GalleryImage(caption=(form.caption.data or "").strip(), url=url, thumb_url=thumb_url,
                                        width=processed.width, height=processed.height, sort_order=top))
            added += 1
        db.session.commit()
        if added:
            flash(f"Added {added} picture{'s' if added != 1 else ''}.", "success")
        for problem in problems:
            flash(problem, "error")
        return redirect(url_for("admin.gallery"))
    return render_template("admin/gallery.html", form=form, images=ordered_images())


@bp.route("/gallery/<int:image_id>", methods=["POST"])
def update_image(image_id):
    image = db.get_or_404(GalleryImage, image_id)
    form = GalleryImageForm()
    if form.validate_on_submit():
        image.caption = (form.caption.data or "").strip()
        image.is_published = form.is_published.data
        db.session.commit()
        flash("Picture saved.", "success")
    return redirect(url_for("admin.gallery") + f"#image-{image.id}")


@bp.route("/gallery/<int:image_id>/move", methods=["POST"])
def move_image(image_id):
    if not reorder(ordered_images(), image_id, request.form.get("direction")):
        abort(404)
    return redirect(url_for("admin.gallery") + f"#image-{image_id}")


@bp.route("/gallery/<int:image_id>/delete", methods=["POST"])
def delete_image(image_id):
    image = db.get_or_404(GalleryImage, image_id)
    # Guilds using it fall back to no picture (done here, not by the database,
    # because SQLite doesn't enforce ON DELETE SET NULL).
    db.session.execute(db.update(Guild).where(Guild.image_id == image.id).values(image_id=None))
    db.session.delete(image)
    if get_setting("hero_image_id") == str(image_id):
        save_setting("hero_image_id", "")
    db.session.commit()
    flash("Picture removed from the site.", "success")
    return redirect(url_for("admin.gallery"))


# --- Settings ------------------------------------------------------------------


def settings_form():
    class SettingsForm(FlaskForm):
        pass

    for s in SETTINGS:
        if s.kind == "image":
            field = SelectField(s.label, choices=image_choices(), validate_choice=False, description=s.help)
        elif s.kind == "url":
            field = StringField(s.label, validators=[Optional(), Length(max=1000), web_url()], description=s.help)
        else:
            field = StringField(s.label, validators=[Optional(), Length(max=300)], description=s.help)
        setattr(SettingsForm, s.key, field)
    return SettingsForm()


@bp.route("/settings", methods=["GET", "POST"])
def settings():
    form = settings_form()
    if request.method == "GET":
        for s in SETTINGS:
            getattr(form, s.key).data = get_setting(s.key) if s.kind != "image" else (get_setting(s.key) or "")
    if form.validate_on_submit():
        for s in SETTINGS:
            save_setting(s.key, getattr(form, s.key).data)
        db.session.commit()
        flash("Settings saved.", "success")
        return redirect(url_for("admin.settings"))
    return render_template("admin/settings.html", form=form, settings=SETTINGS)
