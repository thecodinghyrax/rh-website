"""Devotional search: keyword terms plus tag, leader and year filters.

Every term must match somewhere (title, description, leader, scripture or a
tag name), so adding words narrows the results. "Quoted phrases" stay together.
Plain LIKE matching is plenty for a few thousand rows and works the same on
SQLite (local) and MySQL (production).
"""

import re
from dataclasses import dataclass, field
from datetime import date

from markupsafe import Markup, escape
from sqlalchemy import and_, or_

from .extensions import db
from .models import Devotional, Tag, devotional_tags

MAX_TERMS = 8
MAX_TERM_LENGTH = 100
_TERM_RE = re.compile(r'"([^"]+)"|(\S+)')


def parse_terms(query):
    """Split a search box string into terms, keeping "quoted phrases" whole."""
    terms = []
    for phrase, word in _TERM_RE.findall(query or ""):
        term = (phrase or word).strip()[:MAX_TERM_LENGTH]
        if term and term.lower() not in (t.lower() for t in terms):
            terms.append(term)
    return terms[:MAX_TERMS]


def _like_pattern(term):
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _term_clause(term):
    pattern = _like_pattern(term)
    return or_(
        *(col.ilike(pattern, escape="\\") for col in (
            Devotional.title, Devotional.description, Devotional.leader, Devotional.scripture,
        )),
        Devotional.tags.any(Tag.name.ilike(pattern, escape="\\")),
    )


@dataclass
class DevotionalSearch:
    q: str = ""
    tag: str = ""
    leader: str = ""
    year: int | None = None
    include_unpublished: bool = False  # admin pages list drafts too
    terms: list = field(init=False)

    def __post_init__(self):
        self.q = (self.q or "").strip()
        self.tag = (self.tag or "").strip()
        self.leader = (self.leader or "").strip()
        self.terms = parse_terms(self.q)

    @classmethod
    def from_args(cls, args, include_unpublished=False):
        return cls(
            q=args.get("q", ""),
            tag=args.get("tag", ""),
            leader=args.get("leader", ""),
            year=args.get("year", type=int),
            include_unpublished=include_unpublished,
        )

    @property
    def active(self):
        return bool(self.terms or self.tag or self.leader or self.year)

    def url_args(self):
        """Current filters as query-string arguments, for links and pagination."""
        args = {"q": self.q, "tag": self.tag, "leader": self.leader, "year": self.year}
        return {k: v for k, v in args.items() if v}

    def statement(self):
        if self.include_unpublished:
            stmt = db.select(Devotional).order_by(Devotional.date.desc(), Devotional.id.desc())
        else:
            stmt = Devotional.newest_first()
        conditions = [_term_clause(t) for t in self.terms]
        if self.tag:
            conditions.append(Devotional.tags.any(Tag.slug == self.tag))
        if self.leader:
            conditions.append(Devotional.leader == self.leader)
        if self.year:
            conditions.append(Devotional.date.between(date(self.year, 1, 1), date(self.year, 12, 31)))
        return stmt.where(and_(*conditions)) if conditions else stmt


def filter_options():
    """Choices for the tag, leader and year dropdowns, from published devotionals."""
    published = Devotional.is_published.is_(True)

    tags = db.session.execute(
        db.select(Tag.slug, Tag.name, db.func.count(Devotional.id))
        .join(devotional_tags, devotional_tags.c.tag_id == Tag.id)
        .join(Devotional, Devotional.id == devotional_tags.c.devotional_id)
        .where(published)
        .group_by(Tag.id)
        .order_by(Tag.name)
    ).all()

    leaders = db.session.execute(
        db.select(Devotional.leader, db.func.count(Devotional.id))
        .where(published, Devotional.leader.is_not(None))
        .group_by(Devotional.leader)
        .order_by(Devotional.leader)
    ).all()

    first, last = db.session.execute(
        db.select(db.func.min(Devotional.date), db.func.max(Devotional.date)).where(published)
    ).one()
    years = list(range(last.year, first.year - 1, -1)) if first else []

    return {"tags": tags, "leaders": leaders, "years": years}


def highlight(text, terms):
    """Escape text and wrap each search term in <mark>, case-insensitively.

    Matching runs on the raw text and each piece is escaped separately, so a
    term can never land inside an HTML entity such as &amp;.
    """
    text = text or ""
    if not terms:
        return escape(text)
    pattern = re.compile("|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)), re.IGNORECASE)
    out, pos = [], 0
    for m in pattern.finditer(text):
        out.append(escape(text[pos:m.start()]))
        out.append(Markup("<mark>%s</mark>") % m.group(0))
        pos = m.end()
    out.append(escape(text[pos:]))
    return Markup("").join(out)
