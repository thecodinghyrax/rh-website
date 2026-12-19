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

1. Bash console: `git clone https://github.com/thecodinghyrax/rh-website.git ~/rh-site && cd ~/rh-site && git switch redesign`
2. `mkvirtualenv --python=python3.10 rh-site && pip install -r requirements.txt`
3. Databases tab: create a database (e.g. `rh_v2`), then in a MySQL console:
   `ALTER DATABASE \`USER$rh_v2\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;`
4. Create `~/rh-site/.env` from `.env.example` with `SECRET_KEY` and `DATABASE_URL`.
5. `flask db upgrade` then `flask import-legacy ~/db-backup.sql`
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
cd ~/rh-site && git pull && pip install -r requirements.txt && flask db upgrade
```

Then reload the web app from the Web tab.

## Layout

```
rh/
  __init__.py        app factory
  config.py          settings from environment variables
  models.py          database tables
  public.py          public pages
  legacy_import.py   one-way import from the old site's dump
  cli.py             flask commands (import-legacy)
  templates/, static/
migrations/          Alembic migrations (Flask-Migrate)
tests/
wsgi.py              WSGI entry point
```
