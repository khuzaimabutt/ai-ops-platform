'use strict';
// Plays back snapshot.json (a recording of the real server) instead of calling a server.
(() => {
  const ready = fetch('snapshot.json').then((r) => r.json());
  const norm = (q) => q.trim().toLowerCase().replace(/\s+/g, ' ');
  const OFF = 'This is a recording, so anything that changes data is switched off. Run the project from GitHub to try it for real.';
  const ONLY_EXAMPLES = 'This is a recording, so only the example questions are included. Click one of the example buttons, or run the project from GitHub to ask anything.';
  window.AIOPS_REPLAY = async (path, body, uid) => {
    const s = await ready;
    if (path === '/api/mode') return { mode: 'demo' };
    if (path === '/api/users') return s.users;
    if (path === '/api/results') return s.results;
    if (path === '/api/ask') {
      const a = s.asks[`${uid}|${norm(body.question || '')}`];
      if (!a) throw new Error(ONLY_EXAMPLES);
      return a;
    }
    if (path.startsWith('/api/passage/')) {
      const p = s.passages[`${uid}|${decodeURIComponent(path.slice('/api/passage/'.length))}`];
      if (!p) throw new Error('That source is not part of the recording.');
      return p;
    }
    const page = s.pages[uid] && s.pages[uid][path];
    if (page !== undefined && !body) return page;
    throw new Error(body ? OFF : 'This page is not part of the recording.');
  };
  const reset = document.getElementById('reset');
  if (reset) reset.hidden = true;
})();