from datetime import date, timedelta
from urllib.parse import urlsplit

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DateField,
    HiddenField,
    MultipleFileField,
    SelectField,
    StringField,
    TextAreaField,
)
from wtforms.validators import DataRequired, Length, Optional, Regexp, ValidationError


def most_recent_monday(today=None):
    today = today or date.today()
    return today - timedelta(days=today.weekday())


def default_devotional_title(day):
    # Matches the old site's titles, e.g. "Devotionals for 12-14-2026".
    return f"Devotionals for {day:%m-%d-%Y}"


def web_url():
    """Only http(s) links: blocks javascript: and other tricks in stored URLs."""
    def check(form, field):
        if not field.data:
            return
        parts = urlsplit(field.data.strip())
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValidationError("Enter a full web address starting with https://")
    return check


def parse_tag_names(text):
    """'Prayer, Hope,  prayer ' -> ['Prayer', 'Hope']"""
    seen, names = set(), []
    for raw in (text or "").split(","):
        name = " ".join(raw.split())
        if name and name.lower() not in seen:
            seen.add(name.lower())
            names.append(name)
    return names


class DevotionalForm(FlaskForm):
    date = DateField("Date", validators=[DataRequired()])
    title = StringField("Title", validators=[Optional(), Length(max=200)],
                        description="Leave blank for “Devotionals for MM-DD-YYYY”.")
    leader = StringField("Led by", validators=[Optional(), Length(max=100)])
    scripture = StringField("Scripture", validators=[Optional(), Length(max=200)],
                            description="Optional, e.g. “John 3:16” or “Psalm 23”.")
    description = TextAreaField("Description", validators=[Optional(), Length(max=5000)])
    tags = StringField("Tags", validators=[Optional(), Length(max=500)],
                       description="Separate tags with commas.")
    audio_url = StringField("Audio file", validators=[DataRequired("Upload the recording or paste its link."),
                                                      Length(max=1000), web_url()])
    audio_bytes = HiddenField()
    is_published = BooleanField("Published (visible on the site)", default=True)

    def validate_audio_bytes(self, field):
        if field.data and not str(field.data).isdigit():
            field.data = ""

    def validate_tags(self, field):
        for name in parse_tag_names(field.data):
            if len(name) > 50:
                raise ValidationError(f"“{name[:20]}…” is too long for a tag (50 characters max).")
            if not any(c.isalnum() for c in name):
                raise ValidationError(f"“{name}” isn't a usable tag.")


class AnnouncementForm(FlaskForm):
    title = StringField("Title", validators=[DataRequired(), Length(max=200)])
    body = TextAreaField("Text", validators=[Optional(), Length(max=2000)])
    link_url = StringField("Link", validators=[Optional(), Length(max=1000), web_url()],
                           description="Optional, e.g. a Discord invite.")
    link_label = StringField("Button text", validators=[Optional(), Length(max=100)],
                             description="Defaults to “Learn more”.")
    starts_on = DateField("Show from", validators=[Optional()])
    ends_on = DateField("Show until", validators=[Optional()],
                        description="Leave dates blank to show it until you unpublish it.")
    is_published = BooleanField("Published", default=True)

    def validate_ends_on(self, field):
        if field.data and self.starts_on.data and field.data < self.starts_on.data:
            raise ValidationError("The end date is before the start date.")


class AdminForm(FlaskForm):
    discord_id = StringField(
        "Discord user ID",
        validators=[DataRequired(), Regexp(r"^\d{15,21}$", message="A Discord user ID is 15–21 digits.")],
        description="In Discord: Settings → Advanced → Developer Mode, then right-click the person → Copy User ID.",
    )
    name = StringField("Name", validators=[DataRequired(), Length(max=100)])
    is_owner = BooleanField("Owner (can manage other admins)")


GAMES = ["Retail", "WoW Forever"]
FACTIONS = ["Alliance", "Horde"]


class GuildForm(FlaskForm):
    name = StringField("Guild name", validators=[DataRequired(), Length(max=100)])
    game = SelectField("Game", choices=GAMES)
    faction = SelectField("Faction", choices=FACTIONS)
    realm = StringField("Realm", validators=[Optional(), Length(max=100)],
                        description="As players know it, e.g. “Alexstrasza/Terokkar”.")
    region = SelectField("Region", choices=["US", "EU", "OCE"])
    ruleset = StringField("Ruleset", validators=[Optional(), Length(max=50)], description="Optional, e.g. “Normal”.")
    gm = StringField("Guild master", validators=[Optional(), Length(max=100)])
    tagline = StringField("One-line summary", validators=[Optional(), Length(max=200)],
                          description="Shown on the home page panel, e.g. “Our main home: raids, M+ and more.”")
    recruiting = StringField("Recruiting", validators=[Optional(), Length(max=200)],
                             description="Leave blank to hide the Recruiting badge.")
    description = HiddenField("Description")  # filled by the visual editor
    image_id = SelectField("Picture", coerce=str, validate_choice=False,
                           description="Upload pictures in the Gallery, then pick one here.")
    raiderio_realm = StringField("Raider.IO realm", validators=[Optional(), Length(max=100),
                                 Regexp(r"^[a-z0-9-]+$", message="Lowercase realm slug, e.g. “alexstrasza”.")],
                                 description="Retail only. The single realm in the guild's Raider.IO link, e.g. “alexstrasza”. "
                                             "Leave blank to hide the progress widget.")
    raiderio_name = StringField("Raider.IO guild name", validators=[Optional(), Length(max=100)],
                                description="Only if it differs from the guild name.")
    is_active = BooleanField("Show this guild on the site", default=True)


class RaidTeamForm(FlaskForm):
    name = StringField("Team name", validators=[DataRequired(), Length(max=100)])
    focus = StringField("Focus", validators=[Optional(), Length(max=200)], description="e.g. “Heroic & Normal”")
    schedule = StringField("When", validators=[Optional(), Length(max=200)],
                           description="e.g. “Tue & Thu, 7:30–10 PM Central”")
    recruiting = StringField("Looking for", validators=[Optional(), Length(max=300)],
                             description="e.g. “A healer and ranged DPS”. Leave blank if full.")


class GuildLinkForm(FlaskForm):
    label = StringField("Button text", validators=[DataRequired(), Length(max=100)],
                        description="e.g. “Warcraft Logs” or “Armory”")
    url = StringField("Link", validators=[DataRequired(), Length(max=1000), web_url()])


class ContentBlockForm(FlaskForm):
    html = HiddenField("Content")


class GalleryUploadForm(FlaskForm):
    images = MultipleFileField("Pictures", validators=[DataRequired("Choose at least one picture.")])
    caption = StringField("Caption", validators=[Optional(), Length(max=300)],
                          description="Optional; applied to every picture in this upload. You can edit each one after.")


class GalleryImageForm(FlaskForm):
    caption = StringField("Caption", validators=[Optional(), Length(max=300)])
    is_published = BooleanField("Show in gallery")
