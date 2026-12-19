import csv
from datetime import date

import pytest

from rh.extensions import db
from rh.models import Devotional, Tag
from rh.tagging import suggest_leader, suggest_tags


def tags_of(text):
    return [name for name, _ in suggest_tags(text)]


def test_suggest_tags_reports_matched_words():
    result = dict(suggest_tags("We prayed for peace. Prayer brings peaceful hearts."))
    assert result["Prayer"] == ["prayed", "prayer"]
    assert result["Peace"] == ["peace", "peaceful"]


def test_suggest_tags_uses_word_boundaries():
    # "sing" isn't "sin", "graceful" isn't "grace", "Christmastime" isn't matched as a different word.
    assert tags_of("We sing gracefully") == []
    assert tags_of("Sin and temptation") == ["Temptation & Sin"]


def test_guild_name_is_not_hope():
    assert "Hope" not in tags_of("Welcome to Renewed Hope!")
    assert "Hope" in tags_of("Renewed Hope members share their hope.")


def test_suggest_tags_empty():
    assert suggest_tags("") == []
    assert suggest_tags(None) == []


@pytest.mark.parametrize(
    "text, expected",
    [
        ("For Tony's devotional tonight he talked about grace.", "Tony"),
        ("In Drew's message we look at Psalm 23.", "Drew"),
        ("Here is David Bowyer's devotional all about integrity.", "David"),
        ("one of our own, Kevin Huntsinger shared a sermon", "Kevin"),
        ("Gavin shared a great message tonight", "Gavin"),
        ("Paul's message to the Romans and Jesus's teaching", None),
        ("God's love never fails.", None),
        ("", None),
        # Two different people mentioned once each: too ambiguous.
        ("Tony's devotional followed Terry's message", None),
    ],
)
def test_suggest_leader(text, expected):
    assert suggest_leader(text, known_leaders={"Drew", "Kevin", "David"})[0] == expected


def test_suggest_leader_snaps_typos_to_known_leaders():
    assert suggest_leader("Rodeny's message tonight", known_leaders={"Rodney"}) == ("Rodney", "text says 'Rodeny'")
    assert suggest_leader("Rodeny's message tonight") == ("Rodeny", None)


@pytest.fixture
def devotionals(app):
    db.session.add_all([
        Devotional(slug="2026-12-14", title="Devotionals for 12-14-2026", date=date(2026, 12, 14),
                   description="For Kevin's devotional tonight: Christmas hope and prayer.",
                   audio_url="https://x/1.mp3", leader="Kevin"),
        Devotional(slug="2014-09-29", title="Devotionals for 9-29-14", date=date(2014, 9, 29),
                   description="Here is Tony's devotional all about forgiveness.",
                   audio_url="https://x/2.mp3", leader=None),
        Devotional(slug="2013-01-01", title="Devotionals for 1-1-13", date=date(2013, 1, 1),
                   description="", audio_url="https://x/3.mp3", leader=None),
    ])
    db.session.commit()


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def test_suggest_then_apply(app, devotionals, tmp_path):
    runner = app.test_cli_runner()
    out = tmp_path / "suggestions.csv"

    result = runner.invoke(args=["devotionals", "suggest-tags", str(out)])
    assert result.exit_code == 0, result.output
    rows = {r["slug"]: r for r in read_csv(out)}
    # The devotional with no text and no leader clue is left out.
    assert set(rows) == {"2026-12-14", "2014-09-29"}
    assert rows["2026-12-14"]["suggested_tags"] == "Prayer; Hope; Christmas"
    assert rows["2026-12-14"]["suggested_leader"] == ""  # already has a leader
    assert rows["2014-09-29"]["suggested_leader"] == "Tony"
    assert "Forgiveness: forgiveness" in rows["2014-09-29"]["why"]

    # A reviewer edits the spreadsheet: drops Hope, adds a new tag, fixes nothing else.
    rows["2026-12-14"]["suggested_tags"] = "Prayer; Christmas; Advent Season"
    with open(out, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(next(iter(rows.values())).keys()))
        writer.writeheader()
        writer.writerows(rows.values())

    result = runner.invoke(args=["devotionals", "apply-suggestions", str(out), "--dry-run"])
    assert "Would add 4 tags and 1 leaders" in result.output
    assert db.session.scalar(db.select(db.func.count(Tag.id))) == 0

    result = runner.invoke(args=["devotionals", "apply-suggestions", str(out)])
    assert result.exit_code == 0, result.output
    assert "Added 4 tags and 1 leaders" in result.output
    assert "New tags: Advent Season, Christmas, Forgiveness, Prayer" in result.output

    christmas = db.session.scalars(db.select(Devotional).where(Devotional.slug == "2026-12-14")).one()
    assert [t.name for t in christmas.tags] == ["Advent Season", "Christmas", "Prayer"]
    tony = db.session.scalars(db.select(Devotional).where(Devotional.slug == "2014-09-29")).one()
    assert tony.leader == "Tony"

    # Running it again changes nothing, and tagged devotionals drop out of new suggestion files.
    result = runner.invoke(args=["devotionals", "apply-suggestions", str(out)])
    assert "Added 0 tags and 0 leaders" in result.output
    runner.invoke(args=["devotionals", "suggest-tags", str(out)])
    assert [r["slug"] for r in read_csv(out)] == []


def test_apply_never_replaces_a_recorded_leader(app, devotionals, tmp_path):
    path = tmp_path / "s.csv"
    path.write_text("slug,suggested_tags,suggested_leader\n2026-12-14,,Somebody\nnope,,\n", encoding="utf-8")
    result = app.test_cli_runner().invoke(args=["devotionals", "apply-suggestions", str(path)])
    assert "Added 0 tags and 0 leaders" in result.output
    assert "Skipped unknown slugs: nope" in result.output
    assert db.session.get(Devotional, 1).leader == "Kevin"
