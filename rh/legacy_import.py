"""Import devotionals and announcements from the old site's mysqldump file.

Only the `devotional` and `announcement` tables are read. INSERT statements for
any other table (users, applications, messages...) are skipped without being
parsed, so member data never enters the new database.

Safe to run repeatedly: rows are matched on the old site's id. By default only
missing rows are added; pass update_existing=True to overwrite imported fields
on rows that already exist (tags and other new-site fields are never touched).
"""

import re
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import quote, unquote, urlsplit, urlunsplit

from .extensions import db
from .models import Announcement, Devotional

WANTED_TABLES = ("devotional", "announcement")

# The old site's placeholder when nobody recorded who led the devotional.
PLACEHOLDER_LEADERS = {"devo lead", ""}
LEADER_TYPOS = {"Rondey": "Rodney"}

_ESCAPES = {"0": "\0", "b": "\b", "n": "\n", "r": "\r", "t": "\t", "Z": "\x1a"}
_BARE_TOKEN = re.compile(r"[^,)\s]+")


class DumpFormatError(ValueError):
    pass


def parse_values(text):
    """Parse the VALUES part of a MySQL extended INSERT into a list of tuples.

    `text` starts at the first "(" and may end with ";". Strings come back as
    str with mysqldump's backslash escapes decoded, NULL as None, and numbers
    as int or float.
    """
    rows, row = [], None
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if row is None:
            if ch == "(":
                row = []
            elif ch not in " ,;\n\r\t":
                raise DumpFormatError(f"unexpected {ch!r} at offset {i}")
            i += 1
            continue
        if ch == "'":
            i += 1
            buf = []
            while True:
                if i >= n:
                    raise DumpFormatError("unterminated string")
                c = text[i]
                if c == "\\":
                    nxt = text[i + 1]
                    buf.append(_ESCAPES.get(nxt, nxt))
                    i += 2
                elif c == "'":
                    if i + 1 < n and text[i + 1] == "'":  # '' is an escaped quote
                        buf.append("'")
                        i += 2
                    else:
                        i += 1
                        break
                else:
                    buf.append(c)
                    i += 1
            row.append("".join(buf))
        elif ch == ")":
            rows.append(tuple(row))
            row = None
            i += 1
        elif ch in ", \n\r\t":
            i += 1
        else:
            m = _BARE_TOKEN.match(text, i)
            token = m.group(0)
            i = m.end()
            if token.upper() == "NULL":
                row.append(None)
            elif re.fullmatch(r"-?\d+", token):
                row.append(int(token))
            else:
                try:
                    row.append(float(token))
                except ValueError:
                    raise DumpFormatError(f"unexpected value {token!r}") from None
    if row is not None:
        raise DumpFormatError("unterminated row")
    return rows


def read_tables(lines, tables=WANTED_TABLES):
    """Return {table: [row dict, ...]} for the wanted tables in a dump."""
    columns, data = {}, {t: [] for t in tables}
    current_create = None
    insert_re = re.compile(r"^INSERT INTO `(\w+)` VALUES ")
    for line in lines:
        if current_create is not None:
            col = re.match(r"\s*`(\w+)`", line)
            if col:
                columns[current_create].append(col.group(1))
            elif line.startswith(")"):
                current_create = None
            continue
        create = re.match(r"^CREATE TABLE `(\w+)`", line)
        if create and create.group(1) in tables:
            current_create = create.group(1)
            columns[current_create] = []
            continue
        insert = insert_re.match(line)
        if insert and insert.group(1) in tables:
            table = insert.group(1)
            if table not in columns:
                raise DumpFormatError(f"INSERT for `{table}` before its CREATE TABLE")
            for values in parse_values(line[insert.end():]):
                if len(values) != len(columns[table]):
                    raise DumpFormatError(f"`{table}` row has {len(values)} values, expected {len(columns[table])}")
                data[table].append(dict(zip(columns[table], values, strict=True)))
    return data


def clean_text(value):
    return (value or "").strip()


def clean_leader(value):
    leader = clean_text(value)
    if leader.lower() in PLACEHOLDER_LEADERS:
        return None
    return LEADER_TYPOS.get(leader, leader)


def clean_audio_url(value):
    """Trim and percent-encode the path, without double-encoding '%20'."""
    url = clean_text(value)
    parts = urlsplit(url)
    path = quote(unquote(parts.path), safe="/")
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))


def unique_slug(base, taken):
    slug, n = base, 2
    while slug in taken:
        slug = f"{base}-{n}"
        n += 1
    taken.add(slug)
    return slug


@dataclass
class ImportResult:
    added: dict = field(default_factory=lambda: {t: 0 for t in WANTED_TABLES})
    updated: dict = field(default_factory=lambda: {t: 0 for t in WANTED_TABLES})
    skipped: dict = field(default_factory=lambda: {t: 0 for t in WANTED_TABLES})


def import_dump(path, update_existing=False):
    with open(path, encoding="utf-8") as fh:
        data = read_tables(fh)

    result = ImportResult()
    taken_slugs = set(db.session.scalars(db.select(Devotional.slug)))

    # Oldest first, so the earlier of two same-day devotionals keeps the plain date slug.
    for row in sorted(data["devotional"], key=lambda r: (r["date"], r["id"])):
        fields = dict(
            title=clean_text(row["title"]),
            date=date.fromisoformat(clean_text(row["date"])),
            description=clean_text(row["content"]),
            audio_url=clean_audio_url(row["download_link"]),
            leader=clean_leader(row["lead"]),
        )
        existing = db.session.get(Devotional, row["id"])
        if existing is None:
            slug = unique_slug(fields["date"].isoformat(), taken_slugs)
            db.session.add(Devotional(id=row["id"], slug=slug, **fields))
            result.added["devotional"] += 1
        elif update_existing:
            for key, value in fields.items():
                setattr(existing, key, value)
            result.updated["devotional"] += 1
        else:
            result.skipped["devotional"] += 1

    # The old home page listed announcements newest first.
    for position, row in enumerate(sorted(data["announcement"], key=lambda r: -r["id"])):
        fields = dict(
            title=clean_text(row["title"]),
            body=clean_text(row["description"]),
            link_url=clean_text(row["link"]) or None,
        )
        existing = db.session.get(Announcement, row["id"])
        if existing is None:
            db.session.add(Announcement(id=row["id"], sort_order=position, **fields))
            result.added["announcement"] += 1
        elif update_existing:
            for key, value in fields.items():
                setattr(existing, key, value)
            result.updated["announcement"] += 1
        else:
            result.skipped["announcement"] += 1

    db.session.commit()
    return result
