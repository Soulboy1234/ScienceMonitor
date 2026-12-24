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


@pytest.fixture
def weekly_page(tmp_path):
    from playwright.sync_api import sync_playwright
    html = tmp_path / "weekly.html"
    markup = _sample_rendered_html(Path(__file__).parents[1])
    html.write_text(markup.replace('name="sciencemonitor-ui-token" content=""',
                                   'name="sciencemonitor-ui-token" content="fake-session"'))
    with sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("Chromium is required for the weekly controls")
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 820})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_default_timeout(2000)
        page.add_init_script("""(() => {
          window.posts = [];
          window.setInterval = (fn, ms) => { if (ms === 3000) window.tick = fn; return 1; };
          window.fetch = async (path, options) => {
            const json = (data) => new Response(JSON.stringify(data));
            if (path.startsWith("/ui-status")) return json(window.ui || {});
            if (path.startsWith("/latest-result")) return json({});
            if (path.startsWith("/match-weekly-pdfs")) return json(window.queue || {});
            const {body, method, headers} = options;
            posts.push({path, method, token: new Headers(headers).get("X-ScienceMonitor-UI-Token"),
              run: body.get("run_id"), command: body.get("command"), multipart: body instanceof FormData,
              names: body.getAll("pdf_files").map(file => file.name)});
            if (window.delay) await new Promise(done => { window.release = done; });
            return json(window.reply || {ok:true, message:"已收到"});
          };
        })()""")
        page.goto(html.as_uri() + "#weekly-report")
        yield page
        browser.close()
        assert not errors


def _show_job(page, job, queue=None, active=None):
    page.evaluate("data => { window.ui = data.ui; window.queue = data.queue; return window.tick(); }",
                  dict(ui=dict(report_job=job, active_task=active or {}), queue=queue))


def test_weekly_commands_follow_confirmed_state_and_ignore_stale_response(weekly_page):
    page = weekly_page
    controls = page.locator("[data-report-controls]")
    pause, resume, stop = (controls.get_by_role("button", name=name, exact=True) for name in ("暂停", "继续", "停止"))
    job = dict(status="running", run_id="a" * 32)
    _show_job(page, job)
    assert controls.is_visible() and pause.is_enabled() and resume.is_disabled() and stop.is_enabled()
    assert page.locator(".main").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    assert controls.bounding_box()["y"] < 300
    page.locator(".main").evaluate("el => { el.scrollTop = el.scrollHeight; }")
    assert 0 < controls.bounding_box()["y"] < 300
    assert page.locator('[data-task-trigger="weekly-report"]').is_disabled()
    page.evaluate("window.delay = true")
    pause.click()
    assert pause.is_disabled() and stop.is_disabled()
    _show_job(page, job)
    assert pause.is_disabled()
    page.evaluate("window.delay = false; window.release()")
    page.wait_for_function("!document.querySelector('[data-weekly-action=stop]').disabled")
    for state in ("pausing", "paused"):
        _show_job(page, dict(job, control_state=state))
        assert pause.is_disabled() and resume.is_enabled() and stop.is_enabled()
    resume.click()
    _show_job(page, job)
    stop.click()
    posts = page.evaluate("window.posts")
    assert [r["command"] for r in posts] == ["pause", "resume", "stop"]
    assert all(r["method"] == "POST" and r["path"] == "/control-report" and r["run"] == job["run_id"]
               and r["token"] == "fake-session" for r in posts)
    for state in ("stopping", "finishing"):
        _show_job(page, dict(job, control_state=state))
        assert pause.is_disabled() and resume.is_disabled() and stop.is_disabled()
    _show_job(page, dict(job, status="stopped"))
    assert not controls.is_visible()
    assert "已停止" in page.locator("[data-weekly-report-status-body]").inner_text()
    _show_job(page, dict(status="running"))
    assert not controls.is_visible()
    _show_job(page, job)
    page.evaluate("window.delay = true; window.reply = {ok:false, message:'前次请求过期'}")
    pause.click()
    _show_job(page, dict(job, run_id="b" * 32))
    page.evaluate("window.release()")
    _show_job(page, dict(job, run_id="b" * 32))
    assert "前次请求过期" not in page.locator("body").inner_text()
    assert pause.is_enabled()


def test_pending_article_pages_and_multiple_uploads_bound_to_latest_run(weekly_page):
    page = weekly_page
    paper = dict(journal="Example", title="Test", reason="待补", url="https://example.org/paper")
    job = dict(status="running", run_id="a" * 32, run_stats={"manual_pdfs": [paper]})
    panel = page.locator("[data-manual-pdfs]")
    batch = panel.locator("[data-weekly-action=open]")
    rebuild = panel.locator("[data-weekly-action=rebuild]")
    picker = panel.locator('input[type="file"][name="pdf_files"]')
    _show_job(page, job)
    assert not batch.is_visible() and not rebuild.is_visible()
    queue = dict(run_id=job["run_id"], pending=[paper], total=1)
    job.update(status="partial")
    _show_job(page, job, queue)
    assert batch.is_enabled() and rebuild.is_enabled() and picker.get_attribute("multiple") is not None
    assert "科学复核" in panel.inner_text()
    assert panel.evaluate("el => el.scrollWidth <= el.clientWidth && el.getBoundingClientRect().width > 290")
    batch.click()
    assert page.evaluate("posts[0].path") == "/open-weekly-pdfs"
    _show_job(page, job, dict(queue, pending=[]))
    assert batch.is_disabled() and rebuild.is_enabled()
    page.evaluate("window.reply = {ok:false, message:'校验失败 <img>'}")
    picker.set_input_files([dict(name=f"{i}.pdf", mimeType="application/pdf", buffer=b"%PDF-fake") for i in (1, 2)])
    _show_job(page, job, dict(queue, pending=[]))
    rebuild.click()
    assert page.evaluate("posts[1].names") == ["1.pdf", "2.pdf"]
    assert page.evaluate("posts[1].multipart && posts[1].path === '/rebuild-weekly-pdfs'")
    page.get_by_text("校验失败 <img>", exact=True).wait_for()
    assert not panel.locator("img").count()
    _show_job(page, dict(job, run_id="b" * 32, status="success", run_stats={"manual_pdfs": []}))
    assert picker.is_visible() and picker.evaluate("el => !el.files.length")
    _show_job(page, job, dict(queue, pending=[]), active=dict(kind="deep_read"))
    assert rebuild.is_disabled()
    _show_job(page, job, dict(queue, pending=[]))
    page.evaluate("window.reply = {ok:true, message:'重建已启动'}")
    rebuild.click()
    assert page.evaluate("posts[2].multipart && !posts[2].names.length")
    assert all(r["run"] == job["run_id"] and r["token"] == "fake-session" and r["method"] == "POST"
               for r in page.evaluate("posts"))
    assert rebuild.is_disabled()


def test_weekly_action_input_validation_and_recovered_window(weekly_page):
    page = weekly_page
    job = dict(status="success", run_id="c" * 32, report_date="2026-04-10", window_days=5,
               run_stats=dict(manual_pdfs=[]))
    _show_job(page, job)
    panel = page.locator("[data-manual-pdfs]")
    assert "截至 2026-04-10 的 5 天周报" in panel.inner_text()
    assert "处理中" not in page.locator("[data-weekly-report-status-body]").inner_text()
    picker = panel.locator('input[name="pdf_files"]')
    picker.set_input_files(dict(name="bad.txt", mimeType="text/plain", buffer=b"wrong"))
    panel.locator("[data-weekly-action=rebuild]").click()
    assert "非空的 PDF" in panel.inner_text() and not page.evaluate("posts")
    picker.set_input_files(dict(name="a.pdf", mimeType="application/pdf", buffer=b"%PDF"))
    page.evaluate("""() => {
      window.delayOld = window.fetch;
      window.fetch = async () => new Promise(resolve => { window.releaseOld = () =>
        resolve(new Response(JSON.stringify({report_job:{run_id:'old', status:'running'}}))); });
      window.oldPoll = window.tick();
      window.fetch = window.delayOld;
    }""")
    _show_job(page, job)
    page.evaluate("() => { window.releaseOld(); return window.oldPoll; }")
    assert picker.is_enabled() and picker.evaluate("el => el.files.length") == 1
    page.evaluate("""async () => {
      const prior = window.fetch;
      window.fetch = async () => new Response("", {status:403});
      await window.tick();
      window.fetch = prior;
    }""")
    assert panel.locator("[data-weekly-action=rebuild]").is_disabled()
    _show_job(page, job)
    assert picker.is_enabled()
