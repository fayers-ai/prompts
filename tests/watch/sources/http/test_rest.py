"""Tests for the in-process GitHub REST client used by the watch sources."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING
from urllib.error import HTTPError, URLError

import pytest
from support.http.bridge import Reply

from llm_prompts.watch.core.source import AuthError, WatchError
from llm_prompts.watch.sources import rest

pytestmark = pytest.mark.usefixtures("clean_token")

if TYPE_CHECKING:
    from urllib.request import Request

    from conftest import FakeSubprocess


@pytest.fixture
def clean_token(monkeypatch: pytest.MonkeyPatch) -> None:
    rest.token.cache_clear()
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_HOST", raising=False)


def http_error(
    code: int, headers: dict[str, str] | None = None, body: bytes = b""
) -> HTTPError:
    return HTTPError("u", code, "x", headers or {}, io.BytesIO(body))  # type: ignore[arg-type]


def capture(monkeypatch: pytest.MonkeyPatch) -> list[Request]:
    seen: list[Request] = []

    def urlopen(request: Request, timeout: float) -> Reply:
        seen.append(request)
        return Reply(200, {"Etag": '"a"'}, "[1]")

    monkeypatch.setattr(rest, "urlopen", urlopen)
    return seen


def test_sends_request_with_token_read_once(
    monkeypatch: pytest.MonkeyPatch, fake_subprocess: FakeSubprocess
) -> None:
    fake_subprocess.on("gh", "auth", "token", stdout="tok\n")
    seen = capture(monkeypatch)
    response = rest.conditional_get("repos/o/r/pulls?x=1", '"old"')
    rest.conditional_get("b", None)
    assert response == rest.Response(200, {"etag": '"a"'}, "[1]")
    assert seen[0].full_url == "https://api.github.com/repos/o/r/pulls?x=1"
    assert seen[0].get_header("Authorization") == "Bearer tok"
    assert seen[0].get_header("If-none-match") == '"old"'
    assert len(fake_subprocess.matching("gh", "auth", "token")) == 1


def test_environment_token_and_enterprise_host(
    monkeypatch: pytest.MonkeyPatch, fake_subprocess: FakeSubprocess
) -> None:
    monkeypatch.setenv("GH_TOKEN", "envtok")
    monkeypatch.setenv("GH_HOST", "ghe.example.com")
    seen = capture(monkeypatch)
    rest.conditional_get("repos/o/r", None)
    assert seen[0].full_url == "https://ghe.example.com/api/v3/repos/o/r"
    assert seen[0].get_header("Authorization") == "Bearer envtok"
    assert not fake_subprocess.matching("gh")


@pytest.mark.parametrize("code", [304, 404])
def test_error_statuses_become_responses(
    monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    monkeypatch.setenv("GH_TOKEN", "t")

    def urlopen(request: Request, timeout: float) -> Reply:
        raise http_error(code, {"ETag": '"e"'})

    monkeypatch.setattr(rest, "urlopen", urlopen)
    assert rest.conditional_get("a", '"e"') == rest.Response(code, {"etag": '"e"'}, "")


def test_transient_failure_is_retried_then_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GH_TOKEN", "t")
    monkeypatch.setattr(rest, "RETRY_DELAY_SECONDS", 0)
    replies: list[Exception] = [http_error(502), URLError("reset")]

    def urlopen(request: Request, timeout: float) -> Reply:
        if replies:
            raise replies.pop(0)
        return Reply(200, {}, "ok")

    monkeypatch.setattr(rest, "urlopen", urlopen)
    assert rest.conditional_get("a", None).body == "ok"

    def down(request: Request, timeout: float) -> Reply:
        raise URLError("down")

    monkeypatch.setattr(rest, "urlopen", down)
    with pytest.raises(WatchError):
        rest.conditional_get("a", None)


def test_unreachable_message_names_the_last_http_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GH_TOKEN", "t")
    monkeypatch.setattr(rest, "RETRY_DELAY_SECONDS", 0)

    def down(request: Request, timeout: float) -> Reply:
        raise http_error(503)

    monkeypatch.setattr(rest, "urlopen", down)
    with pytest.raises(WatchError, match=r"unreachable \(HTTP 503\)"):
        rest.conditional_get("a", None)


def test_unreachable_message_names_the_network_error_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GH_TOKEN", "t")
    monkeypatch.setattr(rest, "RETRY_DELAY_SECONDS", 0)

    def down(request: Request, timeout: float) -> Reply:
        raise URLError("connection reset")

    monkeypatch.setattr(rest, "urlopen", down)
    with pytest.raises(WatchError, match=r"unreachable \(connection reset\)"):
        rest.conditional_get("a", None)


def test_unreachable_message_says_when_the_request_timed_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GH_TOKEN", "t")
    monkeypatch.setattr(rest, "RETRY_DELAY_SECONDS", 0)

    def down(request: Request, timeout: float) -> Reply:
        raise TimeoutError

    monkeypatch.setattr(rest, "urlopen", down)
    with pytest.raises(WatchError, match=r"unreachable \(timed out\)"):
        rest.conditional_get("a", None)


def test_missing_gh_raises_watch_error(fake_subprocess: FakeSubprocess) -> None:
    fake_subprocess.on("gh", "auth", "token", returncode=1, stderr="not logged in")
    with pytest.raises(WatchError):
        rest.conditional_get("a", None)


def test_absolute_next_link_is_followed_and_foreign_host_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GH_TOKEN", "tok")
    host, e = "https://api.github.com/", {"Etag": '"a"'}
    p2 = f"{host}repositories/1/runs?page=2"
    link = {**e, "Link": f'<{p2}>; rel="next"'}
    pages = {f"{host}r": (link, '[{"n": 1}]'), p2: (e, '[{"n": 2}]')}
    monkeypatch.setattr(
        rest, "urlopen", lambda request, timeout: Reply(200, *pages[request.full_url])
    )
    assert rest.CachedRest()._get_all("r") == [{"n": 1}, {"n": 2}]
    with pytest.raises(WatchError):
        rest.conditional_get("https://evil.example.com/x", None)


def test_a_401_raises_a_token_rejected_error_with_the_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GH_TOKEN", "t")

    def urlopen(request: Request, timeout: float) -> Reply:
        raise http_error(401, body=b'{"message": "Bad credentials"}')

    class Stub(rest.CachedRest):
        def describe(self) -> str:
            return "acme/widgets#5"

    monkeypatch.setattr(rest, "urlopen", urlopen)
    with pytest.raises(
        AuthError, match="GitHub token rejected: HTTP 401 Bad credentials"
    ):
        Stub()._get("a")


def test_a_gh_that_is_not_logged_in_is_a_token_rejection(
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on("gh", "auth", "token", returncode=1, stderr="not logged in")
    with pytest.raises(AuthError, match="GitHub token rejected"):
        rest.conditional_get("a", None)
