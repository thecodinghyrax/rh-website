import io
import json

import pytest
from PIL import Image

from rh import raiderio
from rh.content import get_block, get_setting
from rh.extensions import db
from rh.models import GalleryImage, Guild, GuildLink, RaidTeam


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Raider.IO is never called for real in tests."""
    def offline(*args):
        raise raiderio.requests.ConnectionError("offline in tests")

    monkeypatch.setattr(raiderio, "fetch_profile", offline)


@pytest.fixture
def local_uploads(app, tmp_path):
    """No Azure: gallery images are saved under a temporary instance folder."""
    app.config["AZURE_STORAGE_CONNECTION_STRING"] = None
    app.instance_path = str(tmp_path)
    return tmp_path


def guild_form(**overrides):
    data = {
        "name": "Renewed Hope", "game": "Retail", "faction": "Alliance", "realm": "Alexstrasza/Terokkar",
        "region": "US", "ruleset": "", "gm": "Zillah", "tagline": "Our main home.", "recruiting": "Everyone welcome",
        "description": "<p>Raids &amp; more<script>alert(1)</script></p>", "image_id": "",
        "raiderio_realm": "alexstrasza", "raiderio_name": "", "is_active": "y",
    }
    data.update(overrides)
    return data


def test_seed_command(app):
    runner = app.test_cli_runner()
    result = runner.invoke(args=["guilds", "seed"])
    assert result.exit_code == 0, result.output
    guilds = db.session.scalars(Guild.active_ordered()).all()
    assert [(g.name, g.game, g.faction) for g in guilds] == [
        ("Renewed Hope", "Retail", "Alliance"),
        ("Saved from the Wipe", "WoW Forever", "Horde"),
        ("Renewed Hope", "WoW Forever", "Alliance"),
    ]
    assert [len(g.raid_teams) for g in guilds] == [2, 1, 0]
    assert guilds[1].gm == "Jason"
    assert runner.invoke(args=["guilds", "seed"]).exit_code != 0  # never duplicates


def test_public_guild_pages(app, client):
    app.test_cli_runner().invoke(args=["guilds", "seed"])
    retail = db.session.scalars(db.select(Guild).where(Guild.game == "Retail")).one()
    retail.raiderio_data = json.dumps({"profile_url": "https://raiderio.com/x", "tiers": [
        {"name": "The Venomous Abyss", "killed": 6, "total": 8, "difficulty": "Heroic", "realm_rank": 7}]})
    retail.raiderio_fetched_at = db.func.now()
    db.session.commit()

    html = client.get("/guilds").get_data(as_text=True)
    assert "Saved from the Wipe" in html and "Progression raid" in html
    assert "6/8 Heroic" in html and "#7 on the realm" in html
    assert "Warcraft Logs" in html

    home = client.get("/").get_data(as_text=True)
    assert "Where we play" in home and "Saved from the Wipe" in home
    assert "Progression raid" not in home  # compact panels on the home page


def test_hidden_guild_not_shown(app, client):
    db.session.add(Guild(name="Secret Guild", game="Retail", faction="Horde", is_active=False))
    db.session.commit()
    assert "Secret Guild" not in client.get("/guilds").get_data(as_text=True)


def test_about_join_gallery_pages(client):
    assert "Our few rules" in client.get("/about").get_data(as_text=True)
    join = client.get("/join").get_data(as_text=True)
    assert "applications channel" in join and "all three" in join
    assert client.get("/gallery").status_code == 200


# --- Admin: guilds ------------------------------------------------------------


def test_create_and_edit_guild(owner_client):
    response = owner_client.post("/admin/guilds/new", data=guild_form())
    guild = db.session.scalars(db.select(Guild)).one()
    assert response.headers["Location"].endswith(f"/admin/guilds/{guild.id}/edit")
    assert guild.description == "<p>Raids &amp; more</p>"  # script removed
    assert guild.ruleset is None and guild.raiderio_name is None

    owner_client.post(f"/admin/guilds/{guild.id}/edit", data=guild_form(name="Renamed", raiderio_realm="", is_active=""))
    db.session.refresh(guild)
    assert guild.name == "Renamed" and guild.raiderio_realm is None and not guild.is_active


def test_guild_validation(owner_client):
    response = owner_client.post("/admin/guilds/new", data=guild_form(raiderio_realm="Alexstrasza/Terokkar"))
    assert "Lowercase realm slug" in response.get_data(as_text=True)


def test_raid_teams_and_links(owner_client):
    owner_client.post("/admin/guilds/new", data=guild_form())
    guild = db.session.scalars(db.select(Guild)).one()

    owner_client.post(f"/admin/guilds/{guild.id}/teams/new", data={"name": "Progression", "focus": "Heroic",
                                                                  "schedule": "Tue & Thu", "recruiting": "Healers"})
    owner_client.post(f"/admin/guilds/{guild.id}/links/new", data={"label": "Logs", "url": "https://www.warcraftlogs.com/x"})
    response = owner_client.post(f"/admin/guilds/{guild.id}/links/new", data={"label": "Bad", "url": "javascript:x"})
    assert "starting with https://" in response.get_data(as_text=True)

    team = db.session.scalars(db.select(RaidTeam)).one()
    owner_client.post(f"/admin/teams/{team.id}/edit", data={"name": "Progression raid", "focus": "Heroic", "schedule": "", "recruiting": ""})
    db.session.refresh(team)
    assert team.name == "Progression raid" and team.recruiting == ""

    link = db.session.scalars(db.select(GuildLink)).one()
    owner_client.post(f"/admin/links/{link.id}/delete")
    owner_client.post(f"/admin/teams/{team.id}/delete")
    db.session.refresh(guild)
    assert guild.raid_teams == [] and guild.links == []


def test_reorder_and_delete_guilds(owner_client):
    for name in ("A", "B", "C"):
        owner_client.post("/admin/guilds/new", data=guild_form(name=name))
    names = lambda: [g.name for g in db.session.scalars(db.select(Guild).order_by(Guild.sort_order))]  # noqa: E731
    assert names() == ["A", "B", "C"]
    c = db.session.scalars(db.select(Guild).where(Guild.name == "C")).one()
    owner_client.post(f"/admin/guilds/{c.id}/move", data={"direction": "up"})
    assert names() == ["A", "C", "B"]
    owner_client.post(f"/admin/guilds/{c.id}/delete")
    assert names() == ["A", "B"]


def test_refresh_raiderio_button(owner_client, monkeypatch):
    owner_client.post("/admin/guilds/new", data=guild_form())
    guild = db.session.scalars(db.select(Guild)).one()
    response = owner_client.post(f"/admin/guilds/{guild.id}/raiderio", follow_redirects=True)
    assert "Raider.IO didn" in response.get_data(as_text=True)  # offline in tests

    monkeypatch.setattr(raiderio, "fetch_profile", lambda *a: {"raid_progression": {}, "profile_url": "u"})
    monkeypatch.setattr(raiderio, "fetch_raids", lambda e: [])
    response = owner_client.post(f"/admin/guilds/{guild.id}/raiderio", follow_redirects=True)
    assert "progress updated" in response.get_data(as_text=True)


# --- Admin: page text and settings -------------------------------------------


def test_edit_and_reset_page_text(owner_client):
    html = owner_client.get("/admin/pages/about").get_data(as_text=True)
    assert "data-editor-for" in html and "quill.js" in html

    owner_client.post("/admin/pages/about", data={"html": "<h2>Hello</h2><p onclick='x()'>Friends</p>"})
    assert get_block("about") == "<h2>Hello</h2><p>Friends</p>"
    assert "Friends" in owner_client.get("/about").get_data(as_text=True)

    owner_client.post("/admin/pages/about/reset")
    assert "Our few rules" in get_block("about")
    assert owner_client.get("/admin/pages/nope").status_code == 404


def test_settings(owner_client, client):
    response = owner_client.post("/admin/settings", data={
        "discord_invite_url": "https://discord.gg/forever", "tagline": "One family", "devotional_time": "Mondays",
        "hero_image_id": "",
    })
    assert response.status_code == 302
    assert get_setting("discord_invite_url") == "https://discord.gg/forever"
    home = owner_client.get("/").get_data(as_text=True)
    assert "https://discord.gg/forever" in home and "One family" in home
    assert "https://discord.gg/forever" in owner_client.get("/join").get_data(as_text=True)

    response = owner_client.post("/admin/settings", data={"discord_invite_url": "discord.gg/nope", "tagline": "x",
                                                         "devotional_time": "x", "hero_image_id": ""})
    assert "starting with https://" in response.get_data(as_text=True)


def test_discord_buttons(app, owner_client):
    # No invite yet: admins get a reminder, visitors see nothing broken.
    assert "add the Discord invite link" in owner_client.get("/join").get_data(as_text=True)
    with app.test_client() as visitor:
        join = visitor.get("/join").get_data(as_text=True)
        assert "add the Discord invite link" not in join and "discord-button" not in join

        owner_client.post("/admin/settings", data={"discord_invite_url": "https://discord.gg/forever",
                                                   "tagline": "x", "devotional_time": "x", "hero_image_id": ""})
        for url in ("/", "/join", "/about"):
            html = visitor.get(url).get_data(as_text=True)
            assert 'class="button discord-button' in html and 'href="https://discord.gg/forever"' in html
            assert '<svg class="icon"' in html  # Discord logo
        assert visitor.get("/join").get_data(as_text=True).count('href="https://discord.gg/forever"') >= 3


# --- Admin: gallery -------------------------------------------------------------


def png(name="shot.png", size=(2400, 1350)):
    buf = io.BytesIO()
    Image.new("RGB", size, (40, 90, 200)).save(buf, "PNG")
    buf.seek(0)
    return (buf, name)


def test_gallery_upload_and_manage(owner_client, local_uploads):
    response = owner_client.post("/admin/gallery", data={
        "images": [png("a.png"), png("b.png"), (io.BytesIO(b"nope"), "c.png")], "caption": "Raid night",
    }, content_type="multipart/form-data", follow_redirects=True)
    html = response.get_data(as_text=True)
    assert "Added 2 pictures" in html and "c.png: That file isn" in html

    images = db.session.scalars(GalleryImage.ordered()).all()
    assert len(images) == 2 and all(i.caption == "Raid night" and i.width == 2000 for i in images)
    assert len(list((local_uploads / "uploads").iterdir())) == 4  # full + thumb each
    assert owner_client.get(images[0].thumb_url).status_code == 200
    assert "Raid night" in owner_client.get("/gallery").get_data(as_text=True)

    first = images[0]
    owner_client.post(f"/admin/gallery/{first.id}", data={"caption": "Hidden one", "is_published": ""})
    assert "Hidden one" not in owner_client.get("/gallery").get_data(as_text=True)

    # Use it as a guild picture and the home page picture, then remove it.
    owner_client.post("/admin/guilds/new", data=guild_form(image_id=str(first.id)))
    owner_client.post("/admin/settings", data={"discord_invite_url": "", "tagline": "x", "devotional_time": "x",
                                               "hero_image_id": str(first.id)})
    assert first.url in owner_client.get("/").get_data(as_text=True)
    owner_client.post(f"/admin/gallery/{first.id}/delete")
    assert db.session.scalars(db.select(Guild)).one().image_id is None
    assert get_setting("hero_image_id") == ""


def test_gallery_upload_requires_a_file(owner_client, local_uploads):
    response = owner_client.post("/admin/gallery", data={"caption": "x"}, content_type="multipart/form-data")
    assert "Choose at least one picture" in response.get_data(as_text=True)
