// Only publisher tabs created here can be inspected. Never attach to existing tabs.
const hosts = chrome.runtime.getManifest().host_permissions.map(pattern => pattern.slice(10, -2));
const domain = url => {
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== 'https:' || parsed.port || parsed.username || parsed.password) return null;
    return hosts.find(host => parsed.hostname === host || parsed.hostname.endsWith('.' + host)) || null;
  } catch { return null; }
};
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

function download(link, doi) {
  return chrome.downloads.download({
    url: link, filename: 'ScienceMonitor/' + doi.replace(/[^a-z0-9.-]/gi, '_') + '.pdf',
    conflictAction: 'uniquify', saveAs: false
  });
}

// Runs in the isolated world of a new tab. Never click an account or verification control.
function articleAction(doi) {
  const identity = document.querySelector('meta[name="citation_doi" i]')?.content?.trim().toLowerCase();
  const here = decodeURIComponent(location.pathname).toLowerCase();
  if (identity ? identity !== doi : !here.includes(doi)) return null;
  if (/verify you are human|captcha|checking your browser|institutional login|purchase access|sign in to access/i
      .test(document.body.innerText.slice(0, 6000))) return null;
  const skip = /appendix|supplement|supporting|figure|附录|补充|附件/i;
  for (const el of document.querySelectorAll('a[href], button')) {
    const label = [el.innerText, el.title, el.getAttribute('aria-label')].filter(Boolean).join(' ').trim();
    if (!el.getClientRects().length || el.closest('form,nav,footer,aside,[role="dialog"]') || el.disabled
        || skip.test(label + ' ' + el.href) || !/^(?:view |download |full(?: text)? )?pdf\b|^下载(?:全文|PDF)/i.test(label)) continue;
    if (el.href) {
      if (/\.pdf(?:[?#]|$)|\/pdf(?:direct)?(?:[/?#]|$)/i.test(el.href)) return {link: el.href};
    } else if (el.tagName === 'BUTTON') {
      el.click();
      return {clicked: true};
    }
  }
  const meta = document.querySelector('meta[name="citation_pdf_url" i]')?.content;
  return meta && !skip.test(meta) ? {link: new URL(meta, location.href).href} : null;
}

async function processJob({article, link, doi, expires}) {
  if (!/^10\.\d{4,9}\/[-a-z0-9._();/:]{1,180}$/i.test(doi) || expires * 1000 <= Date.now()) return;
  if (link) {
    const openWiley = /^10\.1029\/[a-z0-9]+$/i.test(doi) &&
      link === 'https://agupubs.onlinelibrary.wiley.com/doi/pdfdirect/' + doi.toUpperCase() + '?download=true';
    if (openWiley || (domain(link) && /\.pdf(?:[?#]|$)|\/pdf(?:direct)?(?:[/?#]|$)/i.test(link))) {
      await download(link, doi);
    }
    return;
  }
  if (!domain(article) && article.toLowerCase() !== 'https://doi.org/' + doi.toLowerCase()) return;
  // Establish ownership before navigation, including when the publisher redirects.
  const tab = await chrome.tabs.create({active: false, url: 'about:blank'});
  let inspected;
  try {
    await chrome.tabs.update(tab.id, {url: article});
    while (Date.now() < expires * 1000 - 1500) {
      await sleep(450);
      const current = await chrome.tabs.get(tab.id);
      if (current.active || !current.url || current.status !== 'complete') continue;
      if (!domain(current.url)) return;
      inspected = current.url;
      const [{result}] = await chrome.scripting.executeScript({
        target: {tabId: tab.id}, func: articleAction, args: [doi.toLowerCase()]
      });
      if (result?.clicked) { await sleep(2500); return; }
      if (result?.link && domain(result.link) === domain(current.url)) {
        await download(result.link, doi);
        return;
      }
      if (!result) return;
    }
  } finally {
    const current = await chrome.tabs.get(tab.id).catch(() => null);
    if (current && !current.active && inspected && current.url === inspected) await chrome.tabs.remove(tab.id);
  }
}

chrome.runtime.onMessage.addListener((job, sender, respond) => {
  if (sender.id !== chrome.runtime.id || sender.frameId !== 0 || !sender.tab ||
      !/^http:\/\/(?:127\.0\.0\.1|localhost):\d+\/\?token=/.test(sender.url)) return false;
  processJob(job).then(() => respond(true), () => respond(false));
  return true;
});
