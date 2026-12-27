"""Tonie Cloud client: login error classification, token refresh, requests."""

from __future__ import annotations

import asyncio
import inspect
import re
from unittest.mock import MagicMock

import aiohttp
import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.toniebox import tonie_client
from custom_components.toniebox.tonie_client import (
    TonieCloudAPIError,
    TonieCloudAuthError,
    TonieCloudClient,
    TonieCloudConnectionError,
)

from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

TOKEN_URL = tonie_client._TOKEN_URL
API = tonie_client._API_BASE
TOKEN = {"access_token": "token-1", "refresh_token": "refresh-1", "expires_in": 300}


@pytest.fixture
def client(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> TonieCloudClient:
    """A real client on top of the mocked aiohttp session."""
    return TonieCloudClient("parent@example.com", "secret", async_get_clientsession(hass))


async def test_authenticate(client: TonieCloudClient, aioclient_mock: AiohttpClientMocker) -> None:
    """A successful login stores the tokens and notifies listeners."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    listener = MagicMock()
    client.add_token_listener(listener)
    await client.authenticate()
    assert client.access_token == "token-1"
    assert client.refresh_token == "refresh-1"
    assert 230 < client.seconds_until_token_refresh() <= 240
    listener.assert_called_once_with("token-1")
    client.remove_token_listener(listener)
    assert client._token_listeners == []


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"status": 401, "text": "invalid_grant"}, TonieCloudAuthError),
        ({"status": 400, "text": "invalid_grant"}, TonieCloudAuthError),
        ({"status": 503, "text": "Service Unavailable"}, TonieCloudConnectionError),
        ({"status": 429, "text": "slow down"}, TonieCloudConnectionError),
        ({"exc": aiohttp.ClientConnectionError("DNS timeout")}, TonieCloudConnectionError),
        ({"exc": TimeoutError()}, TonieCloudConnectionError),
    ],
)
async def test_authenticate_errors(
    client: TonieCloudClient, aioclient_mock: AiohttpClientMocker, kwargs: dict, error: type
) -> None:
    """Only a rejected login is an auth error; outages are transient."""
    aioclient_mock.post(TOKEN_URL, **kwargs)
    with pytest.raises(error):
        await client.authenticate()
    # A transient error is still a TonieCloudAPIError for generic handlers.
    assert issubclass(TonieCloudConnectionError, TonieCloudAPIError)


async def test_token_listener_errors_are_contained(
    client: TonieCloudClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """A failing listener does not break the login."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    client.add_token_listener(MagicMock(side_effect=RuntimeError))
    await client.authenticate()
    assert client.access_token == "token-1"


async def test_refresh_token(client: TonieCloudClient, aioclient_mock: AiohttpClientMocker) -> None:
    """The refresh token is used; failures fall back to a password login."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    await client.async_refresh_token()  # no refresh token yet → password login
    assert client.access_token == "token-1"

    aioclient_mock.clear_requests()
    aioclient_mock.post(TOKEN_URL, json={"access_token": "token-2", "expires_in": 300})
    await client.async_refresh_token()
    assert client.access_token == "token-2"
    assert client.refresh_token == "refresh-1"  # kept when not rotated
    assert aioclient_mock.mock_calls[-1][2]["grant_type"] == "refresh_token"


@pytest.mark.parametrize(
    "kwargs", [{"status": 400}, {"exc": aiohttp.ClientConnectionError()}]
)
async def test_refresh_falls_back_to_login(
    client: TonieCloudClient, aioclient_mock: AiohttpClientMocker, kwargs: dict
) -> None:
    """An expired refresh token or a hiccup leads to a password login."""
    client._refresh_token = "expired"
    calls = 0

    async def token(method, url, data):
        nonlocal calls
        calls += 1
        if data["grant_type"] == "refresh_token":
            return AiohttpClientMockResponseFactory(**kwargs)
        return AiohttpClientMockResponseFactory(json=TOKEN)

    aioclient_mock.post(TOKEN_URL, side_effect=token)
    await client.async_refresh_token()
    assert calls == 2
    assert client.access_token == "token-1"


def AiohttpClientMockResponseFactory(**kwargs):  # noqa: N802 - mirrors the class
    """Build a mock response for side_effect handlers."""
    from pytest_homeassistant.test_util.aiohttp import (
        AiohttpClientMockResponse,
    )

    return AiohttpClientMockResponse("post", TOKEN_URL, **kwargs)


async def test_get_reauthenticates_on_401(
    client: TonieCloudClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """An expired session is renewed once and the request repeated."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    await client.authenticate()
    responses = iter([AiohttpClientMockResponseFactory(status=401),
                      AiohttpClientMockResponseFactory(json={"uuid": "u1"})])

    async def me(method, url, data):
        return next(responses)

    aioclient_mock.get(f"{API}/me", side_effect=me)
    assert await client.get_user_uuid() == "u1"
    assert await client.get_user_uuid() == "u1"  # cached


async def test_user_uuid_unavailable(
    client: TonieCloudClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """Without /me there is no user UUID (and no exception)."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    aioclient_mock.get(f"{API}/me", status=500)
    assert await client.get_user_uuid() is None


async def test_graphql(client: TonieCloudClient, aioclient_mock: AiohttpClientMocker) -> None:
    """GraphQL renews an expired session and raises on HTTP errors."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    responses = iter([
        AiohttpClientMockResponseFactory(status=401),
        AiohttpClientMockResponseFactory(json={"data": {"x": 1}}),
        AiohttpClientMockResponseFactory(status=500, text="boom"),
    ])

    async def graphql(method, url, data):
        return next(responses)

    aioclient_mock.post(f"{API}/graphql", side_effect=graphql)
    assert await client.graphql_query("{ x }", {"a": 1}) == {"data": {"x": 1}}
    with pytest.raises(aiohttp.ClientResponseError):
        await client.graphql_query("{ x }")


async def test_chapter_helpers(client: TonieCloudClient, aioclient_mock: AiohttpClientMocker) -> None:
    """Sorting, moving and removing chapters patch the full chapter list."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    chapters = [
        {"id": "b", "title": "Beta", "file": "2.mp3"},
        {"id": "a", "title": "alpha", "file": "1.mp3"},
    ]
    aioclient_mock.get(re.compile(r"/creativetonies/ct1$"), json={"chapters": chapters})
    aioclient_mock.patch(re.compile(r"/creativetonies/ct1$"), json={})

    def patched() -> list[str]:
        return [c["id"] for c in aioclient_mock.mock_calls[-1][2]["chapters"]]

    for sort_by, expected in (("title", ["a", "b"]), ("filename", ["a", "b"]), ("date", ["a", "b"])):
        await client.sort_chapters("hh1", "ct1", sort_by)
        assert patched() == expected
    await client.sort_chapters("hh1", "ct1", "random")
    assert sorted(patched()) == ["a", "b"]

    await client.move_chapter("hh1", "ct1", "a", "up")
    assert patched() == ["a", "b"]
    calls = len(aioclient_mock.mock_calls)
    await client.move_chapter("hh1", "ct1", "b", "up")  # already first
    assert len(aioclient_mock.mock_calls) == calls + 1  # only the GET
    await client.move_chapter("hh1", "ct1", "b", "down")
    assert patched() == ["a", "b"]
    with pytest.raises(TonieCloudAPIError):
        await client.move_chapter("hh1", "ct1", "zzz", "up")

    await client.remove_chapter("hh1", "ct1", "a")
    assert patched() == ["b"]
    await client.clear_chapters("hh1", "ct1")
    assert patched() == []


async def test_sort_random_single_chapter(
    client: TonieCloudClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """Nothing to shuffle with one chapter: no PATCH."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    aioclient_mock.get(re.compile(r"/creativetonies/ct1$"), json={"chapters": [{"id": "a"}]})
    await client.sort_chapters("hh1", "ct1", "random")
    assert [c[0].lower() for c in aioclient_mock.mock_calls] == ["post", "get"]


async def test_upload_and_add_chapter(
    client: TonieCloudClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """Upload: ticket, S3 POST, then the chapter is appended."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    aioclient_mock.post(
        f"{API}/file",
        json={"fileId": "f1", "request": {"url": "https://s3.example/upload", "fields": {"key": "f1"}}},
    )
    aioclient_mock.post("https://s3.example/upload", status=204)
    aioclient_mock.get(re.compile(r"/creativetonies/ct1$"), json={"chapters": []})
    aioclient_mock.patch(re.compile(r"/creativetonies/ct1$"), json={"ok": True})
    assert await client.upload_and_add_chapter("hh1", "ct1", b"ID3", "song.ogg", "") == {"ok": True}
    assert aioclient_mock.mock_calls[-1][2] == {
        "chapters": [{"id": "f1", "file": "f1", "title": "song.ogg", "seconds": 0, "transcoding": False}]
    }


@pytest.mark.parametrize(
    ("ticket", "s3_status"),
    [({"fileId": None}, 204), ({"fileId": "f1", "request": {"url": "https://s3.example/upload"}}, 403)],
)
async def test_upload_errors(
    client: TonieCloudClient, aioclient_mock: AiohttpClientMocker, ticket: dict, s3_status: int
) -> None:
    """A missing ticket or a rejected S3 upload raise TonieCloudAPIError."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    aioclient_mock.post(f"{API}/file", json=ticket)
    aioclient_mock.post("https://s3.example/upload", status=s3_status, text="denied")
    with pytest.raises(TonieCloudAPIError):
        await client.upload_file(b"data", "noext")


def _dummy(param: inspect.Parameter):
    """A plausible argument for an API wrapper parameter."""
    if param.default is not inspect.Parameter.empty:
        return param.default
    annotation = str(param.annotation)
    if annotation.startswith("dict"):
        return {}
    if annotation.startswith("list"):
        return []
    if annotation.startswith("bytes"):
        return b"data"
    if annotation.startswith("int"):
        return 1
    if annotation.startswith("bool"):
        return True
    return "x1"


@pytest.mark.parametrize(
    "payload", [{"results": [], "households": [], "creativetonies": []}, []]
)
async def test_api_wrappers(
    client: TonieCloudClient, aioclient_mock: AiohttpClientMocker, payload
) -> None:
    """Every REST wrapper builds a request and unwraps the answer."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    for method in ("get", "post", "put", "patch", "delete"):
        aioclient_mock.request(method, re.compile(r"^https://api\.prod\.tcs\.toys/"), json=payload)
    aioclient_mock.post("https://s3.example/upload", status=204)

    skip = {"authenticate", "async_refresh_token", "graphql_query", "sort_chapters",
            "move_chapter", "remove_chapter", "upload_file", "upload_and_add_chapter",
            "get_user_uuid"}
    called = 0
    for name, member in vars(TonieCloudClient).items():
        if name.startswith("_") or name in skip or not inspect.iscoroutinefunction(member):
            continue
        params = list(inspect.signature(member).parameters.values())[1:]
        try:
            await getattr(client, name)(*[_dummy(p) for p in params])
        except (AttributeError, TonieCloudAPIError):
            # A wrapper that expects a dict answer got the list variant.
            assert payload == []
        called += 1
    assert called > 60


async def test_parallel_requests_renew_the_session_once(
    client: TonieCloudClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """Requests that are rejected together share one new login."""
    logins = 0

    async def token(method, url, data):
        nonlocal logins
        logins += 1
        return AiohttpClientMockResponseFactory(json={**TOKEN, "access_token": f"token-{logins}"})

    aioclient_mock.post(TOKEN_URL, side_effect=token)
    await client.authenticate()
    both_sent = asyncio.Barrier(2)

    async def tonies(method, url, data):
        if client.access_token == "token-1":
            await both_sent.wait()
            return AiohttpClientMockResponseFactory(status=401)
        return AiohttpClientMockResponseFactory(json=[{"id": "t1"}])

    aioclient_mock.get(f"{API}/households/hh/creativetonies", side_effect=tonies)
    answers = await asyncio.gather(
        client.get_creative_tonies("hh"), client.get_creative_tonies("hh")
    )
    assert answers == [[{"id": "t1"}], [{"id": "t1"}]]
    assert logins == 2


async def test_parallel_requests_renew_an_expired_token_once(
    client: TonieCloudClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """Requests that find the token expired wait for the same renewal."""
    async def token(method, url, data):
        await asyncio.sleep(0.01)  # the other requests get their turn
        return AiohttpClientMockResponseFactory(json=TOKEN)

    aioclient_mock.post(TOKEN_URL, side_effect=token)
    aioclient_mock.get(f"{API}/households/hh/creativetonies", json=[])
    await client.authenticate()
    client._token_expires_at = 0
    await asyncio.gather(*(client.get_creative_tonies("hh") for _ in range(4)))
    grants = [
        call[2]["grant_type"] for call in aioclient_mock.mock_calls if str(call[1]) == TOKEN_URL
    ]
    assert grants == ["password", "refresh_token"]


async def test_change_renews_the_session(
    client: TonieCloudClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """A change is repeated with a new session too, and may be answered without a body."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    await client.authenticate()
    responses = iter([
        AiohttpClientMockResponseFactory(status=401),
        AiohttpClientMockResponseFactory(status=200, text=""),
    ])

    async def patch_box(method, url, data):
        return next(responses)

    aioclient_mock.patch(f"{API}/households/hh/tonieboxes/tb", side_effect=patch_box)
    assert await client.patch_toniebox("hh", "tb", {"maxVolume": 50}) == {}


@pytest.mark.parametrize("answer", [[], {}, {"access_token": None}])
async def test_login_without_token(
    client: TonieCloudClient, aioclient_mock: AiohttpClientMocker, answer: object
) -> None:
    """A login answer without a token is an outage, not a wrong password."""
    aioclient_mock.post(TOKEN_URL, json=answer)
    with pytest.raises(TonieCloudConnectionError):
        await client.authenticate()


@pytest.mark.parametrize("answer", [{"json": {"creativetonies": "?"}}, {"text": "<html>"}])
async def test_unexpected_answer(
    client: TonieCloudClient, aioclient_mock: AiohttpClientMocker, answer: dict
) -> None:
    """An answer of the wrong shape is an API error, never an empty list."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    aioclient_mock.get(f"{API}/households/hh/creativetonies", **answer)
    with pytest.raises(TonieCloudAPIError):
        await client.get_creative_tonies("hh")


async def test_list_missing_from_answer(
    client: TonieCloudClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """An object without the list is a failed request, not an empty household."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    aioclient_mock.get(f"{API}/households/hh1/tonieboxes", json={"message": "busy"})
    with pytest.raises(TonieCloudAPIError):
        await client.get_tonieboxes("hh1")
    aioclient_mock.get(f"{API}/households/hh1/creativetonies", json={"creativetonies": []})
    assert await client.get_creative_tonies("hh1") == []
