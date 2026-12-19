import io
import json
from datetime import datetime, timedelta, timezone

import pytest
import requests
from PIL import Image

from rh import raiderio
from rh.content import clean_html, get_block, get_setting, save_block, save_setting
from rh.extensions import db
from rh.images import ImageError, process_image
from rh.models import Guild, utcnow

# --- Cleaning editor HTML -----------------------------------------------------


@pytest.mark.parametrize(
    "dirty, clean",
    [
        ("<p>Hi&nbsp;there</p>", "<p>Hi there</p>"),
        ("<p>x<script>alert(1)</script></p>", "<p>x</p>"),
        ('<a href="javascript:alert(1)">bad</a>', '<a rel="noopener noreferrer">bad</a>'),
        ('<a href="https://x.org" onclick="y()">ok</a>', '<a href="https://x.org" rel="noopener noreferrer">ok</a>'),
        ('<a href="/devotionals">site link</a>', '<a href="/devotionals" rel="noopener noreferrer">site link</a>'),
        ('<img src=x onerror=alert(1)><p style="color:red">styled</p>', "<p>styled</p>"),
        ("<p><br></p>", ""),
        ("<h2>Title</h2><ul><li>one</li></ul>", "<h2>Title</h2><ul><li>one</li></ul>"),
    ],
)
def test_clean_html(dirty, clean):
    assert clean_html(dirty) == clean


def test_blocks_and_settings_fall_back_to_defaults(app):
    assert "Christian community" in get_block("home_intro")
    assert get_setting("devotional_time") == "Every Monday at 8:30 PM Central"
    save_block("home_intro", "<p>New <script>x</script>welcome</p>", "Drew")
    save_setting("devotional_time", "  Mondays at 9  ")
    db.session.commit()
    assert get_block("home_intro") == "<p>New welcome</p>"
    assert get_setting("devotional_time") == "Mondays at 9"
    with pytest.raises(KeyError):
        save_block("nope", "")


# --- Raider.IO ------------------------------------------------------------------

PROFILE = {
    "profile_url": "https://raiderio.com/guilds/us/alexstrasza/Renewed%20Hope",
    "raid_progression": {
        "tier-mn-1": {"summary": "9/9 H", "total_bosses": 9, "heroic_bosses_killed": 9},
        "sporefall": {"summary": "1/1 H", "total_bosses": 1, "heroic_bosses_killed": 1},
        "the-venomous-abyss": {"summary": "6/8 H", "total_bosses": 8, "heroic_bosses_killed": 6},
        "the-gearhold": {"summary": "0/1 N", "total_bosses": 1, "normal_bosses_killed": 0},
    },
    "raid_rankings": {"the-venomous-abyss": {"heroic": {"realm": 7}}, "tier-mn-1": {"heroic": {"realm": 5}}},
}


def raid(slug, name, bosses, starts):
    return {"slug": slug, "name": name, "encounters": [{}] * bosses, "starts": {"us": starts}}


RAIDS = [
    raid("tier-mn-1", "MN Tier 1", 9, "2026-03-17T15:00:00Z"),
    raid("sporefall", "Sporefall", 1, "2026-06-16T15:00:00Z"),
    raid("the-venomous-abyss", "The Venomous Abyss", 8, "2026-08-18T15:00:00Z"),
    raid("the-gearhold", "The Gearhold", 1, "2027-02-23T15:00:00Z"),
]
NOW = datetime(2026, 12, 19, tzinfo=timezone.utc)


def test_summarize_picks_newest_real_raids():
    summary = raiderio.summarize(PROFILE, RAIDS, now=NOW)
    assert summary["profile_url"].startswith("https://raiderio.com/")
    assert summary["tiers"] == [
        {"name": "The Venomous Abyss", "summary": "6/8 H", "difficulty": "Heroic", "killed": 6, "total": 8, "realm_rank": 7},
        {"name": "MN Tier 1", "summary": "9/9 H", "difficulty": "Heroic", "killed": 9, "total": 9, "realm_rank": 5},
    ]


def test_summarize_unknown_raids_fall_back_to_slugs():
    summary = raiderio.summarize(PROFILE, [], now=NOW, limit=1)
    assert summary["tiers"][0]["name"] == "Tier Mn 1"


@pytest.fixture
def retail_guild(app):
    guild = Guild(name="Renewed Hope", game="Retail", faction="Alliance", realm="Alexstrasza", raiderio_realm="alexstrasza")
    db.session.add(guild)
    db.session.commit()
    return guild


def test_refresh_and_cache(app, retail_guild, monkeypatch):
    calls = []
    monkeypatch.setattr(raiderio, "fetch_profile", lambda *a: calls.append(a) or PROFILE)
    monkeypatch.setattr(raiderio, "fetch_raids", lambda expansion: RAIDS if expansion == 11 else [])

    progress = raiderio.progress_for(retail_guild)
    assert progress["tiers"][0]["name"] == "The Venomous Abyss"
    assert calls == [("US", "alexstrasza", "Renewed Hope")]
    raiderio.progress_for(retail_guild)
    assert len(calls) == 1  # cached for an hour

    retail_guild.raiderio_fetched_at = utcnow() - timedelta(hours=2)
    raiderio.progress_for(retail_guild)
    assert len(calls) == 2


def test_refresh_failure_keeps_old_data(app, retail_guild, monkeypatch):
    retail_guild.raiderio_data = json.dumps({"tiers": [{"name": "Old"}]})
    db.session.commit()

    def down(*args):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(raiderio, "fetch_profile", down)
    assert raiderio.progress_for(retail_guild)["tiers"][0]["name"] == "Old"
    assert retail_guild.raiderio_fetched_at is not None  # don't retry on every page view


def test_no_raiderio_realm_means_no_widget(app):
    guild = Guild(name="Saved from the Wipe", game="WoW Forever", faction="Horde")
    assert raiderio.progress_for(guild) is None


# --- Images ---------------------------------------------------------------------


def image_bytes(size=(3840, 2160), fmt="PNG", mode="RGB"):
    buf = io.BytesIO()
    Image.new(mode, size, (200, 30, 30, 128) if mode == "RGBA" else (200, 30, 30)).save(buf, fmt)
    buf.seek(0)
    return buf


def test_process_image_resizes_and_converts():
    result = process_image(image_bytes())
    assert (result.width, result.height) == (2000, 1125)
    thumb = Image.open(io.BytesIO(result.thumb))
    assert thumb.format == "JPEG" and max(thumb.size) == 600
    assert process_image(image_bytes(mode="RGBA")).width == 2000  # transparency flattened


def test_process_image_rejects_non_images():
    with pytest.raises(ImageError):
        process_image(io.BytesIO(b"not an image"))
