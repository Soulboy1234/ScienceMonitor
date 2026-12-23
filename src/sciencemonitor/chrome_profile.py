"""One dedicated, persistent browser profile. Never attach to a user's regular Chrome."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from threading import Event, Lock, Thread
from contextlib import asynccontextmanager
from pathlib import Path

LOGIN_URL = "https://agupubs.onlinelibrary.wiley.com/"


class BrowserFailure(Exception):
    """Only reason codes may leave the browser layer."""


def profile_path():
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    return base / "ScienceMonitor" / "WeeklyChrome"


@asynccontextmanager
async def browser_context():
    from playwright.async_api import async_playwright

    profile = profile_path()
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    if (profile / "SingletonLock").is_symlink():
        raise BrowserFailure("profile_busy")
    # Set the viewer preference on first use only. Do not edit a live Chrome profile.
    prefs = profile / "Default" / "Preferences"
    prefs.parent.mkdir(exist_ok=True)
    try:
        with prefs.open("x", encoding="utf-8") as f:
            json.dump({"plugins": {"always_open_pdf_externally": True}}, f)
    except FileExistsError:
        pass
    async with async_playwright() as pw:
        context = await pw.chromium.launch_persistent_context(
            str(profile), channel="chrome", headless=False, accept_downloads=True,
            chromium_sandbox=True, timeout=15000, no_viewport=True,
        )
        try:
            yield context
        finally:
            await context.close()


async def login(url=LOGIN_URL, ready=None, stop=None):
    async with browser_context() as context:
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto(url, wait_until="commit", timeout=20000)
        if ready and context.pages:
            ready.set_result(True)
        while context.pages and not (stop and stop.is_set()):
            await asyncio.sleep(0.4)


_login_lock, _login_stop, _login_thread = Lock(), Event(), None


def open_login(*, close=False):
    global _login_thread
    from concurrent.futures import Future

    ready = Future()

    def run():
        try:
            asyncio.run(login(ready=ready, stop=_login_stop))
        except Exception:
            if not ready.done():
                ready.set_result(False)

    with _login_lock:
        running = _login_thread and _login_thread.is_alive()
        if close:
            if running:
                _login_stop.set()
                _login_thread.join(timeout=10)
                if _login_thread.is_alive():
                    raise RuntimeError("专用窗口仍在关闭，请稍后再试。")
            return {"kind": "ok", "title": "登录窗口已关闭", "message": "周报将复用专用 Chrome 中仍有效的登录状态。"}
        if running:
            raise RuntimeError("请使用已打开的专用 Chrome 窗口，登录后点「结束登录并关窗」。")
        _login_stop.clear()
        _login_thread = Thread(target=run, daemon=True, name="weekly-chrome-login")
        _login_thread.start()
    if not ready.result(timeout=40):
        raise RuntimeError("专用 Chrome 无法启动。请检查是否已安装 Chrome，或关闭占用专用窗口的任务。")
    return {"kind": "ok", "title": "已打开专用 Chrome", "message": "请完成机构登录并关闭专用窗口，再生成周报。"}
