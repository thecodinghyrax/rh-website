import re
import secrets
from datetime import date, datetime, timezone

from flask_login import UserMixin
from sqlalchemy import or_

from .extensions import db

# Ignored by SQLite. On MySQL it keeps tables utf8mb4 even when the database
# default is latin1, which is what the old site's tables were.
MYSQL_TABLE_ARGS = {"mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}


def utcnow():
    """Naive UTC timestamp. Times are stored in UTC and shown in local time."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TimestampMixin:
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)


devotional_tags = db.Table(
    "devotional_tags",
    db.Column("devotional_id", db.ForeignKey("devotional.id", ondelete="CASCADE"), primary_key=True),
    db.Column("tag_id", db.ForeignKey("tag.id", ondelete="CASCADE"), primary_key=True),
    **MYSQL_TABLE_ARGS,
)


def slugify(text):
    """'Faith & Hope!' -> 'faith-hope'"""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


class Tag(db.Model):
    __table_args__ = MYSQL_TABLE_ARGS

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), nullable=False, unique=True)
    slug = db.Column(db.String(60), nullable=False, unique=True)

    @classmethod
    def get_or_create(cls, name):
        """Find a tag by name (ignoring case and punctuation) or add a new one."""
        name = " ".join(name.split())[:50]
        slug = slugify(name)
        if not slug:
            raise ValueError(f"{name!r} is not a usable tag name")
        tag = db.session.scalars(db.select(cls).where(cls.slug == slug)).first()
        if tag is None:
            tag = cls(name=name, slug=slug)
            db.session.add(tag)
        return tag

    def __repr__(self):
        return f"<Tag {self.slug}>"


class Devotional(TimestampMixin, db.Model):
    __table_args__ = MYSQL_TABLE_ARGS

    id = db.Column(db.Integer, primary_key=True)
    # Used in the URL: /devotionals/2026-12-14
    slug = db.Column(db.String(80), nullable=False, unique=True)
    title = db.Column(db.String(200), nullable=False)
    date = db.Column(db.Date, nullable=False, index=True)
    description = db.Column(db.Text, nullable=False, default="")
    audio_url = db.Column(db.String(1000), nullable=False)
    # File size, required by podcast feeds. Filled on upload or by
    # `flask devotionals fill-audio-sizes` for imported recordings.
    audio_bytes = db.Column(db.Integer)
    # None when the old site only recorded the placeholder "Devo lead".
    leader = db.Column(db.String(100))
    scripture = db.Column(db.String(200))
    is_published = db.Column(db.Boolean, nullable=False, default=True)

    tags = db.relationship(
        Tag,
        secondary=devotional_tags,
        order_by=Tag.name,
        backref=db.backref("devotionals", lazy="dynamic"),
    )

    @classmethod
    def published(cls):
        return db.select(cls).where(cls.is_published.is_(True))

    @classmethod
    def newest_first(cls):
        return cls.published().order_by(cls.date.desc(), cls.id.desc())

    @classmethod
    def unique_slug(cls, day, exclude_id=None):
        """'2026-12-21', or '2026-12-21-2' if that date is already taken."""
        base = day.isoformat()
        stmt = db.select(cls.slug).where(cls.slug.like(f"{base}%"))
        if exclude_id is not None:
            stmt = stmt.where(cls.id != exclude_id)
        taken = set(db.session.scalars(stmt))
        slug, n = base, 2
        while slug in taken:
            slug = f"{base}-{n}"
            n += 1
        return slug

    @property
    def is_mp3(self):
        return self.audio_url.lower().split("?")[0].endswith(".mp3")

    def __repr__(self):
        return f"<Devotional {self.slug}>"


class Announcement(TimestampMixin, db.Model):
    __table_args__ = MYSQL_TABLE_ARGS

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    body = db.Column(db.Text, nullable=False, default="")
    link_url = db.Column(db.String(1000))
    link_label = db.Column(db.String(100))
    # Lower numbers show first.
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    is_published = db.Column(db.Boolean, nullable=False, default=True)
    # Optional window: shown from starts_on through ends_on (inclusive).
    starts_on = db.Column(db.Date)
    ends_on = db.Column(db.Date)

    @classmethod
    def active(cls, today=None):
        today = today or date.today()
        return (
            db.select(cls)
            .where(cls.is_published.is_(True))
            .where(or_(cls.starts_on.is_(None), cls.starts_on <= today))
            .where(or_(cls.ends_on.is_(None), cls.ends_on >= today))
            .order_by(cls.sort_order, cls.id.desc())
        )

    def __repr__(self):
        return f"<Announcement {self.title!r}>"


def new_login_nonce():
    return secrets.token_hex(16)


class Admin(UserMixin, TimestampMixin, db.Model):
    """Someone allowed into /admin. They log in with Discord; there are no passwords."""

    __table_args__ = MYSQL_TABLE_ARGS

    id = db.Column(db.Integer, primary_key=True)
    # Discord's numeric user id (a "snowflake"), stored as text.
    discord_id = db.Column(db.String(32), nullable=False, unique=True)
    name = db.Column(db.String(100), nullable=False)
    avatar_url = db.Column(db.String(500))
    # Owners can add and remove other admins.
    is_owner = db.Column(db.Boolean, nullable=False, default=False)
    # Deactivated admins can't log in, and existing sessions stop working.
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    last_login_at = db.Column(db.DateTime)
    # Changes on every login, so a command-line login link works only once.
    login_nonce = db.Column(db.String(32), nullable=False, default=new_login_nonce)

    def record_login(self):
        self.last_login_at = utcnow()
        self.login_nonce = new_login_nonce()

    def __repr__(self):
        return f"<Admin {self.name} ({self.discord_id})>"
