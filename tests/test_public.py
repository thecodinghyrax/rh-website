from datetime import date, timedelta

from rh.extensions import db
from rh.models import Announcement, Devotional


def add_devotional(n, **overrides):
    fields = dict(
        slug=f"2026-01-{n:02d}",
        title=f"Devotional {n}",
        date=date(2026, 1, n),
        description=f"Message number {n}",
        audio_url=f"https://example.net/{n}.mp3",
        leader="Kevin",
    )
    fields.update(overrides)
    devotional = Devotional(**fields)
    db.session.add(devotional)
    db.session.commit()
    return devotional


def test_home_with_empty_database(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"Renewed Hope" in response.data


def test_home_shows_latest_devotional_and_active_announcements(client):
    add_devotional(1)
    add_devotional(2)
    today = date.today()
    db.session.add_all([
        Announcement(title="Raid night", body="Tuesday"),
        Announcement(title="Expired", ends_on=today - timedelta(days=2)),
        Announcement(title="Hidden draft", is_published=False),
    ])
    db.session.commit()

    html = client.get("/").get_data(as_text=True)
    assert "Devotional 2" in html and "Devotional 1" not in html
    assert "Raid night" in html
    assert "Expired" not in html and "Hidden draft" not in html


def test_devotional_list_is_newest_first_and_paginated(app, client):
    app.config["DEVOTIONALS_PER_PAGE"] = 2
    for n in range(1, 6):
        add_devotional(n)

    page1 = client.get("/devotionals").get_data(as_text=True)
    assert page1.index("Devotional 5") < page1.index("Devotional 4")
    assert "Devotional 3" not in page1

    page3 = client.get("/devotionals?page=3").get_data(as_text=True)
    assert "Devotional 1" in page3


def test_devotional_detail_links_scripture(client):
    add_devotional(7, scripture="John 3:16; Romans 8:28")
    response = client.get("/devotionals/2026-01-07")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "https://www.biblegateway.com/passage/?search=John+3%3A16%3B+Romans+8%3A28&amp;version=NIV" in html
    # Also linked in the devotional list.
    assert "biblegateway.com/passage/?search=John+3%3A16" in client.get("/devotionals").get_data(as_text=True)


def test_unpublished_devotional_is_hidden(client):
    add_devotional(8, is_published=False)
    assert client.get("/devotionals/2026-01-08").status_code == 404
    assert "Devotional 8" not in client.get("/devotionals").get_data(as_text=True)


def test_old_devotional_url_redirects(client):
    response = client.get("/devotional?page=4")
    assert response.status_code == 301
    assert response.headers["Location"].endswith("/devotionals")


def test_unknown_page_is_404(client):
    response = client.get("/applications")
    assert response.status_code == 404
    assert b"Twisting Nether" in response.data


def test_devotional_text_is_escaped(client):
    add_devotional(9, description="<script>alert(1)</script>")
    html = client.get("/devotionals/2026-01-09").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
