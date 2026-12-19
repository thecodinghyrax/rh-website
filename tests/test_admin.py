from datetime import date, datetime, timezone
from urllib.parse import parse_qs, urlsplit

import pytest

from rh import storage
from rh.extensions import db
from rh.models import Admin, Announcement, Devotional, Tag

from .conftest import log_in, make_admin

AUDIO = "https://testaccount.blob.core.windows.net/devotionals/2026-12-21-devotional-abc123.mp3"


def devotional_form(**overrides):
    data = {
        "date": "2026-12-21",
        "title": "",
        "leader": "Kevin",
        "scripture": "Luke 2:10",
        "description": "Good news of great joy.",
        "tags": "Christmas, Joy, christmas",
        "audio_url": AUDIO,
        "audio_bytes": "2873577",
        "is_published": "y",
    }
    data.update(overrides)
    return data


def test_dashboard(owner_client):
    html = owner_client.get("/admin/").get_data(as_text=True)
    assert "Welcome, Drew" in html


def test_new_devotional_form_defaults_to_last_monday(owner_client, monkeypatch):
    import rh.admin
    monkeypatch.setattr(rh.admin, "local_today", lambda: date(2026, 12, 24))  # a Thursday
    html = owner_client.get("/admin/devotionals/new").get_data(as_text=True)
    assert 'value="2026-12-21"' in html


def test_create_devotional(owner_client):
    response = owner_client.post("/admin/devotionals/new", data=devotional_form())
    assert response.status_code == 302

    d = db.session.scalars(db.select(Devotional)).one()
    assert d.slug == "2026-12-21"
    assert d.title == "Devotionals for 12-21-2026"  # blank title gets the default
    assert d.leader == "Kevin" and d.scripture == "Luke 2:10"
    assert [t.name for t in d.tags] == ["Christmas", "Joy"]  # duplicate tag dropped
    assert d.audio_bytes == 2873577
    assert owner_client.get("/devotionals/2026-12-21").status_code == 200


def test_second_devotional_same_day_gets_its_own_slug(owner_client):
    owner_client.post("/admin/devotionals/new", data=devotional_form())
    owner_client.post("/admin/devotionals/new", data=devotional_form(title="Bonus"))
    assert sorted(db.session.scalars(db.select(Devotional.slug))) == ["2026-12-21", "2026-12-21-2"]


@pytest.mark.parametrize(
    "field, value, message",
    [
        ("audio_url", "", "Upload the recording"),
        ("audio_url", "javascript:alert(1)", "starting with https://"),
        ("date", "", "This field is required"),
        ("tags", "!!!", "usable tag"),
    ],
)
def test_devotional_validation(owner_client, field, value, message):
    response = owner_client.post("/admin/devotionals/new", data=devotional_form(**{field: value}))
    assert response.status_code == 200
    assert message in response.get_data(as_text=True)
    assert db.session.scalar(db.select(db.func.count(Devotional.id))) == 0


def test_edit_devotional(owner_client):
    owner_client.post("/admin/devotionals/new", data=devotional_form())
    d = db.session.scalars(db.select(Devotional)).one()

    html = owner_client.get(f"/admin/devotionals/{d.id}/edit").get_data(as_text=True)
    assert 'value="Christmas, Joy"' in html

    owner_client.post(f"/admin/devotionals/{d.id}/edit", data=devotional_form(
        date="2026-12-28", title="New title", tags="Hope", leader="", is_published="",
        audio_url="https://example.net/other.mp3", audio_bytes="",
    ))
    db.session.refresh(d)
    assert d.title == "New title" and d.slug == "2026-12-28"
    assert d.leader is None and not d.is_published
    assert [t.name for t in d.tags] == ["Hope"]
    assert d.audio_bytes is None  # new link, unknown size
    assert owner_client.get("/devotionals/2026-12-28").status_code == 404  # unpublished


def test_delete_devotional(owner_client):
    owner_client.post("/admin/devotionals/new", data=devotional_form())
    d = db.session.scalars(db.select(Devotional)).one()
    owner_client.post(f"/admin/devotionals/{d.id}/delete")
    assert db.session.scalar(db.select(db.func.count(Devotional.id))) == 0
    # Tags themselves stay for reuse.
    assert db.session.scalar(db.select(db.func.count(Tag.id))) == 2


def test_admin_list_shows_drafts_and_missing_filters(owner_client):
    owner_client.post("/admin/devotionals/new", data=devotional_form(title="Published one"))
    owner_client.post("/admin/devotionals/new", data=devotional_form(title="Draft one", is_published="", leader="", tags=""))
    html = owner_client.get("/admin/devotionals").get_data(as_text=True)
    assert "Published one" in html and "Draft one" in html

    for missing in ("leader", "tags", "drafts"):
        html = owner_client.get(f"/admin/devotionals?missing={missing}").get_data(as_text=True)
        assert "Draft one" in html and "Published one" not in html, missing


def test_upload_url(owner_client):
    response = owner_client.post("/admin/devotionals/upload-url", json={"date": "2026-12-21", "size": 3_000_000})
    assert response.status_code == 200
    data = response.get_json()
    public = urlsplit(data["public_url"])
    assert public.netloc == "testaccount.blob.core.windows.net"
    assert public.path.startswith("/devotionals/2026-12-21-devotional-") and public.path.endswith(".mp3")

    upload = urlsplit(data["upload_url"])
    assert upload.path == public.path
    sas = parse_qs(upload.query)
    assert sas["sp"] == ["c"]  # create only: can't overwrite or read other files
    assert "sig" in sas and "se" in sas


@pytest.mark.parametrize(
    "body, message",
    [({"date": "", "size": 10}, "date"), ({"date": "2026-12-21", "size": 0}, "under"),
     ({"date": "2026-12-21", "size": 10**12}, "under")],
)
def test_upload_url_validation(owner_client, body, message):
    response = owner_client.post("/admin/devotionals/upload-url", json=body)
    assert response.status_code == 400
    assert message in response.get_json()["error"]


def test_upload_url_without_azure(app, owner_client):
    app.config["AZURE_STORAGE_CONNECTION_STRING"] = None
    assert owner_client.post("/admin/devotionals/upload-url", json={"date": "2026-12-21", "size": 10}).status_code == 400
    html = owner_client.get("/admin/devotionals/new").get_data(as_text=True)
    assert "Choose MP3" not in html  # paste-a-link only


def test_suggest_tags_endpoint(owner_client):
    response = owner_client.post("/admin/devotionals/suggest-tags", json={"title": "", "description": "We prayed for peace."})
    assert response.get_json() == {"tags": ["Prayer", "Peace"]}


def test_upload_target_names_are_unique(app):
    with app.test_request_context():
        a = storage.audio_upload_target(date(2026, 12, 21), now=datetime(2026, 12, 21, tzinfo=timezone.utc))
        b = storage.audio_upload_target(date(2026, 12, 21))
        assert a.blob_name != b.blob_name
        assert storage.is_our_audio_url(a.public_url)
        assert not storage.is_our_audio_url("https://example.net/x.mp3")


def test_parse_connection_string_with_custom_endpoint():
    account = storage.parse_connection_string("AccountName=x;AccountKey=a2V5;BlobEndpoint=https://cdn.example/")
    assert account.blob_endpoint == "https://cdn.example"
    with pytest.raises(ValueError):
        storage.parse_connection_string("AccountName=x")


# --- Announcements ---------------------------------------------------------


def test_announcement_crud_and_order(owner_client):
    for title in ("First", "Second", "Third"):
        owner_client.post("/admin/announcements/new", data={"title": title, "body": "x", "is_published": "y"})
    titles = lambda: [a.title for a in db.session.scalars(Announcement.active())]  # noqa: E731
    assert titles() == ["Third", "Second", "First"]  # newest on top

    third = db.session.scalars(db.select(Announcement).where(Announcement.title == "Third")).one()
    owner_client.post(f"/admin/announcements/{third.id}/move", data={"direction": "down"})
    assert titles() == ["Second", "Third", "First"]
    owner_client.post(f"/admin/announcements/{third.id}/move", data={"direction": "down"})
    owner_client.post(f"/admin/announcements/{third.id}/move", data={"direction": "down"})  # already last
    assert titles() == ["Second", "First", "Third"]

    owner_client.post(f"/admin/announcements/{third.id}/edit", data={
        "title": "Third, edited", "link_url": "https://discord.gg/new", "link_label": "Join", "is_published": "y",
    })
    db.session.refresh(third)
    assert third.title == "Third, edited" and third.link_label == "Join"

    owner_client.post(f"/admin/announcements/{third.id}/delete")
    assert titles() == ["Second", "First"]


@pytest.mark.parametrize(
    "data, message",
    [({"title": ""}, "This field is required"),
     ({"title": "x", "link_url": "javascript:alert(1)"}, "starting with https://"),
     ({"title": "x", "starts_on": "2026-12-20", "ends_on": "2026-12-01"}, "before the start")],
)
def test_announcement_validation(owner_client, data, message):
    response = owner_client.post("/admin/announcements/new", data=data)
    assert message in response.get_data(as_text=True)
    assert db.session.scalar(db.select(db.func.count(Announcement.id))) == 0


def test_announcement_schedule_shows_on_home(owner_client):
    # follow_redirects shows (and so clears) the "Added ..." messages.
    owner_client.post("/admin/announcements/new", data={"title": "Old news", "ends_on": "2020-01-01", "is_published": "y"},
                      follow_redirects=True)
    owner_client.post("/admin/announcements/new", data={"title": "Current news", "is_published": "y"},
                      follow_redirects=True)
    html = owner_client.get("/").get_data(as_text=True)
    assert "Current news" in html and "Old news" not in html
    assert "Ended" in owner_client.get("/admin/announcements").get_data(as_text=True)


# --- Admins ----------------------------------------------------------------


def test_owner_adds_admin(owner_client):
    response = owner_client.post("/admin/admins", data={"discord_id": "222222222222222222", "name": "Robert"})
    assert response.status_code == 302
    assert db.session.scalars(db.select(Admin).where(Admin.name == "Robert")).one().is_owner is False

    response = owner_client.post("/admin/admins", data={"discord_id": "222222222222222222", "name": "Dup"})
    assert "already an admin" in response.get_data(as_text=True)
    response = owner_client.post("/admin/admins", data={"discord_id": "abc", "name": "Bad"})
    assert "15–21 digits" in response.get_data(as_text=True)


def test_regular_admin_cannot_manage_admins(client, owner):
    robert = make_admin(name="Robert", discord_id="222222222222222222")
    log_in(client, robert)
    html = client.get("/admin/admins").get_data(as_text=True)
    assert "Add an admin" not in html
    assert client.post("/admin/admins", data={"discord_id": "333333333333333333", "name": "X"}).status_code == 403
    assert client.post(f"/admin/admins/{owner.id}/toggle").status_code == 403
    assert client.post(f"/admin/admins/{owner.id}/delete").status_code == 403
    # ...but can edit content.
    assert client.post("/admin/announcements/new", data={"title": "Hi", "is_published": "y"}).status_code == 302


def test_owner_cannot_lock_everyone_out(owner_client, owner):
    owner_client.post(f"/admin/admins/{owner.id}/toggle")
    owner_client.post(f"/admin/admins/{owner.id}/delete")
    assert db.session.get(Admin, owner.id).is_active

    robert = make_admin(name="Robert", discord_id="222222222222222222")
    owner_client.post(f"/admin/admins/{robert.id}/toggle")
    assert not db.session.get(Admin, robert.id).is_active
    owner_client.post(f"/admin/admins/{robert.id}/delete")
    assert db.session.get(Admin, robert.id) is None
