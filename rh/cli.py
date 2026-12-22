import csv
import urllib.error
import urllib.request

import click

from .extensions import db
from .legacy_import import import_dump
from .auth import make_login_link
from .models import Admin, Devotional, Guild, GuildLink, RaidTeam, Tag
from .raiderio import refresh as refresh_raiderio
from .tagging import suggest_leader, suggest_tags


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
    app.cli.add_command(admin_cli)
    app.cli.add_command(guilds_cli)


@click.group("admin")
def admin_cli():
    """Manage who can log in to /admin."""


def find_admin(who):
    """Look up an admin by Discord ID or by name (case-insensitive)."""
    admin = db.session.scalars(
        db.select(Admin).where((Admin.discord_id == who) | (db.func.lower(Admin.name) == who.lower()))
    ).first()
    if admin is None:
        raise click.ClickException(f"No admin matches {who!r}. See `flask admin list`.")
    return admin


@admin_cli.command("add")
@click.argument("discord_id")
@click.argument("name")
@click.option("--owner", is_flag=True, help="Can add and remove other admins.")
def admin_add(discord_id, name, owner):
    """Allow a Discord account into /admin, e.g.: flask admin add 123456789012345678 Drew --owner"""
    if not (discord_id.isdigit() and 15 <= len(discord_id) <= 21):
        raise click.ClickException("A Discord user ID is 15-21 digits (Developer Mode -> Copy User ID).")
    if db.session.scalars(db.select(Admin).where(Admin.discord_id == discord_id)).first():
        raise click.ClickException("That Discord account is already an admin.")
    db.session.add(Admin(discord_id=discord_id, name=name, is_owner=owner))
    db.session.commit()
    click.echo(f"Added {name}{' (owner)' if owner else ''}.")


@admin_cli.command("list")
def admin_list():
    """Show everyone who can log in."""
    for a in db.session.scalars(db.select(Admin).order_by(Admin.name)):
        flags = ", ".join(f for f, on in (("owner", a.is_owner), ("DEACTIVATED", not a.is_active)) if on)
        last = a.last_login_at.strftime("%Y-%m-%d") if a.last_login_at else "never"
        click.echo(f"{a.name:20} {a.discord_id:22} last login {last:10} {flags}")


@admin_cli.command("login-link")
@click.argument("who")
def admin_login_link(who):
    """Print a one-time login link (valid 10 minutes) for an admin, by Discord ID or name."""
    admin = find_admin(who)
    if not admin.is_active:
        raise click.ClickException(f"{admin.name} is deactivated.")
    click.echo(make_login_link(admin))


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


SUGGESTION_COLUMNS = [
    "slug", "date", "title", "leader", "suggested_leader", "leader_note",
    "tags", "suggested_tags", "why", "description",
]


@devotionals_cli.command("suggest-tags")
@click.argument("out_path", type=click.Path(dir_okay=False, writable=True))
@click.option("--include-tagged", is_flag=True, help="Also list devotionals that already have tags.")
def suggest_tags_command(out_path, include_tagged):
    """Write tag and leader suggestions to a CSV for review.

    Open the CSV in a spreadsheet, fix the suggested_tags column (tags
    separated by ";") and suggested_leader column, then run apply-suggestions.
    """
    known = set(db.session.scalars(db.select(Devotional.leader).where(Devotional.leader.is_not(None))))
    rows = []
    for d in db.session.scalars(db.select(Devotional).order_by(Devotional.date.desc())):
        if d.tags and not include_tagged:
            continue
        tags = suggest_tags(f"{d.title}\n{d.description}")
        leader, note = (None, None) if d.leader else suggest_leader(d.description, known)
        if not tags and not leader and not d.description:
            continue
        rows.append({
            "slug": d.slug,
            "date": d.date.isoformat(),
            "title": d.title,
            "leader": d.leader or "",
            "suggested_leader": leader or "",
            "leader_note": note or "",
            "tags": "; ".join(t.name for t in d.tags),
            "suggested_tags": "; ".join(name for name, _ in tags),
            "why": " | ".join(f"{name}: {', '.join(words)}" for name, words in tags),
            "description": d.description,
        })
    # utf-8-sig so Excel opens curly quotes and dashes correctly.
    with open(out_path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=SUGGESTION_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    with_tags = sum(1 for r in rows if r["suggested_tags"])
    with_leader = sum(1 for r in rows if r["suggested_leader"])
    click.echo(f"Wrote {len(rows)} rows to {out_path}: {with_tags} with tag suggestions, {with_leader} with a suggested leader.")


@devotionals_cli.command("apply-suggestions")
@click.argument("csv_path", type=click.Path(exists=True, dir_okay=False))
@click.option("--dry-run", is_flag=True, help="Show what would change without saving.")
def apply_suggestions(csv_path, dry_run):
    """Apply a reviewed suggestions CSV: adds tags and fills in missing leaders.

    Existing tags are never removed and recorded leaders are never replaced.
    """
    existing_tags = set(db.session.scalars(db.select(Tag.slug)))
    tags_added = leaders_set = 0
    new_tag_names, missing = set(), []
    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            d = db.session.scalars(db.select(Devotional).where(Devotional.slug == row["slug"])).first()
            if d is None:
                missing.append(row["slug"])
                continue
            for name in filter(None, (n.strip() for n in row.get("suggested_tags", "").split(";"))):
                tag = Tag.get_or_create(name)
                if tag.slug not in existing_tags:
                    new_tag_names.add(tag.name)
                    existing_tags.add(tag.slug)
                if tag not in d.tags:
                    d.tags.append(tag)
                    tags_added += 1
            leader = (row.get("suggested_leader") or "").strip()
            if leader and not d.leader:
                d.leader = leader[:100]
                leaders_set += 1
    if dry_run:
        db.session.rollback()
    else:
        db.session.commit()
    prefix = "Would add" if dry_run else "Added"
    click.echo(f"{prefix} {tags_added} tags and {leaders_set} leaders.")
    if new_tag_names:
        click.echo(f"New tags: {', '.join(sorted(new_tag_names))}")
    if missing:
        click.echo(f"Skipped unknown slugs: {', '.join(missing)}", err=True)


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


@click.group("guilds")
def guilds_cli():
    """Guild panel commands."""


# Starting point from the GM's announcement; everything is editable in Admin -> Guilds.
SEED_GUILDS = [
    {
        "name": "Renewed Hope", "game": "Retail", "faction": "Alliance", "realm": "Alexstrasza/Terokkar", "gm": "Debi",
        "tagline": "Our main home: Heroic and Normal raids, Mythic+ and everything retail.",
        "recruiting": "Everyone welcome",
        "description": "<p>Our main focus and longtime home. Join us for raids, Mythic+, delves, housing in "
                       "Hope Heights, and all the other cool retail things. We raid on Tuesday and Thursday "
                       "evenings.</p>",
        "raiderio_realm": "alexstrasza",
        "teams": [
            {"name": "Progression raid", "focus": "Heroic", "schedule": "Tue & Thu, 7:30–10 PM Central"},
            {"name": "Casual raid", "focus": "Normal", "schedule": "Sat, 8–10 PM Central"},
        ],
        "links": [
            ("Warcraft Logs", "https://www.warcraftlogs.com/guild/us/alexstrasza/renewed%20hope"),
            ("Raider.IO", "https://raider.io/guilds/us/alexstrasza/Renewed%20Hope"),
            ("Armory", "https://worldofwarcraft.blizzard.com/en-us/guild/us/alexstrasza/renewed-hope"),
        ],
    },
    {
        "name": "Saved from the Wipe", "game": "WoW Forever", "faction": "Horde", "ruleset": "Normal", "gm": "Jason",
        "tagline": "Leveling together now, raiding once we hit max level. Everyone welcome.",
        "recruiting": "Everyone welcome",
        "description": "<p>Our Horde guild in WoW Forever. Everyone is welcome, not just raiders. We're leveling "
                       "up together now, and raids will run on Wednesdays and Saturdays once people reach max "
                       "level.</p>",
        "teams": [{"name": "Raid team", "focus": "Endgame raiding", "schedule": "Wed & Sat (once we're leveled)"}],
        "links": [],
    },
    {
        "name": "Renewed Hope", "game": "WoW Forever", "faction": "Alliance", "ruleset": "Normal", "gm": "Debi",
        "tagline": "Casual adventuring in WoW Forever.",
        "recruiting": "Everyone welcome",
        "description": "<p>Our Alliance guild in WoW Forever, focused on casual adventuring: leveling, dungeons "
                       "and exploring together at your own pace.</p>",
        "teams": [],
        "links": [],
    },
]


@guilds_cli.command("seed")
def guilds_seed():
    """Add the three starting guilds (only if there are no guilds yet)."""
    if db.session.scalar(db.select(db.func.count(Guild.id))):
        raise click.ClickException("Guilds already exist; edit them in Admin -> Guilds.")
    for position, data in enumerate(SEED_GUILDS):
        data = dict(data)
        teams, links = data.pop("teams"), data.pop("links")
        guild = Guild(sort_order=position, **data)
        guild.raid_teams = [RaidTeam(sort_order=i, **t) for i, t in enumerate(teams)]
        guild.links = [GuildLink(label=label, url=url, sort_order=i) for i, (label, url) in enumerate(links)]
        db.session.add(guild)
    db.session.commit()
    click.echo(f"Added {len(SEED_GUILDS)} guilds. Edit them in Admin -> Guilds.")


@guilds_cli.command("refresh")
def guilds_refresh():
    """Update Raider.IO progress for every guild that has a Raider.IO realm (for a scheduled task)."""
    for guild in db.session.scalars(db.select(Guild).where(Guild.raiderio_realm.is_not(None))):
        click.echo(f"{guild.name}: {'updated' if refresh_raiderio(guild) else 'failed'}")
