"""Verify hanzoai/agent has zero Playwright/Selenium/Puppeteer deps and uses hanzo-browser."""

from __future__ import annotations

import asyncio
import base64
import re
from pathlib import Path

import pytest

from examples.tools.computer_use import LocalHanzoBrowserComputer

REPO_ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN_AUTOMATION_RE = re.compile(
    r"\b(playwright|puppeteer|selenium|browser[-_]use|chromedriver|geckodriver)\b",
    re.IGNORECASE,
)


def test_manifests_and_computer_use_free_of_competing_browser_deps() -> None:
    for rel in (
        "pyproject.toml",
        "uv.lock",
        "examples/README.md",
        "examples/tools/computer_use.py",
    ):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        match = FORBIDDEN_AUTOMATION_RE.search(text)
        assert match is None, f"Forbidden browser automation ref {match.group(0)!r} found in {rel}"


def test_local_hanzo_browser_computer_raises_when_cli_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("HANZO_BROWSER_BIN", raising=False)
    monkeypatch.setattr("shutil.which", lambda _name: None)
    computer = LocalHanzoBrowserComputer()
    with pytest.raises(FileNotFoundError, match="hanzo-browser"):
        computer._resolve_bin()


@pytest.mark.asyncio
async def test_local_hanzo_browser_computer_actions_and_screenshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []

    class FakeProc:
        def __init__(self, args: tuple[str, ...]) -> None:
            self.returncode = 0
            self._args = args

        async def communicate(self) -> tuple[bytes, bytes]:
            if len(self._args) >= 3 and self._args[1] == "screenshot":
                Path(self._args[2]).write_bytes(b"\x89PNG\r\n\x1a\nmock")
            return b"ok", b""

        def kill(self) -> None:
            pass

        async def wait(self) -> int:
            return 0

    async def fake_exec(*args: str, **_kwargs: object) -> FakeProc:
        calls.append(args)
        return FakeProc(args)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    async with LocalHanzoBrowserComputer(
        bin_path="/usr/local/bin/hanzo-browser",
        start_url="https://hanzo.ai",
        headless=True,
    ) as computer:
        assert computer.environment == "browser"
        assert computer.dimensions == (1024, 768)

        shot = await computer.screenshot()
        assert base64.b64decode(shot) == b"\x89PNG\r\n\x1a\nmock"

        await computer.click(10, 20, "left")
        await computer.double_click(15, 25)
        await computer.scroll(10, 20, 0, 200)
        await computer.type("hanzo")
        await computer.keypress(["enter", "arrowdown"])
        await computer.drag([(0, 0), (50, 50)])

    assert calls[0] == (
        "/usr/local/bin/hanzo-browser",
        "start",
        "--url",
        "https://hanzo.ai",
        "--headless",
    )
    assert calls[1][0:2] == ("/usr/local/bin/hanzo-browser", "screenshot")
    # Temporary screenshot directory must be cleaned up after screenshot()
    assert not Path(calls[1][2]).exists()
    click_calls = [c for c in calls if len(c) >= 3 and c[1] == "eval" and "mousedown" in c[2]]
    assert click_calls and "el.focus()" in click_calls[0][2]
    type_calls = [
        c for c in calls if len(c) >= 3 and c[1] == "eval" and 'const t = "hanzo"' in c[2]
    ]
    assert len(type_calls) == 1
    assert "HTMLInputElement" in type_calls[0][2]
    assert "isContentEditable" in type_calls[0][2]
    assert not any(len(c) >= 2 and c[1] == "type" for c in calls)
    assert ("/usr/local/bin/hanzo-browser", "press", "Enter") in calls
    assert ("/usr/local/bin/hanzo-browser", "press", "ArrowDown") in calls
    assert calls[-1] == ("/usr/local/bin/hanzo-browser", "stop")


@pytest.mark.asyncio
async def test_local_hanzo_browser_computer_propagates_cli_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FailingProc:
        returncode = 1

        async def communicate(self) -> tuple[bytes, bytes]:
            return b"", b"session not running"

        def kill(self) -> None:
            pass

        async def wait(self) -> int:
            return 1

    async def fake_exec(*_args: str, **_kwargs: object) -> FailingProc:
        return FailingProc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    computer = LocalHanzoBrowserComputer(bin_path="/usr/local/bin/hanzo-browser")
    with pytest.raises(RuntimeError, match="session not running"):
        await computer.type("boom")


@pytest.mark.asyncio
async def test_local_hanzo_browser_computer_kills_subprocess_on_cancel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class SlowProc:
        def __init__(self) -> None:
            self.returncode: int | None = None
            self.killed = False
            self.waited = False

        async def communicate(self) -> tuple[bytes, bytes]:
            await asyncio.sleep(10)
            return b"", b""

        def kill(self) -> None:
            self.killed = True
            self.returncode = -9

        async def wait(self) -> int:
            self.waited = True
            return -9

    proc = SlowProc()

    async def fake_exec(*_args: str, **_kwargs: object) -> SlowProc:
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    computer = LocalHanzoBrowserComputer(bin_path="/usr/local/bin/hanzo-browser")

    task = asyncio.create_task(computer._run_cli("status"))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert proc.killed is True
    assert proc.waited is True
