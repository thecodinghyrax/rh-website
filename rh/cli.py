import click

from .legacy_import import import_dump


def register_cli(app):
    @app.cli.command("import-legacy")
    @click.argument("dump_path", type=click.Path(exists=True, dir_okay=False))
    @click.option(
        "--update-existing",
        is_flag=True,
        help="Overwrite already-imported rows with the dump's values (new-site fields such as tags are kept).",
    )
    def import_legacy(dump_path, update_existing):
        """Import devotionals and announcements from the old site's mysqldump."""
        result = import_dump(dump_path, update_existing=update_existing)
        for table in result.added:
            click.echo(
                f"{table}: {result.added[table]} added, "
                f"{result.updated[table]} updated, {result.skipped[table]} already present"
            )
