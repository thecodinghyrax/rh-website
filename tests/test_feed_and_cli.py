import xml.etree.ElementTree as ET
from datetime import date

from rh import cli
from rh.extensions import db
from rh.models import Devotional

ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"


def add(n, day, url=None, **extra):
    d = Devotional(
        slug=day.isoformat(),
        title=f"Devotional {n}",
        date=day,
        description=f"Message {n} & more",
        audio_url=url or f"https://example.net/{n}.mp3",
        leader="Kevin",
        **extra,
    )
    db.session.add(d)
    db.session.commit()
    return d


def test_podcast_feed(client):
    add(1, date(2026, 12, 14), audio_bytes=2873577)
    add(2, date(2026, 11, 23))
    add(3, date(2026, 11, 16), url="https://example.org/podcast/page/")  # not an mp3
    add(4, date(2026, 11, 9), is_published=False)

    response = client.get("/devotionals/feed.xml", headers={"X-Forwarded-Proto": "https"})
    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("application/rss+xml")

    channel = ET.fromstring(response.data).find("channel")
    assert channel.findtext("title") == "Renewed Hope Devotionals"
    assert channel.find(f"{ITUNES}category").get("text") == "Religion & Spirituality"

    items = channel.findall("item")
    assert [i.findtext("title") for i in items] == ["Devotional 1", "Devotional 2"]
    first = items[0]
    assert first.findtext("link") == "https://localhost/devotionals/2026-12-14"
    assert first.findtext("guid") == f"renewedhope-devotional-{1}"
    assert first.findtext("description") == "Message 1 & more (Led by Kevin)"
    # 8:30 PM Central in December is CST (UTC-6).
    assert first.findtext("pubDate") == "Mon, 14 Dec 2026 20:30:00 -0600"
    enclosure = first.find("enclosure")
    assert enclosure.get("url") == "https://example.net/1.mp3"
    assert enclosure.get("length") == "2873577"
    assert items[1].find("enclosure").get("length") == "0"
    # No owner email configured, so no itunes:owner block.
    assert channel.find(f"{ITUNES}owner") is None


def test_podcast_feed_owner_email(app, client):
    app.config["PODCAST_OWNER_EMAIL"] = "owner@example.com"
    channel = ET.fromstring(client.get("/devotionals/feed.xml").data).find("channel")
    assert channel.find(f"{ITUNES}owner/{ITUNES}email").text == "owner@example.com"


def test_devotionals_page_links_feed(client):
    html = client.get("/devotionals").get_data(as_text=True)
    assert 'type="application/rss+xml"' in html
    assert "/devotionals/feed.xml" in html


def test_sitemap_and_robots(client):
    add(1, date(2026, 12, 14))
    add(2, date(2026, 11, 23), is_published=False)
    root = ET.fromstring(client.get("/sitemap.xml").data)
    locs = [el.text for el in root.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
    assert "http://localhost/devotionals/2026-12-14" in locs
    assert not any("2026-11-23" in loc for loc in locs)
    assert "Sitemap: http://localhost/sitemap.xml" in client.get("/robots.txt").get_data(as_text=True)


def test_search_page(client):
    add(1, date(2026, 12, 14))
    html = client.get("/devotionals?q=message+1").get_data(as_text=True)
    assert "1 devotional found" in html
    assert "<mark>Message</mark> <mark>1</mark>" in html
    assert "0 devotionals found" in client.get("/devotionals?q=zebra").get_data(as_text=True)


def test_search_pagination_keeps_filters(app, client):
    app.config["DEVOTIONALS_PER_PAGE"] = 1
    add(1, date(2026, 12, 14))
    add(2, date(2026, 11, 23))
    html = client.get("/devotionals?q=message&year=2026").get_data(as_text=True)
    assert "page=2" in html and "q=message" in html and "year=2026" in html


def test_bad_year_is_ignored(client):
    assert client.get("/devotionals?year=abc").status_code == 200


def test_tag_command(app):
    add(1, date(2026, 12, 14))
    runner = app.test_cli_runner()
    result = runner.invoke(args=["devotionals", "tag", "2026-12-14", "Christmas", "Hope"])
    assert result.exit_code == 0, result.output
    assert "Christmas, Hope" in result.output

    result = runner.invoke(args=["devotionals", "tag", "2026-12-14", "--remove", "hope"])
    assert [t.name for t in db.session.get(Devotional, 1).tags] == ["Christmas"]

    result = runner.invoke(args=["devotionals", "tag", "1999-01-01", "X"])
    assert result.exit_code != 0


def test_fill_audio_sizes(app, monkeypatch):
    add(1, date(2026, 12, 14))
    add(2, date(2026, 11, 23), audio_bytes=123)
    add(3, date(2026, 11, 16), url="https://example.org/podcast/page/")
    checked = []

    def fake_head(url, timeout=15):
        checked.append(url)
        return 5000

    monkeypatch.setattr(cli, "head_content_length", fake_head)
    result = app.test_cli_runner().invoke(args=["devotionals", "fill-audio-sizes"])
    assert result.exit_code == 0, result.output
    assert checked == ["https://example.net/1.mp3"]  # skips known sizes and non-mp3 links
    assert db.session.get(Devotional, 1).audio_bytes == 5000
