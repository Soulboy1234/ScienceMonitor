(function () {
  const validViews = ["overview", "weekly-report", "deep-read", "manual-llm", "diagnostics", "settings"];
  const links = Array.from(document.querySelectorAll("[data-nav-target]"));
  const views = Array.from(document.querySelectorAll("[data-view]"));
  const titleEl = document.querySelector("[data-current-title]");
  const resizer = document.querySelector("[data-sidebar-resizer]");
  const mainEl = document.querySelector(".main");
  const root = document.documentElement;
  const providerSelect = document.querySelector("[data-provider-select]");
  const weeklyReportStatusRoot = document.querySelector("[data-weekly-report-status-root]");
  const deepReadStatusRoot = document.querySelector("[data-deep-read-status-root]");
  const activeTaskTextRoot = document.querySelector("[data-active-task-text]");
  const activeTaskDetailRoot = document.querySelector("[data-active-task-detail]");
  const tokenUsageRoot = document.querySelector("[data-token-usage-root]");
  const taskTriggerButtons = Array.from(document.querySelectorAll("[data-task-trigger]"));
  const latestResultBodies = Array.from(document.querySelectorAll("[data-latest-result-body]"));
  const uiToken = (document.querySelector('meta[name="sciencemonitor-ui-token"]') || {}).content || "";
  let pollTimer = null;
  let diagnostics = null;
  let loadingDiagnostics = false;
  const searchPapers = document.querySelector("[data-paper-search]");
  const failuresOnly = document.querySelector("[data-failed-only]");
  const paperCount = document.querySelector("[data-paper-count]");
  const cancelRecovery = document.querySelector("[data-cancel-fulltext]");
  searchPapers.addEventListener("input", renderDiagnostics);
  failuresOnly.addEventListener("change", renderDiagnostics);
  document.querySelector("[data-refresh-diagnostics]").addEventListener("click", loadDiagnostics);
  const meta = {
    "overview": { title: "总览" },
    "weekly-report": { title: "周报" },
    "deep-read": { title: "深度解读" },
    "manual-llm": { title: "人工中转" },
    "diagnostics": { title: "论文诊断" },
    "settings": { title: "设置" }
  };
  function activate(viewId) {
    const current = validViews.includes(viewId) ? viewId : "overview";
    if (current === "diagnostics") loadDiagnostics();
    views.forEach((view) => view.classList.toggle("active", view.dataset.view === current));
    links.forEach((link) => link.classList.toggle("active", link.dataset.navTarget === current));
    if (titleEl && meta[current]) titleEl.textContent = meta[current].title;
    if (mainEl) {
      if (typeof mainEl.scrollTo === "function") {
        mainEl.scrollTo({ top: 0, left: 0, behavior: "auto" });
      } else {
        mainEl.scrollTop = 0;
        mainEl.scrollLeft = 0;
      }
    }
  }
  links.forEach((link) => {
    link.addEventListener("click", (event) => {
      event.preventDefault();
      const target = link.dataset.navTarget || "overview";
      window.location.hash = target;
      activate(target);
    });
  });
  window.addEventListener("hashchange", () => activate(window.location.hash.replace(/^#/, "")));
  activate(window.location.hash.replace(/^#/, ""));

  const widthKey = "sciencemonitor.sidebar.width";
  const minWidth = 230;
  const maxWidth = 460;
  const savedWidth = parseInt(window.localStorage.getItem(widthKey) || "", 10);
  if (!Number.isNaN(savedWidth)) {
    root.style.setProperty("--sidebar-width", `${Math.min(maxWidth, Math.max(minWidth, savedWidth))}px`);
  }

  function applySidebarWidth(clientX) {
    const width = Math.min(maxWidth, Math.max(minWidth, clientX));
    root.style.setProperty("--sidebar-width", `${width}px`);
    window.localStorage.setItem(widthKey, String(width));
  }

  if (resizer) {
    const stop = () => {
      resizer.classList.remove("dragging");
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", stop);
    };
    const onMove = (event) => {
      applySidebarWidth(event.clientX);
    };
    resizer.addEventListener("pointerdown", (event) => {
      event.preventDefault();
      resizer.classList.add("dragging");
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", stop);
    });
  }

  function updateProviderPanels() {
    if (!providerSelect) return;
    const provider = providerSelect.value || "codex_local";
    document.querySelectorAll("[data-provider-only]").forEach((node) => {
      node.classList.toggle("active", node.getAttribute("data-provider-only") === provider);
    });
  }

  if (providerSelect) {
    providerSelect.addEventListener("change", updateProviderPanels);
    updateProviderPanels();
  }

  function formatDuration(value) {
    const numeric = Number(value || 0);
    if (!Number.isFinite(numeric) || numeric <= 0) return "";
    const rounded = Math.round(numeric);
    const minutes = Math.floor(rounded / 60);
    const seconds = rounded % 60;
    if (minutes >= 60) {
      const hours = Math.floor(minutes / 60);
      const remainMinutes = minutes % 60;
      return `${hours}h ${remainMinutes}m`;
    }
    if (minutes > 0) return `${minutes}m ${seconds}s`;
    return `${seconds}s`;
  }

  function formatLocalTimestamp(value) {
    const parsed = new Date(String(value || ""));
    if (Number.isNaN(parsed.getTime())) return String(value || "");
    return `${parsed.toLocaleString("zh-CN", { hour12: false })}（本地）`;
  }

  function escapeHtml(value) {
    return String(value || "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function withToken(path) {
    if (!uiToken) return path;
    const separator = path.includes("?") ? "&" : "?";
    return `${path}${separator}token=${encodeURIComponent(uiToken)}`;
  }

  async function loadDiagnostics() {
    if (loadingDiagnostics) return;
    loadingDiagnostics = true;
    paperCount.textContent = "正在读取本地记录…";
    try {
      const response = await window.fetch(withToken("/paper-diagnostics"), { cache: "no-store" });
      if (!response.ok) throw new Error("diagnostics unavailable");
      diagnostics = await response.json();
      renderDiagnostics();
    } catch (_error) {
      paperCount.textContent = "读取失败，请刷新后重试。";
    } finally {
      loadingDiagnostics = false;
    }
  }

  function addDiagnostic(list, heading, lines) {
    const row = document.createElement("div");
    row.className = "info-line";
    const title = document.createElement("strong");
    title.textContent = heading;
    row.append(title);
    for (const line of lines.filter(Boolean)) {
      const field = document.createElement("span");
      field.textContent = line;
      row.append(field);
    }
    list.append(row);
    return row;
  }

  function renderDiagnostics() {
    if (!diagnostics) return;
    const { papers, preferences, candidates, skipped } = diagnostics;
    const query = searchPapers.value.trim().toLowerCase();
    const matches = (...values) => values.join(" ").toLowerCase().includes(query);
    const rows = document.querySelector("[data-papers]");
    rows.replaceChildren();
    for (const { doi, source, analysis, deep_read, failed } of papers) {
      if ((failuresOnly.checked && !failed) || !matches(doi, source?.title)) continue;
      const lines = [source?.title];
      if (source) {
        const retry = source.retry ? " · 可重试时间 " + new Date(source.retry * 1000).toLocaleString() : "";
        lines.push("最近补取 · " + (source.reason || source.status || "未知") + retry,
          source.services.join(" / "), source.elapsed_ms != null && "补取耗时 " + source.elapsed_ms + " ms");
      }
      const row = addDiagnostic(rows, (failed ? "待处理 · " : "") + doi, lines);
      for (const [stage, entry] of [["总结或历史分析", analysis], ["深读", deep_read]]) {
        if (!entry) continue;
        const science = { quotes_located: "已定位引文", conflict: "事实冲突", needs_review: "待复核" };
        const history = addDiagnostic(row, [stage, entry.coverage || "未知", entry.model,
          science[entry.science] || "缺少科学核对记录", entry.failure_kind].filter(Boolean).join(" · "), [
          entry.chunks && "分块 " + entry.chunks + " · 缓存命中 " + entry.cached,
          entry.failed_chunks.length && "失败分块 " + entry.failed_chunks.join(" / ")]);
        if (!entry.locations.length) continue;
        const details = document.createElement("details");
        const summary = document.createElement("summary");
        summary.textContent = "查看 " + entry.locations.length + " 条原文定位";
        details.append(summary);
        addDiagnostic(details, "正文 SHA-256", [entry.source_hash, "位置按正文字符计算，从 0 开始，不含结束位置。请逐条核实结论是否得到引文支持。"]);
        for (const item of entry.locations) {
          addDiagnostic(details, "引文 " + item.index + " · [" + item.start + ", " + item.end + ")",
            [item.chunks.join(" / "), item.article_case_adjusted && "引文首个冠词大小写有差异，下方展示原文",
             item.quote || "历史记录仅保存位置"]);
        }
        history.append(details);
      }
      if (doi.startsWith("10.") && source?.status === "unavailable") {
        const choose = document.createElement("button");
        choose.className = "button-soft";
        choose.textContent = "填入此 DOI";
        choose.onclick = () => {
          const field = document.querySelector("#recovery-doi");
          field.value = doi;
          field.focus();
        };
        row.append(choose);
      }
    }
    paperCount.textContent = "当前筛选 " + rows.childElementCount + " / " + papers.length + " 篇" +
      (skipped ? " · 跳过无效记录 " + skipped + " 条" : "");
    if (!rows.childElementCount) rows.textContent = "没有符合条件的诊断记录。";
    const evidence = document.querySelector("[data-candidates]");
    evidence.replaceChildren();
    for (const item of candidates) {
      if (matches(item.doi, item.tag)) addDiagnostic(evidence, item.tag, [item.doi,
        item.matched ? "词面命中，需确认语境" : "未命中原词，以下为参考上下文", item.evidence]);
    }
    if (!evidence.childElementCount) evidence.textContent = "没有符合条件的候选记录。";
    const focus = document.querySelector("[data-preferences]");
    focus.replaceChildren();
    addDiagnostic(focus, "研究重点", preferences.research_focus);
    addDiagnostic(focus, "优先关注", preferences.priority_alerts);
    addDiagnostic(focus, "推荐信号", preferences.priority_article_signals);
  }

  function renderRecovery(job) {
    const labels = { running: "正在补取", completed: "全文可用", failed: "补取失败", cancelled: "已取消" };
    const wasRunning = !cancelRecovery.hidden;
    cancelRecovery.hidden = job.status !== "running" || !!job.stopping;
    cancelRecovery.elements.run_id.value = job.run_id || "";
    const state = job.stopping && job.status === "running" ? "正在取消" : labels[job.status];
    document.querySelector("[data-fulltext-status]").textContent = state ? state + " · " + job.message : "";
    if (wasRunning && job.status !== "running" && window.location.hash === "#diagnostics") loadDiagnostics();
  }

  function statusMetric(label, value, help) {
    return { label, value: String(value), help };
  }

  function renderStatusMetricGroup(title, description, metrics) {
    if (!metrics.length) return "";
    const cards = metrics.map((metric) => `
      <div class="status-metric">
        <div class="status-metric-head"><span>${escapeHtml(metric.label)}</span><strong>${escapeHtml(metric.value)}</strong></div>
        <p>${escapeHtml(metric.help)}</p>
      </div>`).join("");
    return `
      <section class="status-metric-group">
        <div class="status-metric-group-heading"><h4>${escapeHtml(title)}</h4><p>${escapeHtml(description)}</p></div>
        <div class="status-metric-grid">${cards}</div>
      </section>`;
  }

  function renderStatusSplitMetricGroup(title, description, left, right) {
    const renderColumn = (column) => `
      <div class="status-metric-column ${escapeHtml(column.tone)}">
        <div class="status-metric-column-heading"><h5>${escapeHtml(column.title)}</h5><p>${escapeHtml(column.description)}</p></div>
        <div class="status-metric-grid">${column.metrics.map((metric) => `
          <div class="status-metric">
            <div class="status-metric-head"><span>${escapeHtml(metric.label)}</span><strong>${escapeHtml(metric.value)}</strong></div>
            <p>${escapeHtml(metric.help)}</p>
          </div>`).join("")}</div>
      </div>`;
    if (!left.metrics.length && !right.metrics.length) return "";
    return `
      <section class="status-metric-group">
        <div class="status-metric-group-heading"><h4>${escapeHtml(title)}</h4><p>${escapeHtml(description)}</p></div>
        <div class="status-metric-columns">${renderColumn(left)}${renderColumn(right)}</div>
      </section>`;
  }

  function updateDiagnosticPanel(selector, rows) {
    const panel = weeklyReportStatusRoot.querySelector(selector);
    if (!panel) return;
    const list = panel.querySelector("ul");
    panel.hidden = !rows.length;
    rows.forEach((text, index) => {
      const row = list.children[index] || list.appendChild(document.createElement("li"));
      if (row.textContent !== text) row.textContent = text;
    });
    while (list.children.length > rows.length) list.lastElementChild.remove();
  }

  let inbox = null;
  let matching = false;
  let weeklyRun = "";
  let weeklyJob = {};
  let taskActive = false;
  let pendingAction = null;
  let rebuilding = false;
  let weeklyOffline = false;
  let pollNumber = 0, renderedPoll = 0;
  const reportControls = document.querySelector("[data-report-controls]");
  const pdfInput = document.querySelector("#weekly-pdf-files");
  const controlNote = document.querySelector("[data-control-feedback]");
  const pdfNote = document.querySelector("[data-weekly-pdf-feedback]");
  const weeklyButtons = document.querySelectorAll("[data-weekly-action]");
  const controlLabels = {
    running: "运行中", pausing: "正在暂停，等待当前步骤结束", paused: "已暂停，可继续或停止",
    stopping: "正在停止，等待当前步骤结束", finishing: "正在收尾，暂不能操作"
  };

  function canRebuild() {
    return !!weeklyRun && ["success", "partial", "error"].includes(weeklyJob.status);
  }

  function syncWeeklyActions() {
    if (!weeklyReportStatusRoot) return;
    const control = weeklyJob.control_state || "running";
    const running = weeklyJob.status === "running";
    const ready = canRebuild();
    const blocked = !!pendingAction || rebuilding || weeklyOffline;
    document.querySelector("[data-weekly-offline]").hidden = !weeklyOffline;
    const remaining = inbox?.pending ?? weeklyJob.run_stats?.manual_pdfs ?? [];
    const allowed = {
      pause: running && control === "running",
      resume: running && ["paused", "pausing"].includes(control),
      stop: running && ["running", "paused", "pausing"].includes(control),
      open: ready && !taskActive && remaining.length > 0,
      rebuild: ready && !taskActive
    };
    reportControls.hidden = !(running && weeklyRun);
    reportControls.querySelector("[data-control-state]").textContent = controlLabels[control] || "正在刷新状态";
    weeklyReportStatusRoot.querySelector("[data-pdf-batch]").hidden = !ready;
    weeklyReportStatusRoot.querySelector("[data-pdf-rebuild]").hidden = !ready;
    weeklyReportStatusRoot.querySelector("[data-inbox-guide]").hidden = !remaining.length;
    const date = weeklyJob.report_date || weeklyJob.run_options?.report_date;
    const days = weeklyJob.window_days || weeklyJob.run_options?.window_days;
    weeklyReportStatusRoot.querySelector("[data-rebuild-window]").textContent = date && days
      ? "重建截至 " + date + " 的 " + days + " 天周报" : "沿用原周报日期和窗口";
    pdfInput.disabled = blocked || !allowed.rebuild;
    weeklyButtons.forEach(button => {
      button.disabled = !weeklyRun || blocked || !allowed[button.dataset.weeklyAction];
    });
    const start = document.querySelector('[data-task-trigger="weekly-report"]');
    if (start) start.disabled = running || taskActive || blocked || start.dataset.submitting === "true";
    document.querySelector("[data-weekly-login]").disabled = running || taskActive || blocked;
  }

  function showWeeklyFeedback(node, text, error = false) {
    node.textContent = text;
    node.hidden = !text;
    node.classList.toggle("error", error);
  }

  function checkPdfSelection(files) {
    if (files.some(file => !/\.pdf$/i.test(file.name) || !file.size)) return "请选择非空的 PDF 文件。";
    if (files.some(file => file.size > 25 * 1024 ** 2)) return "每份 PDF 不能超过 25 MiB。";
    if (files.length > 200 || files.reduce((sum, file) => sum + file.size, 0) > 500 * 1024 ** 2)
      return "每次最多选择 200 份 PDF，合计不能超过 500 MiB。";
    return "";
  }

  async function submitWeeklyAction(button) {
    const command = button.dataset.weeklyAction;
    if (button.disabled || !weeklyRun || pendingAction || rebuilding) return;
    const open = command === "open";
    const rebuild = command === "rebuild";
    const note = open || rebuild ? pdfNote : controlNote;
    const body = rebuild ? new FormData() : new URLSearchParams();
    body.set("run_id", weeklyRun);
    if (rebuild) {
      const files = Array.from(pdfInput.files);
      const problem = checkPdfSelection(files);
      if (problem) return showWeeklyFeedback(note, problem, true);
      files.forEach(file => body.append("pdf_files", file));
    } else if (!open) {
      body.set("command", command);
    }
    const path = rebuild ? "/rebuild-weekly-pdfs" : open ? "/open-weekly-pdfs" : "/control-report";
    const request = {run: weeklyRun, command};
    pendingAction = request;
    syncWeeklyActions();
    showWeeklyFeedback(note, rebuild ? "正在校验全文并提交重建任务…" : open ? "正在打开待补文章页…" : "正在发送指令…");
    try {
      const response = await window.fetch(path, {method: "POST", cache: "no-store", referrerPolicy: "no-referrer", body,
        headers: {"X-ScienceMonitor-UI-Token": uiToken}});
      const result = await response.json();
      if (pendingAction !== request || (result.run_id && result.run_id !== request.run)) return;
      const ok = response.ok && result.ok === true;
      showWeeklyFeedback(note, result.message || (ok ? "已提交。" : "提交失败，请核对任务状态。"), !ok);
      if (ok && rebuild) {
        rebuilding = true;
        pdfInput.value = "";
      }
    } catch (_error) {
      if (pendingAction === request) showWeeklyFeedback(note, "未能确认操作结果，请刷新状态后再试。", true);
    } finally {
      if (pendingAction === request) {
        renderedPoll = ++pollNumber;
        pendingAction = null;
        await pollUiStatus();
        syncWeeklyActions();
      }
    }
  }

  weeklyButtons.forEach(button => button.addEventListener("click", () => submitWeeklyAction(button)));
  pdfInput?.addEventListener("change", () => {
    const files = Array.from(pdfInput.files);
    const error = checkPdfSelection(files);
    showWeeklyFeedback(pdfNote, error || (files.length ? "已选择 " + files.length + " 份 PDF，提交后校验。" : ""), !!error);
  });

  function manualPaperRow(paper, key) {
    const row = document.createElement("li");
    row.dataset.paper = key;
    const title = document.createElement(/^https:\/\/[^\s?#]+$/i.test(paper.url) ? "a" : "span");
    if (title.tagName === "A") Object.assign(title, { href: paper.url, target: "_blank", rel: "noopener noreferrer" });
    title.textContent = [paper.journal, paper.title].filter(Boolean).join(" · ");
    const detail = document.createElement("div");
    const reason = document.createElement("p");
    reason.textContent = [paper.doi, paper.reason].filter(Boolean).join(" · ");
    detail.append(title, reason);
    row.append(detail);
    if (/^10\.1029\/[a-z0-9]+$/i.test(paper.doi || "")) {
      const reader = document.createElement("a");
      Object.assign(reader, { className: "pdf-reader", textContent: "打开 PDF", target: "_blank",
        rel: "noopener noreferrer", href: "https://agupubs.onlinelibrary.wiley.com/doi/epdf/" + paper.doi.toUpperCase() });
      reader.title = paper.title;
      row.append(reader);
    }
    return row;
  }

  function renderManualPdfs(rows, total = rows.length) {
    const panel = weeklyReportStatusRoot.querySelector("[data-manual-pdfs]");
    if (!panel) return;
    const list = panel.querySelector("ul");
    const count = panel.querySelector("[data-inbox-count]");
    const retry = weeklyJob.run_stats?.pdf_retries?.length || 0;
    const status = "待处理 " + rows.length + " 篇 · 已匹配 " + (total - rows.length) + " 篇" +
      (retry && canRebuild() ? " · 另有 " + retry + " 篇全文可直接重试" : "");
    if (count.textContent !== status) count.textContent = status;
    syncWeeklyActions();
    panel.hidden = !total && !canRebuild();
    list.hidden = !rows.length;
    const keys = rows.map(p => JSON.stringify([p.doi, p.title, p.journal, p.url, p.reason]));
    // Remove only resolved or changed papers, retaining focus on the next reader link.
    for (const row of Array.from(list.children)) {
      if (!keys.includes(row.dataset.paper)) row.remove();
    }
    rows.forEach((paper, i) => {
      if (list.children[i]?.dataset.paper !== keys[i]) {
        list.insertBefore(manualPaperRow(paper, keys[i]), list.children[i] || null);
      }
    });
    while (list.children.length > rows.length) list.lastElementChild.remove();
  }

  async function matchWeeklyPdfs(job, active) {
    if (matching || pendingAction || rebuilding || active || !canRebuild()
        || !weeklyReportStatusRoot?.closest(".view.active") || job.run_stats?.manual_pdfs?.length === 0) return;
    matching = true;
    const notice = weeklyReportStatusRoot.querySelector("[data-inbox-notice]");
    try {
      const response = await window.fetch(withToken("/match-weekly-pdfs"), {method: "POST", cache: "no-store"});
      if (!response.ok) throw new Error();
      const result = await response.json();
      if (weeklyRun !== job.run_id || result.run_id !== weeklyRun || !Array.isArray(result.pending)
          || !canRebuild() || pendingAction || rebuilding || taskActive) return;
      inbox = result;
      notice.hidden = true;
      renderManualPdfs(result.pending, result.total);
    } catch (_error) {
      if (weeklyRun === job.run_id) notice.hidden = false;
    } finally {
      matching = false;
    }
  }

  function renderWeeklyReportStatus(reportJob) {
    if (!weeklyReportStatusRoot) return;
    if (weeklyJob.control_state !== reportJob?.control_state && !pendingAction) showWeeklyFeedback(controlNote, "");
    weeklyJob = reportJob || {};
    if (weeklyRun !== (weeklyJob.run_id || "")) {
      weeklyRun = weeklyJob.run_id || "";
      pendingAction = null;
      rebuilding = false;
      pdfInput.value = "";
      showWeeklyFeedback(controlNote, "");
      showWeeklyFeedback(pdfNote, "");
      weeklyReportStatusRoot.querySelector("[data-inbox-notice]").hidden = true;
    }
    if (weeklyRun !== inbox?.run_id || reportJob?.status === "running") inbox = null;
    const list = weeklyReportStatusRoot.querySelector(".status-check-list");
    if (!list) return;
    if (!reportJob || Object.keys(reportJob).length === 0) {
      updateDiagnosticPanel("[data-host-diagnostics]", []);
      updateDiagnosticPanel("[data-fetch-diagnostics]", []);
      renderManualPdfs([]);
      list.innerHTML = '<div class="status-check-item" data-weekly-report-status-body><strong>未运行</strong><p>当前没有正在执行的周报任务。</p></div>';
      return;
    }
    const statusClass = reportJob.status === "success"
      ? "status-check-item ok"
      : (reportJob.status === "paused_quota" || reportJob.status === "paused_timeout")
        ? "status-check-item ok"
      : reportJob.status === "error"
        ? "status-check-item error"
        : "status-check-item";
    const elapsed = formatDuration(reportJob.elapsed_seconds);
    const counts = reportJob.run_stats || {};
    const taskMetrics = [];
    if (elapsed) taskMetrics.push(statusMetric("运行时长", elapsed, "从本次任务启动到当前状态累计经过的时间。"));
    if (reportJob.status === "paused_quota") taskMetrics.push(statusMetric("暂停原因", "等待额度恢复", "模型额度不足；已完成结果会保留，恢复后可继续。"));
    if (reportJob.status === "paused_timeout") taskMetrics.push(statusMetric("暂停原因", "本地模型超时", "单次模型调用超过配置时限，可调大超时后继续。"));
    if (Number(reportJob.source_total || 0) > 0) taskMetrics.push(statusMetric("来源进度", `${reportJob.source_completed ?? reportJob.source_index ?? 0}/${reportJob.source_total}`, "已处理的期刊来源数 / 本轮计划处理的来源总数，不是论文数量。"));
    if (reportJob.run_id && !reportJob.legacy_id) taskMetrics.push(statusMetric("运行 ID", reportJob.run_id.slice(0, 12), "本次任务的唯一标识，用于在运行事件日志中定位问题。"));
    if (reportJob.heartbeat_at) taskMetrics.push(statusMetric("最后心跳", formatLocalTimestamp(reportJob.heartbeat_at), "后台任务最后一次确认仍在工作的本地时间。"));

    const collectionMetrics = [];
    if (Number(reportJob.fetched_count || 0) > 0) collectionMetrics.push(statusMetric("已抓取", reportJob.fetched_count, "各期刊返回的候选元数据数量，尚未经过最终范围筛选。"));
    if (Number(reportJob.kept_count || 0) > 0) collectionMetrics.push(statusMetric("已保留", reportJob.kept_count, "候选中通过范围、相关性和去重后写入数据库的论文数量。"));
    if (Number(reportJob.paper_count || 0) > 0) collectionMetrics.push(statusMetric("周报论文", reportJob.paper_count, "当前统计窗口最终进入周报清单的论文数量。"));
    if (Number(reportJob.journal_count || 0) > 0) collectionMetrics.push(statusMetric("期刊数", reportJob.journal_count, "当前周报清单实际覆盖的期刊数量。"));

    const summarySuccessMetrics = [];
    const summaryProblemMetrics = [];
    if (counts.results) {
      const reused = Number(counts.results.reused || 0);
      const created = Number(counts.results.created || 0);
      const updated = Number(counts.results.updated || 0);
      const failed = Number(counts.results.failed || 0);
      const pending = Number(counts.results.pending || 0);
      summarySuccessMetrics.push(statusMetric("成功完成", reused + created + updated, "互斥结果中复用、新建和更新的总和。"));
      summarySuccessMetrics.push(statusMetric("其中：复用", reused, "沿用已有的单篇总结，含本轮尝试分析后回退的笔记。"));
      summarySuccessMetrics.push(statusMetric("其中：新建", created, "本轮首次生成并写入单篇总结的论文数量。"));
      summarySuccessMetrics.push(statusMetric("其中：更新", updated, "已有总结因材料升级等原因被本轮重写的论文数量。"));
      summaryProblemMetrics.push(statusMetric("未成功", failed + pending, "失败与尚未处理完成的论文总和。"));
      summaryProblemMetrics.push(statusMetric("其中：失败", failed, "本轮未形成可用总结，可能由缺材料或模型分析失败造成。"));
      summaryProblemMetrics.push(statusMetric("其中：待处理", pending, "尚未到达复用、新建、更新或失败任一终态。"));
    } else if (Number(reportJob.summary_total || 0) > 0) {
      summaryProblemMetrics.push(statusMetric("待处理", Math.max(0, Number(reportJob.summary_total || 0) - Number(reportJob.summary_completed || 0)), "尚未到达最终处理结果的论文数量。"));
    }
    if (reportJob.summarized_count != null && (reportJob.summary_total || counts.results)) summarySuccessMetrics.push(statusMetric("其中：可参与综合", reportJob.summarized_count, "已通过本轮周报准入检查的笔记数。"));
    if (Number(reportJob.fallback_reuse_count || 0) > 0) summarySuccessMetrics.push(statusMetric("复用中：回退复用", reportJob.fallback_reuse_count, "本次分析未完成，保留先前笔记。是否可参与综合另行判断。"));
    if (Number(reportJob.review_pending_count || 0) > 0) summarySuccessMetrics.push(statusMetric("其中：已生成待复核", reportJob.review_pending_count, "已写成笔记并单独列出，暂不参与综合。"));
    if (Number(reportJob.summary_skipped || 0) > 0) summaryProblemMetrics.push(statusMetric("失败中：分析未完成", reportJob.summary_skipped, "已有可分析材料，但单篇模型分析或校验未成功完成；它是“失败”的子集。"));

    const materialSuccessMetrics = [];
    const materialProblemMetrics = [];
    if (counts.sources) {
      const fullText = Number(counts.sources.full_text || 0);
      const abstract = Number(counts.sources.abstract || 0);
      const missing = Number(counts.sources.missing || 0);
      const unknownSource = Number(counts.sources.unknown || 0);
      materialSuccessMetrics.push(statusMetric("材料可用", fullText + abstract, "全文和仅摘要的总和；两者是材料来源的互斥分项。"));
      materialSuccessMetrics.push(statusMetric("其中：全文", fullText, "找到并使用了通过正文质量检查的全文材料。"));
      materialSuccessMetrics.push(statusMetric("其中：仅摘要", abstract, "本轮采用摘要级笔记，可能已取得全文但分析尚未完成。"));
      materialProblemMetrics.push(statusMetric("材料异常", missing + unknownSource, "缺材料和来源未知的总和。"));
      materialProblemMetrics.push(statusMetric("其中：缺材料", missing, "既没有可用全文，也没有足以分析的摘要。"));
      materialProblemMetrics.push(statusMetric("其中：来源未知", unknownSource, "旧记录或异常路径未能明确标注材料来源。"));
    }
    const coverageLabels = {
      complete: ["完整处理", "可用科学材料已按当前容量规则完成分析。"],
      incomplete: ["覆盖未完成", "材料缺失、必要分块失败或模型分析失败，不能宣称完整覆盖。"],
      provider_compressed: ["压缩输入", "材料由 provider 的压缩策略处理，覆盖范围受压缩输入约束。"],
      manual_material: ["人工材料", "分析使用了人工提供或人工中转的材料。"],
      unknown: ["覆盖未知", "缺少足够的历史记录来判断分析覆盖程度。"],
    };
    Object.entries(counts.coverage || {}).forEach(([key, value]) => {
      const [label, help] = coverageLabels[key] || [key, "运行事件记录的其他分析覆盖状态。"];
      const target = ["complete", "provider_compressed", "manual_material"].includes(key) ? materialSuccessMetrics : materialProblemMetrics;
      const prefix = ["complete", "incomplete", "unknown"].includes(key) ? "覆盖：" : "覆盖方式：";
      target.push(statusMetric(prefix + label, value, help));
    });

    const modelMetrics = [];
    if (reportJob.summary_model) modelMetrics.push(statusMetric("模型", reportJob.summary_model, "本轮单篇总结使用的模型名称。"));
    else if (reportJob.summary_provider) modelMetrics.push(statusMetric("分析后端", reportJob.summary_provider, "负责单篇总结和周报分析的 provider。"));
    if (reportJob.summary_provider === "codex_local" && reportJob.summary_reasoning_effort) modelMetrics.push(statusMetric("推理强度", reportJob.summary_reasoning_effort, "仅 Codex 本地 provider 使用的推理强度设置。"));
    if (Number(reportJob.summary_avg_tokens || 0) > 0) modelMetrics.push(statusMetric("平均单篇 token", reportJob.summary_avg_tokens,
      "summary_request_samples" in reportJob ? "单篇阶段已记录的 token 总数除以有用量记录的论文数，含分块、核查和重试。" : "旧版按部分单篇请求统计的平均用量。"));
    else if (["codex_local", "openai_api", "openrouter_api", "ollama_api"].includes(reportJob.summary_provider) && Number(reportJob.summary_total || 0) > 0 && Number(reportJob.summary_token_samples || 0) === 0) modelMetrics.push(statusMetric("平均单篇 token", "暂无可用统计", "本轮没有新的可计量单篇模型请求，或 provider 未返回 token 用量。"));
    if (reportJob.summary_request_samples) modelMetrics.push(statusMetric("单篇阶段 token", reportJob.summary_token_total, `已计量 ${reportJob.summary_request_samples} 次请求，涉及 ${reportJob.summary_token_samples || 0} 篇，未计入周报综合。`));
    if (reportJob.summary_usage_unknown) modelMetrics.push(statusMetric("用量未知请求", reportJob.summary_usage_unknown, "这些单篇请求没有可用的 token 记录，未纳入统计。"));
    if (counts.actions) {
      modelMetrics.push(statusMetric("模型请求", counts.actions.model_requests || 0, "实际发给模型的请求次数；分块、重试和周报综合会使它高于论文数。"));
      modelMetrics.push(statusMetric("格式修复", counts.actions.model_repairs || 0, "模型结构化输出不合规后触发的修复或重试次数。"));
      modelMetrics.push(statusMetric("全文搜索", counts.actions.full_text_search || 0, "为论文寻找可用全文或公开副本的搜索次数。"));
      modelMetrics.push(statusMetric("摘要升级", counts.actions.full_text_upgrades || 0, "已有摘要级总结成功升级为全文级总结的次数。"));
    }

    const reasonLabels = {rate_limited: "限流", access_denied: "访问被拒绝", skipped_cooldown: "冷却跳过", timeout: "超时", no_open_copy: "无公开副本", invalid_document: "文档不匹配", budget_exhausted: "预算耗尽", http_error: "网络错误"};
    const reasonHelp = {
      access_denied: "目标站点返回权限、机器人验证或禁止访问响应。",
      skipped_cooldown: "同一站点近期已失败，为避免重复请求而在冷却期内跳过。",
      http_error: "来源请求返回其他 HTTP 错误或网络层异常。",
      rate_limited: "来源服务要求降低请求频率，通常对应 HTTP 429。",
      timeout: "来源请求在规定时间内没有完成。",
      no_open_copy: "发现了论文记录，但没有找到可公开访问的全文副本。",
      invalid_document: "下载内容未通过论文身份或正文质量校验。",
      budget_exhausted: "该论文允许尝试的来源或请求预算已经用完。",
    };
    const sourceFailures = counts.source_failures || {};
    const actualRequests = Number((counts.actions && counts.actions.source_requests) || 0);
    const requestFailureKeys = new Set(["rate_limited", "access_denied", "timeout", "no_open_copy", "http_error"]);
    const requestFailures = Object.entries(sourceFailures).reduce((total, [key, value]) => total + (requestFailureKeys.has(key) ? Number(value || 0) : 0), 0);
    const successfulRequests = Math.max(0, actualRequests - requestFailures);
    const cooldownSkips = Number(sourceFailures.skipped_cooldown || 0);
    const requestSuccessMetrics = [];
    const requestProblemMetrics = [];
    if (actualRequests || Object.keys(sourceFailures).length) {
      requestSuccessMetrics.push(statusMetric("实际请求", actualRequests, "真正发出的网页/API 请求次数；它等于正常访问与请求失败之和。"));
      requestSuccessMetrics.push(statusMetric("其中：正常访问", successfulRequests, "实际请求中成功返回、未记录失败原因的次数。"));
      requestProblemMetrics.push(statusMetric("请求失败", requestFailures, "真正发出后失败的请求总数；下方各失败原因是它的组成。"));
      requestProblemMetrics.push(statusMetric("未发出：冷却跳过", cooldownSkips, "同一站点近期已失败，为避免重复请求而跳过；不计入实际请求。"));
    }
    Object.entries(sourceFailures).forEach(([key, value]) => {
      if (key !== "skipped_cooldown") requestProblemMetrics.push(statusMetric(`失败中：${reasonLabels[key] || key}`, value, reasonHelp[key] || "来源获取阶段记录的其他诊断计数。"));
    });
    const metricGroupsHtml = [
      renderStatusMetricGroup("任务概况", "任务身份、耗时和期刊来源处理进度。", taskMetrics),
      renderStatusMetricGroup("采集与筛选", "候选元数据经过范围筛选后如何进入本轮周报。", collectionMetrics),
      renderStatusSplitMetricGroup(
        "单篇总结结果", "左右两侧合计为本轮论文结果；“分析未完成”是失败的子集。",
        { title: "成功输出", description: "复用、新建和更新是互斥的成功归属。", tone: "success", metrics: summarySuccessMetrics },
        { title: "失败与未完成", description: "失败和待处理是互斥结果；带“失败中”的项目不可再次相加。", tone: "problem", metrics: summaryProblemMetrics },
      ),
      renderStatusSplitMetricGroup(
        "材料来源与分析覆盖", "材料来源和分析覆盖是两个独立维度，请分别阅读，不要跨维度相加。",
        { title: "可用与完整", description: "左侧包含可用材料及正常完成的覆盖状态。", tone: "success", metrics: materialSuccessMetrics },
        { title: "缺失与未完成", description: "右侧包含材料异常及未完成或未知的覆盖状态。", tone: "problem", metrics: materialProblemMetrics },
      ),
      renderStatusMetricGroup("模型与本轮动作", "模型配置和本轮实际发生的高成本操作。", modelMetrics),
      renderStatusSplitMetricGroup(
        "来源请求结果与诊断", "实际请求等于正常访问加请求失败；冷却跳过没有发出请求，单独放在右侧。",
        { title: "正常访问", description: "左侧显示真正发出的请求及其中成功返回的部分。", tone: "success", metrics: requestSuccessMetrics },
        { title: "失败与未发出", description: "右侧显示请求失败、失败原因和冷却跳过。", tone: "problem", metrics: requestProblemMetrics },
      ),
    ].join("");
    const hostDetails = Object.entries(counts.source_failures_by_host || {}).map(([host, reasons]) =>
      `${host}：${Object.entries(reasons).map(([key, n]) => `${reasonLabels[key] || key} ${n}`).join(" / ")}` +
      (counts.affected_by_host?.[host] ? ` · 涉及 ${counts.affected_by_host[host]} 篇` : "")
    );
    Object.entries(counts.browser_by_host || {}).forEach(([host, reasons]) => {
      hostDetails.push(`全文补取 · ${host} · ${Object.entries(reasons).map(([label, n]) => `${label} ${n} 篇`).join(" / ")}`);
    });
    const operationContextHtml = reportJob.stage === "fetching" && reportJob.current_source
      ? `<div class="status-operation-context"><div class="status-operation-source"><span>当前期刊来源</span><strong class="mono">${escapeHtml(reportJob.current_journal || reportJob.current_source)}</strong></div><p>${escapeHtml(reportJob.message || "暂无状态信息。")}</p></div>`
      : "";
    let messageHtml = operationContextHtml ? "" : `<p class="status-message">${escapeHtml(reportJob.message || "暂无状态信息。")}</p>`;
    const titleAlreadyHasJournal = reportJob.summary_current_journal
      && reportJob.summary_current_title
      && reportJob.summary_current_title.startsWith(`${reportJob.summary_current_journal} · `);
    const currentSummaryLabel = titleAlreadyHasJournal
      ? reportJob.summary_current_title
      : reportJob.summary_current_journal && reportJob.summary_current_title
      ? `${reportJob.summary_current_journal} · ${reportJob.summary_current_title}`
      : (reportJob.summary_current_title || "");
    const summarizing = (!reportJob.stage || reportJob.stage === "summary_generation")
      && (!reportJob.status || reportJob.status === "running");
    if (summarizing && currentSummaryLabel) {
      messageHtml = `<p class="status-message status-current-paper"><span>${escapeHtml(reportJob.message || "暂无状态信息。")}</span><span>当前单篇：${escapeHtml(currentSummaryLabel)}</span></p>`;
    }
    // Keep diagnostic nodes, focus and reading position across polling and title reflow.
    const scroller = list.closest(".main");
    const anchor = Array.from(weeklyReportStatusRoot.querySelectorAll(".status-host-details:not([hidden])"))
      .find(node => node.getBoundingClientRect().bottom > 0 && node.getBoundingClientRect().top < window.innerHeight);
    const previousTop = anchor && anchor.getBoundingClientRect().top;
    const status = list.querySelector("[data-weekly-report-status-body]");
    if (status) {
      status.className = statusClass;
      const fallback = {success: "周报已生成", partial: "周报部分完成", error: "周报任务失败"};
      const step = reportJob.status === "stopped" ? "已停止" : reportJob.step || fallback[reportJob.status] || "处理中";
      const markup = `<strong class="status-step">${escapeHtml(step)}</strong>
        ${operationContextHtml}${messageHtml}${metricGroupsHtml ? `<div class="status-metric-groups">${metricGroupsHtml}</div>` : ""}`;
      if (status.innerHTML !== markup) status.innerHTML = markup;
    }
    renderManualPdfs(inbox?.pending || counts.manual_pdfs || [], inbox?.total);
    updateDiagnosticPanel("[data-host-diagnostics]", hostDetails);
    updateDiagnosticPanel("[data-fetch-diagnostics]", reportJob.source_messages || []);
    if (anchor && !anchor.hidden && scroller) scroller.scrollTop += anchor.getBoundingClientRect().top - previousTop;
  }

  function renderDeepReadStatus(deepReadJob) {
    if (!deepReadStatusRoot) return;
    const list = deepReadStatusRoot.querySelector(".status-check-list");
    if (!list) return;
    if (!deepReadJob || Object.keys(deepReadJob).length === 0) {
      list.innerHTML = '<div class="status-check-item" data-deep-read-status-body><strong>未运行</strong><p>当前没有正在执行的深度解读任务。</p></div>';
      return;
    }
    const statusClass = deepReadJob.status === "success"
      ? "status-check-item ok"
      : (deepReadJob.status === "paused_quota" || deepReadJob.status === "paused_timeout")
        ? "status-check-item ok"
      : deepReadJob.status === "error"
        ? "status-check-item error"
        : "status-check-item";
    const lines = [];
    const elapsed = formatDuration(deepReadJob.elapsed_seconds);
    const estimated = formatDuration(deepReadJob.estimated_total_seconds);
    const total = Number(deepReadJob.total || 0);
    const completed = Number(deepReadJob.completed || 0);
    const successCount = Number(deepReadJob.success_count || 0);
    const failureCount = Number(deepReadJob.failure_count || 0);
    if (elapsed) lines.push(`运行时长：${elapsed}`);
    if (estimated) lines.push(`预计总时长：${estimated}`);
    if (total > 1) lines.push(`批量进度：${completed}/${total}`);
    if (total > 1 || successCount || failureCount) {
      lines.push(`成功：${successCount}`);
      lines.push(`失败：${failureCount}`);
    }
    if (deepReadJob.source_kind) lines.push(`全文来源：${deepReadJob.source_kind}`);
    if (deepReadJob.output_path) {
      const name = String(deepReadJob.output_path).split(/[\\/]/).pop();
      if (name) lines.push(`最新输出：${name}`);
    }
    const currentPdfHtml = deepReadJob.current_pdf
      ? `<p>当前 PDF：${escapeHtml(deepReadJob.current_pdf)}</p>`
      : "";
    list.innerHTML = `
      <div class="${statusClass}" data-deep-read-status-body>
        <strong>${escapeHtml(deepReadJob.step || "处理中")}</strong>
        <p>${escapeHtml(deepReadJob.message || "暂无状态信息。")}</p>
        ${lines.length ? `<p>${escapeHtml(lines.join(" · "))}</p>` : ""}
        ${currentPdfHtml}
      </div>`;
  }

  function renderActiveTask(activeTask, manualPending) {
    if (!activeTaskTextRoot) return;
    if (!activeTask || Object.keys(activeTask).length === 0) {
      if (Number(manualPending || 0) > 0) {
        activeTaskTextRoot.textContent = "人工中转待处理";
        if (activeTaskDetailRoot) activeTaskDetailRoot.textContent = `当前有 ${manualPending} 个请求等待响应。`;
      } else {
        activeTaskTextRoot.textContent = "当前无运行任务";
        if (activeTaskDetailRoot) activeTaskDetailRoot.textContent = "没有正在执行的后台任务。";
      }
      return;
    }
    const label = activeTask.label || "任务";
    const step = activeTask.step || "";
    const message = activeTask.message || "任务正在运行中。";
    activeTaskTextRoot.textContent = step ? `${label} · ${step}` : label;
    if (activeTaskDetailRoot) activeTaskDetailRoot.textContent = message;
  }

  function updateTaskButtons(activeTask) {
    const hasRunningTask = !!(activeTask && Object.keys(activeTask).length);
    taskTriggerButtons.forEach((button) => {
      button.disabled = hasRunningTask;
      if (!button.dataset.originalLabel) button.dataset.originalLabel = button.textContent || "";
      if (hasRunningTask) {
        button.setAttribute("title", "当前已有任务正在运行，请等待结束后再启动新的任务。");
      } else if (button.dataset.submitting === "true") {
        button.textContent = button.dataset.originalLabel || button.textContent;
        button.dataset.submitting = "false";
      }
    });
  }

  function bindTaskSubmitFeedback() {
    const labels = {
      "weekly-report": "周报任务",
      "fulltext": "全文补取",
      "deep-read": "深度解读",
      "deep-read-folder": "批量深度解读",
      "manual-create": "人工中转请求",
      "manual-import": "人工中转导入"
    };
    document.querySelectorAll("form").forEach((form) => {
      form.addEventListener("submit", (event) => {
        const submitter = event.submitter;
        if (!submitter || !submitter.dataset || !submitter.dataset.taskTrigger) return;
        const label = labels[submitter.dataset.taskTrigger] || "任务";
        if (!submitter.dataset.originalLabel) submitter.dataset.originalLabel = submitter.textContent || "";
        submitter.dataset.submitting = "true";
        submitter.disabled = true;
        submitter.textContent = "已提交，处理中...";
        if (activeTaskTextRoot) activeTaskTextRoot.textContent = `${label} · 已提交`;
        if (activeTaskDetailRoot) activeTaskDetailRoot.textContent = "请求已发送，等待后端返回结果。";
      });
    });
  }

  function hideTokenTooltip() {
    if (!tokenUsageRoot) return;
    const tooltip = tokenUsageRoot.querySelector("[data-token-chart-tooltip]");
    if (!tooltip) return;
    tooltip.hidden = true;
    tooltip.textContent = "";
  }

  function handleTokenChartPointer(event) {
    if (!tokenUsageRoot) return;
    const column = event.target.closest(".token-chart-column");
    const frame = tokenUsageRoot.querySelector("[data-token-chart-frame]");
    const tooltip = tokenUsageRoot.querySelector("[data-token-chart-tooltip]");
    if (!frame || !tooltip || !column || !tokenUsageRoot.contains(column)) {
      hideTokenTooltip();
      return;
    }
    const frameRect = frame.getBoundingClientRect();
    const columnRect = column.getBoundingClientRect();
    const dateText = column.dataset.tokenDate || "";
    const totalTokens = Number(column.dataset.tokenTotal || 0);
    const runCount = Number(column.dataset.tokenRuns || 0);
    tooltip.innerHTML = `${escapeHtml(dateText)}<br>${escapeHtml(totalTokens.toLocaleString("en-US"))} tokens${runCount > 0 ? ` / ${escapeHtml(String(runCount))} 次` : ""}`;
    tooltip.style.left = `${columnRect.left - frameRect.left + (columnRect.width / 2)}px`;
    tooltip.style.top = `${columnRect.top - frameRect.top - 8}px`;
    tooltip.hidden = false;
  }

  async function refreshLatestResult(kind) {
    const target = latestResultBodies.find((node) => node.dataset.latestResultBody === kind);
    if (!target) return;
    try {
      const response = await window.fetch(withToken(`/latest-result?kind=${encodeURIComponent(kind)}`), { cache: "no-store" });
      if (!response.ok) return;
      const payload = await response.json();
      target.innerHTML = payload.html || "";
      target.dataset.latestResultPath = payload.path || "";
      target.dataset.latestResultRevision = payload.revision || "";
    } catch (_error) {
      // Ignore transient polling failures.
    }
  }

  function refreshChangedResults(latestResults) {
    if (!latestResults) return;
    latestResultBodies.forEach((node) => {
      const kind = node.dataset.latestResultBody || "";
      const incoming = latestResults[kind] || {};
      const incomingRevision = incoming.revision || "";
      const incomingPath = incoming.path || "";
      if (incomingRevision !== (node.dataset.latestResultRevision || "") || incomingPath !== (node.dataset.latestResultPath || "")) {
        refreshLatestResult(kind);
      }
    });
  }

  async function pollUiStatus() {
    const poll = ++pollNumber;
    try {
      const response = await window.fetch(withToken("/ui-status"), { cache: "no-store" });
      if (!response.ok) throw new Error("Status unavailable");
      const payload = await response.json();
      if (poll <= renderedPoll) return;
      renderedPoll = poll;
      weeklyOffline = false;
      const reportJob = payload.report_job || {};
      const deepReadJob = payload.deep_read_job || {};
      const activeTask = payload.active_task || {};
      taskActive = Object.keys(activeTask).length > 0;
      renderActiveTask(activeTask, payload.manual_pending || 0);
      renderRecovery(payload.fulltext_job || {});
      updateTaskButtons(activeTask);
      renderWeeklyReportStatus(reportJob);
      if (reportJob.status === "running" && (reportJob.control_state || "running") === "running"
          && !pendingAction && reportJob.pdf_request) {
        window.dispatchEvent(new CustomEvent("sciencemonitor-pdf", { detail: JSON.stringify(reportJob.pdf_request) }));
      }
      renderDeepReadStatus(deepReadJob);
      if (tokenUsageRoot && typeof payload.token_usage_html === "string" && payload.token_usage_html) {
        tokenUsageRoot.innerHTML = payload.token_usage_html;
        hideTokenTooltip();
      }
      refreshChangedResults(payload.latest_results || {});
      await matchWeeklyPdfs(reportJob, taskActive);
    } catch (_error) {
      if (poll >= renderedPoll) {
        renderedPoll = poll;
        weeklyOffline = true;
        syncWeeklyActions();
      }
    }
  }

  function stopPolling() {
    if (pollTimer) {
      window.clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function updateFolderPickerStatus(input, picker, files) {
    const status = picker.querySelector("[data-folder-status]");
    const pathTargetId = input.dataset.folderPathTarget || "";
    const pathInput = pathTargetId ? document.getElementById(pathTargetId) : null;
    const pdfFiles = Array.from(files || []).filter((file) => String(file.name || "").toLowerCase().endsWith(".pdf"));
    if (status) {
      status.textContent = pdfFiles.length
        ? `已选择 ${pdfFiles.length} 个 PDF`
        : "未选择 PDF";
    }
    const first = pdfFiles[0];
    if (first && pathInput && first.path && String(first.path).startsWith("/")) {
      pathInput.value = String(first.path).replace(/[\\/][^\\/]*$/, "");
    }
  }

  function readAllDirectoryEntries(reader) {
    return new Promise((resolve) => {
      const entries = [];
      const readBatch = () => {
        reader.readEntries((batch) => {
          if (!batch.length) {
            resolve(entries);
            return;
          }
          entries.push(...batch);
          readBatch();
        });
      };
      readBatch();
    });
  }

  function entryToFiles(entry) {
    if (!entry) return Promise.resolve([]);
    if (entry.isFile) {
      return new Promise((resolve) => entry.file((file) => resolve([file]), () => resolve([])));
    }
    if (entry.isDirectory) {
      return readAllDirectoryEntries(entry.createReader())
        .then((entries) => Promise.all(entries.map(entryToFiles)))
        .then((groups) => groups.flat());
    }
    return Promise.resolve([]);
  }

  async function filesFromDrop(event) {
    const items = Array.from((event.dataTransfer && event.dataTransfer.items) || []);
    if (items.length && typeof items[0].webkitGetAsEntry === "function") {
      const groups = await Promise.all(items.map((item) => entryToFiles(item.webkitGetAsEntry())));
      return groups.flat();
    }
    return Array.from((event.dataTransfer && event.dataTransfer.files) || []);
  }

  function bindFolderPickers() {
    document.querySelectorAll("[data-folder-picker]").forEach((picker) => {
      const input = picker.querySelector("[data-folder-input]");
      if (!input) return;
      input.addEventListener("change", () => updateFolderPickerStatus(input, picker, input.files));
      picker.addEventListener("dragover", (event) => {
        event.preventDefault();
        picker.classList.add("drag-over");
      });
      picker.addEventListener("dragleave", () => picker.classList.remove("drag-over"));
      picker.addEventListener("drop", async (event) => {
        event.preventDefault();
        picker.classList.remove("drag-over");
        const files = (await filesFromDrop(event)).filter((file) => String(file.name || "").toLowerCase().endsWith(".pdf"));
        if (files.length && typeof window.DataTransfer === "function") {
          const transfer = new window.DataTransfer();
          files.forEach((file) => transfer.items.add(file));
          input.files = transfer.files;
        }
        updateFolderPickerStatus(input, picker, files);
      });
    });
  }

  if (weeklyReportStatusRoot || deepReadStatusRoot) {
    pollUiStatus();
    pollTimer = window.setInterval(pollUiStatus, 3000);
    window.addEventListener("beforeunload", stopPolling);
  }
  if (activeTaskTextRoot) {
    renderActiveTask({}, 0);
  }
  if (taskTriggerButtons.length) {
    updateTaskButtons({});
    bindTaskSubmitFeedback();
  }
  if (tokenUsageRoot) {
    tokenUsageRoot.addEventListener("pointermove", handleTokenChartPointer);
    tokenUsageRoot.addEventListener("pointerleave", hideTokenTooltip);
  }
  bindFolderPickers();
})();
