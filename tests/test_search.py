from datetime import date

import pytest

from rh.extensions import db
from rh.models import Devotional, Tag
from rh.search import DevotionalSearch, filter_options, highlight, parse_terms


def add(n, day, description="", leader="Kevin", tags=(), **extra):
    d = Devotional(
        slug=f"d{n}",
        title=f"Devotional {n}",
        date=day,
        description=description,
        audio_url=f"https://example.net/{n}.mp3",
        leader=leader,
        **extra,
    )
    d.tags = [Tag.get_or_create(t) for t in tags]
    db.session.add(d)
    db.session.commit()
    return d


@pytest.fixture
def sample(app):
    add(1, date(2024, 3, 4), "Grace that saves, and peace beyond understanding.", tags=["Grace"])
    add(2, date(2025, 6, 9), "Draw near to God and he will draw near to you.", leader="Colton", tags=["Prayer", "Hope"])
    add(3, date(2026, 12, 14), "Christmas: a God who came near.", leader=None, scripture="John 1:14")
    add(4, date(2026, 1, 5), "Giving 100% to the work.", leader="Colton", is_published=False)


def slugs(search):
    return [d.slug for d in db.session.scalars(search.statement())]


@pytest.mark.parametrize(
    "query, expected",
    [
        ("grace", ["grace"]),
        ('  "draw near" God ', ["draw near", "God"]),
        ("Hope hope HOPE", ["Hope"]),
        ("", []),
        ('"unclosed phrase', ['"unclosed', "phrase"]),
        (" ".join(f"w{i}" for i in range(20)), [f"w{i}" for i in range(8)]),
    ],
)
def test_parse_terms(query, expected):
    assert parse_terms(query) == expected


def test_no_filters_lists_published_newest_first(sample):
    assert slugs(DevotionalSearch()) == ["d3", "d2", "d1"]


def test_terms_must_all_match(sample):
    assert slugs(DevotionalSearch(q="near")) == ["d3", "d2"]
    assert slugs(DevotionalSearch(q="near God draw")) == ["d2"]
    assert slugs(DevotionalSearch(q="near grace")) == []


def test_search_is_case_insensitive_and_covers_other_fields(sample):
    assert slugs(DevotionalSearch(q="GRACE")) == ["d1"]
    assert slugs(DevotionalSearch(q="colton")) == ["d2"]          # leader
    assert slugs(DevotionalSearch(q="john 1:14")) == ["d3"]       # scripture
    assert slugs(DevotionalSearch(q="prayer")) == ["d2"]          # tag name
    assert slugs(DevotionalSearch(q="devotional 2")) == ["d2"]    # title


def test_quoted_phrase(sample):
    assert slugs(DevotionalSearch(q='"draw near"')) == ["d2"]
    assert slugs(DevotionalSearch(q='"near draw"')) == []


def test_like_wildcards_are_literal(sample):
    assert slugs(DevotionalSearch(q="%")) == []
    assert slugs(DevotionalSearch(q="_")) == []


def test_unpublished_never_matches(sample):
    assert slugs(DevotionalSearch(q="100%")) == []


def test_filters_combine(sample):
    assert slugs(DevotionalSearch(tag="hope")) == ["d2"]
    assert slugs(DevotionalSearch(leader="Kevin")) == ["d1"]
    assert slugs(DevotionalSearch(year=2026)) == ["d3"]
    assert slugs(DevotionalSearch(q="near", year=2025)) == ["d2"]
    assert slugs(DevotionalSearch(q="near", leader="Kevin")) == []


def test_filter_options(sample):
    options = filter_options()
    assert [(slug, count) for slug, _name, count in options["tags"]] == [("grace", 1), ("hope", 1), ("prayer", 1)]
    # Colton's unpublished devotional isn't counted.
    assert options["leaders"] == [("Colton", 1), ("Kevin", 1)]
    assert options["years"] == [2026, 2025, 2024]


def test_filter_options_empty(app):
    assert filter_options() == {"tags": [], "leaders": [], "years": []}


def test_url_args_drop_empty_values():
    assert DevotionalSearch(q="grace", year=2024).url_args() == {"q": "grace", "year": 2024}


def test_highlight_marks_terms_and_escapes_html():
    assert str(highlight("Grace & grace", ["grace"])) == "<mark>Grace</mark> &amp; <mark>grace</mark>"
    # A term must never match inside an escaped entity.
    assert str(highlight("Tom & Jerry", ["amp"])) == "Tom &amp; Jerry"
    assert str(highlight("<b>near</b>", ["near"])) == "&lt;b&gt;<mark>near</mark>&lt;/b&gt;"
    assert str(highlight("plain", [])) == "plain"


def test_tag_get_or_create_matches_loosely(app):
    first = Tag.get_or_create("Faith & Hope")
    db.session.commit()
    assert first.slug == "faith-hope"
    assert Tag.get_or_create("  faith   hope! ") is first
    with pytest.raises(ValueError):
        Tag.get_or_create("!!!")
