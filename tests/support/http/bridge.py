"""Route the in-process REST client of the watch sources through fake_subprocess.

Each fake serves `gh api -i <path>` calls. The client sends HTTP, so this bridge
turns each request into that call and the fake's output into an HTTP reply.
"""

from __future__ import annotations

from email.message import Message
import io
import re
from typing import TYPE_CHECKING, Self
from urllib.error import HTTPError

import pytest

from llm_prompts.watch.sources import rest

if TYPE_CHECKING:
    from collections.abc import Mapping
    from urllib.request import Request


class Reply:
    """A urlopen reply with a status, headers and body."""

    def __init__(
        self, status: int, headers: Mapping[str, str] | Message, body: str
    ) -> None:
        self.status = status
        self.headers = headers
        self._body = body.encode()

    def read(self) -> bytes:
        """Return the body."""
        return self._body

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None


@pytest.fixture(autouse=True)  # ruff: ignore[pytest-fixture-autouse]
def rest_over_fake_subprocess(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Serve REST requests from the test's fake_subprocess, where it uses one."""
    name = request.module.__name__
    if "fake_subprocess" not in request.fixturenames or name.endswith("test_rest"):
        return
    monkeypatch.setenv("GH_TOKEN", "test-token")
    rest.token.cache_clear()
    prefix = "https://api.github.com/"

    def urlopen(http_request: Request, timeout: float) -> Reply:
        argv = ["gh", "api", "-i", http_request.full_url.removeprefix(prefix)]
        etag = http_request.get_header("If-none-match")
        if etag:
            argv += ["-H", f"If-None-Match: {etag}"]
        fake = request.getfixturevalue("fake_subprocess")
        out = fake.run(argv, capture_output=True, text=True).stdout
        head, _, body = out.partition("\n\n")
        status_line, *lines = head.splitlines()
        status = int(re.match(r"HTTP/\S+ (\d+)", status_line)[1])  # type: ignore[index]
        headers = Message()
        for line in lines:
            name, _, value = line.partition(":")
            headers[name] = value.strip()
        if status >= 300:
            raise HTTPError(argv[3], status, "", headers, io.BytesIO(body.encode()))
        return Reply(status, headers, body)

    monkeypatch.setattr(rest, "urlopen", urlopen)
