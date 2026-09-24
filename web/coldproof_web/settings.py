"""ColdProof SA platform settings.

The platform is the signed-in, role-checked web interface in front of the
existing FastAPI service. Every value that differs between a laptop demo and a
hosted deployment comes from the environment (or `.env`, read with the same
loader the service uses), never from this file.

Local-demo defaults are deliberately narrow: the platform binds to loopback
hosts only, and refuses to start for any other host name unless HTTPS is
switched on. That turns "we forgot TLS" from a quiet misconfiguration into a
startup error.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

WEB_DIR = Path(__file__).resolve().parents[1]
ROOT = WEB_DIR.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

# Same `.env` parser as the service, so the two processes can never read one
# file two different ways. Real environment variables win over `.env`.
from coldproof_sa.lib.weather_engine import load_dotenv  # noqa: E402

# COLDPROOF_NO_DOTENV=1 (set by the test settings) turns this off as well: the
# explicit path used to bypass it, so a workstation's real service token leaked
# into the service's own tests and they failed with 401.
if os.environ.get("COLDPROOF_NO_DOTENV") != "1":
    load_dotenv(ROOT / ".env")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _flag(name: str) -> bool:
    return _env(name).lower() in {"1", "true", "yes", "on"}


TESTING = _flag("COLDPROOF_WEB_TESTING")
DEBUG = _flag("COLDPROOF_WEB_DEBUG")
HTTPS = _flag("COLDPROOF_WEB_HTTPS")

SECRET_KEY = _env("COLDPROOF_WEB_SECRET_KEY")
if not SECRET_KEY:
    raise ImproperlyConfigured(
        "COLDPROOF_WEB_SECRET_KEY is not set. Run `uv run python web/init_platform.py` "
        "once from the project root; it writes the platform's keys into .env.")

# --- hosts and transport ------------------------------------------------------
_LOOPBACK = {"127.0.0.1", "localhost", "::1", "[::1]", "testserver"}
ALLOWED_HOSTS = [h.strip() for h in _env("COLDPROOF_WEB_HOSTS", "127.0.0.1,localhost").split(",")
                 if h.strip()]
_exposed = [h for h in ALLOWED_HOSTS if h not in _LOOPBACK]
if _exposed and not HTTPS:
    raise ImproperlyConfigured(
        f"COLDPROOF_WEB_HOSTS includes {', '.join(_exposed)} but COLDPROOF_WEB_HTTPS is "
        "not on. The platform only serves plain HTTP on this machine's loopback "
        "address. Put it behind a TLS proxy and set COLDPROOF_WEB_HTTPS=1 first.")

if HTTPS:
    SECURE_SSL_REDIRECT = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_HSTS_SECONDS = 31_536_000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    CSRF_TRUSTED_ORIGINS = [f"https://{h}" for h in _exposed]

SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# --- applications -------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "audit",
    "accounts",
    "portal",
]
# The Django admin site is deliberately NOT installed. It would expose group
# permission editing that bypasses the role matrix in portal/rbac.py, and a
# second management surface is a second thing to secure. User management is
# the small, audited page under /manage/users/.

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "accounts.middleware.HtmxRedirectMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Every route needs a signed-in user unless it is explicitly marked
    # @login_not_required (only sign-in itself and the static files).
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "audit.service.CurrentRequestMiddleware",
    "accounts.middleware.SessionPolicyMiddleware",
    "accounts.middleware.SecondFactorMiddleware",
    "accounts.middleware.PrivacyNoticeMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "portal.middleware.SecurityHeadersMiddleware",
]

ROOT_URLCONF = "coldproof_web.urls"
WSGI_APPLICATION = "coldproof_web.wsgi.application"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "portal:home"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [WEB_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "portal.context.navigation",
    ]},
}]

# --- database -----------------------------------------------------------------
# The platform keeps its own small database (accounts, roles, audit trail),
# separate from the service's domain store. PostgreSQL is one environment
# variable away; SQLite is the default because this is a single-machine demo.
DATA_DIR = Path(_env("COLDPROOF_DATA_DIR") or (ROOT / "data"))
if _env("COLDPROOF_WEB_DB_ENGINE") == "postgresql":
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": _env("COLDPROOF_WEB_DB_NAME", "coldproof_platform"),
        "USER": _env("COLDPROOF_WEB_DB_USER"),
        "PASSWORD": _env("COLDPROOF_WEB_DB_PASSWORD"),
        "HOST": _env("COLDPROOF_WEB_DB_HOST", "127.0.0.1"),
        "PORT": _env("COLDPROOF_WEB_DB_PORT", "5432"),
    }}
else:
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": Path(_env("COLDPROOF_WEB_DB") or (DATA_DIR / "platform.sqlite3")),
        # IMMEDIATE takes the write lock at BEGIN, so two requests appending to
        # the audit chain at once queue rather than both reading the same head.
        "OPTIONS": {"transaction_mode": "IMMEDIATE",
                    "init_command": "PRAGMA journal_mode=WAL;"},
    }}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- authentication -------------------------------------------------------------
_ARGON2 = importlib.util.find_spec("argon2") is not None
PASSWORD_HASHERS = (
    (["django.contrib.auth.hashers.Argon2PasswordHasher"] if _ARGON2 else [])
    + ["django.contrib.auth.hashers.ScryptPasswordHasher",
       "django.contrib.auth.hashers.PBKDF2PasswordHasher"]
)
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
     "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

#: Failed sign-ins (password or second factor) before an account is locked.
COLDPROOF_LOCKOUT_THRESHOLD = int(_env("COLDPROOF_LOCKOUT_THRESHOLD", "5"))
COLDPROOF_LOCKOUT_MINUTES = int(_env("COLDPROOF_LOCKOUT_MINUTES", "15"))
#: Sign-in attempts per client address per window, whatever the account.
COLDPROOF_LOGIN_RATE = int(_env("COLDPROOF_LOGIN_RATE", "20"))
COLDPROOF_LOGIN_RATE_WINDOW_S = int(_env("COLDPROOF_LOGIN_RATE_WINDOW_S", "300"))
#: Roles that must use a second factor. A Clinical User who enrols one is
#: held to it too.
COLDPROOF_MFA_ROLES = ("Manager", "Administrator")

# Sessions: 15 minutes idle, 8 hours absolute, gone when the browser closes.
SESSION_COOKIE_AGE = int(_env("COLDPROOF_SESSION_IDLE_S", "900"))
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Strict"
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Strict"
COLDPROOF_SESSION_ABSOLUTE_S = int(_env("COLDPROOF_SESSION_ABSOLUTE_S", str(8 * 3600)))

# Rate-limit counters. Local memory is right for one process; a multi-process
# deployment needs a shared cache (named in docs/PLATFORM.md).
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# --- keys ---------------------------------------------------------------------
#: HMAC key over every audit entry. Without it, someone with write access to
#: the database could rebuild a consistent chain after editing it.
COLDPROOF_AUDIT_KEY = _env("COLDPROOF_AUDIT_KEY")
#: Fernet key that encrypts second-factor secrets at rest.
COLDPROOF_FIELD_KEY = _env("COLDPROOF_FIELD_KEY")
#: Salt for pseudonymised staff numbers, shared with the custody record.
COLDPROOF_SALT = _env("COLDPROOF_SALT", "coldproof-demo-salt")
for _name in ("COLDPROOF_AUDIT_KEY", "COLDPROOF_FIELD_KEY"):
    if not globals()[_name]:
        raise ImproperlyConfigured(
            f"{_name} is not set. Run `uv run python web/init_platform.py` once "
            "from the project root.")

# --- the service behind the platform ---------------------------------------------
COLDPROOF_BACKEND_URL = _env("COLDPROOF_BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
COLDPROOF_SERVICE_TOKEN = _env("COLDPROOF_SERVICE_TOKEN")
COLDPROOF_BACKEND_TIMEOUT_S = float(_env("COLDPROOF_BACKEND_TIMEOUT_S", "20"))

# --- POPIA: who is responsible, shown on the privacy notice ------------------------
COLDPROOF_ORG_NAME = _env("COLDPROOF_ORG_NAME", "the organisation that runs this installation")
COLDPROOF_INFO_OFFICER_NAME = _env("COLDPROOF_INFO_OFFICER_NAME", "")
COLDPROOF_INFO_OFFICER_EMAIL = _env("COLDPROOF_INFO_OFFICER_EMAIL", "")
COLDPROOF_INFO_OFFICER_PHONE = _env("COLDPROOF_INFO_OFFICER_PHONE", "")
#: Trust X-Forwarded-For for the client address in the audit trail. Only on
#: behind a proxy that sets it; otherwise any caller can write any address.
COLDPROOF_TRUST_PROXY = _flag("COLDPROOF_WEB_TRUST_PROXY")

# --- static files, locale ---------------------------------------------------------
STATIC_URL = "static/"
STATIC_ROOT = WEB_DIR / "staticfiles"
STATICFILES_DIRS = [WEB_DIR / "static"]
WHITENOISE_USE_FINDERS = True   # serve straight from static/ without collectstatic
LANGUAGE_CODE = "en-za"
TIME_ZONE = "Africa/Johannesburg"
USE_I18N = False
USE_TZ = True

# --- logging ----------------------------------------------------------------------
# Errors also go to logs/platform-errors.log with the full traceback, so a
# "Something went wrong" page leaves a record someone can read after the
# terminal has scrolled away. Kept to 5 files of 1 MB.
LOG_DIR = Path(_env("COLDPROOF_LOG_DIR") or (ROOT / "logs"))
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": "portal.logging.JsonFormatter"},
                   "plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "json"},
                 "errors_file": {"class": "logging.handlers.RotatingFileHandler", "level": "ERROR",
                                 "filename": str(LOG_DIR / "platform-errors.log"), "maxBytes": 1_000_000,
                                 "backupCount": 5, "encoding": "utf-8", "formatter": "plain", "delay": True}},
    "root": {"handlers": ["console", "errors_file"], "level": _env("COLDPROOF_WEB_LOG_LEVEL", "INFO")},
    "loggers": {"django.server": {"level": "WARNING"}},
}
