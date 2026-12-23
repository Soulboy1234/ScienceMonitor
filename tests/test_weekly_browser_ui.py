"""Browser tests use intercepted requests and an ephemeral Chromium profile."""
import asyncio
from pathlib import Path

import pytest

from sciencemonitor.config_ui_review import _sample_rendered_html
from sciencemonitor.config_ui_result_cards import render_weekly_report_status_card
from sciencemonitor.publisher_browser import ArticleVisit, PUBLISHERS, BrowserFailure
from sciencemonitor.source_backoff import SourcePolicy


def test_visible_current_title_and_host_panel():
    job = dict(status="running", stage="summary_generation", step="生成单篇总结", message="正在模型分析。",
               summary_current_title="JGR · <title>", summary_current_journal="JGR",
               run_stats=dict(source_failures_by_host={"doi.org": {"access_denied": 1}}))
    html = render_weekly_report_status_card(job)
    assert html.index("正在模型分析") < html.index("当前单篇：JGR · &lt;title&gt;") < html.index("任务概况")
    assert "JGR · JGR" not in html and '<details class="status-host-details"' not in html
    assert 'data-host-diagnostics' in html and "按主机查看失败与跳过诊断" in html
    assert "当前单篇" not in render_weekly_report_status_card(dict(job, stage="report_render"))


def test_progress_across_real_ui_polls(tmp_path):
    from playwright.sync_api import sync_playwright
    html = tmp_path / "status.html"
    html.write_text(_sample_rendered_html(Path(__file__).parents[1]))
    with sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("Chromium is required for the UI profile")
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 720, "height": 780})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script("""(() => {
          window.setInterval = (fn, ms) => { if (ms === 3000) window.tick = fn; return 1; };
          window.fetch = async () => new Response(JSON.stringify({report_job: window.job || {}}));
        })()""")
        page.goto(html.as_uri() + "#weekly-report")
        assert not errors, errors
        panel = page.locator("[data-host-diagnostics]")
        assert panel.is_hidden()
        hosts = {f"journal-{i}.example": {"access_denied": 1} for i in range(40)}
        job = dict(status="running", stage="summary_generation", summary_current_title="Solar wind",
                   summary_current_journal="JGR", step="生成单篇总结", message="正在模型分析。",
                   run_stats=dict(source_failures_by_host=hosts), source_messages=["示例期刊 · 40/40"])
        def refresh(**changes):
            page.evaluate("data => { window.job = data; return window.tick(); }", dict(job, **changes))
        refresh()
        assert panel.is_visible()
        assert "JGR · Solar wind" in page.locator(".status-current-paper").inner_text()
        assert "40/40" in page.locator("[data-fetch-diagnostics]").inner_text()
        panel.locator("ul").evaluate("el => {el.focus(); el.scrollTop = 85; window.reading = el;}")
        for i in range(4):
            hosts["journal-0.example"]["access_denied"] = i + 2
            refresh(summary_current_title="GOLD " + "extended" * (28 + i))
            assert panel.locator("ul").evaluate(
                "el => el === window.reading && el.scrollTop === 85 && el === document.activeElement")
            assert page.locator(".status-current-paper").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        assert "5" in panel.locator("li").first.inner_text()
        refresh(stage="report_render", step="综合周报")
        assert not page.locator(".status-current-paper").count()
        refresh(status="error", message="已中断")
        assert not page.locator(".status-current-paper").count()
        refresh(stage="fetching", current_source="jgr", current_journal="JGR", run_stats={}, source_messages=[])
        assert panel.is_hidden() and "JGR" in page.locator(".status-operation-source").inner_text()
        browser.close()


def test_all_publishers_click_an_article_link_and_reject_login():
    from playwright.async_api import async_playwright

    async def scenario():
        async with async_playwright() as pw:
            if not Path(pw.chromium.executable_path).exists():
                pytest.skip("Chromium is required for the UI profile")
            browser = await pw.chromium.launch()
            context = await browser.new_context(accept_downloads=True)
            async def fake(route):
                url = route.request.url
                if url.endswith("/full.pdf"):
                    return await route.fulfill(body=b"%PDF-test", content_type="application/pdf",
                                               headers={"Content-Disposition": "attachment; filename=article.pdf"})
                if url.endswith("/signin"):
                    return await route.fulfill(status=401, body="Log in to access")
                if url.endswith("/reader"):
                    return await route.fulfill(content_type="text/html", body='<a href="./full.pdf">Download PDF</a>')
                html = ('<a href="./supplement.pdf">Supplement PDF</a>'
                        '<button aria-label="PDF" onclick="window.open(\'/reader\')">View</button>')
                await route.fulfill(body=html, content_type="text/html")
            await context.route("**/*", fake)
            for name, hosts in PUBLISHERS.items():
                visit = ArticleVisit(name, SourcePolicy())
                assert await visit.visit(context, f"https://{hosts[0]}/article") == b"%PDF-test", name
                assert not context.pages
            visit = ArticleVisit("grl", SourcePolicy())
            with pytest.raises(BrowserFailure, match="login_required"):
                await visit.visit(context, "https://wiley.com/signin")
            await browser.close()
    asyncio.run(scenario())
