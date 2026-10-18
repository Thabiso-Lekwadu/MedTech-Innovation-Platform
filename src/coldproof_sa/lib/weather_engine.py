"""Ambient weather, adapted from EcoTransit's `weather_engine.py`.

The original module was well built and is carried over almost unchanged: a
three-tier provider chain (OpenWeatherMap → Open-Meteo → hard baseline) that can
never take down routing, with a 5-minute cache and a `.env` loader that keeps the
key out of logs and out of every response.

Three changes:

**1. No key ships in this repository.** The original `files/.env.example`
contained what appears to be a live OpenWeatherMap key, in a file whose own
comment says only the example is committed. `.env.example` here contains a
placeholder. If that key was real, rotate it, anything committed to a repository
must be treated as disclosed.

**2. The thresholds are vaccine thresholds.** "Extreme heat" at 38 degC was a
reefer-condenser-strain threshold for frozen fish. A 2-8 degC vaccine fridge is
under meaningful stress far earlier, and, the asymmetry the fish model had no
concept of, a cold night is its own hazard, because an ambient near or below
freezing can freeze stock in a poorly placed cooler box or an unheated store.

**3. It reports cold as well as heat.** `cold_chain_note()` says what the ambient
means for stock, in both directions.
"""
from __future__ import annotations

import logging
import math
import os
import re
import threading
import time
from pathlib import Path
from typing import TypedDict

import requests

from datetime import datetime, timezone

from . import saws

logger = logging.getLogger("coldproof_sa.lib.weather")

# A failed request's exception text carries the full URL, and OpenWeatherMap
# takes its key as the `appid` query parameter. Logged as it was, every network
# failure wrote the key to the service log in clear (found in the 18 September
# 2026 audit). Every record from the weather loggers, and every probe message
# returned by the API, now passes through `redact` first.
_SECRET_PATTERNS = (
    (re.compile(r"(appid=)[^&\s'\")]+", re.IGNORECASE), r"\1<redacted>"),
    (re.compile(r"(api[_-]?key=)[^&\s'\")]+", re.IGNORECASE), r"\1<redacted>"),
    (re.compile(r"(x-api-key['\"]?\s*[:=]\s*['\"]?)[^'\",\s}]+", re.IGNORECASE),
     r"\1<redacted>"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+"), r"\1<redacted>"),
)


def redact(text) -> str:
    """Remove anything that looks like a credential from a message."""
    out = str(text)
    for pattern, replacement in _SECRET_PATTERNS:
        out = pattern.sub(replacement, out)
    return out


class _RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:                                        # pragma: no cover
            return True
        cleaned = redact(message)
        if cleaned != message:
            record.msg, record.args = cleaned, ()
        return True


for _name in ("coldproof_sa.lib.weather", "coldproof_sa.lib.saws"):
    logging.getLogger(_name).addFilter(_RedactingFilter())

_OWM_KEY_ENV_NAMES = ("OPENWEATHERMAP_API_KEY", "OWM_API_KEY", "API_KEY")


# ---------------------------------------------------------------------------
# .env loading (carried over; never logs a value)
# ---------------------------------------------------------------------------
def _parse_dotenv_line(line: str) -> tuple[str, str] | None:
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    if stripped.lower().startswith("export "):
        stripped = stripped[len("export "):]
    if "=" not in stripped:
        return None
    key, _, value = stripped.partition("=")
    key, value = key.strip(), value.strip()
    if value and value[0] not in ("'", '"') and " #" in value:
        value = value.split(" #", 1)[0].strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1]
    return (key, value) if key else None


def load_dotenv(dotenv_path: str | Path | None = None) -> bool:
    """Load `.env` without overriding the real environment. Never raises.

    COLDPROOF_NO_DOTENV=1 turns it off. The test suite sets it, so a
    workstation's real `.env` (service token, signing key) cannot leak into
    tests that expect the defaults.
    """
    if dotenv_path is None and os.environ.get("COLDPROOF_NO_DOTENV") == "1":
        return False
    candidates: list[Path] = []
    if dotenv_path is not None:
        candidates.append(Path(dotenv_path))
    else:
        # This file is <root>/src/coldproof_sa/lib/weather_engine.py, so the
        # project root is parents[3]; parents[2] is `src/`. It was [2], the
        # idiom copied from cli.py, which sits one directory shallower, so the
        # package-relative candidate pointed at a `src/.env` that never exists
        # and only the cwd fallback below ever found the file. That made `.env`
        # work from the project root and silently do nothing from anywhere
        # else, which is the worst of the three possible behaviours.
        candidates.append(Path(__file__).resolve().parents[3] / ".env")
        try:
            candidates.append(Path.cwd() / ".env")
        except Exception:
            pass

    loaded = False
    seen: set[str] = set()
    for path in candidates:
        try:
            resolved = str(path.resolve())
            if resolved in seen or not path.exists():
                continue
            seen.add(resolved)
            for raw in path.read_text(encoding="utf-8").splitlines():
                parsed = _parse_dotenv_line(raw)
                # A blank value means "not set". Copying .env.example leaves
                # lines like `COLDPROOF_SIGNING_KEY=`; the first value seen
                # wins, so a blank one used to shadow a real key added lower
                # down, and the demo key stayed in use without a word.
                if parsed and parsed[1] != "":
                    os.environ.setdefault(parsed[0], parsed[1])
            logger.info("[WEATHER] Loaded environment from %s (values not logged).", path.name)
            loaded = True
        except Exception as exc:
            logger.warning("[WEATHER] Could not read %s (%s); continuing.", path, exc)
    return loaded


_PLACEHOLDER_PREFIXES = ("your-", "paste", "replace", "xxx", "<", "changeme")

#: Variable names that mean "this is an OpenWeatherMap key" unambiguously.
#: `API_KEY` is deliberately NOT one of them, see `_looks_like_owm_key`.
_UNAMBIGUOUS_KEY_NAMES = frozenset({"OPENWEATHERMAP_API_KEY", "OWM_API_KEY"})

#: An OpenWeatherMap key is 32 hexadecimal characters.
_OWM_KEY_PATTERN = re.compile(r"^[0-9a-fA-F]{32}$")


def _is_placeholder(value: str) -> bool:
    return (not value) or value.lower().startswith(_PLACEHOLDER_PREFIXES)


def _looks_like_owm_key(value: str) -> bool:
    """Shape check, used only for the generic `API_KEY` variable.

    `API_KEY` is accepted for compatibility with the predecessor project, but it
    is a name half the world uses. Taking whatever sits in it as an
    OpenWeatherMap key has two costs, and both were live:

      * `ACTIVE_PROVIDER` flips to "openweathermap" and the system reports
        station-blended readings, while every request 401s and the data
        silently comes from Open-Meteo instead. The provenance is then wrong in
        a system whose entire argument is that provenance is enforced.
      * An unrelated secret (an LLM or maps key) gets sent to
        api.openweathermap.org on every lookup.

    A 32-hex-character string is an OpenWeatherMap key; `sk-...`, `AIza...` and
    friends are not. Requiring the shape for the generic name only keeps the
    compatibility path without guessing.
    """
    return bool(_OWM_KEY_PATTERN.match(value))


def _key_from_credentials_file() -> tuple[str, str]:
    """`conf/local/credentials.yml`, the Kedro-shaped place to put a key.

    This exists because of a real gap: the Kedro hook injects that file's key
    into the environment during `kedro run`, but the FastAPI service never runs
    that hook. A key placed there therefore worked for the pipeline and was
    silently ignored by the API, which then fell back to Open-Meteo without
    anyone being told. Reading the file here closes it for every entry point.
    """
    for candidate in (Path("conf/local/credentials.yml"),
                      Path(__file__).resolve().parents[3] / "conf/local/credentials.yml"):
        try:
            if not candidate.exists():
                continue
            import yaml

            block = (yaml.safe_load(candidate.read_text(encoding="utf-8")) or {})
            value = str(((block.get("openweathermap") or {}).get("api_key")) or "").strip()
            if value and not _is_placeholder(value):
                return value, str(candidate)
        except Exception as exc:                                 # pragma: no cover
            logger.warning("[WEATHER] Could not read %s (%s); continuing.",
                           candidate, exc)
    return "", ""


# Where the active key came from, for the credential-status report. The VALUE is
# never stored anywhere it could be logged or serialised.
KEY_SOURCE = ""


def resolve_owm_api_key() -> str:
    global KEY_SOURCE
    for name in _OWM_KEY_ENV_NAMES:
        value = os.environ.get(name, "").strip()
        # Reject the shipped placeholder so a forgotten .env.example copy does not
        # send a meaningless key on every request.
        if _is_placeholder(value):
            continue
        if name not in _UNAMBIGUOUS_KEY_NAMES and not _looks_like_owm_key(value):
            logger.warning(
                "[WEATHER] %s is set but does not look like an OpenWeatherMap "
                "key (they are 32 hex characters), so it is being IGNORED "
                "rather than sent to api.openweathermap.org. If it really is "
                "one, put it in OPENWEATHERMAP_API_KEY. Using the keyless "
                "Open-Meteo provider.", name)
            continue
        KEY_SOURCE = f"environment ({name})"
        return value

    value, path = _key_from_credentials_file()
    if value:
        KEY_SOURCE = path
        return value

    KEY_SOURCE = ""
    return ""


# Where the live provider checks look. Durban until a deployment says
# otherwise: the service passes its reference place in.
PROBE_POINT = {"lat": -29.8587, "lon": 31.0218, "label": "Durban"}


def credential_status(probe: bool = False, probe_point: dict | None = None) -> dict:
    """What is configured, where it came from, and, optionally, whether it
    actually works. The key itself is never returned, logged or echoed; only its
    length and last four characters, which is enough to tell two keys apart and
    not enough to use one.
    """
    key = OPENWEATHERMAP_API_KEY
    status = {
        "openweathermap": {
            "configured": bool(key),
            "source": KEY_SOURCE or None,
            "fingerprint": (f"…{key[-4:]} ({len(key)} chars)" if key else None),
            "required": False,
            "note": ("Optional. Without it the system uses Open-Meteo, which "
                     "needs no key and works normally, the weather layer is "
                     "not a single point of failure."),
        },
        "active_provider": ACTIVE_PROVIDER,
        "saws": saws.credential_status(),
        "forecast_chain": {
            "saws_days": SAWS_FORECAST_MAX_DAYS,
            "openweathermap_days": OWM_FORECAST_MAX_DAYS,
            "open_meteo_days": FORECAST_MAX_DAYS,
            "note": ("A forecast is served by the first provider in the chain "
                     "that covers the requested horizon. OpenWeatherMap's "
                     "3-hourly points are interpolated to hourly and every "
                     "filled hour is labelled `openweathermap (interpolated)`; "
                     "a horizon beyond what it serves falls through to "
                     "Open-Meteo rather than being truncated."),
        },
        "open_meteo": {"configured": True, "required": False,
                       "note": "Keyless by design. Always available as the fallback."},
    }

    if probe:
        point = probe_point or PROBE_POINT
        status["openweathermap"]["live_check"] = _probe_openweathermap(point)
        status["open_meteo"]["live_check"] = _probe_open_meteo(point)
        if saws.is_configured() and "warnings" in saws.products():
            status["saws"]["live_check"] = saws.probe_warnings()
    return status


def _probe_openweathermap(point: dict | None = None) -> dict:
    """One real call against a known coordinate. Reports the ACTUAL outcome."""
    if not OPENWEATHERMAP_API_KEY:
        return {"ok": None, "detail": "No key configured, so nothing to check."}
    try:
        resp = requests.get(OPENWEATHERMAP_BASE_URL,
                            params={"lat": (point or PROBE_POINT)["lat"],
                                    "lon": (point or PROBE_POINT)["lon"],
                                    "appid": OPENWEATHERMAP_API_KEY, "units": "metric"},
                            timeout=10)
        if resp.status_code == 401:
            return {"ok": False, "status": 401,
                    "detail": "OpenWeatherMap rejected the key (401). It is wrong, "
                              "revoked, or not yet active, a new key can take up "
                              "to a couple of hours to become valid."}
        if resp.status_code == 429:
            return {"ok": False, "status": 429,
                    "detail": "Rate limited (429). The key is valid but over its "
                              "call allowance."}
        resp.raise_for_status()
        temp = resp.json().get("main", {}).get("temp")
        return {"ok": True, "status": resp.status_code,
                "detail": f"Key works. {(point or PROBE_POINT)['label']} "
                          f"currently {temp} degC."}
    except requests.RequestException as exc:
        return {"ok": False,
                "detail": redact(f"Could not reach OpenWeatherMap: {exc}")}


def _probe_open_meteo(point: dict | None = None) -> dict:
    point = point or PROBE_POINT
    try:
        reading = _fetch_open_meteo(point["lat"], point["lon"])
        if reading is None:
            return {"ok": False, "detail": "Open-Meteo returned nothing usable."}
        return {"ok": True, "detail": f"Keyless provider works. {point['label']} "
                                      f"currently {reading['temp_c']} degC."}
    except Exception as exc:                                     # pragma: no cover
        return {"ok": False, "detail": f"Could not reach Open-Meteo: {exc}"}


load_dotenv()
OPENWEATHERMAP_API_KEY = resolve_owm_api_key()
WEATHER_KEY_CONFIGURED = bool(OPENWEATHERMAP_API_KEY)
#: The provider we INTEND to use, decided on key presence alone. Not evidence
#: that it works, see `served_provider()` for what actually answered.
def _active_provider() -> str:
    """The provider this build would TRY first, not a claim about what served.

    `LAST_SERVED_SOURCE` is the one that answered, and the two differ whenever
    a configured provider is unreachable or its credentials have expired.
    Reporting the intended provider as though it had served is the one thing
    this project cannot do, so both are exposed and the difference is visible.
    """
    if saws.forecast_enabled():
        return saws.PROVIDER_NAME
    return "openweathermap" if WEATHER_KEY_CONFIGURED else "open-meteo"


ACTIVE_PROVIDER = _active_provider()

#: The provider that actually served the most recent reading. Empty until the
#: first lookup. Set by `get_current_weather`.
LAST_SERVED_SOURCE = ""

if WEATHER_KEY_CONFIGURED:
    logger.info("[WEATHER] OpenWeatherMap key detected; station-blended readings (key not logged).")
else:
    logger.info("[WEATHER] No OpenWeatherMap key; using the keyless Open-Meteo provider.")


# ---------------------------------------------------------------------------
SAWS_FORECAST_MAX_DAYS = 10
OPEN_METEO_BASE_URL = "https://api.open-meteo.com/v1/forecast"
OPENWEATHERMAP_BASE_URL = "https://api.openweathermap.org/data/2.5/weather"
REQUEST_TIMEOUT_SECONDS = 5.0
CACHE_TTL_SECONDS = 300.0

FALLBACK_TEMP_C = 25.0
FALLBACK_RAIN_MM = 0.0

# --- Vaccine cold-chain thresholds -----------------------------------------
# An appliance that loses power at 35 degC has minutes; at 15 degC it has hours.
EXTREME_HEAT_THRESHOLD_C = 35.0     # was 38.0 (reefer condenser strain)
ELEVATED_HEAT_THRESHOLD_C = 28.0
# The direction the fish model had no concept of. Below this, stock in a cooler
# box with conditioned ice packs, or in an unheated store, can freeze, and
# freezing destroys adjuvanted vaccines irreversibly.
FREEZE_RISK_THRESHOLD_C = 4.0
HEAVY_RAIN_THRESHOLD_MM = 5.0

_cache: dict[tuple[float, float], tuple[float, "WeatherReading"]] = {}
_cache_lock = threading.Lock()


class WeatherReading(TypedDict):
    temp_c: float
    rain_mm: float
    alert: str
    source: str


def _classify_alert(temp_c: float, rain_mm: float) -> str:
    if temp_c >= EXTREME_HEAT_THRESHOLD_C:
        return "Extreme Heat"
    if temp_c <= FREEZE_RISK_THRESHOLD_C:
        return "Freeze Risk"
    if temp_c >= ELEVATED_HEAT_THRESHOLD_C:
        return "Elevated Heat"
    if rain_mm >= HEAVY_RAIN_THRESHOLD_MM:
        return "Heavy Rain / Access Risk"
    return "Normal"


def cold_chain_note(ambient_c: float, target_max_c: float = 8.0) -> str:
    """What this ambient means for stock, in plain words, in both directions."""
    if ambient_c <= FREEZE_RISK_THRESHOLD_C:
        return ("Freeze risk. Stock in cooler boxes or unheated stores can drop below "
                "0 degC overnight. Adjuvanted vaccines are destroyed irreversibly by "
                "freezing and a vaccine vial monitor will not show it.")
    if ambient_c >= EXTREME_HEAT_THRESHOLD_C:
        return ("Extreme heat. An appliance that loses cooling now has minutes, not "
                "hours, of usable margin. Stage backup cooling before any scheduled "
                "interruption.")
    if ambient_c >= ELEVATED_HEAT_THRESHOLD_C:
        return ("Elevated heat. Time-to-breach on a power interruption is materially "
                "shortened; check margins on any appliance with a high decay constant.")
    if ambient_c <= target_max_c:
        return ("Ambient is at or below the upper storage limit, a passive box holds "
                "specification without active cooling.")
    return "Normal operating conditions for 2-8 degC storage."


def _fallback_reading() -> WeatherReading:
    return {"temp_c": FALLBACK_TEMP_C, "rain_mm": FALLBACK_RAIN_MM,
            "alert": _classify_alert(FALLBACK_TEMP_C, FALLBACK_RAIN_MM),
            "source": "fallback"}


def _fetch_openweathermap(lat: float, lon: float) -> WeatherReading | None:
    try:
        resp = requests.get(
            OPENWEATHERMAP_BASE_URL,
            params={"lat": lat, "lon": lon, "appid": OPENWEATHERMAP_API_KEY,
                    "units": "metric"},
            timeout=REQUEST_TIMEOUT_SECONDS)
        resp.raise_for_status()
        payload = resp.json()
        temp_c = float(payload["main"]["temp"])
        rain_block = payload.get("rain") or {}
        rain_mm = float(rain_block.get("1h", rain_block.get("3h", 0.0)) or 0.0)
        return {"temp_c": temp_c, "rain_mm": rain_mm,
                "alert": _classify_alert(temp_c, rain_mm), "source": "openweathermap"}
    except Exception as exc:
        logger.warning("[WEATHER] OpenWeatherMap failed for (%.4f, %.4f): %s. "
                       "Falling back to Open-Meteo.", lat, lon, exc)
        return None


def _fetch_open_meteo(lat: float, lon: float) -> WeatherReading | None:
    try:
        resp = requests.get(
            OPEN_METEO_BASE_URL,
            params={"latitude": lat, "longitude": lon,
                    "current": "temperature_2m,rain", "timezone": "auto"},
            timeout=REQUEST_TIMEOUT_SECONDS)
        resp.raise_for_status()
        current = resp.json()["current"]
        temp_c = float(current["temperature_2m"])
        rain_mm = float(current.get("rain", 0.0) or 0.0)
        return {"temp_c": temp_c, "rain_mm": rain_mm,
                "alert": _classify_alert(temp_c, rain_mm), "source": "open-meteo"}
    except Exception as exc:
        logger.warning("[WEATHER] Open-Meteo failed for (%.4f, %.4f): %s. "
                       "Using the fallback baseline.", lat, lon, exc)
        return None


def get_current_weather(lat: float, lon: float) -> WeatherReading:
    """Live ambient for a coordinate. Never raises."""
    key = (round(lat, 2), round(lon, 2))
    now = time.monotonic()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and now - cached[0] < CACHE_TTL_SECONDS:
            return cached[1]

    # The chain, in order of what the number is worth.
    #
    # SAWS first, because it is the national meteorological authority for the
    # country this system operates in: it runs the observation network the
    # global models are validated against, and it is strongest exactly where
    # South Africa is hardest to model, the escarpment, the Karoo's diurnal
    # range, coastal fog. For a system whose whole output is a function of
    # ambient, a 3 degC error moves a predicted holdover margin by tens of
    # minutes.
    #
    # Each provider returns None rather than a guess when it cannot answer, so
    # a fall-through is a real fall-through. The synthetic fallback is last and
    # labels itself, because a made-up ambient that reads like a measurement is
    # worse than no ambient at all.
    reading: WeatherReading | None = None
    if saws.forecast_enabled():
        reading = saws.current(lat, lon)
    if reading is None and OPENWEATHERMAP_API_KEY:
        reading = _fetch_openweathermap(lat, lon)
    if reading is None:
        reading = _fetch_open_meteo(lat, lon)
    if reading is None:
        reading = _fallback_reading()

    # Record what ACTUALLY served this reading. `ACTIVE_PROVIDER` is decided at
    # import time on whether a key is present, so it claims "openweathermap"
    # for a key that is expired, unactivated or simply the wrong key, while
    # the data quietly comes from Open-Meteo, or from the synthetic fallback.
    # Reporting a provider nobody answered from is the one thing this project
    # cannot do.
    global LAST_SERVED_SOURCE
    LAST_SERVED_SOURCE = reading.get("source", "unknown")

    with _cache_lock:
        _cache[key] = (now, reading)
    return reading


def served_provider() -> str:
    """What last answered a weather request, or "" before the first one.

    Prefer this over `ACTIVE_PROVIDER` anywhere the answer is shown to a user
    or written into a report: `ACTIVE_PROVIDER` is the CONFIGURED intent, this
    is the observed outcome, and they disagree exactly when it matters.
    """
    return LAST_SERVED_SOURCE


def get_weather_profile(coordinates) -> list[WeatherReading]:
    """Sample weather at each (lon, lat). One failure never affects the others."""
    return [get_current_weather(lat, lon) for lon, lat in coordinates]


# ---------------------------------------------------------------------------
# Multi-day forecasting, for planning a trip that has not happened yet
#
# Everything above answers "what is the ambient NOW". That is the right question
# for a fridge being watched and the wrong one for a consignment leaving on
# Thursday. Choosing a departure day and hour is the cheapest intervention in
# the whole system, route choice moves peak cargo temperature by a fraction of
# a degree, departure timing moves it by several, and it can only be made
# against a forecast.
#
# Provider choice is by HORIZON, not by preference.
#
# This path used to skip OpenWeatherMap entirely, on the reasoning that
# Open-Meteo serves 16 days of hourly data with no key while OpenWeatherMap's
# free tier stops at 5 days / 3-hourly, and that a planner silently degrading
# to 5 days because of which key happened to be set would be worse than a
# consistent one. The second half of that is right. The first half threw away
# a configured, paid-for provider on every request it could have served.
#
# So: within 5 days the configured OpenWeatherMap key is used and its 3-hourly
# points are interpolated to the hourly resolution the planner ranks on, with
# every filled hour LABELLED as interpolated. Beyond 5 days the request falls
# through to Open-Meteo rather than being truncated, and the log says why. The
# horizon is never silently shortened, which was the real concern, and it is
# addressed by falling through rather than by refusing to use the key.
#
# When the network is unreachable the result is a CLIMATOLOGY fallback, a
# diurnal curve, not a forecast, and it is labelled `climatology` in every row
# so nothing downstream can mistake it for observed data.
# ---------------------------------------------------------------------------
FORECAST_MAX_DAYS = 16
FORECAST_CACHE_TTL_SECONDS = 1800.0
_forecast_cache: dict[tuple[float, float, int], tuple[float, list]] = {}
_forecast_lock = threading.Lock()


class HourlyForecast(TypedDict):
    ts: str
    temp_c: float
    rain_mm: float
    source: str


def _climatology_hourly(lat: float, lon: float, days: int,
                        start: "datetime | None" = None) -> list:
    """A diurnal curve for when no forecast can be fetched.

    NOT a forecast, and never labelled as one. A sinusoid peaking mid-afternoon,
    with an amplitude and mean that vary with latitude so the Northern Cape is
    hotter and swingier than the coast. It exists so that a planning screen
    still demonstrates the MECHANISM offline; every row carries
    `source="climatology"` and the caller is expected to say so.
    """
    from datetime import datetime, timedelta, timezone as _tz

    start = start or datetime.now(_tz.utc).replace(minute=0, second=0,
                                                   microsecond=0)
    # Interior and north-west South Africa run hotter and swing harder than the
    # coast. Crude, and honest about being crude.
    inland = max(0.0, min(1.0, (26.0 - abs(lon - 24.0) * 1.2) / 26.0))
    mean_c = 19.0 + 5.0 * inland + 0.25 * (lat + 29.0)
    swing_c = 5.5 + 5.0 * inland
    rows: list = []
    for hour in range(int(days * 24)):
        when = start + timedelta(hours=hour)
        # Peak at 14:00 local-ish, trough at 02:00.
        phase = (when.hour - 14.0) / 24.0 * 2.0 * math.pi
        rows.append({"ts": when.isoformat(),
                     "temp_c": round(mean_c + swing_c * math.cos(phase), 2),
                     "rain_mm": 0.0, "source": "climatology"})
    return rows


OPENWEATHERMAP_FORECAST_URL = "https://api.openweathermap.org/data/2.5/forecast"
# What the free tier actually serves: 5 days at 3-hourly steps, 40 entries.
OWM_FORECAST_MAX_DAYS = 5
OWM_FORECAST_STEP_HOURS = 3


def _fetch_openweathermap_hourly(lat: float, lon: float, days: int) -> list | None:
    """OpenWeatherMap's 5-day / 3-hourly forecast, interpolated to hourly.

    ## Why interpolate at all, and why say so

    The planner ranks departure SLOTS, and its finest slot is one hour. Handing
    it 3-hourly points would make two of every three candidate departure hours
    invisible, the planner would still produce a ranking, and the ranking would
    silently be over a third of the times an operator can actually leave.

    So the gaps are filled by linear interpolation between real observations,
    and every interpolated row is marked `openweathermap (interpolated)` rather
    than being passed off as an observation. A reading between two forecast
    points is a reasonable estimate of a smooth diurnal curve and is not a
    forecast for that hour, and the difference belongs in the data rather than
    in a comment.

    Rain is NOT interpolated. Precipitation is not smooth, a 3-hourly figure
    of 4 mm says four millimetres fell in that window, not that 1.3 mm falls
    each hour, so each hour carries its enclosing window's figure and nothing
    is invented between them.
    """
    if not OPENWEATHERMAP_API_KEY:
        return None
    try:
        resp = requests.get(
            OPENWEATHERMAP_FORECAST_URL,
            params={"lat": lat, "lon": lon, "appid": OPENWEATHERMAP_API_KEY,
                    "units": "metric"},
            timeout=REQUEST_TIMEOUT_SECONDS * 2)
        if resp.status_code in (401, 403):
            logger.warning(
                "[WEATHER] OpenWeatherMap rejected the configured key for the "
                "forecast endpoint (HTTP %d). Falling through to Open-Meteo. "
                "A brand-new key can take up to a couple of hours to activate; "
                "if this persists the key is wrong, revoked, or over quota.",
                resp.status_code)
            return None
        resp.raise_for_status()
        entries = resp.json().get("list") or []
    except Exception as exc:
        logger.warning("[WEATHER] OpenWeatherMap hourly forecast failed for "
                       "(%.4f, %.4f): %s. Falling through to Open-Meteo.",
                       lat, lon, exc)
        return None

    points = []
    for entry in entries:
        try:
            epoch = float(entry["dt"])
            temp = float(entry["main"]["temp"])
        except (KeyError, TypeError, ValueError):
            continue
        rain = 0.0
        block = entry.get("rain") or {}
        if isinstance(block, dict):
            rain = float(block.get("3h") or block.get("1h") or 0.0)
        points.append((epoch, temp, rain))
    if len(points) < 2:
        logger.warning("[WEATHER] OpenWeatherMap returned %d usable forecast "
                       "point(s), not enough to build an hourly series. "
                       "Falling through to Open-Meteo.", len(points))
        return None

    points.sort(key=lambda p: p[0])
    horizon = points[0][0] + min(int(days), OWM_FORECAST_MAX_DAYS) * 86400.0
    rows: list = []
    for index in range(len(points) - 1):
        t0, temp0, rain0 = points[index]
        t1, temp1, _ = points[index + 1]
        span = t1 - t0
        if span <= 0:
            continue
        steps = max(1, int(round(span / 3600.0)))
        for step in range(steps):
            stamp = t0 + step * 3600.0
            if stamp > horizon:
                break
            fraction = (stamp - t0) / span
            rows.append({
                "ts": datetime.fromtimestamp(stamp, tz=timezone.utc).isoformat(),
                "temp_c": temp0 + (temp1 - temp0) * fraction,
                # The enclosing window's total, repeated, not divided up.
                # Precipitation is not a smooth quantity.
                "rain_mm": rain0,
                "source": ("openweathermap" if step == 0
                           else "openweathermap (interpolated)"),
            })
    last_epoch, last_temp, last_rain = points[-1]
    if last_epoch <= horizon:
        rows.append({
            "ts": datetime.fromtimestamp(last_epoch, tz=timezone.utc).isoformat(),
            "temp_c": last_temp, "rain_mm": last_rain,
            "source": "openweathermap"})
    return rows or None


def _fetch_open_meteo_hourly(lat: float, lon: float, days: int) -> list | None:
    try:
        resp = requests.get(
            OPEN_METEO_BASE_URL,
            params={"latitude": lat, "longitude": lon,
                    "hourly": "temperature_2m,precipitation",
                    "forecast_days": min(int(days), FORECAST_MAX_DAYS),
                    "timezone": "UTC"},
            timeout=REQUEST_TIMEOUT_SECONDS * 2)
        resp.raise_for_status()
        hourly = resp.json()["hourly"]
        times = hourly["time"]
        temps = hourly["temperature_2m"]
        rains = hourly.get("precipitation") or [0.0] * len(times)
        rows = []
        for when, temp, rain in zip(times, temps, rains):
            if temp is None:
                continue
            # Open-Meteo returns naive UTC strings when timezone=UTC.
            stamp = when if when.endswith("Z") or "+" in when else when + "+00:00"
            rows.append({"ts": stamp, "temp_c": float(temp),
                         "rain_mm": float(rain or 0.0), "source": "open-meteo"})
        return rows or None
    except Exception as exc:
        logger.warning("[WEATHER] Hourly forecast failed for (%.4f, %.4f): %s. "
                       "Falling back to a climatology curve, which is NOT a "
                       "forecast and is labelled as such.", lat, lon, exc)
        return None


def get_hourly_forecast(lat: float, lon: float, days: int = 7) -> list:
    """Hourly ambient for the next `days`. Never raises, never returns empty.

    Each row is `{ts, temp_c, rain_mm, source}` and the source is the honest
    one: `open-meteo` for a real forecast, `climatology` for the offline curve.
    Callers must surface it, a planning decision made against a sinusoid should
    not look like one made against a forecast.
    """
    days = max(1, min(int(days), FORECAST_MAX_DAYS))
    key = (round(lat, 2), round(lon, 2), days)
    now = time.monotonic()
    with _forecast_lock:
        cached = _forecast_cache.get(key)
        if cached and now - cached[0] < FORECAST_CACHE_TTL_SECONDS:
            return cached[1]

    # The chain, and the one rule that governs it: **a provider is used where
    # it can actually answer, and a horizon is never silently shortened.**
    #
    # Each provider serves a different window. SAWS publishes 10 days,
    # OpenWeatherMap's free tier 5 (at 3-hourly steps, interpolated to hourly
    # here), Open-Meteo 16. Asking for 10 days and getting 5 back without being
    # told would be the worst outcome available: the departure ranking would
    # still render, over a window a third of the size, looking exactly like a
    # complete one. So a request that outruns the preferred provider falls
    # through to one that covers it, and says which in the log and in the row.
    rows = None
    if saws.forecast_enabled() and days <= SAWS_FORECAST_MAX_DAYS:
        rows = saws.hourly(lat, lon, days)
    if rows is None and OPENWEATHERMAP_API_KEY and days <= OWM_FORECAST_MAX_DAYS:
        rows = _fetch_openweathermap_hourly(lat, lon, days)
    if rows is None and days > OWM_FORECAST_MAX_DAYS and OPENWEATHERMAP_API_KEY:
        logger.info("[WEATHER] A %d-day horizon exceeds the %d days the "
                    "configured OpenWeatherMap tier serves, so Open-Meteo is "
                    "used for this request rather than truncating the window.",
                    days, OWM_FORECAST_MAX_DAYS)
    if rows is None:
        rows = _fetch_open_meteo_hourly(lat, lon, days)
    if rows is None:
        rows = _climatology_hourly(lat, lon, days)

    with _forecast_lock:
        _forecast_cache[key] = (now, rows)
    return rows


def forecast_summary(rows: list) -> dict:
    """Headline figures for a forecast, plus what produced it."""
    if not rows:
        return {"source": "none", "hours": 0, "is_forecast": False}
    temps = [r["temp_c"] for r in rows]
    sources = sorted({r.get("source", "unknown") for r in rows})
    # Counted per row, not merely listed. "openweathermap+openweathermap
    # (interpolated)" tells a reader that both appear; it does not tell them
    # that two hours in three were filled in, which is the thing worth knowing
    # before ranking departure slots an hour apart.
    by_source: dict = {}
    for row in rows:
        key = row.get("source", "unknown")
        by_source[key] = by_source.get(key, 0) + 1
    observed = sum(n for k, n in by_source.items() if "interpolated" not in k)
    interpolated = len(rows) - observed

    if "climatology" in sources:
        note = ("NOT A FORECAST. The network was unreachable, so this is a "
                "diurnal climatology curve, it demonstrates the mechanism and "
                "must not be used to plan a real consignment.")
    elif interpolated:
        note = ("Hourly series from %s. %d of %d hours are real forecast "
                "points and %d were filled by linear interpolation between "
                "them, because this provider publishes at a coarser step than "
                "the planner ranks at. Interpolated hours are estimates of a "
                "smooth curve, not forecasts for those hours, and are labelled "
                "as such in every row."
                % ("+".join(sorted({k.split(" (")[0] for k in by_source})),
                   observed, len(rows), interpolated))
    else:
        note = "Hourly forecast from %s." % "+".join(sources)

    return {
        "source": "+".join(sources),
        "is_forecast": "climatology" not in sources,
        "hours": len(rows),
        "days": round(len(rows) / 24.0, 1),
        "by_source": by_source,
        "observed_hours": observed,
        "interpolated_hours": interpolated,
        "min_temp_c": round(min(temps), 1),
        "max_temp_c": round(max(temps), 1),
        "mean_temp_c": round(sum(temps) / len(temps), 1),
        "total_rain_mm": round(sum(r.get("rain_mm", 0.0) for r in rows), 1),
        "from": rows[0]["ts"], "to": rows[-1]["ts"],
        "note": note,
    }


def ambient_lookup_from_forecast(rows: list):
    """Turn forecast rows into the `ambient_by_hour(dt) -> degC` callable that
    `routing.compare_departure_windows` expects.

    Interpolates linearly between the two bracketing hours, and clamps outside
    the horizon to the nearest end rather than extrapolating, a forecast does
    not know about the day after it stops, and pretending otherwise with a
    trend line is how a planner confidently recommends a departure it has no
    information about.
    """
    from datetime import datetime, timezone as _tz

    parsed = []
    for row in rows or []:
        try:
            when = datetime.fromisoformat(str(row["ts"]).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=_tz.utc)
        parsed.append((when.timestamp(), float(row["temp_c"])))
    parsed.sort()

    if not parsed:
        def flat(_when):
            return FALLBACK_TEMP_C
        return flat

    stamps = [p[0] for p in parsed]
    temps = [p[1] for p in parsed]

    def lookup(when) -> float:
        target = when.timestamp() if hasattr(when, "timestamp") else float(when)
        if target <= stamps[0]:
            return temps[0]
        if target >= stamps[-1]:
            return temps[-1]
        lo, hi = 0, len(stamps) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if stamps[mid] <= target:
                lo = mid
            else:
                hi = mid
        span = stamps[hi] - stamps[lo]
        if span <= 0:
            return temps[lo]
        fraction = (target - stamps[lo]) / span
        return temps[lo] + (temps[hi] - temps[lo]) * fraction

    return lookup
