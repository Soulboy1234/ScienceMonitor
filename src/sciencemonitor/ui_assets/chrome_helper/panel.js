// The click arms only this tab's next report. No panel or publisher credentials leave the tab.
(() => {
  if (!document.querySelector('meta[name="sciencemonitor-ui"][content="config-ui"]')) return;
  const start = document.querySelector('button[data-task-trigger="weekly-report"]');
  const label = document.querySelector('[data-pdf-mode]');
  const help = document.querySelector('[data-pdf-helper-info]');
  if (!start || !label || !help || new URL(start.form.action).pathname !== '/run-report') return;
  label.textContent = '日常 Chrome · PDF 助手已连接';
  help.textContent = '请保持本页面打开，助手将尝试识别出版商的下载按钮。';
  const key = 'sciencemonitor-weekly-pdf';
  const seen = new Set();
  start.addEventListener('click', event => {
    if (!event.isTrusted) return;
    const marker = crypto.randomUUID().replaceAll('-', '');
    sessionStorage.setItem(key, marker);
    const input = start.form.querySelector('input[name="pdf_helper"]') || document.createElement('input');
    Object.assign(input, { type: 'hidden', name: 'pdf_helper', value: marker });
    start.form.appendChild(input);
  }, true);
  window.addEventListener('sciencemonitor-pdf', event => {
    let job;
    try { job = JSON.parse(event.detail); } catch { return; }
    if (!job?.marker || job.marker !== sessionStorage.getItem(key) || !job.doi || seen.has(job.doi)
        || !Number.isFinite(job.expires) || job.expires * 1000 <= Date.now()) return;
    seen.add(job.doi);
    chrome.runtime.sendMessage(job).catch(() => {
      help.textContent = '助手未响应，请刷新页面后再试。';
    });
  });
})();
