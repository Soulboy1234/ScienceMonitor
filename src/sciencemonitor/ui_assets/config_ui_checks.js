// Only evaluated against local review fixtures by the UI harness.
({
  activate: ({ view, title }) => {
    document.querySelectorAll('.view').forEach(node => node.classList.toggle('active', node.dataset.view === view));
    document.querySelectorAll('.nav-link').forEach(node => node.classList.toggle('active', node.dataset.navTarget === view));
    const heading = document.querySelector('[data-current-title]');
    if (heading) heading.textContent = title;
  },
  scrollMain: (offset) => {
    const main = document.querySelector('.main');
    if (main) main.scrollTop = offset;
  },
  mockDiagnostics: () => {
    const original = window.fetch;
    window.fetch = (url, ...args) => !url.startsWith("/paper-diagnostics") ? original(url, ...args) :
      Promise.resolve(new Response(JSON.stringify({
        papers: [{doi: "10.1234/test", failed: true, source: {status: "unavailable", services: []}}],
        candidates: [{tag: "Test", evidence: "<b>sample</b>", matched: true}],
        preferences: {research_focus: ["test"], priority_alerts: [], priority_article_signals: []}
      })));
  },
  overview: () => {
    const tokenRoot = document.querySelector('[data-token-usage-root]');
    const statsStrip = document.querySelector('.run-stats-card .stats-strip');
    const statChips = statsStrip ? Array.from(statsStrip.querySelectorAll('.stat-chip')) : [];
    const statChipTops = statChips.map((node) => node.getBoundingClientRect().top);
    const overviewRoot = document.querySelector('.view[data-view="overview"]');
    const llmCard = overviewRoot ? Array.from(overviewRoot.querySelectorAll('.card')).find((node) => (node.querySelector('h4')?.textContent || '').includes('LLM 状态')) : null;
    const runtimePanel = overviewRoot ? Array.from(overviewRoot.querySelectorAll('.panel')).find((node) => (node.querySelector('h3')?.textContent || '').includes('运行状态检查')) : null;
    const runtimeRows = runtimePanel ? Array.from(runtimePanel.querySelectorAll('.status-check-row')) : [];
    const chart = tokenRoot?.querySelector('.token-chart-days');
    const columns = chart ? Array.from(chart.querySelectorAll('.token-chart-column')) : [];
    const xAxisSlots = tokenRoot ? Array.from(tokenRoot.querySelectorAll('.token-chart-axis-slot.visible')) : [];
    const xAxisLabels = xAxisSlots.map((node) => node.querySelector('.token-chart-axis-label')).filter(Boolean);
    const yTickContainer = tokenRoot?.querySelector('.token-chart-axis-y-ticks');
    const yTicks = yTickContainer ? Array.from(yTickContainer.querySelectorAll('.token-y-tick')) : [];
    const legend = tokenRoot?.querySelector('.token-chart-legend');
    const summary = tokenRoot?.querySelector('.token-usage-summary');
    const yAxis = tokenRoot?.querySelector('.token-chart-axis-y');
    const xAxis = tokenRoot?.querySelector('.token-chart-axis-x');
    const xAxisLabelGrid = tokenRoot?.querySelector('.token-chart-axis-labels');
    const grid = tokenRoot?.querySelector('.token-chart-grid');
    const gridLines = grid ? Array.from(grid.querySelectorAll('.token-grid-line')) : [];
    const tooltip = tokenRoot?.querySelector('[data-token-chart-tooltip]');
    const nonZeroColumns = columns.filter((node) => node.classList.contains('has-value'));
    const chartRect = chart?.getBoundingClientRect();
    const xAxisRect = xAxis?.getBoundingClientRect();
    const labelGridRect = xAxisLabelGrid?.getBoundingClientRect();
    const chartScaleMax = yTicks.length
      ? Math.max(...yTicks.map((node) => Number((node.textContent || '0').replaceAll(',', '')) || 0))
      : 0;
    const yTickCenters = yTicks.map((node) => {
      const rect = node.getBoundingClientRect();
      return rect.top + rect.height / 2;
    });
    const gridLineTops = gridLines.map((node) => node.getBoundingClientRect().top);
    const zeroTickBottomDelta = yTickCenters.length && chartRect
      ? Math.abs(yTickCenters[yTickCenters.length - 1] - chartRect.bottom)
      : 999;
    let maxTickDelta = 999;
    if (yTickCenters.length && yTickCenters.length === gridLineTops.length) {
      maxTickDelta = Math.max(...yTickCenters.map((center, index) => Math.abs(center - gridLineTops[index])));
    }
    const xLabelOverflow = xAxisLabels.some((node) => {
      const rect = node.getBoundingClientRect();
      return !xAxisRect || rect.left < xAxisRect.left - 1 || rect.right > xAxisRect.right + 1;
    });
    const ratioDeltas = nonZeroColumns.map((node) => {
      const totalTokens = Number(node.dataset.tokenTotal || 0);
      const totalHeightPercent = Array.from(node.querySelectorAll('.token-chart-segment'))
        .reduce((sum, seg) => sum + (Number.parseFloat(seg.style.height || '0') || 0), 0);
      const expectedRatio = chartScaleMax > 0 ? totalTokens / chartScaleMax : 0;
      const actualRatio = totalHeightPercent / 100;
      return Math.abs(expectedRatio - actualRatio);
    });
    const pixelRatioDeltas = nonZeroColumns.map((node) => {
      const totalTokens = Number(node.dataset.tokenTotal || 0);
      const totalPixelHeight = Array.from(node.querySelectorAll('.token-chart-segment'))
        .reduce((sum, seg) => sum + seg.getBoundingClientRect().height, 0);
      const expectedRatio = chartScaleMax > 0 ? totalTokens / chartScaleMax : 0;
      const actualRatio = chartRect && chartRect.height > 0 ? totalPixelHeight / chartRect.height : 0;
      return Math.abs(expectedRatio - actualRatio);
    });
    const xSlotCenters = xAxisSlots.map((node) => {
      const rect = node.getBoundingClientRect();
      return rect.left + (rect.width / 2);
    });
    const xSlotSpacings = [];
    for (let index = 0; index < xSlotCenters.length - 1; index += 1) {
      xSlotSpacings.push(xSlotCenters[index + 1] - xSlotCenters[index]);
    }
    const xSlotSpacingVariance = xSlotSpacings.length
      ? Math.max(...xSlotSpacings) - Math.min(...xSlotSpacings)
      : 0;
    const nonZeroColumnOverflow = nonZeroColumns.map((node) => {
      const rect = node.getBoundingClientRect();
      if (!chartRect) return 999;
      return Math.max(0, chartRect.left - rect.left, rect.right - chartRect.right);
    });
    return {
      overviewTokenMissing: !(tokenRoot && chart && summary && xAxisLabelGrid && yTickContainer),
      overviewStatsChipCount: statChips.length,
      overviewStatsTopVariance: statChipTops.length ? Math.max(...statChipTops) - Math.min(...statChipTops) : 999,
      overviewRuntimeRows: runtimeRows.length,
      overviewLlmTop: llmCard ? llmCard.getBoundingClientRect().top : 99999,
      overviewRuntimeTop: runtimePanel ? runtimePanel.getBoundingClientRect().top : 99999,
      overviewColumnCount: columns.length,
      overviewNonZeroColumns: nonZeroColumns.length,
      overviewLegendCount: legend ? legend.children.length : 0,
      overviewChartHeight: chartRect ? chartRect.height : 0,
      overviewSummaryText: summary ? summary.textContent || '' : '',
      overviewXAxisLabelCount: xAxisSlots.length,
      overviewXAxisBelowChart: xAxisRect && chartRect ? xAxisRect.top >= chartRect.bottom - 1 : false,
      overviewYAxisMissing: !yAxis,
      overviewXAxisMissing: !xAxis,
      overviewYAxisTickContainerMissing: !yTickContainer,
      overviewXAxisLabelGridMissing: !xAxisLabelGrid,
      overviewGridCount: gridLines.length,
      overviewYTickCount: yTicks.length,
      overviewYTickMaxDelta: maxTickDelta,
      overviewZeroTickBottomDelta: zeroTickBottomDelta,
      overviewMaxRatioDelta: ratioDeltas.length ? Math.max(...ratioDeltas) : 0,
      overviewMaxPixelRatioDelta: pixelRatioDeltas.length ? Math.max(...pixelRatioDeltas) : 0,
      overviewXLabelOverflow: xLabelOverflow,
      overviewXLabelSpacingVariance: xSlotSpacingVariance,
      overviewNonZeroColumnOverflow: nonZeroColumnOverflow.length ? Math.max(...nonZeroColumnOverflow) : 0,
      overviewTooltipMissing: !tooltip,
    };
  },
  weekly: () => {
    const form = document.querySelector('.weekly-report-form-card');
    const journals = document.querySelector('.weekly-report-journals-card');
    const main = document.querySelector('.main');
    const formStack = document.querySelector('.weekly-report-form-card .form-stack');
    if (!form || !journals || !main || !formStack) {
      return {weeklyMissing: true};
    }
    const formRect = form.getBoundingClientRect();
    const journalsRect = journals.getBoundingClientRect();
    const stackChildren = Array.from(formStack.children).filter((node) => node.offsetParent !== null);
    const gaps = [];
    for (let index = 0; index < stackChildren.length - 1; index += 1) {
      const currentRect = stackChildren[index].getBoundingClientRect();
      const nextRect = stackChildren[index + 1].getBoundingClientRect();
      gaps.push(nextRect.top - currentRect.bottom);
    }
    return {
      weeklyMissing: false,
      weeklyFormWidth: formRect.width,
      weeklyJournalsWidth: journalsRect.width,
      weeklySameRowDelta: Math.abs(formRect.top - journalsRect.top),
      weeklyFormStackGap: parseFloat(getComputedStyle(formStack).gap || '0'),
      weeklyGapMin: gaps.length ? Math.min(...gaps) : 0,
      weeklyGapMax: gaps.length ? Math.max(...gaps) : 0,
      weeklyGapVariance: gaps.length ? Math.max(...gaps) - Math.min(...gaps) : 0,
      weeklyMainScrollWidth: main.scrollWidth,
      weeklyMainClientWidth: main.clientWidth,
      weeklyDocumentScrollWidth: document.documentElement.scrollWidth,
      weeklyDocumentClientWidth: document.documentElement.clientWidth,
    };
  },
  panels: ({ metricPrefix, viewName, panels }) => {
    const root = document.querySelector(`.view[data-view="${viewName}"]`);
    const main = document.querySelector('.main');
    if (!root || !main) {
      return { [`${metricPrefix}_missing`]: true };
    }
    const missingPanels = panels.filter((panel) => !root.querySelector(`[data-ui-panel="${panel}"]`));
    return {
      [`${metricPrefix}_missing`]: false,
      [`${metricPrefix}_missing_panels`]: missingPanels,
      [`${metricPrefix}_main_scroll_width`]: main.scrollWidth,
      [`${metricPrefix}_main_client_width`]: main.clientWidth,
      [`${metricPrefix}_document_scroll_width`]: document.documentElement.scrollWidth,
      [`${metricPrefix}_document_client_width`]: document.documentElement.clientWidth,
    };
  },
  snapshot: () => {
    const activeView = document.querySelector('.view.active');
    const activeNav = document.querySelector('.nav-link.active');
    const main = document.querySelector('.main');
    const title = document.querySelector('[data-current-title]');
    const hasFormalLink = !!document.querySelector('[data-tag-governance-link="formal"]');
    const hasPendingLink = !!document.querySelector('[data-tag-governance-link="pending"]');
    const hasPromoteButton = !!document.querySelector('[data-tag-action="promote-pending"]');
    const hasDeepReadFolderForm = !!document.querySelector('form[action="/run-deep-read-folder"]');
    const hasDeepReadFolderButton = !!document.querySelector('[data-task-trigger="deep-read-folder"]');
    return {
      active_view: activeView ? activeView.getAttribute('data-view') : '',
      active_nav: activeNav ? activeNav.getAttribute('data-nav-target') : '',
      title: title ? title.textContent.trim() : '',
      scroll_top: main ? main.scrollTop : -1,
      has_formal_link: hasFormalLink,
      has_pending_link: hasPendingLink,
      has_promote_button: hasPromoteButton,
      has_deep_read_folder_form: hasDeepReadFolderForm,
      has_deep_read_folder_button: hasDeepReadFolderButton,
    };
  },
  provider: () => {
    const visible = (value) => {
      const node = document.querySelector(`[data-provider-only="${value}"]`);
      if (!node) return false;
      const style = window.getComputedStyle(node);
      return style.display !== 'none' && !node.hasAttribute('hidden');
    };
    return {
      codex_visible: visible('codex_local'),
      openai_visible: visible('openai_api'),
      openrouter_visible: visible('openrouter_api'),
      ollama_visible: visible('ollama_api'),
    };
  }
})
