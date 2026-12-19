"""Raider.IO raid progression for guild panels.

Raider.IO's public API needs no key. We fetch at most once an hour per guild,
store a small summary, and keep showing the last good summary if Raider.IO
is slow or down. Retail only: Raider.IO doesn't track WoW Forever realms.
"""

import json
from datetime import datetime, timedelta, timezone

import requests
from flask import current_app

from .extensions import db
from .models import utcnow

API = "https://raider.io/api/v1"
DIFFICULTY_NAMES = {"N": "Normal", "H": "Heroic", "M": "Mythic"}
MIN_BOSSES = 4  # ignore one-boss events when picking the "current" raid


def _get(path, params):
    response = requests.get(f"{API}/{path}", params=params, timeout=current_app.config["RAIDERIO_TIMEOUT"])
    response.raise_for_status()
    return response.json()


def fetch_profile(region, realm, name):
    return _get("guilds/profile", {
        "region": region.lower(), "realm": realm, "name": name, "fields": "raid_progression,raid_rankings",
    })


def fetch_raids(expansion_id):
    return _get("raiding/static-data", {"expansion_id": expansion_id}).get("raids", [])


def _parse_time(value):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None


def summarize(profile, raids, now=None, limit=2):
    """Pick the newest real raids the guild has entries for and describe them.

    Returns {"profile_url": ..., "tiers": [{"name", "summary", "difficulty", "killed",
    "total", "realm_rank"}, ...]}, newest raid first.
    """
    now = now or datetime.now(timezone.utc)
    progression = profile.get("raid_progression") or {}
    rankings = profile.get("raid_rankings") or {}

    known = []
    for raid in raids:
        starts = _parse_time((raid.get("starts") or {}).get("us"))
        if raid.get("slug") in progression and starts and starts <= now and len(raid.get("encounters", [])) >= MIN_BOSSES:
            known.append((starts, raid))
    known.sort(key=lambda pair: pair[0], reverse=True)
    picked = [(raid["slug"], raid["name"]) for _, raid in known[:limit]]
    if not picked:
        # Unknown raids (e.g. a new expansion): fall back to Raider.IO's own order.
        picked = [(slug, slug.replace("-", " ").title()) for slug in list(progression)[:limit]]

    tiers = []
    for slug, name in picked:
        prog = progression[slug]
        summary = prog.get("summary", "")  # e.g. "9/9 H"
        letter = summary.split()[-1] if summary else ""
        difficulty = DIFFICULTY_NAMES.get(letter, letter)
        killed = prog.get(f"{difficulty.lower()}_bosses_killed", 0) if difficulty else 0
        rank = ((rankings.get(slug) or {}).get(difficulty.lower()) or {}).get("realm") or None
        tiers.append({
            "name": name,
            "summary": summary,
            "difficulty": difficulty,
            "killed": killed,
            "total": prog.get("total_bosses", 0),
            "realm_rank": rank,
        })
    return {"profile_url": profile.get("profile_url"), "tiers": tiers}


def refresh(guild):
    """Fetch and store a fresh summary. Returns True on success; keeps old data on failure."""
    guild.raiderio_fetched_at = utcnow()  # also on failure, so a Raider.IO outage isn't retried every page view
    try:
        profile = fetch_profile(guild.region, guild.raiderio_realm, guild.raiderio_name or guild.name)
        expansion = current_app.config["RAIDERIO_EXPANSION_ID"]
        raids = fetch_raids(expansion) + fetch_raids(expansion - 1)
        guild.raiderio_data = json.dumps(summarize(profile, raids))
        return True
    except (requests.RequestException, ValueError, KeyError, TypeError):
        current_app.logger.warning("Raider.IO refresh failed for %s", guild.name, exc_info=True)
        return False
    finally:
        db.session.commit()


def progress_for(guild, auto_refresh=True):
    """The cached summary for a guild's panel, refreshing it if it's over an hour old."""
    if not guild.raiderio_realm:
        return None
    max_age = timedelta(seconds=current_app.config["RAIDERIO_CACHE_SECONDS"])
    if auto_refresh and (guild.raiderio_fetched_at is None or utcnow() - guild.raiderio_fetched_at > max_age):
        refresh(guild)
    try:
        return json.loads(guild.raiderio_data) if guild.raiderio_data else None
    except ValueError:
        return None
