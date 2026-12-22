"""Admin-editable text and settings.

Content blocks are rich-text sections of pages; settings are single values.
Each has a default here, used until an admin saves their own version, so a
fresh database shows sensible content with no seeding step.
"""

from dataclasses import dataclass

import nh3

from .extensions import db
from .models import ContentBlock, GalleryImage, SiteSetting

# --- Cleaning editor HTML ----------------------------------------------------

ALLOWED_TAGS = {"p", "br", "strong", "b", "em", "i", "u", "s", "a", "ul", "ol", "li", "h2", "h3", "blockquote"}
ALLOWED_ATTRIBUTES = {"a": {"href", "title"}}


def clean_html(html):
    """Keep simple formatting and links; drop scripts, styles and anything else."""
    cleaned = nh3.clean(
        (html or "").replace("\u00a0", " ").replace("&nbsp;", " "),
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes={"http", "https", "mailto"},
        link_rel="noopener noreferrer",
    ).strip()
    # The editor's way of saying "empty".
    return "" if cleaned in ("<p></p>", "<p><br></p>") else cleaned


# --- Content blocks ----------------------------------------------------------


@dataclass(frozen=True)
class Block:
    key: str
    label: str
    where: str
    default: str


BLOCKS = [
    Block("home_intro", "Welcome", "Home page, under the banner", """
<p>We're a Christian community that plays World of Warcraft together: believers and non-believers alike,
all looking for a fun, family-friendly place to play without the harshness you find in a lot of guilds.
Many of us play in more than one of our guilds, so come find your home and bring your friends.</p>
"""),
    Block("about", "About us", "About page", """
<h2>Who we are</h2>
<p>Renewed Hope is an established Christian community in World of Warcraft, full of believers and
non-believers alike. Our focus has been and always will be a fun place to enjoy the game without the
harshness and vulgarity found in many other guilds.</p>
<p>You don't have to be a Christian to join, but you must respect the beliefs of others. At times,
respectful religious talk comes up in chat. If hearing some occasional "God talk" would bother you,
we may not be the right fit.</p>
<h2>Our few rules</h2>
<ul>
<li><strong>Keep language and conversations clean.</strong> There are countless guilds where foul language
and suggestive conversation are the norm. We're proud to be an alternative.</li>
<li><strong>Respect each other.</strong> We come from all walks of life and carry our own views. We respect
each other even when we don't agree.</li>
<li><strong>Act honorably.</strong> Out in the world we represent the whole community. Being a jerk reflects
poorly on all of us, and honestly accomplishes nothing.</li>
</ul>
<h2>Devotionals</h2>
<p>Every Monday night at 8:30 PM Central we gather in Discord for a short message and a time to share
prayer requests and praise reports. Everyone is welcome, and participation is never required.
Missed one? <a href="/devotionals">Listen to the recordings</a>.</p>
"""),
    Block("join", "How to join", "Join page", """
<h2>One application, all three guilds</h2>
<p>Joining takes one short application, and it happens right in our Discord. The same application covers
all three of our guilds, so you only fill it out once.</p>
<ol>
<li><strong>Join our Discord.</strong> It's home base for all of our guilds: chat, voice, events and devotionals.</li>
<li><strong>Find the applications channel.</strong> Copy the questions posted there, paste them into a message
with your answers, and send it.</li>
<li><strong>Tell us where you'd like to play.</strong> Retail or WoW Forever, Alliance or Horde, raiding or
casual adventuring. Pick one guild, two, or all three.</li>
<li><strong>An officer will follow up</strong> in Discord and get you an invite.</li>
</ol>
<p>Have questions first? Say hello in Discord anytime. We're happy to chat.</p>
"""),
    Block("guilds_intro", "Where we play: intro", "Guilds page, above the panels", """
<p>Renewed Hope is one community playing in three guilds. Each has its own focus, and you're welcome in
any or all of them. Our retail guild is our main home.</p>
"""),
]
BLOCKS_BY_KEY = {b.key: b for b in BLOCKS}


def get_block(key):
    """The saved HTML for a block, or its default."""
    row = db.session.get(ContentBlock, key)
    return row.html if row else BLOCKS_BY_KEY[key].default.strip()


def save_block(key, html, editor_name=None):
    if key not in BLOCKS_BY_KEY:
        raise KeyError(key)
    row = db.session.get(ContentBlock, key) or ContentBlock(key=key)
    row.html = clean_html(html)
    row.updated_by = editor_name
    db.session.add(row)
    return row


# --- Settings ----------------------------------------------------------------


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    default: str = ""
    help: str = ""
    kind: str = "text"  # text, url or image


SETTINGS = [
    Setting("discord_invite_url", "Discord invite link", "",
            "Used by every “Join our Discord” button. In Discord, create an invite set to never expire.", "url"),
    Setting("tagline", "Tagline", "A Christian World of Warcraft community: one family across Retail and WoW Forever.",
            "Shown under the name on the home page."),
    Setting("devotional_time", "Devotional time", "Every Monday at 8:30 PM Central",
            "Shown on the home page and the devotionals page."),
    Setting("hero_image_id", "Home page picture", "", "Pick a picture from the gallery.", "image"),
]
SETTINGS_BY_KEY = {s.key: s for s in SETTINGS}


def get_setting(key):
    row = db.session.get(SiteSetting, key)
    return row.value if row and row.value else SETTINGS_BY_KEY[key].default


def save_setting(key, value):
    if key not in SETTINGS_BY_KEY:
        raise KeyError(key)
    row = db.session.get(SiteSetting, key) or SiteSetting(key=key)
    row.value = (value or "").strip()
    db.session.add(row)
    return row


def get_image_setting(key):
    value = get_setting(key)
    return db.session.get(GalleryImage, int(value)) if value.isdigit() else None


def site_context():
    """Values every page template can use."""
    return {
        "discord_invite_url": get_setting("discord_invite_url"),
        "devotional_time": get_setting("devotional_time"),
    }
