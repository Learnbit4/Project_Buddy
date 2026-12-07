CSS = r"""
:root{
  --bg:#f4f5fa;--surface:#fff;--surface-2:#f7f8fc;--text:#0f172a;--muted:#64748b;--border:#e3e7f0;
  --accent:#4f46e5;--accent-h:#4338ca;--accent-soft:#eef0ff;--accent-text:#4338ca;
  --ok:#047857;--ok-soft:#d8f5e8;--warn:#b45309;--warn-soft:#fdf0cf;--bad:#b91c1c;--bad-soft:#fde4e4;--info:#0369a1;--info-soft:#e0f1fb;
  --shadow:0 1px 2px rgba(15,23,42,.05),0 6px 20px rgba(15,23,42,.06);--radius:14px;
  --font:"Inter","Segoe UI Variable","Segoe UI",system-ui,-apple-system,Roboto,sans-serif;
}
:root[data-theme=dark]{
  --bg:#0a0f1e;--surface:#121a2c;--surface-2:#172139;--text:#e7eaf3;--muted:#93a1ba;--border:#222f4a;
  --accent:#8b8df8;--accent-h:#a4a6fb;--accent-soft:#222655;--accent-text:#c9caff;
  --ok:#34d399;--ok-soft:#073627;--warn:#fbbf24;--warn-soft:#3a2b08;--bad:#f87171;--bad-soft:#3f1717;--info:#7dd3fc;--info-soft:#0b2b40;
  --shadow:0 1px 2px rgba(0,0,0,.45),0 10px 30px rgba(0,0,0,.28);
}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--text);font:14.5px/1.55 var(--font);-webkit-font-smoothing:antialiased}
[hidden]{display:none!important}
a{color:var(--accent-text)}h1,h2,h3{margin:0;letter-spacing:-.015em}h1{font-size:26px;line-height:1.2;overflow-wrap:anywhere}h2{font-size:16px}h3{font-size:15px}
p{margin:0}.muted{color:var(--muted)}.small{font-size:12.5px}.mono{font-variant-numeric:tabular-nums}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:6px}
.i{width:18px;height:18px;flex:none}.i.sm{width:15px;height:15px}.i.lg{width:22px;height:22px}

/* shell */
.app{display:grid;grid-template-columns:248px minmax(0,1fr);min-height:100vh}
@media(min-width:881px){.app{background-image:linear-gradient(90deg,var(--surface) 0 247px,var(--border) 247px 248px,transparent 248px)}.side{border-right:0!important;background:transparent!important}}
.side{position:sticky;top:0;height:100vh;padding:22px 14px 18px;background:var(--surface);border-right:1px solid var(--border);display:flex;flex-direction:column;gap:22px}
.brand{display:flex;align-items:center;gap:11px;font-weight:700;font-size:16px;color:var(--text);text-decoration:none;padding:2px 8px}
.logo{width:34px;height:34px;border-radius:10px;background:linear-gradient(135deg,#6366f1,#06b6d4);display:grid;place-items:center;color:#fff;box-shadow:0 4px 12px rgba(79,70,229,.35)}
.nav{display:flex;flex-direction:column;gap:4px}
.nav a{display:flex;gap:11px;align-items:center;padding:10px 12px;border-radius:10px;color:var(--muted);text-decoration:none;font-weight:600}
.nav a:hover{background:var(--surface-2);color:var(--text)}.nav a.active{background:var(--accent-soft);color:var(--accent-text)}
.nav .live{margin-left:auto;width:8px;height:8px;border-radius:50%;background:var(--bad);animation:pulse 1.4s infinite}
.side-foot{margin-top:auto;display:flex;align-items:center;justify-content:space-between;gap:8px;color:var(--muted);font-size:12.5px;padding:0 6px}
.side-foot .lock{display:flex;align-items:center;gap:6px}
.content{padding:34px clamp(18px,4vw,52px) 60px;width:100%;max-width:1220px;min-width:0}
@media(max-width:880px){
  .app{grid-template-columns:minmax(0,1fr)}.side{position:static;height:auto;flex-direction:row;flex-wrap:wrap;align-items:center;gap:10px;padding:12px 16px;border-right:0;border-bottom:1px solid var(--border)}
  .nav{flex-direction:row}.side-foot{margin:0 0 0 auto}.side-foot .lock span{display:none}.content{padding-top:24px}
}

/* page header + buttons */
.page-head{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;flex-wrap:wrap;margin-bottom:24px}
.page-head .sub{color:var(--muted);margin-top:6px}.crumb{display:inline-flex;align-items:center;gap:6px;color:var(--muted);text-decoration:none;font-weight:600;margin-bottom:12px}
.crumb:hover{color:var(--text)}.actions{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;font:inherit;font-weight:600;padding:9px 16px;border-radius:10px;border:1px solid var(--border);background:var(--surface);color:var(--text);cursor:pointer;text-decoration:none;transition:background .15s,border-color .15s,transform .05s,box-shadow .15s}
.btn:hover{background:var(--surface-2);border-color:color-mix(in srgb,var(--border),var(--text) 18%)}.btn:active{transform:translateY(1px)}
.btn-primary{background:var(--accent);border-color:var(--accent);color:#fff;box-shadow:0 2px 8px rgba(79,70,229,.3)}.btn-primary:hover{background:var(--accent-h);border-color:var(--accent-h)}
.btn-danger{background:var(--bad);border-color:var(--bad);color:#fff}.btn-danger:hover{filter:brightness(1.08);background:var(--bad)}
.btn-ghost{background:transparent;border-color:transparent;color:var(--muted)}.btn-ghost:hover{background:var(--bad-soft);color:var(--bad);border-color:transparent}
.btn[disabled]{opacity:.45;cursor:not-allowed;box-shadow:none}.btn-sm{padding:6px 12px;font-size:13px}
.icon-btn{display:inline-grid;place-items:center;width:32px;height:32px;border-radius:9px;border:1px solid var(--border);background:var(--surface);color:var(--muted);cursor:pointer}
.icon-btn:hover{color:var(--text);background:var(--surface-2)}

/* cards, stats */
.card{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);box-shadow:var(--shadow);padding:20px}
.card-head{display:flex;align-items:center;gap:10px;margin-bottom:12px}.card-head .i{color:var(--accent)}.card-head .count{margin-left:auto}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px;margin-bottom:22px}
.stat{display:flex;gap:14px;align-items:center;padding:18px}.stat .ico{width:44px;height:44px;border-radius:12px;display:grid;place-items:center;background:var(--accent-soft);color:var(--accent-text)}
.stat .ico.ok{background:var(--ok-soft);color:var(--ok)}.stat .ico.warn{background:var(--warn-soft);color:var(--warn)}.stat .ico.info{background:var(--info-soft);color:var(--info)}
.stat .n{font-size:26px;font-weight:700;letter-spacing:-.02em;line-height:1.1}.stat .l{color:var(--muted);font-size:13px}
.stack{display:flex;flex-direction:column;gap:16px}.grid-eq{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;align-items:start}
@media(max-width:860px){.grid-eq{grid-template-columns:1fr}}

/* notices + chips */
.notice{display:flex;gap:12px;padding:12px 14px;border-radius:12px;font-size:13.5px;border:1px solid transparent}
.notice .i{margin-top:2px}.notice.warn{background:var(--warn-soft);color:var(--warn)}.notice.info{background:var(--info-soft);color:var(--info)}.notice.bad{background:var(--bad-soft);color:var(--bad)}
.notice b{font-weight:700}.notice p+p{margin-top:8px}.notice ul{margin:6px 0 0;padding-left:18px}.notice.warn,.notice.info,.notice.bad{color:var(--text)}.notice.warn .i{color:var(--warn)}.notice.info .i{color:var(--info)}.notice.bad .i{color:var(--bad)}
.chip{display:inline-flex;align-items:center;gap:6px;padding:2px 10px;border-radius:999px;font-size:12px;font-weight:600;background:var(--surface-2);color:var(--muted);white-space:nowrap}
.chip::before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor}
.chip.ok{background:var(--ok-soft);color:var(--ok)}.chip.warn{background:var(--warn-soft);color:var(--warn)}.chip.bad{background:var(--bad-soft);color:var(--bad)}.chip.info{background:var(--info-soft);color:var(--info)}.chip.plain::before{display:none}

/* toolbar, table */
.toolbar{display:flex;gap:12px;flex-wrap:wrap;align-items:center;margin-bottom:14px}
.search{position:relative;flex:1;min-width:220px;max-width:380px}.search .i{position:absolute;left:12px;top:50%;transform:translateY(-50%);color:var(--muted)}
input[type=text],input:not([type]),input[type=search]{font:inherit;color:var(--text);background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:9px 12px;width:100%}
.search input{padding-left:38px}input:focus{outline:2px solid var(--accent);outline-offset:0;border-color:var(--accent)}
.seg-ctl{display:inline-flex;background:var(--surface-2);border:1px solid var(--border);border-radius:10px;padding:3px}
.seg-ctl button{font:inherit;font-weight:600;border:0;background:none;color:var(--muted);padding:6px 14px;border-radius:8px;cursor:pointer}.seg-ctl button[aria-pressed=true]{background:var(--surface);color:var(--text);box-shadow:var(--shadow)}
.tbl-wrap{overflow-x:auto;padding:0}.tbl{width:100%;border-collapse:separate;border-spacing:0}
.tbl th{font-size:11.5px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:700;text-align:left;padding:12px 16px;background:var(--surface-2);border-bottom:1px solid var(--border);white-space:nowrap}
.tbl td{padding:14px 16px;border-bottom:1px solid var(--border);vertical-align:middle}.tbl tr:last-child td{border-bottom:0}
.tbl tbody tr:hover td{background:var(--surface-2)}.tbl td.num{font-variant-numeric:tabular-nums}
.title-cell{display:flex;align-items:center;gap:12px}.title-cell a{font-weight:600;color:var(--text);text-decoration:none}.title-cell a:hover{color:var(--accent-text);text-decoration:underline}
.type-ico{width:36px;height:36px;border-radius:10px;background:var(--accent-soft);color:var(--accent-text);display:grid;place-items:center;flex:none}.type-ico.doc{background:var(--info-soft);color:var(--info)}
.empty{text-align:center;padding:44px 20px;color:var(--muted)}.empty .i{width:40px;height:40px;color:var(--accent);margin-bottom:10px}.empty h3{color:var(--text);margin-bottom:6px}

/* upload */
.drop{border:2px dashed var(--border);border-radius:var(--radius);padding:26px;display:flex;align-items:center;gap:18px;flex-wrap:wrap;transition:border-color .15s,background .15s;background:var(--surface)}
.drop.over{border-color:var(--accent);background:var(--accent-soft)}.drop .ico{width:48px;height:48px;border-radius:14px;background:var(--accent-soft);color:var(--accent-text);display:grid;place-items:center}
.drop .txt{flex:1;min-width:220px}.drop .txt b{display:block;font-size:15px}.upload-opts{margin-top:14px;display:flex;flex-direction:column;gap:12px}
.filebox{display:flex;align-items:center;gap:12px;padding:12px 14px;border:1px solid var(--border);border-radius:12px;background:var(--surface-2)}.filebox .grow{flex:1;min-width:0}.filebox .name{font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
label.check{display:flex;gap:10px;align-items:flex-start;cursor:pointer}input[type=checkbox]{width:17px;height:17px;margin-top:2px;accent-color:var(--accent)}
.progress{height:8px;border-radius:99px;background:var(--surface-2);border:1px solid var(--border);overflow:hidden;min-width:200px;flex:1}.progress>i{display:block;height:100%;width:0;background:var(--accent);transition:width .4s}
.jobline{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.mt{margin-top:10px}.mb{margin-bottom:14px}

/* tabs, lists, action items */
.tabs{display:flex;gap:4px;border-bottom:1px solid var(--border);margin:26px 0 18px}
.tab{display:inline-flex;align-items:center;gap:8px;padding:10px 14px;border:0;background:none;color:var(--muted);font:inherit;font-weight:600;border-bottom:2px solid transparent;cursor:pointer;margin-bottom:-1px}
.tab:hover{color:var(--text)}.tab[aria-selected=true]{color:var(--accent-text);border-color:var(--accent)}.tab .chip{padding:0 8px}
.summary{font-size:15.5px;line-height:1.65}.bul{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:10px}
.bul li{display:flex;gap:10px}.bul li::before{content:"";flex:none;width:7px;height:7px;border-radius:50%;background:var(--accent);margin-top:8px}.bul.risk li::before{background:var(--warn)}
.avatar{width:28px;height:28px;border-radius:50%;display:inline-grid;place-items:center;font-size:11px;font-weight:700;color:#fff;flex:none}
.a0{background:#4f46e5}.a1{background:#0891b2}.a2{background:#059669}.a3{background:#d97706}.a4{background:#db2777}.a5{background:#7c3aed}.avatar.none{background:var(--border);color:var(--muted)}
.owner{display:flex;align-items:center;gap:9px;white-space:nowrap}.task{font-weight:600}.ts{color:var(--muted);font-variant-numeric:tabular-nums}

/* transcript */
.tx-tools{display:flex;gap:12px;align-items:center;margin-bottom:10px;flex-wrap:wrap}
.line{display:grid;grid-template-columns:74px 84px minmax(0,1fr);gap:12px;padding:9px 4px;border-bottom:1px solid var(--border)}.line:last-child{border-bottom:0}
.who{font-weight:700;font-size:12.5px}.who-remote{color:var(--info)}.who-you{color:var(--ok)}.who-other{color:var(--accent-text)}.line p{word-break:break-word}
@media(max-width:640px){.line{grid-template-columns:1fr}}

/* record */
.rec-grid{display:grid;grid-template-columns:minmax(0,380px) minmax(0,1fr);gap:16px;align-items:start}@media(max-width:980px){.rec-grid{grid-template-columns:1fr}}
.rec-state{display:flex;align-items:center;gap:12px}.rec-dot{width:14px;height:14px;border-radius:50%;background:var(--muted)}.rec-state.on .rec-dot{background:var(--bad);animation:pulse 1.2s infinite}
.timer{font-size:44px;font-weight:700;letter-spacing:-.02em;font-variant-numeric:tabular-nums;margin:6px 0 14px}
.meter-row{display:grid;grid-template-columns:62px 1fr 56px;align-items:center;gap:10px;margin:8px 0;font-size:13px}.meter{height:10px;border-radius:99px;background:var(--surface-2);border:1px solid var(--border);overflow:hidden}
.meter>i{display:block;height:100%;width:0;background:var(--ok);transition:width .25s}.meter>i.hot{background:var(--warn)}.meter>i.max{background:var(--bad)}
.devices{display:flex;flex-direction:column;gap:8px}.dev{display:flex;gap:10px;align-items:center;font-size:13px}.dev .i{color:var(--accent)}.dev span{overflow:hidden;text-overflow:ellipsis}
.live-feed{min-height:260px;max-height:62vh;overflow:auto}.live-feed .line{grid-template-columns:70px 78px minmax(0,1fr)}
.form-row{display:flex;flex-direction:column;gap:6px;margin:14px 0}.form-row label.lbl{font-weight:600;font-size:13px}

/* dialog + toast */
dialog{border:1px solid var(--border);border-radius:18px;background:var(--surface);color:var(--text);padding:0;max-width:480px;width:calc(100% - 32px);box-shadow:0 30px 80px rgba(2,6,23,.45)}
dialog::backdrop{background:rgba(2,6,23,.6);backdrop-filter:blur(3px)}.dlg{padding:24px;display:flex;flex-direction:column;gap:14px}
.dlg .ico{width:44px;height:44px;border-radius:12px;background:var(--bad-soft);color:var(--bad);display:grid;place-items:center}.dlg-actions{display:flex;justify-content:flex-end;gap:10px;margin-top:4px}
.phrase{background:var(--surface-2);border:1px solid var(--border);border-radius:8px;padding:2px 8px;font-weight:700;word-break:break-word}
#toasts{position:fixed;right:20px;bottom:20px;display:flex;flex-direction:column;gap:10px;z-index:60}
.toast{display:flex;gap:10px;align-items:center;padding:12px 16px;border-radius:12px;background:var(--text);color:var(--bg);box-shadow:var(--shadow);font-weight:600;animation:rise .25s}
.toast.bad{background:var(--bad);color:#fff}.toast.ok{background:var(--ok);color:#fff}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.35}}@keyframes rise{from{transform:translateY(8px);opacity:0}to{transform:none;opacity:1}}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
"""

THEME_JS = """
(() => {
  let t = null;
  try { t = localStorage.getItem('buddy-theme'); } catch (e) {}
  if (t !== 'light' && t !== 'dark') t = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  document.documentElement.dataset.theme = t;
})();
"""

JS = r"""
(() => {
  const meta = document.querySelector('meta[name=buddy-token]');
  const token = meta ? meta.content : '';
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const post = (url, body) => fetch(url, {method: 'POST', headers: {'X-Buddy-Token': token, 'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
  const names = {ingest: 'Reading', map: 'Analyzing', reduce: 'Summarizing', verify: 'Verifying', export: 'Writing PDF'};

  function toast(msg, kind) {
    const box = $('#toasts'); if (!box) return;
    const t = document.createElement('div'); t.className = 'toast ' + (kind || ''); t.textContent = msg; box.append(t);
    setTimeout(() => t.remove(), 4200);
  }
  window.buddyToast = toast;

  // theme
  const themeBtn = $('#theme');
  if (themeBtn) themeBtn.addEventListener('click', () => {
    const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem('buddy-theme', next); } catch (e) {}
  });

  // toast after redirect
  const qs = new URLSearchParams(location.search);
  if (qs.get('deleted')) { toast('Session deleted', 'ok'); history.replaceState(null, '', location.pathname); }

  // sessions: search + type filter
  const rows = $$('tr.row');
  if (rows.length) {
    let kind = 'all', q = '';
    const apply = () => {
      let shown = 0;
      rows.forEach((r) => { const ok = (kind === 'all' || r.dataset.type === kind) && r.dataset.title.includes(q); r.hidden = !ok; if (ok) shown++; });
      const none = $('#no-match'); if (none) none.hidden = shown !== 0;
    };
    const search = $('#search'); if (search) search.addEventListener('input', () => { q = search.value.trim().toLowerCase(); apply(); });
    $$('.seg-ctl button').forEach((b) => b.addEventListener('click', () => {
      $$('.seg-ctl button').forEach((x) => x.setAttribute('aria-pressed', 'false')); b.setAttribute('aria-pressed', 'true'); kind = b.dataset.kind; apply();
    }));
  }

  // tabs
  $$('.tab').forEach((tab) => tab.addEventListener('click', () => {
    $$('.tab').forEach((t) => t.setAttribute('aria-selected', String(t === tab)));
    $$('.panel').forEach((p) => { p.hidden = p.id !== tab.dataset.panel; });
  }));

  // transcript search
  const txSearch = $('#tx-search');
  if (txSearch) txSearch.addEventListener('input', () => {
    const q = txSearch.value.trim().toLowerCase(); let n = 0;
    $$('#tx .line').forEach((l) => { const ok = l.textContent.toLowerCase().includes(q); l.hidden = !ok; if (ok) n++; });
    const c = $('#tx-count'); if (c) c.textContent = n + ' lines';
  });

  // job tracking (analysis and uploads)
  function track(jobId, ui, onDone) {
    const timer = setInterval(async () => {
      let j; try { j = await (await fetch('/api/jobs/' + jobId)).json(); } catch (e) { return; }
      const label = (names[j.stage] || j.stage) + ' ' + j.done + '/' + j.total + ' \u00b7 ' + Math.round(j.elapsed_s) + 's';
      if (j.state === 'running') { ui.bar.parentElement.hidden = false; ui.bar.style.width = (j.total ? Math.max(4, 100 * j.done / j.total) : 6) + '%'; ui.status.textContent = label; return; }
      clearInterval(timer); ui.bar.parentElement.hidden = true; ui.cancel.hidden = true;
      if (j.state === 'done') { ui.status.textContent = 'Done'; onDone(j); }
      else if (j.state === 'cancelled') { ui.status.textContent = 'Cancelled'; ui.reset(); toast('Cancelled'); }
      else { ui.status.textContent = ''; ui.reset(); toast(j.error || 'Failed', 'bad'); const e = $('#job-error'); if (e) { e.hidden = false; e.querySelector('span').textContent = j.error || 'Failed'; } }
    }, 1000);
    ui.cancel.hidden = false; ui.cancel.disabled = false;
    ui.cancel.onclick = async () => { ui.cancel.disabled = true; await post('/api/jobs/' + jobId + '/cancel'); };
  }

  // analyze an existing session
  const analyze = $('#analyze');
  if (analyze) {
    const ui = {bar: $('#job-bar'), status: $('#job-status'), cancel: $('#job-cancel'), reset: () => { analyze.disabled = false; }};
    analyze.addEventListener('click', async () => {
      analyze.disabled = true; ui.status.textContent = 'Starting...';
      const r = await post('/api/sessions/' + analyze.dataset.session + '/analyze', {include_transcript: analyze.dataset.transcript === '1'});
      const j = await r.json();
      if (!r.ok) { ui.status.textContent = ''; toast(j.detail || 'Could not start', 'bad'); analyze.disabled = false; return; }
      track(j.id, ui, () => location.reload());
    });
  }

  // delete with typed confirmation
  const dlg = $('#del-dialog');
  if (dlg) {
    const input = $('#del-input'), go = $('#del-go');
    $('#delete').addEventListener('click', () => { input.value = ''; go.disabled = true; dlg.showModal(); input.focus(); });
    input.addEventListener('input', () => { go.disabled = input.value.trim() !== dlg.dataset.phrase; });
    $('#del-cancel').addEventListener('click', () => dlg.close());
    go.addEventListener('click', async () => {
      go.disabled = true;
      const r = await post('/api/sessions/' + dlg.dataset.session + '/delete', {confirm: input.value});
      if (r.ok) { location.href = '/?deleted=1'; return; }
      const j = await r.json(); dlg.close(); toast(j.detail || 'Could not delete', 'bad');
    });
  }

  // upload a document
  const drop = $('#drop');
  if (drop) {
    const file = $('#file'), opts = $('#upload-opts'), info = $('#file-name'), size = $('#file-size'), go = $('#upload-go');
    const ui = {bar: $('#up-bar'), status: $('#up-status'), cancel: $('#up-cancel'), reset: () => { go.disabled = false; }};
    const okExt = ['.pdf', '.docx', '.md', '.txt']; let chosen = null;
    const fmt = (n) => n > 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB';
    function pick(f) {
      if (!f) return;
      const ext = f.name.slice(f.name.lastIndexOf('.')).toLowerCase();
      if (!okExt.includes(ext)) { toast('Unsupported file type. Use PDF, DOCX, Markdown or text.', 'bad'); return; }
      if (f.size > 25 * 1048576) { toast('That file is larger than 25 MB.', 'bad'); return; }
      chosen = f; info.textContent = f.name; size.textContent = fmt(f.size); opts.hidden = false; go.disabled = false;
    }
    $('#pick').addEventListener('click', () => file.click());
    file.addEventListener('change', () => pick(file.files[0]));
    ['dragenter', 'dragover'].forEach((e) => drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.add('over'); }));
    ['dragleave', 'drop'].forEach((e) => drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.remove('over'); }));
    drop.addEventListener('drop', (ev) => pick(ev.dataTransfer.files[0]));
    $('#upload-clear').addEventListener('click', () => { chosen = null; file.value = ''; opts.hidden = true; });
    go.addEventListener('click', async () => {
      if (!chosen) return;
      go.disabled = true; ui.status.textContent = 'Uploading...';
      const fd = new FormData(); fd.append('file', chosen); fd.append('include_transcript', $('#include-src').checked ? '1' : '0');
      const r = await fetch('/api/upload', {method: 'POST', headers: {'X-Buddy-Token': token}, body: fd});
      const j = await r.json();
      if (!r.ok) { ui.status.textContent = ''; toast(j.detail || 'Upload failed', 'bad'); go.disabled = false; return; }
      track(j.id, ui, (job) => { location.href = '/s/' + job.session_id; });
    });
  }
})();
"""

RECORD_JS = r"""
(() => {
  const token = document.querySelector('meta[name=buddy-token]').content;
  const $ = (s) => document.querySelector(s);
  const post = (url, body) => fetch(url, {method: 'POST', headers: {'X-Buddy-Token': token, 'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
  const hms = (s) => { s = Math.floor(s); const p = (n) => String(n).padStart(2, '0'); return p(Math.floor(s / 3600)) + ':' + p(Math.floor(s % 3600 / 60)) + ':' + p(s % 60); };
  let next = 0, timer = null;

  fetch('/api/devices').then((r) => r.json()).then((d) => {
    const box = $('#devices'); box.textContent = '';
    const add = (label, text) => { const row = document.createElement('div'); row.className = 'dev'; const b = document.createElement('b'); b.textContent = label; const s = document.createElement('span'); s.textContent = text; row.append(b, s); box.append(row); };
    if (d.error) { add('Audio', d.error); return; }
    const pick = (kind) => (d.devices.filter((x) => x.kind === kind && x.is_default)[0] || d.devices.filter((x) => x.kind === kind)[0]);
    const l = pick('loopback'), m = pick('input');
    add('Remote', l ? l.name : 'none found'); add('Your mic', m ? m.name : 'none found');
  });

  const sync = () => { $('#start').disabled = !$('#consent').checked; };
  $('#consent').addEventListener('change', sync);

  function addLines(lines) {
    const box = $('#lines');
    if (lines.length && box.dataset.empty === '1') { box.textContent = ''; box.dataset.empty = '0'; }
    const atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 40;
    for (const l of lines) {
      const row = document.createElement('div'); row.className = 'line';
      const ts = document.createElement('span'); ts.className = 'ts'; ts.textContent = l.timestamp;
      const sp = document.createElement('span'); sp.className = 'who ' + (l.speaker === 'You' ? 'who-you' : l.speaker === 'Remote' ? 'who-remote' : 'who-other'); sp.textContent = l.speaker;
      const tx = document.createElement('p'); tx.textContent = l.text;
      row.append(ts, sp, tx); box.append(row);
    }
    if (lines.length && atBottom) box.scrollTop = box.scrollHeight;
  }
  const level = (bar, label, db) => {
    const pct = Math.max(0, Math.min(100, (db + 70) / 70 * 100)); bar.style.width = pct + '%';
    bar.className = db > -6 ? 'max' : db > -20 ? 'hot' : ''; label.textContent = db <= -89 ? 'silent' : db + ' dB';
  };

  async function tick() {
    const s = await (await fetch('/api/record/status')).json();
    const t = await (await fetch('/api/record/transcript?after=' + next)).json();
    addLines(t.lines); next = t.next;
    const live = s.state === 'recording' || s.state === 'stopping';
    $('#setup').hidden = live || s.state === 'stopped' || s.state === 'failed';
    $('#running').hidden = !live;
    $('#rec-state').className = 'rec-state' + (live ? ' on' : '');
    $('#rec-label').textContent = s.state === 'stopping' ? 'Finishing transcription' : live ? 'Recording' : 'Stopped';
    $('#timer').textContent = hms(s.elapsed_s);
    level($('#remote-bar'), $('#remote-db'), s.remote_db); level($('#you-bar'), $('#you-db'), s.you_db);
    $('#lag').textContent = (s.stt_ready ? '' : 'Loading the speech model... ') + (s.lag_s > 0 ? Math.round(s.lag_s) + ' s of speech still to transcribe' : '');
    $('#count').textContent = s.segments + ' lines';
    $('#stop').hidden = s.state !== 'recording'; $('#skip').hidden = s.state !== 'stopping';
    const err = $('#errors'); err.hidden = !s.errors.length; err.querySelector('span').textContent = s.errors.join(' | ');
    if (s.state === 'stopped' || s.state === 'failed') {
      clearInterval(timer);
      const done = $('#done'); done.hidden = false; done.textContent = '';
      const msg = document.createElement('p'); msg.textContent = (s.state === 'failed' ? 'The recording ended with an error. ' : 'Recording saved. ') + s.segments + ' lines.' + (s.note ? ' ' + s.note : ''); done.append(msg);
      if (s.session_id) { const a = document.createElement('a'); a.className = 'btn btn-primary'; a.href = '/s/' + s.session_id; a.textContent = 'Open the session'; const w = document.createElement('div'); w.className = 'mt'; w.append(a); done.append(w); }
    }
  }

  $('#start').addEventListener('click', async () => {
    $('#start').disabled = true;
    const r = await post('/api/record/start', {title: $('#title').value, consent: $('#consent').checked});
    if (!r.ok) { const j = await r.json(); window.buddyToast('Could not start: ' + (j.detail || r.status), 'bad'); sync(); return; }
    next = 0; $('#lines').textContent = 'Nothing yet.'; $('#lines').dataset.empty = '1';
    timer = setInterval(tick, 1000); tick();
  });
  $('#stop').addEventListener('click', async () => { $('#stop').disabled = true; await post('/api/record/stop', {analyze_after: $('#after').checked}); tick(); });
  $('#skip').addEventListener('click', async () => { $('#skip').disabled = true; await post('/api/record/skip'); });

  fetch('/api/record/status').then((r) => r.json()).then((s) => { if (s.state === 'recording' || s.state === 'stopping') { timer = setInterval(tick, 1000); tick(); } });
})();
"""
