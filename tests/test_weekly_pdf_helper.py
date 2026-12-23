"""Exercise the optional extension against local fixtures in isolated Chromium."""
from pathlib import Path
import json
import time

import pytest
from playwright.sync_api import sync_playwright

from sciencemonitor.publisher_browser import PUBLISHERS

HELPER = Path(__file__).parents[1] / "src/sciencemonitor/ui_assets/chrome_helper"


def test_helper_permissions_exclude_logins_and_arbitrary_sites():
    manifest = json.loads((HELPER / "manifest.json").read_text())
    domains = {host for group in PUBLISHERS.values() for host in group} - {"wiley.com", "agu.org"}
    assert set(manifest["host_permissions"]) == {"https://*."+host+"/*" for host in domains}
    assert set(manifest["permissions"]) == {"downloads", "scripting"}
    assert set(manifest["content_scripts"][0]["matches"]) == {"http://127.0.0.1/*", "http://localhost/*"}


def test_authorized_click_once_from_actual_chrome_extension(tmp_path):
    base = "http://127.0.0.1:48765"
    publisher = "https://weekly-fixture.nature.com"
    panel = """<html><head><meta name="sciencemonitor-ui" content="config-ui"></head>
        <body><form action="/run-report?token=test" method="post">
        <button data-task-trigger="weekly-report">Run</button></form>
        <strong data-pdf-mode></strong><span data-pdf-helper-info></span></body></html>"""
    article = """<meta name="citation_doi" content="10.1038/demo"><main>
        <button onclick="fetch('/bad')">Supplement PDF</button>
        <button onclick="fetch('/clicked')">Download PDF</button></main>"""
    visited = []
    def respond(route):
        url = route.request.url
        if route.request.method == "POST":
            return route.fulfill(content_type="text/html", body="<html>Accepted</html>")
        if url.startswith(base):
            return route.fulfill(content_type="text/html", body=panel)
        if url.startswith(publisher):
            visited.append(url)
            return route.fulfill(content_type="text/html", body=article)
        return route.abort()

    with sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("Chromium is required for extension integration tests")
        with pw.chromium.launch_persistent_context(str(tmp_path/"browser"), channel="chromium", headless=True,
                args=["--host-resolver-rules=MAP * ~NOTFOUND", f"--disable-extensions-except={HELPER}", f"--load-extension={HELPER}"]) as ctx:
            ctx.route("**/*", respond)
            page = ctx.pages[0]
            page.goto(base + "/?token=test")
            page.get_by_text("PDF 助手已连接", exact=False).wait_for(timeout=4000)
            with page.expect_request("**/run-report?token=test", timeout=4000) as submitted:
                page.get_by_text("Run").click()
            page.goto(base+"/?token=test&submitted=1#weekly-report")
            page.get_by_text("PDF 助手已连接", exact=False).wait_for(timeout=4000)
            marker = page.evaluate("sessionStorage.getItem('sciencemonitor-weekly-pdf')")
            assert marker and len(marker) == 32 and marker in submitted.value.post_data
            job = dict(doi="10.1038/demo", article=publisher+"/article", link="", expires=time.time()+15, marker=marker)
            def send(request):
                page.evaluate("""request => window.dispatchEvent(new CustomEvent("sciencemonitor-pdf",
                    { detail: JSON.stringify(request) }))""", request)
            send(dict(job, marker="invalid", article=publisher+"/wrong"))
            send(dict(job, expires=0, article=publisher+"/expired"))
            with ctx.expect_event("request", predicate=lambda req: req.url.endswith("/clicked"), timeout=7500):
                send(job)
                send(job)
            assert visited.count(publisher+"/article") == 1
            assert not any(url.endswith(("/bad", "/wrong", "/expired")) for url in visited)
