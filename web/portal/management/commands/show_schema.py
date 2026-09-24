"""Print the schema of both databases, and how many rows each table holds.

    uv run python web/manage.py show_schema
    uv run python web/manage.py show_schema --table stock_batch

The service's domain store (data/coldproof.sqlite3: readings, appliances,
stock, custody chains, forecasts) and the platform's own database
(data/platform.sqlite3: accounts, roles, audit trail) are listed separately.
Read-only: it opens the service store in SQLite's read-only mode.
"""
import os
import sqlite3
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection


def _sqlite_schema(path: Path, only: str | None):
    uri = f"file:{path.as_posix()}?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        for t in tables:
            if only and t != only:
                continue
            n = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            cols = con.execute(f'PRAGMA table_info("{t}")').fetchall()
            yield t, n, [(c[1], c[2] or "", bool(c[3]), bool(c[5])) for c in cols]
    finally:
        con.close()


class Command(BaseCommand):
    help = "Show the tables, columns and row counts of the service store and the platform database."

    def add_arguments(self, parser):
        parser.add_argument("--table", default=None, help="Show one table only.")

    def _print(self, title, rows):
        self.stdout.write(self.style.MIGRATE_HEADING(f"\n{title}"))
        for t, n, cols in rows:
            self.stdout.write(f"\n  {t}  ({n:,} rows)")
            for name, typ, notnull, pk in cols:
                flags = " ".join(f for f in ("PRIMARY KEY" if pk else "", "NOT NULL" if notnull else "") if f)
                self.stdout.write(f"    {name:<28} {typ:<14} {flags}")

    def handle(self, *args, **opts):
        store = Path(os.environ.get("COLDPROOF_DB") or (settings.DATA_DIR / "coldproof.sqlite3"))
        if store.exists():
            self._print(f"Service store: {store}", _sqlite_schema(store, opts["table"]))
        else:
            self.stdout.write(f"Service store not found at {store}. Start the service once to create it.")
        with connection.cursor() as cur:
            names = [t for t in connection.introspection.table_names(cur) if not opts["table"] or t == opts["table"]]
            rows = []
            for t in names:
                cur.execute(f'SELECT COUNT(*) FROM "{t}"')
                n = cur.fetchone()[0]
                desc = connection.introspection.get_table_description(cur, t)
                pk = connection.introspection.get_primary_key_column(cur, t)
                rows.append((t, n, [(d.name, d.type_code if isinstance(d.type_code, str) else "",
                                     not d.null_ok, d.name == pk) for d in desc]))
        self._print(f"Platform database: {settings.DATABASES['default']['NAME']}", rows)
        self.stdout.write("\nTo browse either file with a mouse, open it in DB Browser for SQLite "
                          "(sqlitebrowser.org) in read-only mode while the processes are running.")
