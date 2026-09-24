"""Refuse UPDATE and DELETE on the audit table in the database itself.

The model already refuses, but anything that goes around the model (a raw SQL
statement, a database browser, a script) would not. These triggers make the
database refuse too. Removing them needs a schema change, which is itself a
visible, reviewable event rather than a quiet edit.
"""
from django.db import migrations

SQLITE = [
    """CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_auditevent
       BEGIN SELECT RAISE(ABORT, 'audit trail is append-only'); END;""",
    """CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_auditevent
       BEGIN SELECT RAISE(ABORT, 'audit trail is append-only'); END;""",
]
SQLITE_DROP = ["DROP TRIGGER IF EXISTS audit_no_update;", "DROP TRIGGER IF EXISTS audit_no_delete;"]

POSTGRES = [
    """CREATE OR REPLACE FUNCTION audit_refuse_change() RETURNS trigger AS $$
       BEGIN RAISE EXCEPTION 'audit trail is append-only'; END; $$ LANGUAGE plpgsql;""",
    """CREATE TRIGGER audit_no_update_delete BEFORE UPDATE OR DELETE ON audit_auditevent
       FOR EACH ROW EXECUTE FUNCTION audit_refuse_change();""",
    """CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit_auditevent
       FOR EACH STATEMENT EXECUTE FUNCTION audit_refuse_change();""",
]
POSTGRES_DROP = ["DROP TRIGGER IF EXISTS audit_no_update_delete ON audit_auditevent;",
                 "DROP TRIGGER IF EXISTS audit_no_truncate ON audit_auditevent;",
                 "DROP FUNCTION IF EXISTS audit_refuse_change();"]


def _run(statements_by_vendor):
    def apply(apps, schema_editor):
        for sql in statements_by_vendor.get(schema_editor.connection.vendor, []):
            schema_editor.execute(sql)
    return apply


class Migration(migrations.Migration):
    dependencies = [("audit", "0001_initial")]
    operations = [migrations.RunPython(
        _run({"sqlite": SQLITE, "postgresql": POSTGRES}),
        _run({"sqlite": SQLITE_DROP, "postgresql": POSTGRES_DROP}))]
