from datetime import date

import pytest

from rh.extensions import db
from rh.legacy_import import (
    DumpFormatError,
    clean_audio_url,
    clean_leader,
    import_dump,
    parse_values,
    read_tables,
)
from rh.models import Announcement, Devotional

# A tiny made-up dump in mysqldump's format. The `user` table stands in for
# the member tables the importer must skip.
SAMPLE_DUMP = r"""-- MySQL dump
CREATE TABLE `announcement` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `title` varchar(200) NOT NULL,
  `description` varchar(300) NOT NULL,
  `link` varchar(1000) DEFAULT NULL,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB;
INSERT INTO `announcement` VALUES (3,'Old news','First',NULL),(7,'Won\'t you join?','Second','https://discord.gg/example');
CREATE TABLE `devotional` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `title` varchar(200) NOT NULL,
  `date` varchar(40) NOT NULL,
  `content` text NOT NULL,
  `download_link` varchar(1000) NOT NULL,
  `date_updated` datetime DEFAULT NULL,
  `lead` varchar(20) NOT NULL,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB;
INSERT INTO `devotional` VALUES (1,'Devotionals for 6-20-13','2013-06-20','It\'s (really) good, isn\'t it?\nLine two.','https://example.blob.core.windows.net/devotionals/Devotionals%20for%206-20-13.mp3',NULL,'Devo lead'),(2,'Second the same day','2013-06-20','','https://example.blob.core.windows.net/devotionals/Devotional 6-20-13b.mp3','2019-01-01 00:00:00','Rondey'),(5,'Devotionals for 12-14-2026','2026-12-14','God came near — so we could draw near.',' https://example.blob.core.windows.net/devotionals/Devotional 12-14-26.mp3','2026-12-14 21:04:54','Michael ');
CREATE TABLE `user` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `email` varchar(120) NOT NULL,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB;
INSERT INTO `user` VALUES (1,'member@example.com');
"""


@pytest.fixture
def dump_path(tmp_path):
    path = tmp_path / "dump.sql"
    path.write_text(SAMPLE_DUMP, encoding="utf-8")
    return path


def test_parse_values_handles_escapes_nulls_and_numbers():
    rows = parse_values(r"(1,'a,b (c)','it\'s','x''y',NULL,-2,1.5,'back\\slash','line\nbreak');")
    assert rows == [(1, "a,b (c)", "it's", "x'y", None, -2, 1.5, "back\\slash", "line\nbreak")]


def test_parse_values_multiple_rows():
    assert parse_values("(1,'a'),(2,'b')") == [(1, "a"), (2, "b")]


def test_parse_values_rejects_truncated_input():
    with pytest.raises(DumpFormatError):
        parse_values("(1,'unterminated")


def test_read_tables_skips_member_tables():
    data = read_tables(SAMPLE_DUMP.splitlines())
    assert set(data) == {"devotional", "announcement"}
    assert [row["id"] for row in data["devotional"]] == [1, 2, 5]
    assert "member@example.com" not in repr(data)


@pytest.mark.parametrize(
    "raw, expected",
    [("Devo lead", None), ("  ", None), ("Michael ", "Michael"), ("Rondey", "Rodney"), ("Kevin", "Kevin")],
)
def test_clean_leader(raw, expected):
    assert clean_leader(raw) == expected


def test_clean_audio_url_encodes_spaces_once():
    assert clean_audio_url(" https://x.net/d/Devotional 12-14-26.mp3") == "https://x.net/d/Devotional%2012-14-26.mp3"
    assert clean_audio_url("https://x.net/d/A%20B.mp3") == "https://x.net/d/A%20B.mp3"


def test_import_dump(app, dump_path):
    result = import_dump(dump_path)
    assert result.added == {"devotional": 3, "announcement": 2}

    first, second, latest = (db.session.get(Devotional, i) for i in (1, 2, 5))
    assert first.slug == "2013-06-20"
    assert second.slug == "2013-06-20-2"
    assert first.leader is None and second.leader == "Rodney" and latest.leader == "Michael"
    assert first.description == "It's (really) good, isn't it?\nLine two."
    assert latest.date == date(2026, 12, 14)
    assert latest.description == "God came near — so we could draw near."
    assert latest.audio_url.endswith("/Devotional%2012-14-26.mp3")

    # Newest announcement first, as on the old home page.
    assert [a.id for a in db.session.scalars(db.select(Announcement).order_by(Announcement.sort_order))] == [7, 3]
    assert db.session.get(Announcement, 3).link_url is None


def test_import_dump_is_repeatable(app, dump_path):
    import_dump(dump_path)
    db.session.get(Devotional, 5).title = "Edited on the new site"
    db.session.commit()

    result = import_dump(dump_path)
    assert result.added == {"devotional": 0, "announcement": 0}
    assert result.skipped == {"devotional": 3, "announcement": 2}
    assert db.session.get(Devotional, 5).title == "Edited on the new site"

    result = import_dump(dump_path, update_existing=True)
    assert result.updated["devotional"] == 3
    assert db.session.get(Devotional, 5).title == "Devotionals for 12-14-2026"
    assert db.session.scalar(db.select(db.func.count(Devotional.id))) == 3
