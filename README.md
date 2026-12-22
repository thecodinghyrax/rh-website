# Renewed Hope website

The website for Renewed Hope, a Christian World of Warcraft community that plays
across three guilds in Retail and WoW Forever. Built with Flask, SQLAlchemy and
MySQL, hosted on PythonAnywhere. Devotional audio lives in Azure Blob Storage.

This is the 2026 rebuild. The previous site (accounts, applications, calendar)
is preserved on the `main` and `version_2` branches.

## Local development

Requires Python 3.10+ (production runs 3.10).

```bash
uv venv --python 3.10 .venv          # or: python3.10 -m venv .venv
uv pip install -r requirements-dev.txt   # or: .venv/bin/pip install -r requirements-dev.txt
cp .env.example .env                 # then set SECRET_KEY
.venv/bin/flask db upgrade           # creates instance/rh.db (SQLite)
.venv/bin/flask --debug run
```

Leave `DATABASE_URL` unset locally to use SQLite.

### Importing the old site's content

The importer reads devotionals and announcements from a mysqldump of the old
site's database and skips every other table, so member data never comes across.
Keep dumps **outside the repo** (they contain member emails); `*.sql` and
`data/` are gitignored as a safety net.

```bash
.venv/bin/flask import-legacy ../data/db-backup.sql
```

It is safe to re-run: rows already imported are left alone, so edits made on
the new site survive. `--update-existing` overwrites imported fields from the
dump (tags and other new-site fields are kept).

### Devotional commands

```bash
.venv/bin/flask devotionals fill-audio-sizes        # look up file sizes for the podcast feed
.venv/bin/flask devotionals tag 2026-12-14 Christmas Hope
.venv/bin/flask devotionals tag 2026-12-14 --remove Hope
```

Tagging will move to the admin pages; the command is there until then.

### Suggesting tags and leaders for the archive

Keyword rules (in `rh/tagging.py`) suggest topic tags for each devotional and,
where the leader wasn't recorded, guess it from phrases like "For Tony's
devotional tonight". Suggestions go to a spreadsheet for review first:

```bash
.venv/bin/flask devotionals suggest-tags ../data/tag-suggestions.csv
# review in a spreadsheet: edit suggested_tags (separated by ";") and suggested_leader
.venv/bin/flask devotionals apply-suggestions ../data/tag-suggestions.csv --dry-run
.venv/bin/flask devotionals apply-suggestions ../data/tag-suggestions.csv
```

Applying only adds: existing tags are never removed and recorded leaders are
never replaced. Slugs are stable across re-imports, so a reviewed file can be
applied to production after the cutover import.

## Admin

`/admin` is for the few people who keep the site up to date. They log in with
Discord (no passwords); only Discord accounts on the admin list get in. See
**[docs/SETUP.md](docs/SETUP.md)** for creating the Discord app, adding the
first admin, and enabling direct-to-Azure MP3 uploads.

```bash
.venv/bin/flask admin add DISCORD_ID Name --owner   # allow someone in
.venv/bin/flask admin list
.venv/bin/flask admin login-link Name               # one-time login link (10 minutes)
```

Admins can:

- add and edit devotionals (with MP3 upload and suggested tags)
- manage announcements (order, schedule, publish)
- edit the three guild panels: details, raid teams, links (Warcraft Logs,
  Raider.IO, ...) and a picture
- edit the home, About, How to join and guilds text with a visual editor
- upload screenshots to the gallery (resized automatically)
- change site settings: the Discord invite link, tagline, devotional time and
  home page picture

Owners also manage the admin list.

### Guild commands

```bash
.venv/bin/flask guilds seed      # first run only: the three guilds with placeholder details
.venv/bin/flask guilds refresh   # fetch Raider.IO progress now
```

Raider.IO progress is cached for an hour and refreshed when a page needs it, so
no scheduled task is required. Raider.IO only covers retail guilds; leave the
Raider.IO realm blank for WoW Forever guilds.

## Public features

- `/`, `/about`, `/guilds`, `/join`, `/gallery`: editable community pages
- `/devotionals`: search (every word must match; `"quoted phrases"` stay
  together) across titles, descriptions, leaders, scripture and tags, with
  topic, leader and year filters
- `/devotionals/<date>`: a shareable page for each devotional
- `/devotionals/feed.xml`: podcast RSS feed for podcast apps
- `/sitemap.xml` and `/robots.txt` for search engines

### Tests

```bash
.venv/bin/pytest
```

### Database changes

Models live in `rh/models.py`. After changing them:

```bash
.venv/bin/flask db migrate -m "describe the change"   # review the generated file in migrations/versions/
.venv/bin/flask db upgrade
```

## Deploying to PythonAnywhere

Deploy with git, never by uploading files by hand, so the server always matches
the repo.

First time:

1. Bash console: `git clone --depth 1 https://github.com/thecodinghyrax/rh-website.git ~/rh-site && cd ~/rh-site`
   (`--depth 1` skips the old site's history, about 100 MB, which matters on a 1 GB account)
2. `mkvirtualenv --python=python3.10 rh-site && pip install --no-cache-dir -r requirements.txt`
3. Databases tab: create a database (e.g. `rh_v2`), then in a MySQL console:
   `ALTER DATABASE \`USER$rh_v2\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;`
4. Create `~/rh-site/.env` from `.env.example`: `SECRET_KEY`, `DATABASE_URL`, `SITE_URL`, Discord and Azure settings (see docs/SETUP.md).
5. `flask db upgrade`, `flask import-legacy ~/db-backup.sql`, `flask devotionals fill-audio-sizes`, `flask guilds seed`, then `flask admin add YOUR_DISCORD_ID Drew --owner`
   Then log in and set the Discord invite link under **Admin → Settings**.
6. Web tab: set source code to `~/rh-site`, virtualenv to the one above, static
   files URL `/static/` → `~/rh-site/rh/static`, and make the WSGI file:

   ```python
   import sys
   sys.path.insert(0, "/home/USER/rh-site")
   from wsgi import application  # noqa
   ```

7. Reload the web app.

Updates:

```bash
workon rh-site && cd ~/rh-site && git pull && pip install --no-cache-dir -r requirements.txt && flask db upgrade
```

Then reload the web app from the Web tab.

## Layout

```
rh/
  __init__.py        app factory
  config.py          settings from environment variables
  models.py          database tables
  public.py          public pages, podcast feed, sitemap
  auth.py            Discord login and one-time login links
  admin.py           admin pages: devotionals, announcements, admins
  admin_content.py   admin pages: guilds, page text, gallery, settings
  content.py         editable page text, site settings, HTML cleaning
  raiderio.py        Raider.IO progress (cached)
  images.py          picture resizing and storage
  storage.py         Azure upload URLs
  tagging.py         tag and leader suggestions
  search.py          devotional search and filters
  legacy_import.py   one-way import from the old site's dump
  cli.py             flask commands
  templates/, static/
migrations/          Alembic migrations (Flask-Migrate)
tests/
wsgi.py              WSGI entry point
```
