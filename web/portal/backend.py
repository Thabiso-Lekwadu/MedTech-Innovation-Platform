"""The only way the platform talks to the ColdProof service.

Server-side, with the service token. A browser never sees the service's address
or its token, and never calls it.
"""
from __future__ import annotations

import logging
from typing import Any

import requests
from django.conf import settings

logger = logging.getLogger("coldproof.backend")

#: Calls that are legitimately slow, with the timeout they need. The same list
#: the retired Streamlit console used.
SLOW_PATHS = {
    "/v1/assets": 60.0,
    "/v1/trip/evaluate": 90.0,
    "/v1/trip/plan": 180.0,
    "/v1/fleet/progress": 90.0,
    "/v1/storage/simulate": 120.0,
    "/v1/validation/run": 120.0,
}


class BackendUnavailable(RuntimeError):
    """The service could not be reached or refused the platform's token."""


class BackendError(RuntimeError):
    def __init__(self, status: int, detail: str):
        super().__init__(f"{status}: {detail}")
        self.status = status
        self.detail = detail


def _headers() -> dict:
    token = settings.COLDPROOF_SERVICE_TOKEN
    return {"Authorization": f"Bearer {token}"} if token else {}


def _clean(params: dict | None) -> dict | None:
    if not params:
        return None
    return {k: v for k, v in params.items() if v is not None}


def _send(method: str, path: str, *, params: dict | None = None,
          json: dict | None = None, timeout: float | None = None):
    url = f"{settings.COLDPROOF_BACKEND_URL}{path}"
    try:
        return requests.request(method, url, params=_clean(params), json=json,
                                headers=_headers(),
                                timeout=timeout or SLOW_PATHS.get(path)
                                or settings.COLDPROOF_BACKEND_TIMEOUT_S)
    except requests.RequestException as exc:
        logger.warning("service unreachable", extra={"backend": {"path": path,
                                                                 "error": exc.__class__.__name__}})
        if isinstance(exc, requests.Timeout):
            raise BackendUnavailable(
                f"The ColdProof service took too long to answer {path}.") from exc
        raise BackendUnavailable(
            f"The ColdProof service is not answering at {settings.COLDPROOF_BACKEND_URL}.") from exc


TOKEN_REFUSAL = "A valid service token is required."


def _is_token_refusal(resp) -> bool:
    """A 401 is the service's token check only when it says so. The custody
    endpoint also answers 401 when a clinic's key is missing, and that answer
    must reach the user as written, not as a token problem."""
    try:
        body = resp.json()
    except Exception:  # noqa: BLE001 - no JSON body: treat as the token check
        return True
    return not isinstance(body, dict) or body.get("detail") == TOKEN_REFUSAL


def _call(method: str, path: str, *, params: dict | None = None,
          json: dict | None = None, timeout: float | None = None) -> Any:
    resp = _send(method, path, params=params, json=json, timeout=timeout)
    if resp.status_code == 401 and _is_token_refusal(resp):
        raise BackendUnavailable("The ColdProof service refused the platform's service token. "
                                 "COLDPROOF_SERVICE_TOKEN must match in both processes.")
    if resp.status_code >= 400:
        try:
            body = resp.json()
            detail = body.get("detail", resp.text) if isinstance(body, dict) else resp.text
        except ValueError:
            detail = resp.text
        if isinstance(detail, (list, dict)):
            detail = "; ".join(str(d.get("msg", d)) if isinstance(d, dict) else str(d)
                               for d in (detail if isinstance(detail, list) else [detail]))
        raise BackendError(resp.status_code, str(detail)[:600])
    return resp.json()


def get(path: str, **params) -> Any:
    return _call("GET", path, params=params or None)


def post(path: str, body: dict | None = None, timeout: float | None = None,
         **params) -> Any:
    out = _call("POST", path, json=body or {}, params=params or None, timeout=timeout)
    forget_shared()
    return out


def delete(path: str, **params) -> Any:
    out = _call("DELETE", path, params=params or None)
    forget_shared()
    return out


def get_bytes(path: str, **params) -> bytes | None:
    resp = _send("GET", path, params=params or None)
    return resp.content if resp.status_code == 200 else None


def try_get(path: str, default=None, **params):
    """GET, or `default` on any failure. For panels that should degrade to a
    note, not an error page, when one call misses."""
    try:
        return get(path, **params)
    except (BackendUnavailable, BackendError):
        return default


# ---------------------------------------------------------------------------
# Shared reads
#
# One page of the monitor asks for the estate several times at once: the live
# panel, the feed panel, stock, registration and decommissioning each need
# /v1/assets. Five identical calls at the same moment queue behind the
# service's lock, and on a slow first weather lookup the last one could time
# out and a panel would think the estate was empty. So identical reads within a
# few seconds share one call: the first caller fetches, the others wait for its
# answer.
# ---------------------------------------------------------------------------
import threading as _threading
import time as _time

_shared: dict[tuple, tuple[float, Any]] = {}
_shared_locks: dict[tuple, _threading.Lock] = {}
_shared_guard = _threading.Lock()


def shared_get(path: str, ttl: float = 3.0, **params) -> Any:
    key = (path, tuple(sorted((k, str(v)) for k, v in params.items() if v is not None)))
    with _shared_guard:
        lock = _shared_locks.setdefault(key, _threading.Lock())
    with lock:
        hit = _shared.get(key)
        if hit and _time.monotonic() - hit[0] < ttl:
            return hit[1]
        value = get(path, **params)
        _shared[key] = (_time.monotonic(), value)
        return value


def forget_shared(path: str | None = None) -> None:
    """Drop cached reads after a change, so the next read shows it."""
    with _shared_guard:
        for key in list(_shared):
            if path is None or key[0] == path:
                _shared.pop(key, None)
