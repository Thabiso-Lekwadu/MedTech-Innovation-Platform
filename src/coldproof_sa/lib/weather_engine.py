"""Ambient weather — adapted from EcoTransit's `weather_engine.py`.

The original module was well built and is carried over almost unchanged: a
three-tier provider chain (OpenWeatherMap → Open-Meteo → hard baseline) that can
never take down routing, with a 5-minute cache and a `.env` loader that keeps the
key out of logs and out of every response.

Three changes:

**1. No key ships in this repository.** The original `files/.env.example`
contained what appears to be a live OpenWeatherMap key, in a file whose own
comment says only the example is committed. `.env.example` here contains a
placeholder. If that key was real, rotate it — anything committed to a repository
must be treated as disclosed.

**2. The thresholds are vaccine thresholds.** "Extreme heat" at 38 degC was a
reefer-condenser-strain threshold for frozen fish. A 2-8 degC vaccine fridge is
under meaningful stress far earlier, and — the asymmetry the fish model had no
concept of — a cold night is its own hazard, because an ambient near or below
freezing can freeze stock in a poorly placed cooler box or an unheated store.

**3. It reports cold as well as heat.** `cold_chain_note()` says what the ambient
means for stock, in both directions.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import TypedDict

import requests

logger = logging.getLogger("coldproof_sa.lib.weather")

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
    """Load `.env` without overriding the real environment. Never raises."""
    candidates: list[Path] = []
    if dotenv_path is not None:
        candidates.append(Path(dotenv_path))
    else:
        # This file is <root>/src/coldproof_sa/lib/weather_engine.py, so the
        # project root is parents[3]; parents[2] is `src/`. It was [2] — the
        # idiom copied from cli.py, which sits one directory shallower — so the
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
                if parsed:
                    os.environ.setdefault(parsed[0], parsed[1])
            logger.info("[WEATHER] Loaded environment from %s (values not logged).", path.name)
            loaded = True
        except Exception as exc:
            logger.warning("[WEATHER] Could not read %s (%s); continuing.", path, exc)
    return loaded


_PLACEHOLDER_PREFIXES = ("your-", "paste", "replace", "xxx", "<", "changeme")

#: Variable names that mean "this is an OpenWeatherMap key" unambiguously.
#: `API_KEY` is deliberately NOT one of them — see `_looks_like_owm_key`.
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


def credential_status(probe: bool = False) -> dict:
    """What is configured, where it came from, and — optionally — whether it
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
                     "needs no key and works normally — the weather layer is "
                     "not a single point of failure."),
        },
        "active_provider": ACTIVE_PROVIDER,
        "open_meteo": {"configured": True, "required": False,
                       "note": "Keyless by design. Always available as the fallback."},
    }

    if probe:
        status["openweathermap"]["live_check"] = _probe_openweathermap()
        status["open_meteo"]["live_check"] = _probe_open_meteo()
    return status


def _probe_openweathermap() -> dict:
    """One real call against a known coordinate. Reports the ACTUAL outcome."""
    if not OPENWEATHERMAP_API_KEY:
        return {"ok": None, "detail": "No key configured, so nothing to check."}
    try:
        resp = requests.get(OPENWEATHERMAP_BASE_URL,
                            params={"lat": -29.8587, "lon": 31.0218,
                                    "appid": OPENWEATHERMAP_API_KEY, "units": "metric"},
                            timeout=10)
        if resp.status_code == 401:
            return {"ok": False, "status": 401,
                    "detail": "OpenWeatherMap rejected the key (401). It is wrong, "
                              "revoked, or not yet active — a new key can take up "
                              "to a couple of hours to become valid."}
        if resp.status_code == 429:
            return {"ok": False, "status": 429,
                    "detail": "Rate limited (429). The key is valid but over its "
                              "call allowance."}
        resp.raise_for_status()
        temp = resp.json().get("main", {}).get("temp")
        return {"ok": True, "status": resp.status_code,
                "detail": f"Key works. Durban currently {temp} degC."}
    except requests.RequestException as exc:
        return {"ok": False, "detail": f"Could not reach OpenWeatherMap: {exc}"}


def _probe_open_meteo() -> dict:
    try:
        reading = _fetch_open_meteo(-29.8587, 31.0218)
        if reading is None:
            return {"ok": False, "detail": "Open-Meteo returned nothing usable."}
        return {"ok": True, "detail": f"Keyless provider works. Durban "
                                      f"currently {reading['temp_c']} degC."}
    except Exception as exc:                                     # pragma: no cover
        return {"ok": False, "detail": f"Could not reach Open-Meteo: {exc}"}


load_dotenv()
OPENWEATHERMAP_API_KEY = resolve_owm_api_key()
WEATHER_KEY_CONFIGURED = bool(OPENWEATHERMAP_API_KEY)
#: The provider we INTEND to use, decided on key presence alone. Not evidence
#: that it works — see `served_provider()` for what actually answered.
ACTIVE_PROVIDER = "openweathermap" if WEATHER_KEY_CONFIGURED else "open-meteo"

#: The provider that actually served the most recent reading. Empty until the
#: first lookup. Set by `get_current_weather`.
LAST_SERVED_SOURCE = ""

if WEATHER_KEY_CONFIGURED:
    logger.info("[WEATHER] OpenWeatherMap key detected; station-blended readings (key not logged).")
else:
    logger.info("[WEATHER] No OpenWeatherMap key; using the keyless Open-Meteo provider.")


# ---------------------------------------------------------------------------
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
# box with conditioned ice packs, or in an unheated store, can freeze — and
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
        return ("Ambient is at or below the upper storage limit — a passive box holds "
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

    reading: WeatherReading | None = None
    if OPENWEATHERMAP_API_KEY:
        reading = _fetch_openweathermap(lat, lon)
    if reading is None:
        reading = _fetch_open_meteo(lat, lon)
    if reading is None:
        reading = _fallback_reading()

    # Record what ACTUALLY served this reading. `ACTIVE_PROVIDER` is decided at
    # import time on whether a key is present, so it claims "openweathermap"
    # for a key that is expired, unactivated or simply the wrong key — while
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
