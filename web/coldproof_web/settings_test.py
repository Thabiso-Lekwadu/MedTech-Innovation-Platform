"""Settings for the automated tests: fixed throwaway keys, fast hashing,
an in-memory database, and a service URL nothing listens on."""
import os

os.environ.update({
    "COLDPROOF_NO_DOTENV": "1",   # never read the workstation's real .env in tests
    "COLDPROOF_WEB_TESTING": "1",
    "COLDPROOF_WEB_SECRET_KEY": "test-only-secret-key-not-for-use-anywhere-0123456789",
    "COLDPROOF_AUDIT_KEY": "test-only-audit-key",
    "COLDPROOF_FIELD_KEY": "dGVzdC1vbmx5LWZpZWxkLWtleS0zMi1ieXRlcy1vayE=",
    "COLDPROOF_BACKEND_URL": "http://127.0.0.1:9",
    "COLDPROOF_WEB_HOSTS": "127.0.0.1,localhost,testserver",
    "COLDPROOF_WEB_HTTPS": "",
    "COLDPROOF_WEB_DB": ":memory:",
    "COLDPROOF_LOG_DIR": __import__("tempfile").mkdtemp(prefix="cp-logs-"),
})

from .settings import *  # noqa: E402,F403

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
# Set on the settings object, not in os.environ: the service's own tests read
# the environment and must not inherit a token from here.
COLDPROOF_SERVICE_TOKEN = "test-service-token"
DATABASES["default"]["OPTIONS"] = {}  # noqa: F405
LOGGING = {"version": 1, "disable_existing_loggers": False,
           "root": {"handlers": [], "level": "CRITICAL"}}
