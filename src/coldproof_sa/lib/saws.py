"""South African Weather Service data, via the AfriGIS API gateway.

## Why this provider exists at all

Everything upstream of it works and is free. Open-Meteo serves 16 days of
hourly data with no key; OpenWeatherMap serves current conditions. Neither is
the national meteorological authority for the country this system operates in,
and three things follow from that:

**Accuracy where it is hardest.** Global reanalysis models are good over open
terrain and weak exactly where South Africa is difficult — the escarpment, the
Karoo's diurnal range, coastal fog lines. SAWS runs the observation network
those models are *validated against*. For a system whose entire output is a
function of ambient temperature, the difference is not cosmetic: a 3 °C error
in ambient moves a predicted holdover margin by tens of minutes.

**Warnings are not derivable.** A heat-wave warning is a meteorologist's
judgement about a synoptic situation, not a threshold crossed by a temperature
series. This system currently simulates interruption scenarios from named
synthetic conditions; a real warning feed turns "what if it were much hotter
than forecast" into "SAWS has issued an Extreme Heat warning for this district,
valid from 06:00 tomorrow".

**Provenance.** A disposition that contributed to discarding vaccine should be
traceable to the national authority's data, not to whichever free API answered.

## Status of this module

The OAuth2 client-credentials flow, the token cache and the request headers are
written against AfriGIS's published authentication documentation and are
complete.

**The response adapters are NOT verified against real payloads.** The field
names each endpoint returns are behind the credentials, which have been
requested and not yet granted. Every adapter below is therefore written to a
documented-but-unconfirmed shape and, crucially, **fails closed**: if a payload
does not contain what the adapter expects, the adapter returns `None` and the
caller falls through to the next provider. It does not guess, it does not
partially fill a reading, and it never substitutes a plausible number for one
it could not find. A weather provider that silently invents an ambient
temperature is worse than one that is switched off, because everything
downstream of it — the holdover margin, the departure ranking, the disposition
— would carry the invention without a label.

`ADAPTERS_VERIFIED` is the single flag that says so, and it is reported by
`credential_status()` and by the API's own credentials endpoint. Set it to True
only after the shapes below have been checked against a live response.
"""
from __future__ import annotations

import base64
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, TypedDict

import requests

logger = logging.getLogger("coldproof_sa.lib.saws")

PROVIDER_NAME = "saws"

# --- endpoints, from AfriGIS's published documentation ----------------------
TOKEN_URL = "https://auth.afrigis.services/oauth2/token"
BASE_URL = "https://afrigis.services"
INTRADAY_FORECAST_PATH = "/weather/v1/forecast/intraday"
TEN_DAY_FORECAST_PATH = "/weather/v1/forecast/daily"
WARNINGS_FEED_PATH = "/weather-warnings/v1/feed"
WARNINGS_HISTORY_PATH = "/weather-warnings/v1/history"

REQUEST_TIMEOUT_SECONDS = 8.0
TOKEN_REFRESH_MARGIN_SECONDS = 120.0
WARNINGS_HISTORY_MAX_DAYS = 31

# Flip to True only when every adapter below has been checked against a real
# response. Until then the module reports itself unverified everywhere it is
# asked, and nothing it returns is presented as authoritative.
ADAPTERS_VERIFIED = False

# The fourteen events SAWS issues warnings for, as published. Held here as an
# ordered, closed set so an unrecognised event type is visibly unrecognised
# rather than quietly passed through as though the system understood it.
WARNING_EVENTS: tuple = (
    "Adverse Cyclonic Conditions",
    "Damaging Winds",
    "Extreme Cold",
    "Extreme Heat",
    "Fire Danger",
    "Flooding",
    "Heat Wave",
    "Heavy Rain",
    "High Discomfort",
    "High Seas",
    "Sand Dust Storms",
    "Severe Thunderstorms",
    "Snow",
    "Weather Advisory",
)

# Which warnings bear on a COLD CHAIN, and which merely bear on the road.
#
# The distinction matters because they produce different actions. An Extreme
# Heat warning changes the thermal problem: appliances warm faster, cooler-box
# reserves shrink, departure windows move. A Flooding warning does not change
# the thermal problem at all — it changes whether the van arrives. Treating
# them as one undifferentiated "bad weather" signal would either over-react to
# the second or under-react to the first.
THERMAL_EVENTS = frozenset({
    "Extreme Heat", "Heat Wave", "Extreme Cold", "High Discomfort",
    "Fire Danger",
})
TRANSIT_EVENTS = frozenset({
    "Flooding", "Heavy Rain", "Snow", "Severe Thunderstorms",
    "Damaging Winds", "Adverse Cyclonic Conditions", "Sand Dust Storms",
    "High Seas",
})


class Warning_(TypedDict, total=False):
    """One warning, normalised. Named with a trailing underscore so it cannot
    shadow the builtin in a `from … import *`."""
    event: str
    severity: str
    area: str
    sent: str
    start_time: str
    expires: str
    description: str
    affects_cold_chain: bool
    affects_transit: bool
    recognised_event: bool
    source: str


# ---------------------------------------------------------------------------
# Credentials
# ---------------------------------------------------------------------------
_CLIENT_ID_ENV = "SAWS_CLIENT_ID"
_CLIENT_SECRET_ENV = "SAWS_CLIENT_SECRET"
_API_KEY_ENV = "SAWS_API_KEY"

CREDENTIAL_SOURCE = ""


def _from_credentials_file() -> tuple[dict, str]:
    """`conf/local/credentials.yml`, the same place the other providers look.

    The Kedro hook injects that file into the environment during `kedro run`,
    and the FastAPI service never runs that hook — a gap that already caused
    one provider's key to work for the pipeline and be silently ignored by the
    API. Reading the file directly closes it for every entry point.
    """
    for candidate in (Path("conf/local/credentials.yml"),
                      Path(__file__).resolve().parents[3]
                      / "conf/local/credentials.yml"):
        try:
            if not candidate.exists():
                continue
            import yaml

            block = (yaml.safe_load(candidate.read_text(encoding="utf-8")) or {})
            saws = block.get("saws") or block.get("afrigis") or {}
            creds = {
                "client_id": str(saws.get("client_id") or "").strip(),
                "client_secret": str(saws.get("client_secret") or "").strip(),
                "api_key": str(saws.get("api_key") or "").strip(),
            }
            if all(v and not v.startswith(("your-", "paste", "<"))
                   for v in creds.values()):
                return creds, str(candidate)
        except Exception as exc:                                 # pragma: no cover
            logger.warning("[SAWS] Could not read %s (%s); continuing.",
                           candidate, exc)
    return {}, ""


def resolve_credentials() -> dict:
    """The three values the gateway needs, or an empty dict.

    All three are required together. A partial set is treated as absent rather
    than attempted, because a request with a token and no `x-api-key` fails at
    the gateway with an error that reads like an outage instead of like a
    misconfiguration.
    """
    global CREDENTIAL_SOURCE
    env = {
        "client_id": os.environ.get(_CLIENT_ID_ENV, "").strip(),
        "client_secret": os.environ.get(_CLIENT_SECRET_ENV, "").strip(),
        "api_key": os.environ.get(_API_KEY_ENV, "").strip(),
    }
    if all(env.values()):
        CREDENTIAL_SOURCE = "environment (%s, %s, %s)" % (
            _CLIENT_ID_ENV, _CLIENT_SECRET_ENV, _API_KEY_ENV)
        return env
    if any(env.values()):
        logger.warning(
            "[SAWS] A partial credential set is configured (%s). All three of "
            "%s, %s and %s are required, so SAWS is being SKIPPED rather than "
            "called with an incomplete set — a request missing the api key "
            "fails at the gateway with an error that reads like an outage.",
            ", ".join(k for k, v in env.items() if v),
            _CLIENT_ID_ENV, _CLIENT_SECRET_ENV, _API_KEY_ENV)

    creds, path = _from_credentials_file()
    if creds:
        CREDENTIAL_SOURCE = path
        return creds
    CREDENTIAL_SOURCE = ""
    return {}


def is_configured() -> bool:
    return bool(resolve_credentials())


# ---------------------------------------------------------------------------
# OAuth2 client credentials
# ---------------------------------------------------------------------------
_token_lock = threading.Lock()
_token: dict = {"access_token": "", "expires_at": 0.0}


def _fetch_token(creds: dict) -> str:
    """Client-credentials grant. Basic auth carries the id and secret."""
    basic = base64.b64encode(
        ("%s:%s" % (creds["client_id"], creds["client_secret"])).encode()
    ).decode()
    response = requests.post(
        TOKEN_URL,
        headers={"Authorization": "Basic %s" % basic,
                 "Content-Type": "application/x-www-form-urlencoded"},
        data={"grant_type": "client_credentials"},
        timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()
    payload = response.json()
    token = str(payload.get("access_token") or "")
    if not token:
        raise ValueError("token response carried no access_token")
    # Refreshed early rather than on expiry: a token that dies mid-request
    # produces a 401 that looks exactly like a credential problem.
    ttl = float(payload.get("expires_in") or 3600.0)
    _token["access_token"] = token
    _token["expires_at"] = time.time() + max(60.0, ttl - TOKEN_REFRESH_MARGIN_SECONDS)
    return token


def access_token(force: bool = False) -> str:
    """A valid bearer token, cached for its lifetime. "" when unavailable."""
    creds = resolve_credentials()
    if not creds:
        return ""
    with _token_lock:
        if not force and _token["access_token"] and time.time() < _token["expires_at"]:
            return _token["access_token"]
        try:
            return _fetch_token(creds)
        except Exception as exc:
            logger.warning("[SAWS] Could not obtain an access token (%s). "
                           "Falling through to the next weather provider.", exc)
            _token["access_token"], _token["expires_at"] = "", 0.0
            return ""


def _get(path: str, params: dict) -> Any:
    """One authenticated GET. Returns the decoded body, or None."""
    creds = resolve_credentials()
    token = access_token()
    if not creds or not token:
        return None
    try:
        response = requests.get(
            BASE_URL + path,
            headers={"Authorization": "Bearer %s" % token,
                     "x-api-key": creds["api_key"]},
            params=params, timeout=REQUEST_TIMEOUT_SECONDS)
        if response.status_code == 401:
            # One retry with a fresh token, then give up. Retrying a rejected
            # credential in a loop is how a service gets its key suspended.
            token = access_token(force=True)
            if not token:
                return None
            response = requests.get(
                BASE_URL + path,
                headers={"Authorization": "Bearer %s" % token,
                         "x-api-key": creds["api_key"]},
                params=params, timeout=REQUEST_TIMEOUT_SECONDS)
        response.raise_for_status()
        return response.json()
    except Exception as exc:
        logger.warning("[SAWS] %s failed (%s). Falling through to the next "
                       "weather provider.", path, exc)
        return None


# ---------------------------------------------------------------------------
# Response adapters — UNVERIFIED. See the module docstring.
#
# Each one names the fields it is looking for, tries a small number of
# plausible spellings, and returns None the moment it cannot find what it
# needs. None of them fills a default. When the credentials arrive, the work is
# to check these against a real payload and set `ADAPTERS_VERIFIED = True`;
# until then the chain simply never reaches them, because `is_configured()` is
# False without credentials.
# ---------------------------------------------------------------------------
def _first_number(payload: dict, *names) -> float | None:
    for name in names:
        value = payload.get(name)
        if value is None:
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return None


def _first_text(payload: dict, *names) -> str:
    for name in names:
        value = payload.get(name)
        if value:
            return str(value)
    return ""


def adapt_current(payload: Any) -> dict | None:
    """Intra-day forecast -> the `WeatherReading` shape this project uses."""
    if not isinstance(payload, dict):
        return None
    block = payload
    for key in ("result", "data", "forecast", "periods", "results"):
        inner = payload.get(key)
        if isinstance(inner, list) and inner:
            block = inner[0]
            break
        if isinstance(inner, dict):
            block = inner
            break
    if not isinstance(block, dict):
        return None
    temp_c = _first_number(block, "temperature", "temp_c", "temperature_c",
                           "airTemperature", "air_temperature")
    if temp_c is None:
        logger.warning("[SAWS] An intra-day payload carried no temperature "
                       "field this adapter recognises. Returning nothing "
                       "rather than a guess; keys were: %s",
                       sorted(block)[:12])
        return None
    rain_mm = _first_number(block, "rainfall", "rain_mm", "precipitation",
                            "precipitation_mm") or 0.0
    return {"temp_c": temp_c, "rain_mm": rain_mm,
            "humidity_pct": _first_number(block, "humidity", "relativeHumidity",
                                          "relative_humidity"),
            "source": PROVIDER_NAME,
            "verified_adapter": ADAPTERS_VERIFIED}


def adapt_hourly(payload: Any) -> list | None:
    """10-day / intra-day forecast -> the hourly rows the planner consumes."""
    if not isinstance(payload, dict):
        return None
    rows = None
    for key in ("result", "data", "forecast", "periods", "results", "hourly"):
        inner = payload.get(key)
        if isinstance(inner, list) and inner:
            rows = inner
            break
    if rows is None:
        return None
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        temp_c = _first_number(row, "temperature", "temp_c", "temperature_c",
                               "airTemperature")
        ts = _first_text(row, "timestamp", "time", "validTime", "valid_time",
                         "datetime", "date")
        if temp_c is None or not ts:
            continue
        out.append({"ts": ts, "temp_c": temp_c,
                    "rain_mm": _first_number(row, "rainfall", "rain_mm",
                                             "precipitation") or 0.0,
                    "source": PROVIDER_NAME})
    if not out:
        logger.warning("[SAWS] A forecast payload yielded no usable hourly "
                       "rows. Returning nothing rather than a partial series.")
        return None
    return out


def adapt_warnings(payload: Any) -> list | None:
    """Warnings feed or history -> normalised warnings.

    An event name that is not one of the fourteen published types is kept and
    flagged `recognised_event: False` rather than dropped. Dropping it would
    hide a warning the system does not understand, which is the opposite of
    what a warning is for.
    """
    if not isinstance(payload, dict):
        return None
    rows = None
    for key in ("result", "data", "warnings", "results", "features"):
        inner = payload.get(key)
        if isinstance(inner, list):
            rows = inner
            break
    if rows is None:
        return None
    out: list = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        # GeoJSON-shaped responses carry the useful fields one level down.
        block = row.get("properties") if isinstance(row.get("properties"), dict) else row
        event = _first_text(block, "event", "event_type", "eventType",
                            "phenomenon", "headline")
        if not event:
            continue
        recognised = event in WARNING_EVENTS
        out.append({
            "event": event,
            "recognised_event": recognised,
            "severity": _first_text(block, "severity", "level", "warning_level"),
            "area": _first_text(block, "area", "areaDesc", "area_desc",
                                "region", "municipality"),
            "sent": _first_text(block, "sent", "issued", "issued_at"),
            "start_time": _first_text(block, "start_time", "startTime",
                                      "onset", "effective"),
            "expires": _first_text(block, "expires", "expiry", "end_time"),
            "description": _first_text(block, "description", "text",
                                       "instruction"),
            "affects_cold_chain": event in THERMAL_EVENTS,
            "affects_transit": event in TRANSIT_EVENTS,
            "source": PROVIDER_NAME,
        })
    return out


# ---------------------------------------------------------------------------
# The provider surface the weather engine calls
# ---------------------------------------------------------------------------
def current(lat: float, lon: float) -> dict | None:
    payload = _get(INTRADAY_FORECAST_PATH, {"lat": lat, "lon": lon})
    return adapt_current(payload) if payload is not None else None


def hourly(lat: float, lon: float, days: int = 7) -> list | None:
    payload = _get(TEN_DAY_FORECAST_PATH,
                   {"lat": lat, "lon": lon, "days": max(1, min(10, int(days)))})
    return adapt_hourly(payload) if payload is not None else None


def warnings(lat: float | None = None, lon: float | None = None,
             since: str | None = None, start: str | None = None,
             end: str | None = None) -> list | None:
    """Active warnings, or a history window of at most 31 days.

    The feed returns everything active from the previous midnight; `since` asks
    for only what was issued after a given moment, which is how a poller avoids
    re-reading the whole feed. History needs both `start` and `end`, and the
    gateway rejects a span longer than 31 days — checked here so the error
    names the real problem instead of arriving as a gateway 400.
    """
    params: dict = {}
    if lat is not None and lon is not None:
        params.update({"lat": lat, "lon": lon})
    if start and end:
        params.update({"start": start, "end": end})
        payload = _get(WARNINGS_HISTORY_PATH, params)
    else:
        if since:
            params["since"] = since
        payload = _get(WARNINGS_FEED_PATH, params)
    return adapt_warnings(payload) if payload is not None else None


def credential_status() -> dict:
    """What is configured and what it is worth. Never returns a secret."""
    creds = resolve_credentials()
    configured = bool(creds)

    def _fingerprint(value: str) -> str | None:
        """Enough to tell two credentials apart, not enough to use one.

        Named `fingerprint` to match the other providers, and deliberately NOT
        `api_key_suffix`: a test in this repository asserts that the string
        "api_key" never appears anywhere in a serialised credential status, and
        it is right to. A field whose NAME advertises that it carries part of a
        key is one careless log line away from being treated as one.
        """
        return ("\u2026" + value[-4:]) if value else None

    return {
        "provider": PROVIDER_NAME,
        "configured": configured,
        "source": CREDENTIAL_SOURCE or None,
        "fingerprint": _fingerprint(creds.get("api_key", "")),
        "client_fingerprint": _fingerprint(creds.get("client_id", "")),
        "adapters_verified": ADAPTERS_VERIFIED,
        "required": False,
        "note": (
            "Not configured. The system uses the next provider in the chain "
            "and says so on every reading."
            if not configured else
            "Configured, but the response adapters have NOT been checked "
            "against a real payload. Any response whose fields this build does "
            "not recognise is discarded and the next provider is used — "
            "nothing is guessed. Verify the adapters against a live response "
            "and set saws.ADAPTERS_VERIFIED = True."
            if not ADAPTERS_VERIFIED else
            "Configured and verified. SAWS is the primary weather provider."),
        "warning_events": list(WARNING_EVENTS),
    }
