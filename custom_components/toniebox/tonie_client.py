"""Tonie Cloud API Client — Full v2 implementation.

Covers ALL documented REST endpoints from https://api.tonie.cloud/v2/doc/

Authentication: Keycloak OpenID Connect (Resource Owner Password Flow)
  POST https://login.tonies.com/auth/realms/tonies/protocol/openid-connect/token

API Base: https://api.prod.tcs.toys/v2
  (api.tonie.cloud/v2 is a CDN proxy that does NOT expose /contenttonies or /discs)
"""

import asyncio
from collections.abc import Callable
import logging
import random
import time
from typing import Any

import aiohttp

from .models import JsonObject
from .parsing import json_objects

_LOGGER = logging.getLogger(__name__)

_TOKEN_URL = "https://login.tonies.com/auth/realms/tonies/protocol/openid-connect/token"
_API_BASE = "https://api.prod.tcs.toys/v2"
_CLIENT_ID = "meine-tonies"
_TOKEN_REFRESH_BUFFER = 60
# Upper bound for a single cloud request. Without it a hanging DNS lookup or a
# stalled connection would block a poll for aiohttp's default of 5 minutes.
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)
# An audio file may take a while on a slow line, a stalled one must not.
_UPLOAD_TIMEOUT = aiohttp.ClientTimeout(total=1800, sock_connect=30, sock_read=120)
# Status codes the login endpoint uses for rejected credentials. Anything else
# (5xx, 429, ...) is an outage on the Tonies side and must not trigger reauth.
_AUTH_REJECTED_STATUSES = frozenset({400, 401})
_HTTP_OK = 200
_HTTP_ERROR = 400
_HTTP_UNAUTHORIZED = 401

# Supported audio content types by file extension
_AUDIO_CONTENT_TYPES: dict[str, str] = {
    "mp3": "audio/mpeg",
    "ogg": "audio/ogg",
    "wav": "audio/wav",
    "flac": "audio/flac",
    "m4a": "audio/mp4",
    "aac": "audio/aac",
    "opus": "audio/opus",
}

type TokenListener = Callable[[str], None]


class TonieCloudAuthError(Exception):
    """Raised when the Tonie Cloud rejects the credentials."""


class TonieCloudAPIError(Exception):
    """Raised on API errors."""


class TonieCloudConnectionError(TonieCloudAPIError):
    """Raised when the Tonie Cloud cannot be reached or answers with an outage.

    Covers DNS failures, timeouts and 5xx answers of the login endpoint. Unlike
    TonieCloudAuthError this is transient: the credentials may well be valid.
    """


# Errors a request can end with. TonieCloudAuthError is not part of it: rejected
# credentials need the user, everything here passes or concerns one request.
REQUEST_ERRORS: tuple[type[Exception], ...] = (
    TonieCloudAPIError,
    aiohttp.ClientError,
    TimeoutError,
)
# Everything the client raises while talking to the cloud.
CLOUD_ERRORS: tuple[type[Exception], ...] = (*REQUEST_ERRORS, TonieCloudAuthError)


class TonieCloudClient:
    """Full async client for the Tonie Cloud REST API."""

    def __init__(
        self, username: str, password: str, session: aiohttp.ClientSession
    ) -> None:
        """Initialize the client; no request is made yet."""
        self._username = username
        self._password = password
        self._session = session
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._token_expires_at: float = 0.0
        self._user_uuid: str | None = None
        self._token_listeners: list[TokenListener] = []
        # Polls, actions and the ICI token refresh may all find the token
        # expired at the same time; only one of them may renew it.
        self._auth_lock = asyncio.Lock()

    @property
    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._access_token}"}

    def _is_token_expired(self) -> bool:
        return time.monotonic() >= (self._token_expires_at - _TOKEN_REFRESH_BUFFER)

    def seconds_until_token_refresh(self) -> float:
        """Seconds until the access token enters its refresh window."""
        return max(
            0.0, self._token_expires_at - _TOKEN_REFRESH_BUFFER - time.monotonic()
        )

    @property
    def access_token(self) -> str | None:
        """Return the current access token."""
        return self._access_token

    @property
    def refresh_token(self) -> str | None:
        """Return the current refresh token."""
        return self._refresh_token

    def add_token_listener(self, callback: TokenListener) -> None:
        """Register a callback for token refresh events."""
        self._token_listeners.append(callback)

    def remove_token_listener(self, callback: TokenListener) -> None:
        """Remove a token refresh callback."""
        # Equality, not identity: bound methods are a new object on every access.
        self._token_listeners = [cb for cb in self._token_listeners if cb != callback]

    async def get_user_uuid(self) -> str | None:
        """Get the user UUID from /me, cached after first call."""
        if self._user_uuid:
            return self._user_uuid
        try:
            me = await self.get_me()
        except CLOUD_ERRORS:
            _LOGGER.debug("Could not fetch user UUID", exc_info=True)
            return None
        self._user_uuid = me.get("uuid") or me.get("id")
        return self._user_uuid

    # ── Authentication ────────────────────────────────────────────────────────

    async def authenticate(self) -> None:
        """Authenticate with Keycloak (Resource Owner Password flow)."""
        async with self._auth_lock:
            await self._login()

    async def async_refresh_token(self) -> None:
        """Force a token refresh now (e.g. after an ICI MQTT auth failure)."""
        async with self._auth_lock:
            await self._refresh_access_token()

    async def _request_token(self, data: dict[str, str]) -> None:
        """Request a token and tell the listeners about it."""
        try:
            async with self._session.post(
                _TOKEN_URL, data=data, timeout=_REQUEST_TIMEOUT
            ) as resp:
                if resp.status in _AUTH_REJECTED_STATUSES:
                    raise TonieCloudAuthError(f"Invalid credentials ({resp.status})")
                if resp.status != _HTTP_OK:
                    raise TonieCloudConnectionError(
                        f"Tonies login unavailable (HTTP {resp.status})"
                    )
                token_data = await resp.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise TonieCloudConnectionError(
                f"Tonies login not reachable: {err!r}"
            ) from err
        if not isinstance(token_data, dict) or not token_data.get("access_token"):
            raise TonieCloudConnectionError("Tonies login answered without a token")

        access_token: str = token_data["access_token"]
        self._access_token = access_token
        # The refresh token is kept when the answer does not rotate it.
        self._refresh_token = token_data.get("refresh_token") or self._refresh_token
        expires_in: float = token_data.get("expires_in") or 300
        self._token_expires_at = time.monotonic() + expires_in
        _LOGGER.debug("Authenticated, token valid for %ss", expires_in)
        for callback in self._token_listeners:
            try:
                callback(access_token)
            except Exception:
                _LOGGER.exception("Token listener failed")

    async def _login(self) -> None:
        """Log in with the password."""
        await self._request_token(
            {
                "client_id": _CLIENT_ID,
                "grant_type": "password",
                "username": self._username,
                "password": self._password,
                "scope": "openid",
            }
        )

    async def _refresh_access_token(self) -> None:
        """Renew the access token, with the password if need be."""
        if self._refresh_token:
            try:
                await self._request_token(
                    {
                        "client_id": _CLIENT_ID,
                        "grant_type": "refresh_token",
                        "refresh_token": self._refresh_token,
                    }
                )
            except TonieCloudAuthError, TonieCloudConnectionError:
                _LOGGER.debug("Token refresh failed, logging in again")
            else:
                return
        await self._login()

    # ── HTTP helpers ──────────────────────────────────────────────────────────

    async def _ensure_auth(self) -> None:
        """Renew the access token shortly before it expires."""
        if not self._is_token_expired():
            return
        async with self._auth_lock:
            # Another request may have renewed it while this one waited.
            if self._is_token_expired():
                await self._refresh_access_token()

    async def _request(
        self, method: str, path: str, payload: JsonObject | None = None
    ) -> aiohttp.ClientResponse:
        """Send a request; a rejected session is renewed once."""
        await self._ensure_auth()
        token = self._access_token
        resp = await self._send(method, path, payload)
        if resp.status == _HTTP_UNAUTHORIZED:
            resp.release()
            async with self._auth_lock:
                if self._access_token == token:
                    await self._login()
            resp = await self._send(method, path, payload)
        if resp.status >= _HTTP_ERROR:
            _LOGGER.debug("%s %s failed with HTTP %s", method, path, resp.status)
        resp.raise_for_status()
        return resp

    async def _send(
        self, method: str, path: str, payload: JsonObject | None
    ) -> aiohttp.ClientResponse:
        """Send one request with the current access token."""
        return await self._session.request(
            method,
            f"{_API_BASE}{path}",
            json=payload,
            headers=self._auth_headers,
            timeout=_REQUEST_TIMEOUT,
        )

    async def _get(self, path: str) -> object:
        """GET a JSON document of any shape."""
        async with await self._request("get", path) as resp:
            return await _read_json(resp)

    async def _get_object(self, path: str) -> JsonObject:
        """GET a JSON object."""
        return _expect_object(await self._get(path), path)

    async def _get_list(self, path: str, key: str = "results") -> list[Any]:
        """GET a JSON list, which the API may wrap into an object."""
        data = await self._get(path)
        if isinstance(data, dict):
            data = data.get(key, [])
        if not isinstance(data, list):
            raise TonieCloudAPIError(f"Unexpected answer from {path}")
        return data

    async def _write(
        self, method: str, path: str, payload: JsonObject | None = None
    ) -> JsonObject:
        """Send a change and return the answer, {} if it holds no object."""
        async with await self._request(method, path, payload or {}) as resp:
            try:
                data = await _read_json(resp)
            except TonieCloudAPIError:
                # Most changes are answered without a body.
                return {}
        return data if isinstance(data, dict) else {}

    async def _post(self, path: str, payload: JsonObject | None = None) -> JsonObject:
        return await self._write("post", path, payload)

    async def _put(self, path: str, payload: JsonObject) -> JsonObject:
        return await self._write("put", path, payload)

    async def _patch(self, path: str, payload: JsonObject) -> JsonObject:
        return await self._write("patch", path, payload)

    async def _delete(self, path: str) -> None:
        (await self._request("delete", path)).release()

    # ── GraphQL ───────────────────────────────────────────────────────────────

    async def graphql_query(
        self, query: str, variables: JsonObject | None = None
    ) -> JsonObject:
        """POST /graphql — execute a GraphQL query.

        Returns the full response dict (with "data" and possibly "errors" keys).
        Raises on HTTP errors.
        """
        payload: JsonObject = {"query": query}
        if variables:
            payload["variables"] = variables
        async with await self._request("post", "/graphql", payload) as resp:
            return _expect_object(await _read_json(resp), "/graphql")

    # ── /me ──────────────────────────────────────────────────────────────────

    async def get_me(self) -> JsonObject:
        """GET /me — authenticated user profile."""
        return await self._get_object("/me")

    async def patch_me(self, payload: JsonObject) -> JsonObject:
        """PATCH /me — update user profile."""
        return await self._patch("/me", payload)

    # ── /config ───────────────────────────────────────────────────────────────

    async def get_config(self) -> JsonObject:
        """GET /config — global app config."""
        return await self._get_object("/config")

    # ── /version ─────────────────────────────────────────────────────────────

    async def get_version(self) -> JsonObject:
        """GET /version — API version info."""
        return await self._get_object("/version")

    # ── /geoip ───────────────────────────────────────────────────────────────

    async def get_geoip(self) -> JsonObject:
        """GET /geoip — geo location of current IP."""
        return await self._get_object("/geoip")

    # ── /flags ───────────────────────────────────────────────────────────────

    async def get_flags(self) -> JsonObject:
        """GET /flags — feature flags."""
        return await self._get_object("/flags")

    # ── /timezones ────────────────────────────────────────────────────────────

    async def get_timezones(self) -> list[Any]:
        """GET /timezones — list of supported timezones."""
        return await self._get_list("/timezones")

    # ── /toniebox-languages ───────────────────────────────────────────────────

    async def get_toniebox_languages(self) -> list[Any]:
        """GET /toniebox-languages — list of supported toniebox languages."""
        return await self._get_list("/toniebox-languages")

    # ── /notifications ────────────────────────────────────────────────────────

    async def get_notifications(self) -> list[Any]:
        """GET /notifications — user notifications."""
        return await self._get_list("/notifications")

    async def delete_all_notifications(self) -> None:
        """DELETE /notifications — clear all notifications."""
        await self._delete("/notifications")

    async def get_notification(self, notification_id: str) -> JsonObject:
        """GET /notifications/{id}."""
        return await self._get_object(f"/notifications/{notification_id}")

    async def patch_notification(
        self, notification_id: str, payload: JsonObject
    ) -> JsonObject:
        """PATCH /notifications/{id} — e.g. mark as read."""
        return await self._patch(f"/notifications/{notification_id}", payload)

    async def delete_notification(self, notification_id: str) -> None:
        """DELETE /notifications/{id}."""
        await self._delete(f"/notifications/{notification_id}")

    # ── /system-notifications ─────────────────────────────────────────────────

    async def get_system_notifications(self) -> list[Any]:
        """GET /system-notifications — system-wide announcements."""
        return await self._get_list("/system-notifications")

    async def get_system_notification(self, notification_id: str) -> JsonObject:
        """GET /system-notifications/{id}."""
        return await self._get_object(f"/system-notifications/{notification_id}")

    async def delete_system_notification(self, notification_id: str) -> None:
        """DELETE /system-notifications/{id}."""
        await self._delete(f"/system-notifications/{notification_id}")

    # ── /consents ─────────────────────────────────────────────────────────────

    async def get_consent(self, consent_type: str) -> JsonObject:
        """GET /consents/{consent_type}."""
        return await self._get_object(f"/consents/{consent_type}")

    async def patch_consent(self, consent_type: str, payload: JsonObject) -> JsonObject:
        """PATCH /consents/{consent_type}."""
        return await self._patch(f"/consents/{consent_type}", payload)

    # ── /invitations ──────────────────────────────────────────────────────────

    async def get_invitations(self) -> list[Any]:
        """GET /invitations — pending invitations for current user."""
        return await self._get_list("/invitations")

    async def get_invitation(self, invitation_id: str) -> JsonObject:
        """GET /invitations/{id}."""
        return await self._get_object(f"/invitations/{invitation_id}")

    async def delete_invitation(self, invitation_id: str) -> None:
        """DELETE /invitations/{id} — decline invitation."""
        await self._delete(f"/invitations/{invitation_id}")

    async def accept_invitation(self, invitation_id: str) -> JsonObject:
        """POST /invitations/{id}/accept."""
        return await self._post(f"/invitations/{invitation_id}/accept")

    # ── /households ───────────────────────────────────────────────────────────

    async def get_households(self) -> list[Any]:
        """GET /households."""
        return await self._get_list("/households", "households")

    async def create_household(self, payload: JsonObject) -> JsonObject:
        """POST /households."""
        return await self._post("/households", payload)

    async def get_household(self, household_id: str) -> JsonObject:
        """GET /households/{id}."""
        return await self._get_object(f"/households/{household_id}")

    async def patch_household(
        self, household_id: str, payload: JsonObject
    ) -> JsonObject:
        """PATCH /households/{id}."""
        return await self._patch(f"/households/{household_id}", payload)

    async def delete_household(self, household_id: str) -> None:
        """DELETE /households/{id}."""
        await self._delete(f"/households/{household_id}")

    # ── /households/{id}/children ─────────────────────────────────────────────

    async def get_children(self, household_id: str) -> list[Any]:
        """GET /households/{hh}/children."""
        return await self._get_list(f"/households/{household_id}/children")

    async def create_child(self, household_id: str, payload: JsonObject) -> JsonObject:
        """POST /households/{hh}/children."""
        return await self._post(f"/households/{household_id}/children", payload)

    async def get_child(self, household_id: str, child_id: str) -> JsonObject:
        """GET /households/{hh}/children/{id}."""
        return await self._get_object(f"/households/{household_id}/children/{child_id}")

    async def patch_child(
        self, household_id: str, child_id: str, payload: JsonObject
    ) -> JsonObject:
        """PATCH /households/{hh}/children/{id}."""
        return await self._patch(
            f"/households/{household_id}/children/{child_id}", payload
        )

    async def delete_child(self, household_id: str, child_id: str) -> None:
        """DELETE /households/{hh}/children/{id}."""
        await self._delete(f"/households/{household_id}/children/{child_id}")

    # ── /households/{id}/memberships ──────────────────────────────────────────

    async def get_memberships(self, household_id: str) -> list[Any]:
        """GET /households/{hh}/memberships."""
        return await self._get_list(f"/households/{household_id}/memberships")

    async def get_membership(self, household_id: str, membership_id: str) -> JsonObject:
        """GET /households/{hh}/memberships/{id}."""
        return await self._get_object(
            f"/households/{household_id}/memberships/{membership_id}"
        )

    async def patch_membership(
        self, household_id: str, membership_id: str, payload: JsonObject
    ) -> JsonObject:
        """PATCH /households/{hh}/memberships/{id}."""
        return await self._patch(
            f"/households/{household_id}/memberships/{membership_id}", payload
        )

    async def delete_membership(self, household_id: str, membership_id: str) -> None:
        """DELETE /households/{hh}/memberships/{id}."""
        await self._delete(f"/households/{household_id}/memberships/{membership_id}")

    async def get_eligible_owners(self, household_id: str) -> list[Any]:
        """GET /households/{hh}/eligible-owners."""
        return await self._get_list(f"/households/{household_id}/eligible-owners")

    # ── /households/{id}/invitations ──────────────────────────────────────────

    async def get_household_invitations(self, household_id: str) -> list[Any]:
        """GET /households/{hh}/invitations."""
        return await self._get_list(f"/households/{household_id}/invitations")

    async def create_household_invitation(
        self, household_id: str, payload: JsonObject
    ) -> JsonObject:
        """POST /households/{hh}/invitations — invite by email."""
        return await self._post(f"/households/{household_id}/invitations", payload)

    async def resend_household_invitation(
        self, household_id: str, invitation_id: str
    ) -> JsonObject:
        """POST /households/{hh}/invitations/{id}/resend."""
        return await self._post(
            f"/households/{household_id}/invitations/{invitation_id}/resend"
        )

    async def delete_household_invitation(
        self, household_id: str, invitation_id: str
    ) -> None:
        """DELETE /households/{hh}/invitations/{id}."""
        await self._delete(f"/households/{household_id}/invitations/{invitation_id}")

    async def get_membership_permissions(
        self, household_id: str, membership_id: str
    ) -> list[Any]:
        """GET /households/{hh}/memberships/{id}/permissions — Creative Tonies this member can access."""
        return await self._get_list(
            f"/households/{household_id}/memberships/{membership_id}/permissions"
        )

    async def put_membership(
        self, household_id: str, membership_id: str, payload: JsonObject
    ) -> JsonObject:
        """PUT /households/{hh}/memberships/{id} — change membership type / transfer ownership."""
        return await self._put(
            f"/households/{household_id}/memberships/{membership_id}", payload
        )

    async def get_household_invitation(
        self, household_id: str, invitation_id: str
    ) -> JsonObject:
        """GET /households/{hh}/invitations/{id}."""
        return await self._get_object(
            f"/households/{household_id}/invitations/{invitation_id}"
        )

    async def put_household_invitation(
        self, household_id: str, invitation_id: str, payload: JsonObject
    ) -> JsonObject:
        """PUT /households/{hh}/invitations/{id} — change invitation type."""
        return await self._put(
            f"/households/{household_id}/invitations/{invitation_id}", payload
        )

    async def patch_household_invitation(
        self, household_id: str, invitation_id: str, payload: JsonObject
    ) -> JsonObject:
        """PATCH /households/{hh}/invitations/{id}."""
        return await self._patch(
            f"/households/{household_id}/invitations/{invitation_id}", payload
        )

    # ── /households/{id}/tonieboxes ───────────────────────────────────────────

    async def get_tonieboxes(self, household_id: str) -> list[Any]:
        """GET /households/{hh}/tonieboxes."""
        return await self._get_list(f"/households/{household_id}/tonieboxes")

    async def get_toniebox(self, household_id: str, toniebox_id: str) -> JsonObject:
        """GET /households/{hh}/tonieboxes/{id}."""
        return await self._get_object(
            f"/households/{household_id}/tonieboxes/{toniebox_id}"
        )

    async def patch_toniebox(
        self, household_id: str, toniebox_id: str, payload: JsonObject
    ) -> JsonObject:
        """PATCH /households/{hh}/tonieboxes/{id} — rename, set timezone/language etc."""
        return await self._patch(
            f"/households/{household_id}/tonieboxes/{toniebox_id}", payload
        )

    async def delete_toniebox(self, household_id: str, toniebox_id: str) -> None:
        """DELETE /households/{hh}/tonieboxes/{id} — remove from household."""
        await self._delete(f"/households/{household_id}/tonieboxes/{toniebox_id}")

    async def put_toniebox(
        self, household_id: str, toniebox_id: str, payload: JsonObject
    ) -> JsonObject:
        """PUT /households/{hh}/tonieboxes/{id} — replace all Toniebox settings."""
        return await self._put(
            f"/households/{household_id}/tonieboxes/{toniebox_id}", payload
        )

    async def reset_toniebox(self, household_id: str, toniebox_id: str) -> JsonObject:
        """Factory-reset Toniebox settings (keep in household) via PATCH reset=true."""
        return await self._patch(
            f"/households/{household_id}/tonieboxes/{toniebox_id}", {"reset": True}
        )

    async def create_toniebox(
        self, household_id: str, payload: JsonObject
    ) -> JsonObject:
        """POST /households/{hh}/tonieboxes — add Toniebox to household."""
        return await self._post(f"/households/{household_id}/tonieboxes", payload)

    async def get_toniebox_by_id(self, toniebox_id: str) -> JsonObject:
        """GET /tonieboxes/{id} — direct lookup without household."""
        return await self._get_object(f"/tonieboxes/{toniebox_id}")

    async def get_bedtime_schedules(
        self, household_id: str, toniebox_id: str
    ) -> list[Any]:
        """GET /households/{hh}/tonieboxes/{id}/bedtime-schedules."""
        return await self._get_list(
            f"/households/{household_id}/tonieboxes/{toniebox_id}/bedtime-schedules"
        )

    async def create_bedtime_schedule(
        self, household_id: str, toniebox_id: str, payload: JsonObject
    ) -> JsonObject:
        """POST /households/{hh}/tonieboxes/{id}/bedtime-schedules."""
        return await self._post(
            f"/households/{household_id}/tonieboxes/{toniebox_id}/bedtime-schedules",
            payload,
        )

    async def patch_bedtime_schedule(
        self, household_id: str, toniebox_id: str, schedule_id: str, payload: JsonObject
    ) -> JsonObject:
        """PATCH /households/{hh}/tonieboxes/{id}/bedtime-schedules/{sid}."""
        return await self._patch(
            f"/households/{household_id}/tonieboxes/{toniebox_id}/bedtime-schedules/{schedule_id}",
            payload,
        )

    async def delete_bedtime_schedule(
        self, household_id: str, toniebox_id: str, schedule_id: str
    ) -> None:
        """DELETE /households/{hh}/tonieboxes/{id}/bedtime-schedules/{sid}."""
        await self._delete(
            f"/households/{household_id}/tonieboxes/{toniebox_id}/bedtime-schedules/{schedule_id}"
        )

    # ── /playback-info ────────────────────────────────────────────────────────

    async def get_playback_info(self, toniebox_id: str, tonie_id: str) -> JsonObject:
        """GET /playback-info/{toniebox_id}/{tonie_id} — current playback state."""
        return await self._get_object(f"/playback-info/{toniebox_id}/{tonie_id}")

    # ── /households/{id}/creativetonies ───────────────────────────────────────

    async def get_creative_tonies(self, household_id: str) -> list[Any]:
        """GET /households/{hh}/creativetonies."""
        return await self._get_list(
            f"/households/{household_id}/creativetonies", "creativetonies"
        )

    async def get_creative_tonie(self, household_id: str, tonie_id: str) -> JsonObject:
        """GET /households/{hh}/creativetonies/{id}."""
        return await self._get_object(
            f"/households/{household_id}/creativetonies/{tonie_id}"
        )

    async def patch_creative_tonie(
        self, household_id: str, tonie_id: str, payload: JsonObject
    ) -> JsonObject:
        """PATCH /households/{hh}/creativetonies/{id}."""
        return await self._patch(
            f"/households/{household_id}/creativetonies/{tonie_id}", payload
        )

    async def delete_creative_tonie(self, household_id: str, tonie_id: str) -> None:
        """DELETE /households/{hh}/creativetonies/{id}."""
        await self._delete(f"/households/{household_id}/creativetonies/{tonie_id}")

    async def redeem_token_to_creative_tonie(
        self, household_id: str, tonie_id: str, token: str
    ) -> JsonObject:
        """POST /households/{hh}/creativetonies/{id}/redeem-token."""
        return await self._post(
            f"/households/{household_id}/creativetonies/{tonie_id}/redeem-token",
            {"token": token},
        )

    async def get_creative_tonie_permissions(
        self, household_id: str, tonie_id: str
    ) -> list[Any]:
        """GET /households/{hh}/creativetonies/{id}/permissions."""
        return await self._get_list(
            f"/households/{household_id}/creativetonies/{tonie_id}/permissions"
        )

    async def put_creative_tonie_permission(
        self, household_id: str, tonie_id: str, permission_id: str, payload: JsonObject
    ) -> JsonObject:
        """PUT /households/{hh}/creativetonies/{id}/permissions/{pid}."""
        return await self._put(
            f"/households/{household_id}/creativetonies/{tonie_id}/permissions/{permission_id}",
            payload,
        )

    # ── Chapter helpers ───────────────────────────────────────────────────────

    async def sort_chapters(
        self, household_id: str, tonie_id: str, sort_by: str = "title"
    ) -> None:
        """Sort chapters on a creative tonie.

        sort_by "random" shuffles the chapters into a new random order (this
        triggers a full re-transcode of the tonie on the Tonie Cloud).
        """
        tonie = await self.get_creative_tonie(household_id, tonie_id)
        chapters = list(json_objects(tonie.get("chapters")))
        if sort_by == "title":
            chapters.sort(key=lambda c: (c.get("title") or "").lower())
        elif sort_by == "filename":
            chapters.sort(key=lambda c: (c.get("file") or c.get("title") or "").lower())
        elif sort_by == "date":
            chapters.sort(key=lambda c: c.get("id") or "")
        elif sort_by == "random":
            # Nothing to shuffle with fewer than 2 chapters.
            if len(chapters) < 2:
                return
            random.shuffle(chapters)
        await self.patch_creative_tonie(household_id, tonie_id, {"chapters": chapters})

    async def clear_chapters(self, household_id: str, tonie_id: str) -> None:
        """Remove all chapters from a creative tonie."""
        await self.patch_creative_tonie(household_id, tonie_id, {"chapters": []})

    async def remove_chapter(
        self, household_id: str, tonie_id: str, chapter_id: str
    ) -> None:
        """Remove a single chapter by ID."""
        tonie = await self.get_creative_tonie(household_id, tonie_id)
        chapters = [
            c for c in json_objects(tonie.get("chapters")) if c.get("id") != chapter_id
        ]
        await self.patch_creative_tonie(household_id, tonie_id, {"chapters": chapters})

    async def move_chapter(
        self, household_id: str, tonie_id: str, chapter_id: str, direction: str
    ) -> None:
        """Move a chapter one position up or down.

        Args:
            direction: 'up' to move earlier in the list, 'down' to move later.
        """
        tonie = await self.get_creative_tonie(household_id, tonie_id)
        chapters = list(json_objects(tonie.get("chapters")))
        idx = next(
            (i for i, c in enumerate(chapters) if c.get("id") == chapter_id), None
        )
        if idx is None:
            raise TonieCloudAPIError(
                f"Chapter {chapter_id} not found on tonie {tonie_id}"
            )

        if direction == "up" and idx > 0:
            chapters[idx], chapters[idx - 1] = chapters[idx - 1], chapters[idx]
        elif direction == "down" and idx < len(chapters) - 1:
            chapters[idx], chapters[idx + 1] = chapters[idx + 1], chapters[idx]
        else:
            _LOGGER.debug("move_chapter: chapter already at boundary, no change needed")
            return

        await self.patch_creative_tonie(household_id, tonie_id, {"chapters": chapters})

    # ── /households/{id}/contenttonies ────────────────────────────────────────

    async def get_content_tonies(self, household_id: str) -> list[Any]:
        """GET /households/{hh}/contenttonies — all purchased/assigned content tonies."""
        data = await self._get(f"/households/{household_id}/contenttonies")
        # Undocumented endpoint: the wrapper key is a guess
        return _find_list(
            data,
            "contenttonies",
            "contentTonies",
            "content_tonies",
            "data",
            "items",
            "results",
            "tonies",
            "tonie",
            "figurines",
            "tonieFigurines",
        )

    async def patch_content_tonie(
        self, household_id: str, tonie_id: str, payload: JsonObject
    ) -> JsonObject:
        """PATCH /households/{hh}/contenttonies/{id} — e.g. lock to household."""
        return await self._patch(
            f"/households/{household_id}/contenttonies/{tonie_id}", payload
        )

    async def delete_content_tonie(self, household_id: str, tonie_id: str) -> None:
        """DELETE /households/{hh}/contenttonies/{id}."""
        await self._delete(f"/households/{household_id}/contenttonies/{tonie_id}")

    async def put_content_tonie_permission(
        self, household_id: str, tonie_id: str, permission_id: str, payload: JsonObject
    ) -> JsonObject:
        """PUT /households/{hh}/contenttonies/{id}/permissions/{pid}."""
        return await self._put(
            f"/households/{household_id}/contenttonies/{tonie_id}/permissions/{permission_id}",
            payload,
        )

    async def patch_content_tonie_permission(
        self, household_id: str, tonie_id: str, permission_id: str, payload: JsonObject
    ) -> JsonObject:
        """PATCH /households/{hh}/contenttonies/{id}/permissions/{pid}."""
        return await self._patch(
            f"/households/{household_id}/contenttonies/{tonie_id}/permissions/{permission_id}",
            payload,
        )

    async def get_content_tonie_permissions(
        self, household_id: str, tonie_id: str
    ) -> list[Any]:
        """GET /households/{hh}/contenttonies/{id}/permissions."""
        return await self._get_list(
            f"/households/{household_id}/contenttonies/{tonie_id}/permissions"
        )

    # ── /households/{id}/discs ────────────────────────────────────────────────

    async def get_discs(self, household_id: str) -> list[Any]:
        """GET /households/{hh}/discs — all content discs."""
        data = await self._get(f"/households/{household_id}/discs")
        return _find_list(data, "discs", "data", "items", "results")

    async def patch_disc(
        self, household_id: str, disc_id: str, payload: JsonObject
    ) -> JsonObject:
        """PATCH /households/{hh}/discs/{id} — e.g. lock disc."""
        return await self._patch(f"/households/{household_id}/discs/{disc_id}", payload)

    async def delete_disc(self, household_id: str, disc_id: str) -> None:
        """DELETE /households/{hh}/discs/{id}."""
        await self._delete(f"/households/{household_id}/discs/{disc_id}")

    async def put_disc_permission(
        self, household_id: str, disc_id: str, permission_id: str, payload: JsonObject
    ) -> JsonObject:
        """PUT /households/{hh}/discs/{id}/permissions/{pid}."""
        return await self._put(
            f"/households/{household_id}/discs/{disc_id}/permissions/{permission_id}",
            payload,
        )

    async def patch_disc_permission(
        self, household_id: str, disc_id: str, permission_id: str, payload: JsonObject
    ) -> JsonObject:
        """PATCH /households/{hh}/discs/{disc_pk}/permissions/{id}."""
        return await self._patch(
            f"/households/{household_id}/discs/{disc_id}/permissions/{permission_id}",
            payload,
        )

    # ── /households/{id}/tonie tune ───────────────────────────────────────────

    async def put_tonie_tune(
        self, household_id: str, tonie_id: str, tune_id: str
    ) -> JsonObject:
        """PUT /households/{hh}/tonie/{id}/tune/{tune_id} — apply Tune to Tonie."""
        return await self._put(
            f"/households/{household_id}/tonie/{tonie_id}/tune/{tune_id}", {}
        )

    async def delete_tonie_tune(self, household_id: str, tonie_id: str) -> None:
        """DELETE /households/{hh}/tonie/{id}/tune — remove active Tune."""
        await self._delete(f"/households/{household_id}/tonie/{tonie_id}/tune")

    # ── /file (audio upload) ──────────────────────────────────────────────────

    async def upload_file(self, file_data: bytes, filename: str) -> str:
        """Upload an audio file to the Tonie Cloud and return its file ID.

        The API does not accept the audio itself. POST /file returns a file ID
        plus a presigned S3 POST (url + form fields); the audio goes to S3.
        """
        ticket = await self._post("/file", {})
        file_id = ticket.get("fileId")
        request = ticket.get("request") or {}
        if not isinstance(file_id, str) or not request.get("url"):
            raise TonieCloudAPIError("POST /file returned no upload ticket")

        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "mp3"
        content_type = _AUDIO_CONTENT_TYPES.get(ext, "audio/mpeg")
        form = aiohttp.FormData()
        # S3 requires the policy fields before the file and rejects a second
        # auth mechanism, so no Tonie bearer header here.
        for key, value in (request.get("fields") or {}).items():
            form.add_field(key, value)
        form.add_field("file", file_data, filename=filename, content_type=content_type)
        async with self._session.post(
            request["url"], data=form, timeout=_UPLOAD_TIMEOUT
        ) as resp:
            if resp.status >= _HTTP_ERROR:
                body = await resp.text()
                raise TonieCloudAPIError(
                    f"S3 upload failed ({resp.status}): {body[:300]}"
                )
        return file_id

    async def upload_and_add_chapter(
        self,
        household_id: str,
        tonie_id: str,
        file_data: bytes,
        filename: str,
        title: str,
    ) -> JsonObject:
        """Upload an audio file and append it as a new chapter on a Creative Tonie.

        Three steps:
          1. POST /file  ->  file ID and presigned S3 POST
          2. POST to S3  ->  audio stored under that file ID
          3. PATCH /creativetonies/{id}  ->  append chapter referencing the file
        """
        file_id = await self.upload_file(file_data, filename)
        tonie = await self.get_creative_tonie(household_id, tonie_id)
        chapters = list(json_objects(tonie.get("chapters")))
        chapters.append(
            {
                "id": file_id,
                "file": file_id,
                "title": title or filename,
                "seconds": 0,
                "transcoding": False,
            }
        )
        return await self.patch_creative_tonie(
            household_id, tonie_id, {"chapters": chapters}
        )

    # ── /check-tune-status ────────────────────────────────────────────────────

    async def check_tune_status(self, payload: JsonObject) -> JsonObject:
        """POST /check-tune-status."""
        return await self._post("/check-tune-status", payload)

    # ── /box-item-previews ────────────────────────────────────────────────────

    async def get_box_item_previews(self) -> list[Any]:
        """GET /box-item-previews — preview data for toniebox items."""
        return await self._get_list("/box-item-previews")

    # ── /toniebox-setup ───────────────────────────────────────────────────────

    async def get_toniebox_setup(self, setup_id: str) -> JsonObject:
        """GET /toniebox-setup/{id}."""
        return await self._get_object(f"/toniebox-setup/{setup_id}")

    async def patch_toniebox_setup(
        self, setup_id: str, payload: JsonObject
    ) -> JsonObject:
        """PATCH /toniebox-setup/{id}."""
        return await self._patch(f"/toniebox-setup/{setup_id}", payload)

    async def patch_toniebox_setup_frontend_status(
        self, toniebox_id: str, payload: JsonObject
    ) -> JsonObject:
        """PATCH /toniebox-setup/{toniebox_id}/frontendstatus."""
        return await self._patch(
            f"/toniebox-setup/{toniebox_id}/frontendstatus", payload
        )

    async def create_toniebox_setup(
        self, setup_id: str, payload: JsonObject
    ) -> JsonObject:
        """POST /toniebox-setup/{id} — start automatic Toniebox setup."""
        return await self._post(f"/toniebox-setup/{setup_id}", payload)

    async def create_wifi_setup(self, setup_id: str, payload: JsonObject) -> JsonObject:
        """POST /wifi-setup/{id} — start Wi-Fi-only setup."""
        return await self._post(f"/wifi-setup/{setup_id}", payload)

    # ── /wifi-setup ───────────────────────────────────────────────────────────

    async def get_wifi_setup(self, setup_id: str) -> JsonObject:
        """GET /wifi-setup/{id}."""
        return await self._get_object(f"/wifi-setup/{setup_id}")

    async def patch_wifi_setup_frontend_status(
        self, toniebox_id: str, payload: JsonObject
    ) -> JsonObject:
        """PATCH /wifi-setup/{toniebox_id}/frontend-status."""
        return await self._patch(f"/wifi-setup/{toniebox_id}/frontend-status", payload)

    # ── /tunes-vouchers ───────────────────────────────────────────────────────

    async def redeem_voucher(self, code: str) -> JsonObject:
        """POST /tunes-vouchers/{code} — redeem a Tunes voucher."""
        return await self._post(f"/tunes-vouchers/{code}")

    # ── /contenttonieitems ────────────────────────────────────────────────────

    async def get_compatible_tunes_for_content_tonie(self, sales_id: str) -> list[Any]:
        """GET /contenttonieitems/{sales_id}/compatibletunes-item-sales-ids."""
        return await self._get_list(
            f"/contenttonieitems/{sales_id}/compatibletunes-item-sales-ids"
        )

    # ── /tunesitems ───────────────────────────────────────────────────────────

    async def get_compatible_content_tonies_for_tune(self, sales_id: str) -> list[Any]:
        """GET /tunesitems/{sales_id}/compatible-contenttonie-item-sales-ids."""
        return await self._get_list(
            f"/tunesitems/{sales_id}/compatible-contenttonie-item-sales-ids"
        )


async def _read_json(resp: aiohttp.ClientResponse) -> object:
    """Read the JSON body of a response."""
    try:
        data: object = await resp.json()
    except (aiohttp.ContentTypeError, ValueError) as err:
        raise TonieCloudAPIError("The Tonie Cloud answered without JSON") from err
    return data


def _find_list(data: object, *keys: str) -> list[Any]:
    """Return a list or the first one an object wraps, preferring `keys`."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for value in (*(data.get(key) for key in keys), *data.values()):
            if isinstance(value, list):
                return value
    return []


def _expect_object(data: object, path: str) -> JsonObject:
    """Return a JSON object or raise if the answer is something else."""
    if not isinstance(data, dict):
        raise TonieCloudAPIError(f"Unexpected answer from {path}")
    return data
