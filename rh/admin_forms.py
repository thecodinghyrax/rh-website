from datetime import date, timedelta
from urllib.parse import urlsplit

from flask_wtf import FlaskForm
from wtforms import BooleanField, DateField, HiddenField, StringField, TextAreaField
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
