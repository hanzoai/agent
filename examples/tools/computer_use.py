from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from agents import (
    Agent,
    AsyncComputer,
    Button,
    ComputerTool,
    Environment,
    ModelSettings,
    Runner,
    trace,
)

# Uncomment to see very verbose logs
# import logging
# logging.getLogger("openai.agents").setLevel(logging.DEBUG)
# logging.getLogger("openai.agents").addHandler(logging.StreamHandler())


async def main() -> None:
    async with LocalHanzoBrowserComputer() as computer:
        with trace("Computer use example"):
            agent = Agent(
                name="Browser user",
                instructions="You are a helpful agent.",
                tools=[ComputerTool(computer)],
                # Use the computer using model, and set truncation to auto because its required
                model="computer-use-preview",
                model_settings=ModelSettings(truncation="auto"),
            )
            result = await Runner.run(agent, "Search for SF sports news and summarize.")
            print(result.final_output)


CUA_KEY_TO_CDP_KEY: dict[str, str] = {
    "/": "Divide",
    "\\": "Backslash",
    "alt": "Alt",
    "arrowdown": "ArrowDown",
    "arrowleft": "ArrowLeft",
    "arrowright": "ArrowRight",
    "arrowup": "ArrowUp",
    "backspace": "Backspace",
    "capslock": "CapsLock",
    "cmd": "Meta",
    "ctrl": "Control",
    "delete": "Delete",
    "end": "End",
    "enter": "Enter",
    "esc": "Escape",
    "home": "Home",
    "insert": "Insert",
    "option": "Alt",
    "pagedown": "PageDown",
    "pageup": "PageUp",
    "shift": "Shift",
    "space": " ",
    "super": "Meta",
    "tab": "Tab",
    "win": "Meta",
}


class LocalHanzoBrowserComputer(AsyncComputer):
    """A computer implemented using native `hanzo-browser` (`@hanzo/browser`) over CDP."""

    def __init__(
        self,
        *,
        bin_path: str | None = None,
        start_url: str = "https://www.bing.com",
        headless: bool = False,
        command_timeout: float = 30.0,
    ) -> None:
        self._bin_path = bin_path or os.environ.get("HANZO_BROWSER_BIN")
        self._start_url = start_url
        self._headless = headless
        self._command_timeout = command_timeout
        self._resolved_bin: str | None = None
        self._started = False

    def _resolve_bin(self) -> str:
        if self._resolved_bin:
            return self._resolved_bin
        candidate = self._bin_path or shutil.which("hanzo-browser")
        if not candidate:
            raise FileNotFoundError(
                "hanzo-browser CLI not found on PATH. Install it with: bun add -g @hanzo/browser"
            )
        self._resolved_bin = candidate
        return candidate

    async def _run_cli(self, *args: str) -> str:
        exe = self._resolve_bin()
        proc = await asyncio.create_subprocess_exec(
            exe,
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._command_timeout
            )
        except asyncio.TimeoutError:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            raise TimeoutError(
                f"hanzo-browser {' '.join(args)} timed out after {self._command_timeout}s"
            ) from None
        except BaseException:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            raise
        if proc.returncode != 0:
            err = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(
                f"hanzo-browser {' '.join(args)} exited with {proc.returncode}: {err}"
            )
        return stdout.decode("utf-8", errors="replace").strip()

    async def __aenter__(self) -> LocalHanzoBrowserComputer:
        start_args = ["start", "--url", self._start_url]
        if self._headless:
            start_args.append("--headless")
        await self._run_cli(*start_args)
        self._started = True
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if self._started:
            self._started = False
            try:
                await self._run_cli("stop")
            except Exception:
                pass

    @property
    def environment(self) -> Environment:
        return "browser"

    @property
    def dimensions(self) -> tuple[int, int]:
        return (1024, 768)

    async def screenshot(self) -> str:
        """Capture only the viewport (not full_page) via `hanzo-browser screenshot`."""
        tmp_dir = tempfile.mkdtemp(prefix="hanzo-agent-shot-")
        shot_path = Path(tmp_dir) / "viewport.png"
        try:
            await self._run_cli("screenshot", str(shot_path))
            return base64.b64encode(shot_path.read_bytes()).decode("utf-8")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    async def _eval_js(self, expression: str) -> str:
        return await self._run_cli("eval", expression)

    async def click(self, x: int, y: int, button: Button = "left") -> None:
        btn_code = {"left": 0, "wheel": 1, "right": 2}.get(button, 0)
        expr = (
            f"(() => {{ const el = document.elementFromPoint({int(x)}, {int(y)});"
            f" if (!el) return false;"
            f" if (el instanceof HTMLElement) el.focus();"
            f" for (const t of ['mousedown','mouseup','click'])"
            f" el.dispatchEvent(new MouseEvent(t, {{bubbles:true,cancelable:true,"
            f"clientX:{int(x)},clientY:{int(y)},button:{btn_code}}}));"
            f" return true; }})()"
        )
        await self._eval_js(expr)

    async def double_click(self, x: int, y: int) -> None:
        expr = (
            f"(() => {{ const el = document.elementFromPoint({int(x)}, {int(y)});"
            f" if (!el) return false;"
            f" el.dispatchEvent(new MouseEvent('dblclick', {{bubbles:true,cancelable:true,"
            f"clientX:{int(x)},clientY:{int(y)},detail:2}}));"
            f" return true; }})()"
        )
        await self._eval_js(expr)

    async def scroll(self, x: int, y: int, scroll_x: int, scroll_y: int) -> None:
        await self.move(x, y)
        await self._eval_js(f"window.scrollBy({int(scroll_x)}, {int(scroll_y)})")

    async def type(self, text: str) -> None:
        payload = json.dumps(text)
        expr = (
            f"(() => {{ const t = {payload}; const el = document.activeElement;"
            " if (!el) return false;"
            " if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) {"
            " const proto = el instanceof HTMLTextAreaElement"
            " ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;"
            " const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;"
            " const start = el.selectionStart ?? el.value.length;"
            " const end = el.selectionEnd ?? el.value.length;"
            " const next = el.value.slice(0, start) + t + el.value.slice(end);"
            " if (setter) setter.call(el, next); else el.value = next;"
            " if (typeof el.setSelectionRange === 'function') {"
            " const pos = start + t.length; el.setSelectionRange(pos, pos); }"
            " el.dispatchEvent(new InputEvent('input', {bubbles:true,data:t,inputType:'insertText'}));"
            " return true; }"
            " if (el instanceof HTMLElement && el.isContentEditable) {"
            " if (document.execCommand && document.execCommand('insertText', false, t)) return true;"
            " el.textContent = (el.textContent || '') + t;"
            " el.dispatchEvent(new InputEvent('input', {bubbles:true,data:t,inputType:'insertText'}));"
            " return true; }"
            " return false; })()"
        )
        await self._eval_js(expr)

    async def wait(self) -> None:
        await asyncio.sleep(1)

    async def move(self, x: int, y: int) -> None:
        expr = (
            f"(() => {{ const el = document.elementFromPoint({int(x)}, {int(y)}) || document.body;"
            f" if (el) el.dispatchEvent(new MouseEvent('mousemove', {{bubbles:true,"
            f"clientX:{int(x)},clientY:{int(y)}}})); }})()"
        )
        await self._eval_js(expr)

    async def keypress(self, keys: list[str]) -> None:
        for key in keys:
            mapped_key = CUA_KEY_TO_CDP_KEY.get(key.lower(), key)
            await self._run_cli("press", mapped_key)

    async def drag(self, path: list[tuple[int, int]]) -> None:
        if not path:
            return
        coords = json.dumps([[int(px), int(py)] for px, py in path])
        expr = (
            f"(() => {{ const pts = {coords};"
            f" const first = pts[0], last = pts[pts.length - 1];"
            f" const target = document.elementFromPoint(first[0], first[1]) || document.body;"
            f" if (!target) return;"
            f" target.dispatchEvent(new MouseEvent('mousedown', {{bubbles:true,clientX:first[0],clientY:first[1]}}));"
            f" for (const p of pts.slice(1))"
            f" target.dispatchEvent(new MouseEvent('mousemove', {{bubbles:true,clientX:p[0],clientY:p[1]}}));"
            f" target.dispatchEvent(new MouseEvent('mouseup', {{bubbles:true,clientX:last[0],clientY:last[1]}}));"
            f" }})()"
        )
        await self._eval_js(expr)


if __name__ == "__main__":
    asyncio.run(main())
