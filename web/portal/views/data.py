"""Data: the data models and the stored records, read-only, in the browser.

Two databases, shown side by side:

* the service store (`data/coldproof.sqlite3`): appliances, readings, stock,
  forecasts, custody chains and certificates. Opened in SQLite's read-only
  mode, so nothing on this page can change it, and the service keeps writing
  while it is open;
* the platform database: accounts, roles and the audit trail. Read through
  Django's connection with SELECT only.

Administrator only. Secrets are never shown: password hashes, authenticator
secrets and session contents are replaced with "hidden", and the session table
is not listed at all.
"""
from __future__ import annotations

import csv
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.http import Http404, StreamingHttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from audit.service import record

from ..decorators import record_personal_access

from ..decorators import area

PAGE = 50
HIDDEN_TABLES = {"django_session"}
#: Tables that hold people's personal information. Opening one is audited as an
#: access to personal information; the cold-chain tables are not personal.
PERSONAL_TABLES = {"auth_user", "auth_user_groups", "auth_user_user_permissions",
                   "accounts_profile", "accounts_privacydecision",
                   "accounts_trainingacknowledgement", "portal_actionrequest",
                   "audit_auditevent"}
SECRET_COLUMN = re.compile(r"password|secret|session_data|session_key", re.I)

#: What each table holds, in a sentence. Shown above the table.
DESCRIPTIONS = {
    "appliance": "Every fridge, freezer or cooler box registered, with its thermal model, alarm band and the products it may hold.",
    "reading": "Every temperature reading, with when it was measured, when it arrived and where it came from (hardware or simulated).",
    "stock_batch": "Each delivery of stock into an appliance: product, doses, lot, and the heat and freeze history of that batch alone.",
    "calibration": "Each time a digital twin learned its decay constant from a warming episode, with the fit quality.",
    "forecast": "Predictions written down before the outcome, and, once scored, what actually happened.",
    "event": "Registrations, decommissions, purges, product changes and other appliance life-cycle events.",
    "consignment": "Each consignment raised on Dispatch and Routing.",
    "custody_entry": "The hash-chained entries of each consignment's custody record, in order.",
    "certificate": "Sealed certificates: provisional (depot signed) or final (receiving facility countersigned).",
    "position": "Vehicle position fixes received by the service's fleet routes.",
    "weather_warning": "South African Weather Service warnings as received, with their provenance.",
    "room_sensor": "Sensors measuring the air in a room where appliances stand. Appliances link to one with room_id; a facility with exactly one uses it for every appliance.",
    "room_reading": "Each room-sensor reading: the air temperature, and whether mains power was present (1/0). The air drives every margin; the power signal times power cuts, which is how the latent reserve is measured.",
    "schema_version": "Which version of this database layout is in use.",
    "auth_user": "Platform accounts. Passwords are stored only as salted hashes and are hidden here.",
    "auth_group": "The three roles: Clinical User, Manager, Administrator.",
    "auth_user_groups": "Which role each account holds.",
    "auth_permission": "Every permission the platform knows. Roles are given theirs from portal/rbac.py.",
    "auth_group_permissions": "Which permissions each role holds.",
    "auth_user_user_permissions": "Permissions given to one account directly. Should be empty: roles carry permissions.",
    "accounts_profile": "Lockout state and the encrypted authenticator secret (hidden here) for each account.",
    "portal_actionrequest": "Action requests: what was asked or done, the monitor at that moment, the fingerprint of the request, and the Manager's signed decision.",
    "accounts_trainingacknowledgement": "Which Manager confirmed training for which tab, and when.",
    "audit_auditevent": "The audit trail. Append-only, hash-chained and signed. Read it as sentences on the Audit Trail tab.",
    "django_migrations": "Which database changes have been applied. Updated by `manage.py migrate`.",
    "django_content_type": "Django's list of data models. Internal.",
}


def _service_path() -> Path:
    return Path(os.environ.get("COLDPROOF_DB") or (settings.DATA_DIR / "coldproof.sqlite3"))


# --- the two sources ---------------------------------------------------------------------
class ServiceStore:
    key, label = "service", "Service store"

    def __init__(self):
        self.path = _service_path()

    def available(self) -> bool:
        return self.path.exists()

    def _con(self):
        return closing(sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True, timeout=5))

    def tables(self) -> list[tuple[str, int]]:
        with self._con() as con:
            names = [r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
            return [(n, con.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0]) for n in names]

    def columns(self, table: str) -> list[dict]:
        with self._con() as con:
            fks = {r[3]: f"{r[2]}.{r[4]}" for r in con.execute(f'PRAGMA foreign_key_list("{table}")')}
            return [{"name": c[1], "type": c[2] or "", "not_null": bool(c[3]), "pk": bool(c[5]),
                     "default": c[4], "fk": fks.get(c[1])}
                    for c in con.execute(f'PRAGMA table_info("{table}")')]

    def rows(self, table, cols, where, params, limit, offset):
        sql = f'SELECT {", ".join(chr(34) + c + chr(34) for c in cols)} FROM "{table}"{where} ORDER BY rowid DESC'
        with self._con() as con:
            total = con.execute(f'SELECT COUNT(*) FROM "{table}"{where}', params).fetchone()[0]
            if limit is not None:
                sql += f" LIMIT {int(limit)} OFFSET {int(offset)}"
            return total, con.execute(sql, params).fetchall()

    @property
    def where_label(self) -> str:
        return str(self.path)


class PlatformStore:
    key, label = "platform", "Platform database"

    def available(self) -> bool:
        return True

    def tables(self) -> list[tuple[str, int]]:
        with connection.cursor() as cur:
            out = []
            for n in sorted(connection.introspection.table_names(cur)):
                if n in HIDDEN_TABLES:
                    continue
                cur.execute(f'SELECT COUNT(*) FROM "{n}"')
                out.append((n, cur.fetchone()[0]))
            return out

    def columns(self, table: str) -> list[dict]:
        with connection.cursor() as cur:
            pk = connection.introspection.get_primary_key_column(cur, table)
            rels = connection.introspection.get_relations(cur, table)
            return [{"name": d.name, "type": d.type_code if isinstance(d.type_code, str) else "",
                     "not_null": not d.null_ok, "pk": d.name == pk, "default": None,
                     "fk": (f"{rels[d.name][1]}.{rels[d.name][0]}" if d.name in rels else None)}
                    for d in connection.introspection.get_table_description(cur, table)]

    def rows(self, table, cols, where, params, limit, offset):
        with connection.cursor() as cur:
            pk = connection.introspection.get_primary_key_column(cur, table)
            cur.execute(f'SELECT COUNT(*) FROM "{table}"{where}', params)
            total = cur.fetchone()[0]
            order = f' ORDER BY "{pk}" DESC' if pk else ""
            sql = f'SELECT {", ".join(chr(34) + c + chr(34) for c in cols)} FROM "{table}"{where}{order}'
            if limit is not None:
                sql += f" LIMIT {int(limit)} OFFSET {int(offset)}"
            cur.execute(sql, params)
            return total, cur.fetchall()

    @property
    def where_label(self) -> str:
        return str(settings.DATABASES["default"]["NAME"])


def _short(path: str) -> str:
    """The path as the reader needs it: relative to the project when it is
    inside it (data/coldproof.sqlite3), in full otherwise."""
    try:
        return str(Path(path).resolve().relative_to(Path(settings.ROOT).resolve()))
    except (ValueError, OSError):
        return str(path)


def _sources():
    return {"service": ServiceStore(), "platform": PlatformStore()}


def _pick(request):
    """The source and table asked for, checked against what exists: a table
    name is never taken from the request into SQL without that check."""
    sources = _sources()
    src = sources.get(request.GET.get("db", "service"))
    if src is None:
        raise Http404
    table = request.GET.get("table") or ""
    if table:
        names = {n for n, _ in src.tables()} if src.available() else set()
        if table not in names:
            raise Http404
    return sources, src, table


def _filter(request, cols):
    col, text = request.GET.get("col", ""), request.GET.get("q", "").strip()
    if col in cols and text:
        return f' WHERE CAST("{col}" AS TEXT) LIKE %s', [f"%{text}%"], col, text
    return "", [], col if col in cols else "", text


def _cell(name, value):
    if value is not None and SECRET_COLUMN.search(name):
        return "hidden", True
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>", True
    return value, False


@area("data")
@require_GET
def data(request):
    sources, src, table = _pick(request)
    ctx = {"sources": [], "db": src.key, "table": table}
    for s in sources.values():
        try:
            ctx["sources"].append({"key": s.key, "label": s.label, "where": _short(s.where_label),
                                   "where_full": s.where_label, "available": s.available(),
                                   "tables": s.tables() if s.available() else []})
        except Exception as exc:  # noqa: BLE001 - a locked or missing file is reported, not raised
            ctx["sources"].append({"key": s.key, "label": s.label, "where": _short(s.where_label),
                                   "where_full": s.where_label, "available": False, "error": str(exc), "tables": []})
    if table:
        columns = src.columns(table)
        names = [c["name"] for c in columns]
        where, params, col, text = _filter(request, names)
        if src.key == "service":
            where = where.replace("%s", "?")
        try:
            page = max(1, min(int(request.GET.get("page", "1")[:9]), 10**6))
        except ValueError:
            page = 1
        total, rows = src.rows(table, names, where, params, PAGE, (page - 1) * PAGE)
        if rows == [] and total and page > 1:
            page = max(1, -(-total // PAGE))
            total, rows = src.rows(table, names, where, params, PAGE, (page - 1) * PAGE)
        if table in PERSONAL_TABLES:
            record_personal_access(request, "data", f"the {table} table",
                                   target_id=f"{src.key}:{table}",
                                   detail={"filter": f"{col} contains {text}" if col and text else ""},
                                   fingerprint=f"{col}|{text}")
        cells = [[_cell(n, v) for n, v in zip(names, r)] for r in rows]
        ctx.update({"columns": columns, "rows": cells, "total": total, "page": page,
                    "pages": max(1, -(-total // PAGE)), "col": col, "q": text,
                    "first": (page - 1) * PAGE + 1 if total else 0,
                    "last": min(page * PAGE, total),
                    "description": DESCRIPTIONS.get(table, "")})
    return render(request, "portal/data.html", ctx)


def _csv_cell(value):
    from ..csvsafe import csv_safe
    return csv_safe(value)


@area("data")
@require_GET
def data_csv(request):
    _sources_, src, table = _pick(request)
    if not table:
        raise Http404
    names = [c["name"] for c in src.columns(table)]
    where, params, col, text = _filter(request, names)
    if src.key == "service":
        where = where.replace("%s", "?")
    _total, rows = src.rows(table, names, where, params, 100_000, 0)
    record("export", request=request, target_type="data_table", target_id=f"{src.key}:{table}",
           detail={"rows": len(rows), "filter": f"{col} contains {text}" if col and text else ""})

    class _Echo:
        def write(self, value):
            return value

    writer = csv.writer(_Echo())

    def gen():
        yield writer.writerow(names)
        for r in rows:
            yield writer.writerow([_csv_cell(_cell(n, v)[0]) for n, v in zip(names, r)])

    stamp = timezone.now().strftime("%Y%m%dT%H%M%SZ")
    resp = StreamingHttpResponse(gen(), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="coldproof-{src.key}-{table}-{stamp}.csv"'
    return resp
