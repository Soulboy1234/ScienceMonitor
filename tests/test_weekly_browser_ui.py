"""Browser tests use intercepted requests and an ephemeral Chromium profile."""
from pathlib import Path

import pytest

from sciencemonitor.config_ui_review import _sample_rendered_html
from sciencemonitor.config_ui_result_cards import render_weekly_report_status_card
from sciencemonitor.publisher_browser import PUBLISHERS, BrowserFailure, pdf_link
from sciencemonitor.article_fetch import SummarySourceMaterial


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
        paper = dict(journal="JGR", title="Sample <tag>", reason="需机构授权", url="https://agupubs.onlinelibrary.wiley.com/doi/10.1029/example")
        job["run_stats"]["manual_pdfs"] = [paper]
        refresh()
        todo = page.locator("[data-manual-pdfs]")
        assert todo.is_visible() and "Sample <tag>" in todo.inner_text()
        assert todo.locator("a").get_attribute("href") == paper["url"]
        todo.locator("a").evaluate("el => {window.pdfLink = el;}")
        assert panel.is_visible()
        assert "JGR · Solar wind" in page.locator(".status-current-paper").inner_text()
        assert "40/40" in page.locator("[data-fetch-diagnostics]").inner_text()
        panel.locator("ul").evaluate("el => {el.focus(); el.scrollTop = 85; window.reading = el;}")
        for i in range(4):
            hosts["journal-0.example"]["access_denied"] = i + 2
            refresh(summary_current_title="GOLD " + "extended" * (28 + i))
            assert todo.locator("a").evaluate("el => el === window.pdfLink")
            assert panel.locator("ul").evaluate(
                "el => el === window.reading && el.scrollTop === 85 && el === document.activeElement")
            assert page.locator(".status-current-paper").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        assert "5" in panel.locator("li").first.inner_text()
        refresh(stage="report_render", step="综合周报")
        assert not page.locator(".status-current-paper").count()
        refresh(status="error", message="已中断")
        assert not page.locator(".status-current-paper").count()
        refresh(summary_total=3, summarized_count=1, review_pending_count=1, fallback_reuse_count=1,
                summary_token_total=42, summary_token_samples=2, summary_request_samples=4, summary_avg_tokens=21,
                run_stats=dict(results=dict(reused=1, created=1, pending=1)))
        metrics = page.locator("[data-weekly-report-status-body]")
        assert all(label in metrics.inner_text() for label in ("可参与综合", "已生成待复核", "回退复用", "已计量 4 次请求"))
        refresh(stage="fetching", current_source="jgr", current_journal="JGR", run_stats={}, source_messages=[],
                source_index=1, source_total=2, source_completed=0)
        assert "0/2" in metrics.inner_text()
        assert todo.is_hidden()
        assert panel.is_hidden() and "JGR" in page.locator(".status-operation-source").inner_text()
        page.evaluate("""() => {
          window.fetch = async (url, options) => {
            if (!url.includes("/match-weekly-pdfs")) return new Response(JSON.stringify({ report_job: window.job }));
            window.sent = options.method;
            return new Response(JSON.stringify(window.queue));
          };
        }""")
        paper["doi"] = "10.1029/2025ja012345"
        run_id = "a" * 32
        other = dict(paper, title="Another", doi="10.1038/test", url="https://doi.org/10.1038/test")
        queue = dict(run_id=run_id, pending=[paper, other], total=2)
        def check_queue(rows):
            page.evaluate("q => { window.queue = q; }", dict(queue, pending=rows))
            refresh(run_id=run_id, status="partial", run_stats={"manual_pdfs": [paper, other]})
        check_queue([paper, other])
        link = todo.get_by_role("link", name="打开 PDF")
        link.wait_for(timeout=2000)
        assert link.count() == 1
        assert link.get_attribute("href") == "https://agupubs.onlinelibrary.wiley.com/doi/epdf/10.1029/2025JA012345"
        assert link.get_attribute("rel") == "noopener noreferrer" and link.get_attribute("target") == "_blank"
        assert page.evaluate("window.sent") == "POST"
        todo.get_by_text("JGR · Another").focus()
        check_queue([other])
        assert todo.locator("li").count() == 1
        assert todo.get_by_text("JGR · Another").evaluate("el => document.activeElement === el")
        assert "待处理 1 篇" in todo.inner_text()
        check_queue([])
        assert "待处理 0 篇" in todo.inner_text() and not todo.locator("li").count()
        refresh(run_id="b" * 32, run_stats={"manual_pdfs": [other]})
        assert "Another" in todo.inner_text() and not errors
        browser.close()


def test_all_publishers_choose_only_matched_article_downloads():
    for name, hosts in PUBLISHERS.items():
        link = f"https://{hosts[0]}/article/full.pdf"
        material = SummarySourceMaterial(open_license=True, pdf_urls=[
            "https://invalid.example/test.pdf", link + "?token=secret", link.replace("full", "supplement"), link])
        row = dict(doi="10.1029/2025JA000001", source_id=name)
        if "wiley.com" in hosts:
            assert "pdfdirect" in pdf_link(row, material)
        else:
            assert pdf_link(row, material) == link
        with pytest.raises(BrowserFailure, match="wiley_manual|no_pdf_link"):
            pdf_link(row, SummarySourceMaterial(pdf_urls=material.pdf_urls[:-1]))
