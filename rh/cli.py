import urllib.error
import urllib.request

import click

from .extensions import db
from .legacy_import import import_dump
from .models import Devotional, Tag


def register_cli(app):
    @app.cli.command("import-legacy")
    @click.argument("dump_path", type=click.Path(exists=True, dir_okay=False))
    @click.option(
        "--update-existing",
        is_flag=True,
        help="Overwrite already-imported rows with the dump's values (new-site fields such as tags are kept).",
    )
    def import_legacy(dump_path, update_existing):
        """Import devotionals and announcements from the old site's mysqldump."""
        result = import_dump(dump_path, update_existing=update_existing)
        for table in result.added:
            click.echo(
                f"{table}: {result.added[table]} added, "
                f"{result.updated[table]} updated, {result.skipped[table]} already present"
            )

    app.cli.add_command(devotionals_cli)


@click.group("devotionals")
def devotionals_cli():
    """Devotional maintenance commands."""


def head_content_length(url, timeout=15):
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "renewedhope-site"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        length = response.headers.get("Content-Length")
        return int(length) if length and length.isdigit() else None


@devotionals_cli.command("fill-audio-sizes")
@click.option("--limit", type=int, default=None, help="Only check this many recordings.")
def fill_audio_sizes(limit):
    """Look up file sizes for recordings that don't have one (for the podcast feed)."""
    stmt = db.select(Devotional).where(Devotional.audio_bytes.is_(None)).order_by(Devotional.date.desc())
    todo = [d for d in db.session.scalars(stmt) if d.is_mp3][:limit]
    filled = failed = 0
    with click.progressbar(todo, label=f"Checking {len(todo)} recordings") as bar:
        for d in bar:
            try:
                size = head_content_length(d.audio_url)
            except (urllib.error.URLError, TimeoutError, ValueError) as exc:
                failed += 1
                click.echo(f"\n  {d.slug}: {exc}", err=True)
                continue
            if size:
                d.audio_bytes = size
                filled += 1
                if filled % 25 == 0:
                    db.session.commit()
    db.session.commit()
    click.echo(f"{filled} sizes filled, {failed} failed.")


@devotionals_cli.command("tag")
@click.argument("slug")
@click.argument("tags", nargs=-1, required=True)
@click.option("--remove", is_flag=True, help="Remove these tags instead of adding them.")
def tag_devotional(slug, tags, remove):
    """Add (or --remove) tags on a devotional, e.g.: flask devotionals tag 2026-12-14 Christmas Hope"""
    devotional = db.session.scalars(db.select(Devotional).where(Devotional.slug == slug)).first()
    if devotional is None:
        raise click.ClickException(f"No devotional with slug {slug!r}")
    for name in tags:
        tag = Tag.get_or_create(name)
        if remove:
            if tag in devotional.tags:
                devotional.tags.remove(tag)
        elif tag not in devotional.tags:
            devotional.tags.append(tag)
    db.session.commit()
    click.echo(f"{slug}: {', '.join(t.name for t in devotional.tags) or '(no tags)'}")
