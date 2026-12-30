// 校驗網頁 [D292]。只用 docs/interfaces/review-api.md 的 API，所以校驗團隊可以換成自己的畫面。
// 文件的內容不可信：一律經 h() 放進 textContent，這裡不使用 innerHTML。
const $ = (id) => document.getElementById(id);
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'style') Object.assign(el.style, v);
    else if (k === 'value' || k === 'checked' || k === 'disabled') el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...kids.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false));
  return el;
}
class Failed extends Error { constructor(status, body) { super(body?.error?.message || '伺服器沒有回應。請確認它還在執行。'); this.status = status; this.body = body?.error || {}; } }
async function api(path, body) {
  let res, data = null;
  try {
    res = await fetch('/api' + path, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    data = await res.json();
  } catch { if (!res) throw new Failed(0); }
  if (!res.ok) throw new Failed(res.status, data);
  return data;
}
let sayTimer;
function say(text, ms = 7000) { $('say').textContent = text; clearTimeout(sayTimer); if (text) sayTimer = setTimeout(() => say(''), ms); }
const put = (el, ...kids) => { el.append(...h('div', {}, kids).childNodes); return el; };
const guard = (fn) => async (...a) => { try { return await fn(...a); } catch (e) { console.error(e); say(e instanceof Failed ? e.message : '網頁發生錯誤。請重新載入。', 12000); } };
const enc = encodeURIComponent;
const time = (t) => t ? new Date(t).toLocaleString('zh-TW', {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false}) : '';
const letter = (n) => (n > 26 ? letter(Math.floor((n - 1) / 26)) : '') + String.fromCharCode(65 + (n - 1) % 26);
const colOf = (s) => [...s].reduce((a, c) => a * 26 + c.charCodeAt(0) - 64, 0);
function rangeOf(s) { const m = /^([A-Z]+)(\d+)(?::([A-Z]+)(\d+))?$/.exec(s || ''); return m && {c0: colOf(m[1]), r0: +m[2], c1: colOf(m[3] || m[1]), r1: +(m[4] || m[2])}; }

const KINDS = {text: '文字', table: '表格', chart: '圖表', picture: '圖片', ocr: '圖片裡的字', figure: '圖片的說明', figure_type: '圖片的種類', structure: '內容之間的關係', container: '這一頁的基本資料',
  page_image: '整頁的影像', fact: '寫出的句子', relation: '主題', insight: '重點'};
const STATUS = {human: '人看過', program: '只有程式檢查', todo: '還沒看'};
const ACTIONS = {approve: '看過，內容正確', correct: '已改正', reject: '已刪掉'};
const LEVEL = (c) => h('span', {class: 'level', title: '這份內容的機密等級'}, `機密等級 ${c === 'property' ? '專屬' : c}`);
const kindName = (r) => r.kind === 'text' && r.payload.origin === 'program' ? '這一段的標題（平台自動組成，原檔沒有這一行）' : r.kind === 'fact' && r.payload.text.startsWith('資料清單：') ? '程式寫給 agent 的清單說明' : KINDS[r.kind] || '其他內容';
const now = (r) => r.current || r.payload;
const textOf = (p) => p.text ?? p.statement ?? p.label ?? p.figure_type ?? p.title ?? p.note ?? '';

let who = localStorage.getItem('reviewer') || '', project = null, view = null, leaving = null;

function askName(first) {
  return new Promise((done) => {
    const input = h('input', {type: 'text', value: who, maxlength: 80, required: true, id: 'who', autocomplete: 'name'});
    const d = h('dialog', {'aria-labelledby': 'whot'}, h('form', {method: 'dialog', onsubmit: () => { who = input.value.trim(); localStorage.setItem('reviewer', who); }},
      h('h1', {id: 'whot'}, '你的名字'), h('p', {}, '你做的每一個決定都會記下這個名字。平台不會檢查名字是不是真的。'),
      h('p', {}, input), h('button', {class: 'pri'}, '開始')));
    d.addEventListener('cancel', (e) => { if (first) e.preventDefault(); });
    d.addEventListener('close', () => { d.remove(); who ? done() : askName(first).then(done); });
    document.body.append(d); d.showModal(); input.focus();
  });
}

// ---- 上方的列與背景工作 ----
const VIEWS = [['files', '檔案與進度'], ['topics', '跨頁的主題'], ['pending', '待確認'], ['publish', '套用與發佈'], ['compare', '比較前後']];
function drawTop(extra = []) {
  const at = route()[0], n = {pending: project?.unconfirmed, topics: project?.topics.todo};
  $('top').replaceChildren(h('strong', {}, '內容校驗'), h('nav', {'aria-label': '主要頁面'}, VIEWS.map(([k, t]) =>
    h('a', {href: '#/' + k, 'aria-current': at === k || (k === 'files' && at === 'page') ? 'page' : null}, t + (n[k] ? `（${n[k]}）` : '')))),
    ...extra, h('span', {class: 'sp'}), project?.classification ? LEVEL(project.classification) : '', h('button', {onclick: () => askName(false).then(() => drawTop(extra)), title: '換名字'}, `校驗人：${who}`));
  document.title = `內容校驗－${project?.project || ''}`;
}
let polling = null, dismissed = sessionStorage.getItem('job') || '';
function drawJob(job) {
  const el = $('job'); el.className = job?.state || '';
  if (!job || (job.state !== 'running' && dismissed === job.id)) return el.replaceChildren();
  const name = job.kind === 'apply' ? '套用修改' : '發佈新的版本', steps = {};
  for (const s of job.steps) { const t = steps[s.name] ??= [0, 0]; t[0] += s.done; t[1] += s.failed; }
  const past = Object.entries(steps).map(([n, [a, b]]) => `${n} ${a} 份${b ? `（失敗 ${b}）` : ''}`).join('、');
  if (job.state === 'running') {
    const s = Math.max(0, Math.round((Date.now() - new Date(job.at)) / 1000));
    el.replaceChildren(h('strong', {}, `正在${name}…`), h('span', {}, `已經 ${s} 秒。${past ? '做完：' + past + '。' : ''}${job.left ? `還有 ${job.left} 份要做。` : ''}`), h('span', {class: 'sub'}, '你可以繼續看別頁。'));
  } else {
    el.replaceChildren(h('strong', {}, job.state === 'done' ? `${name}：完成` : `${name}：沒有做完`), h('span', {}, job.message),
      job.detail ? h('details', {}, h('summary', {}, '給平台管理者的說明'), h('div', {class: 'sub tx'}, job.detail)) : '',
      job.kind === 'apply' && job.new ? h('a', {class: 'btn', href: '#', onclick: (e) => { e.preventDefault(); gotoNext(true); }}, '看新出現的內容') : '',
      job.kind === 'publish' && route()[0] !== 'publish' ? h('a', {class: 'btn', href: '#/publish'}, '看版本') : '',
      h('button', {onclick: () => { dismissed = job.id; sessionStorage.setItem('job', dismissed); drawJob(job); }}, '關閉'));
  }
}
async function poll() {
  clearTimeout(polling);
  let job;
  try { job = (await api('/job')).job; } catch (e) { say(e.message); polling = setTimeout(poll, 5000); return; }
  const was = project?.job?.state; if (project) project.job = job;
  drawJob(job);
  if (job?.state === 'running') polling = setTimeout(poll, 1000);
  else if (was === 'running') { project = await api('/project'); drawTop(); if (['files', 'publish', 'topics'].includes(route()[0])) show(); else if (route()[0] === 'page' && !dirty()) show(); }
}
const startJob = guard(async (kind) => {
  if (dirty() && !confirm('這一頁有還沒存的修改。要先離開嗎？')) return;
  dismissed = ''; say(''); const {job} = await api('/jobs', {kind, by: who}); project.job = job; drawJob(job); poll();
});

// ---- 檔案與進度 ----
const bar = (c) => { const n = c.human + c.program + c.todo || 1; return h('span', {class: 'bar', role: 'img', 'aria-label': `人看過 ${c.human}，只有程式檢查 ${c.program}，還沒看 ${c.todo}`},
  ['human', 'program', 'todo'].map((k) => h('i', {class: 'c-' + k, style: {width: `${c[k] / n * 100}%`}}))); };
const stateOf = (p) => p.empty ? 'empty' : p.todo ? 'todo' : p.stale ? 'stale' : p.program ? 'program' : 'human';
const allPages = () => project.files.flatMap((f) => f.pages.map((p) => ({...p, source: f.source, filename: f.filename})));
const href = (p) => `#/page/${p.source}/${p.page}`;
function pageLink(p, cur) {
  const s = stateOf(p);
  return h('a', {href: href(p), class: s, 'aria-current': cur ? 'page' : null, title: `${p.label}：${s === 'empty' ? '沒有讀到內容' : `人看過 ${p.human}，只有程式檢查 ${p.program}，還沒看 ${p.todo}${p.stale ? `，套用後會重寫 ${p.stale}` : ''}`}`},
    s === 'human' ? '✓ ' : '', p.label, s === 'stale' ? '（等套用）' : '', s === 'empty' ? '（沒有讀到內容）' : '', p.new ? h('span', {class: 'new'}, ` 新 ${p.new}`) : '');
}
function gotoNext(fresh) {
  const pages = allPages(), [, s, n] = route(), i = pages.findIndex((p) => p.source === s && p.page === +n);
  const order = [...pages.slice(i + 1), ...pages.slice(0, i + 1)];
  const next = order.find((p) => p.new && p.todo) || order.find((p) => p.todo) || (!fresh && order.find((p) => p.program));
  if (next) location.hash = href(next);
  else if (project.topics.stale || pages.some((p) => p.stale)) { location.hash = '#/publish'; say('每一頁都看完了。先套用修改，再看重寫的內容與跨頁的主題。'); }
  else if (project.topics.todo) { location.hash = '#/topics'; say('每一頁都看完了。接下來看跨頁的主題。'); }
  else { location.hash = '#/publish'; say('都看完了。接下來在這裡發佈新的版本。'); }
}
function filesView() {
  const pages = allPages(), count = (k) => pages.filter((p) => stateOf(p) === k).length;
  const legend = (k, t) => h('span', {}, h('i', {class: 'key c-' + k}), t);
  return h('div', {class: 'sheet'}, h('h1', {}, project.project),
    h('p', {}, '請一頁一頁對照原檔。先看讀到的字對不對，再看由它寫出的句子對不對。'),
    h('div', {class: 'box row'}, h('button', {class: 'pri', onclick: () => gotoNext()}, count('todo') || count('program') ? '從還沒看的頁開始' : '繼續'),
      h('span', {}, `共 ${pages.length} 頁。看完 ${count('human')} 頁，只有程式檢查 ${count('program')} 頁，還沒看完 ${count('todo')} 頁`, count('stale') ? `，等套用後再看 ${count('stale')} 頁` : '', count('empty') ? `，沒有讀到內容 ${count('empty')} 頁` : '', '。')),
    h('div', {class: 'legend'}, legend('human', '人看過'), legend('program', '只有程式檢查：直接從檔案讀出，沒有用到 AI'), legend('todo', '還沒看：AI 讀出或寫出的，可能有錯')),
    h('table', {class: 'plain', style: {marginTop: '10px'}}, h('thead', {}, h('tr', {}, ['檔案', '機密等級', '進度（筆數）', '頁'].map((t) => h('th', {scope: 'col'}, t)))),
      h('tbody', {}, project.files.map((f) => { const c = {human: 0, program: 0, todo: 0, stale: 0}; for (const p of f.pages) for (const k in c) c[k] += p[k];
        return h('tr', {}, h('td', {}, h('strong', {}, f.filename), h('br'), h('a', {href: `/api/files/${f.source}`, download: ''}, '下載原檔')), h('td', {}, f.classification),
          h('td', {}, bar(c), h('br'), h('span', {class: 'sub'}, `${c.human}／${c.program}／${c.todo}${c.stale ? `，套用後會重寫 ${c.stale}` : ''}`)), h('td', {}, h('div', {class: 'pages'}, f.pages.map((p) => pageLink({...p, source: f.source}))))); }))),
    h('div', {class: 'box row'}, h('strong', {}, '跨頁的主題與重點'), bar(project.topics), h('span', {class: 'sub'}, `人看過 ${project.topics.human}，還沒看 ${project.topics.todo}`), h('a', {class: 'btn', href: '#/topics'}, '去看')),
    project.unconfirmed ? h('div', {class: 'tip'}, `有 ${project.unconfirmed} 個之前的決定需要你確認，才能發佈。 `, h('a', {href: '#/pending'}, '去確認')) : '');
}

// ---- 送出決定 ----
const decide = (r, action, reason, value) => ({target_id: r.id, fingerprint: r.fingerprint, action, reason, reviewer: who, seen_at: r.decision?.at ?? null, ...(value ? {value} : {})});
const newId = () => crypto.randomUUID ? crypto.randomUUID() : [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, '0')).join('');
async function send(decisions, additions = []) {
  const body = {schema_version: '1', review_id: newId(), decisions, additions};
  try { return await api('/reviews', body); }
  catch (e) { if (e.status === 0) return await api('/reviews', body); throw e; }  // 斷線時不知道有沒有收到。用同一個 id 再送一次，平台只處理一次
}
function plain(message) {  // 平台的訊息是寫給程式看的，換成一般的說法
  return String(message).replace(/(?:v_[0-9a-f]{12}|p_[0-9a-f]+)\/[a-z]-[0-9a-f.]+/g, '這一筆').replace(/`/g, '').replace(/\bvalue\b/g, '內容').replace(/\bcells?\b/g, '格子').replace(/\btext\b/g, '文字')
    .replace(/\blabel\b/g, '主題名稱').replace(/\bmembers\b/g, '句子').replace(/\bspans\b/g, '標記').replace(/\blines\b/g, '每一行');
}
const problem = (e) => e.code === 'changed' ? '你打開這一頁之後，內容改變了，所以這一筆沒有存。' : `平台沒有接受：${plain(e.message)}`;

// ---- 一筆內容 ----
const edits = new Set();  // 開著的編輯區
const dirty = () => [...edits].some((e) => e.isConnected && e.dataset.dirty);
const status = (r) => r.stale ? h('span', {class: 'st'}, '套用後會重寫，現在不用看') : h('span', {class: 'st ' + r.status}, r.status === 'human' && r.decision ? ACTIONS[r.decision.action] : STATUS[r.status]);
const REASONS = {correct: '和原檔不同', reject: '原檔沒有這件事', add: '漏讀'};

function card(r, ctx) {
  const d = r.decision, gone = d?.action === 'reject', p = now(r);
  const el = h('div', {class: `it ${r.stage === 'extract' ? 'read' : ''} ${gone ? 'gone' : ''}`, 'data-id': r.id, tabindex: 0, role: 'group', 'aria-label': kindName(r)});
  const slot = h('div');
  const undo = async () => ctx.after(await send([decide(r, r.by_human ? 'reject' : 'approve', '收回之前的決定')]), r);
  const reject = () => form(slot, r, '為什麼刪掉？', REASONS.reject, '刪掉', async (reason) => ctx.after(await send([decide(r, 'reject', reason)]), r));
  const fix = () => edit(slot, r, ctx);
  const canFix = r.editable && !gone && !r.stale && !['picture', 'container', 'page_image', 'structure'].includes(r.kind);
  el.append(h('div', {class: 'meta'}, h('span', {}, r.by_human ? `人補上的${kindName(r)}` : kindName(r)), status(r), r.new ? h('span', {class: 'new'}, '套用後新出現') : '',
    d ? h('span', {}, `${d.reviewer}，${time(d.at)}${d.action !== 'approve' || r.by_human ? `：${d.reason}` : ''}`) : '', h('div', {class: 'bt'}, 
      canFix && r.kind !== 'table' ? h('button', {onclick: fix, 'data-key': 'e'}, '改正') : '',
      r.editable && !gone && !r.stale && !r.by_human ? h('button', {onclick: reject, 'data-key': 'x'}, '刪掉') : '',
      r.by_human && !gone ? h('button', {onclick: guard(undo)}, '撤掉這一筆') : '',
      d && d.action !== 'approve' && !r.by_human ? h('button', {onclick: guard(undo)}, '收回，用原本的內容') : '')), content(r, ctx, slot),
    r.current ? h('div', {class: 'was'}, '原本：', r.kind === 'table' ? '表格裡標色的格子改過' : h('s', {}, textOf(r.payload))) : '', slot, ctx.extra ? ctx.extra(r) : '');
  el.addEventListener('click', (e) => { if (!e.target.closest('button,input,textarea,a,select')) ctx.select(r); });
  el.addEventListener('focus', () => ctx.select(r, true));
  return el;
}
function content(r, ctx, slot) {
  const p = now(r);
  if (r.kind === 'table') return cells(r, ctx, slot);
  if (r.kind === 'picture') return h('div', {}, p.asset ? h('img', {src: `/api/${p.asset}`, alt: p.alt || '文件裡的圖片', onerror: (e) => e.target.replaceWith(h('div', {class: 'sub'}, '這張圖不能在網頁顯示。請下載原檔看。'))}) : h('span', {class: 'sub'}, '沒有圖片可以顯示'));
  if (r.kind === 'structure') return h('div', {class: 'tx'}, [p.note, p.meaning, ...(p.edges || []).map((e) => `${e.from_text || '？'} → ${e.to_text || '？'}`)].filter(Boolean).join('\n') || `${p.members?.length || 0} 個內容屬於同一組`);
  if (r.kind === 'chart' && p.series) return h('div', {class: 'tx'}, p.text);
  return h('div', {class: 'tx'}, textOf(p));
}
function form(slot, r, ask, reason, label, go) {
  const input = h('input', {type: 'text', value: reason, maxlength: 500, required: true});
  const el = h('form', {class: 'edit', onsubmit: guard(async (e) => { e.preventDefault(); if (input.value.trim()) await go(input.value.trim()); })}, h('label', {}, ask, input),
    h('div', {class: 'row'}, h('button', {class: 'pri'}, label), h('button', {type: 'button', onclick: () => slot.replaceChildren()}, '取消')));
  slot.replaceChildren(el); input.focus(); input.select();
}
async function whole(r) { return r.partial ? await api(`/records/${r.id}`) : r; }
function edit(slot, r, ctx) {
  const p = now(r), box = p.series ? null : h('textarea', {rows: Math.min(12, Math.max(2, Math.ceil(textOf(p).length / 34) + (textOf(p).match(/\n/g) || []).length))}, textOf(p));
  const points = p.series ? p.series.flatMap((s, i) => s.points.map((q, j) => ({i, j, name: `${s.name || ''} ${q.category ?? q.x ?? ''}`, input: h('input', {type: 'text', value: String(q.y)})}))) : [];
  const reason = h('input', {type: 'text', value: REASONS.correct, maxlength: 500, required: true}), bad = h('div', {class: 'err', role: 'alert'});
  const el = h('form', {class: 'edit', oninput: () => { el.dataset.dirty = '1'; }, onsubmit: guard(async (e) => {
    e.preventDefault(); bad.textContent = '';
    const v = structuredClone(p);
    if (box) { v['statement' in p ? 'statement' : 'text' in p ? 'text' : 'label' in p ? 'label' : 'figure_type'] = box.value; if (r.kind === 'ocr') delete v.lines; if (r.kind === 'ocr') v.lines = p.lines; }
    for (const q of points) { const y = Number(q.input.value); if (q.input.value.trim() === '' || Number.isNaN(y)) { bad.textContent = `「${q.name}」要是數字。`; q.input.focus(); return; } v.series[q.i].points[q.j].y = y; }
    if (JSON.stringify(v) === JSON.stringify(p)) { bad.textContent = '內容沒有改變。'; return; }
    if (box && !box.value.trim()) { bad.textContent = '內容不能是空白的。不需要這一筆時，請用「刪掉」。'; return; }
    const res = await send([decide(r, 'correct', reason.value.trim(), v)]);
    if (res.errors.length) { bad.textContent = problem(res.errors[0]); if (res.errors[0].code === 'changed') ctx.after(res, r); return; }
    ctx.after(res, r);
  })}, box ? h('label', {}, r.kind === 'ocr' ? '改成原檔的字（行數要和原本相同）' : r.stage === 'extract' ? '改成原檔的字' : '改成正確的句子', box) : h('div', {}, points.map((q) => h('label', {}, q.name, q.input))),
    h('label', {}, '原因', reason), bad, h('div', {class: 'row'}, h('button', {class: 'pri'}, '存起來'), h('button', {type: 'button', onclick: () => { slot.replaceChildren(); }}, '取消')));
  edits.add(el); slot.replaceChildren(el); (box || points[0]?.input).focus();
  el.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); if (!el.dataset.dirty || confirm('不要剛才的修改嗎？')) slot.replaceChildren(); } if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) el.requestSubmit(); });
}
// 表格：直接點格子改。一次存全部改過的格子
function cells(r, ctx, slot) {
  const p = now(r), changed = new Map(), fixed = !r.editable || r.stale || r.decision?.action === 'reject';
  const was = new Map(r.payload.cells.map((c) => [`${c.row},${c.col}`, c.text])), wrap = h('div', {class: 'tb'}), body = h('table', {class: 'cells'});
  const byRow = {}; const tds = new Map();
  const more = h('div');
  const add = (list) => { for (const c of list) (byRow[c.row] ??= []).push(c);
    for (const n of Object.keys(byRow).map(Number).sort((a, b) => a - b)) {
      if (body.querySelector(`tr[data-r="${n}"]`)) continue;
      body.append(h('tr', {'data-r': n}, byRow[n].sort((a, b) => a.col - b.col).map(cellOf))); } };
  function cellOf(c) {
    const key = `${c.row},${c.col}`, td = h(c.header ? 'th' : 'td', {rowspan: c.rowspan > 1 ? c.rowspan : null, colspan: c.colspan > 1 ? c.colspan : null, class: was.get(key) !== c.text && r.current ? 'chg' : null});
    tds.set(key, td);
    const rest = () => { const v = changed.has(key) ? changed.get(key) : c.text;
      td.replaceChildren(fixed ? h('span', {style: {padding: '3px 8px', display: 'inline-block'}}, v) : h('button', {type: 'button', 'aria-label': `第 ${c.row + 1} 列第 ${c.col + 1} 欄：${v || '空白'}。按下去修改`, onclick: open}, v)); td.classList.toggle('chg', changed.has(key) || (was.get(key) !== c.text && !!r.current)); };
    function open() {
      ctx.select(r);
      const input = h('input', {type: 'text', value: changed.has(key) ? changed.get(key) : c.text, 'aria-label': '這一格的正確內容'});
      const close = (keep) => { if (!input.isConnected) return; if (keep) { input.value === c.text ? changed.delete(key) : changed.set(key, input.value); td.classList.remove('wrong'); } input.onblur = null; rest(); bar(); };
      input.onblur = () => close(true);
      input.addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); close(true); const all = [...tds.keys()], i = all.indexOf(key); if (e.key === 'Tab') tds.get(all[i + (e.shiftKey ? -1 : 1)])?.querySelector('button')?.click(); else slot.querySelector('.pri')?.focus(); } if (e.key === 'Escape') { close(false); td.querySelector('button').focus(); } });
      td.replaceChildren(input); input.focus(); input.select();
    }
    rest(); return td;
  }
  let reason, bad;
  function bar() {
    if (!changed.size) return slot.replaceChildren();
    if (slot.querySelector('.edit')) { slot.querySelector('.n').textContent = `改了 ${changed.size} 格。`; return; }
    reason = h('input', {type: 'text', value: REASONS.correct, maxlength: 500, required: true}); bad = h('div', {class: 'cellerr', role: 'alert'});
    const el = h('form', {class: 'edit', 'data-dirty': '1', onsubmit: guard(async (e) => {
      e.preventDefault(); bad.textContent = ''; for (const td of tds.values()) td.classList.remove('wrong');
      const v = structuredClone(now(await whole(r)));
      for (const c of v.cells) if (changed.has(`${c.row},${c.col}`)) c.text = changed.get(`${c.row},${c.col}`);
      const res = await send([decide(r, 'correct', reason.value.trim(), v)]);
      const x = res.errors[0];
      if (x) { bad.textContent = (x.code === 'cell' ? `第 ${x.row + 1} 列第 ${x.col + 1} 欄沒有存。` : '') + problem(x);
        if (x.code === 'cell') { const td = tds.get(`${x.row},${x.col}`); td?.classList.add('wrong'); td?.after(); td?.scrollIntoView({block: 'nearest'}); td?.setAttribute('title', plain(x.message)); }
        if (x.code !== 'changed') return; }
      ctx.after(res, r);
    })}, h('div', {class: 'n'}, `改了 ${changed.size} 格。`), h('label', {}, '原因', reason), bad,
      h('div', {class: 'row'}, h('button', {class: 'pri'}, '存起來'), h('button', {type: 'button', onclick: () => { changed.clear(); slot.replaceChildren(); body.replaceChildren(); tds.clear(); const all = Object.values(byRow).flat(); for (const k in byRow) delete byRow[k]; add(all); }}, '取消')));
    edits.add(el); slot.replaceChildren(el);
  }
  add(p.cells); wrap.append(body);
  const step = () => { if (!r.partial || r.partial.to >= r.partial.total) { r.partial && (r.partial.seen = true); return more.replaceChildren(); }
    more.replaceChildren(h('button', {type: 'button', onclick: guard(async () => { const next = await api(`/records/${r.id}?from=${r.partial.to}`); for (const c of next.payload.cells) was.set(`${c.row},${c.col}`, c.text); r.partial.to = next.partial.to; add(now(next).cells); step(); })},
      `再顯示 200 列（已顯示 ${r.partial.to}，共 ${r.partial.total} 列）`), h('span', {class: 'sub'}, ' 沒有顯示完的表格，不會算成看過。')); };
  step();
  const out = h('div', {}, fixed ? '' : h('div', {class: 'sub'}, '點格子就能改。'), wrap, more);
  out.mark = (range) => { for (const [k, td] of tds) { const [a] = k.split(',').map(Number); td.classList.toggle('rng', !!range && a + 1 >= range.r0 && a + 1 <= range.r1); } };
  return out;
}

// ---- 一頁 ----
async function pageView(source, n) {
  const data = await api(`/pages/${source}/${n}`);
  n = +n;
  const file = project.files.find((f) => f.source === source), byId = new Map(data.records.map((r) => [r.id, r]));
  const seen = new Set(), cardOf = new Map(), blocks = new Map();
  let sel = null, original = null, warned = false, since = Date.now(), zoom = 1;
  const track = (event) => { const seconds = document.hidden ? 0 : (Date.now() - since) / 1000; since = Date.now(); api('/timing', {event, source, page: n, reviewer: who, seconds}).catch(() => {}); };

  // 分組：頁面上的一塊，加上由它讀出或寫出的內容
  const groups = [], groupOf = new Map();
  const reads = data.records.filter((r) => r.stage === 'extract');
  const parentOf = (r) => ['ocr', 'figure', 'figure_type'].includes(r.kind) ? byId.get(r.payload.target) : r.kind === 'table' ? r.support.map((i) => byId.get(i)).find((x) => x?.kind === 'picture') : null;
  for (const r of reads) if (!parentOf(r)) { const g = {no: groups.length + 1, head: r, items: [r], facts: []}; groups.push(g); groupOf.set(r.id, g); }
  for (const r of reads) if (parentOf(r)) { const g = groupOf.get(parentOf(r).id); if (g) { g.items.push(r); groupOf.set(r.id, g); } }
  const loose = {no: null, head: null, items: [], facts: []};
  for (const r of data.records) if (r.stage !== 'extract') { const gs = r.support.map((i) => groupOf.get(i)).filter(Boolean); (gs.find((g) => !['title', 'heading'].includes(g.head.payload.role)) || gs[0] || loose).facts.push(r); }
  if (loose.facts.length) groups.push(loose);
  const RANK = {table: 1, ocr: 2, figure: 3, figure_type: 4};  // 說明由圖片裡的字寫出，所以先看字
  for (const g of groups) g.items.sort((a, b) => (a === g.head ? 0 : RANK[a.kind] || 5) - (b === g.head ? 0 : RANK[b.kind] || 5));

  const left = h('div', {class: 'scroll', tabindex: 0, 'aria-label': '原檔的畫面'}), list = h('div', {class: 'list'}), missTip = h('div');
  const legend = h('div', {class: 'legend'});
  const ctx = {select, after: guard(async (res, r) => {
    const x = res.errors[0];
    if (x) say(problem(x) + (x.code === 'changed' ? ' 已經重新載入，請再看一次。' : ''), 12000);
    project = await api('/project'); const keep = list.scrollTop; const next = await pageView(source, n);
    const copies = res.warnings.flatMap((w) => w.target_ids).filter((i) => !next.stale.has(i)).length;  // 會重寫的不必檢查
    if (!x) copies ? say(`存好了。另外有 ${copies} 處還是原本的字，請一併檢查。`, 12000) : say(next.stale.size && r?.stage === 'extract' ? '存好了。由它寫出的句子，套用後會重寫，現在不用改。' : '存好了。', 4000);
    next.again = true; swap(next); next.restore(keep, r?.id, seen);
  })};

  function select(r, quiet) {
    if (!r) return;
    if (sel === r.id && quiet) return;
    sel = r.id;
    const g = groupOf.get(r.id) || groups.find((x) => x.facts.includes(r));
    for (const [id, el] of cardOf) el.classList.toggle('on', id === r.id);
    for (const x of groups) x.el?.classList.toggle('on', x === g);
    const ids = new Set([r.id, ...r.support]);
    const tb = g?.items.find((x) => x.kind === 'table'); if (tb) cardOf.get(tb.id)?.querySelector('.tb')?.parentNode.mark?.(r.stage !== 'extract' && !original?.rows ? rangeOf(r.places[0]?.range) : null);
    let first = null;
    for (const [el, b] of blocks) { const on = b.group ? (b.group === g || b.group.items.some((x) => ids.has(x.id))) : false; el.classList.toggle('on', on); if (on) first ??= el; }
    if (original?.kind === 'grid') { const rs = r.places.map((p) => rangeOf(p.range)).filter(Boolean); for (const td of left.querySelectorAll('td')) { const on = rs.some((x) => +td.dataset.r >= x.r0 && +td.dataset.r <= x.r1 && +td.dataset.c >= x.c0 && +td.dataset.c <= x.c1); td.classList.toggle('on', on); if (on) first ??= td; } }
    if (original?.kind === 'text') for (const li of left.querySelectorAll('li')) { const on = r.places.some((p) => p.lines && +li.dataset.n >= p.lines[0] && +li.dataset.n <= p.lines[1]); li.classList.toggle('on', on); if (on) first ??= li; }
    first?.scrollIntoView({block: 'nearest', inline: 'nearest'});
  }
  function fromLeft(g) { const el = cardOf.get((g.items[0] || g.facts[0]).id); select(g.items[0] || g.facts[0]); el?.scrollIntoView({block: 'nearest'}); g.el.scrollIntoView({block: 'nearest'}); }

  // 右邊
  const watch = new IntersectionObserver((es) => { for (const e of es) if (e.isIntersecting) seen.add(e.target.dataset.end); counts(); }, {root: list, threshold: 0});
  for (const g of groups) {
    const one = (r) => { const el = card(r, ctx); cardOf.set(r.id, el); const end = h('i', {'data-end': r.id, style: {display: 'block', height: '1px'}}); el.append(end); watch.observe(end); return el; };
    const quiet = g.head && !g.facts.length && !['title', 'heading'].includes(g.head.payload.role);
    g.quiet = quiet;
    g.el = h('section', {class: 'grp'}, h('div', {class: 'gh'}, g.no ? h('span', {class: 'no'}, String(g.no)) : '', g.head ? '讀到的內容' : '沒有指出位置的句子', quiet ? h('span', {}, '（沒有由它寫出句子）') : ''),
      g.items.map(one), g.facts.length && g.head ? h('div', {class: 'gh'}, `由它寫出的句子，${g.facts.length} 句`) : '', g.facts.map(one));
    list.append(g.el);
  }
  if (!data.records.length) list.append(h('div', {class: 'tip'}, '這一頁沒有讀到任何內容。請看左邊。需要的內容請按「補上漏讀的內容」。'));
  list.prepend(missTip);
  const open = () => data.records.filter((r) => r.editable && !r.stale && !r.decision && r.status !== 'human');
  const full = (r) => !r.partial || r.partial.to >= r.partial.total;
  const info = h('div', {class: 'sub'});
  function counts() { const left = open(), unseen = left.filter((r) => !seen.has(r.id)).length; info.textContent = left.length ? `這一頁共 ${data.records.length} 筆，還有 ${left.length} 筆要確認${unseen ? `，其中 ${unseen} 筆還沒有捲到` : '，都已經顯示'}。` : data.records.length ? `這一頁共 ${data.records.length} 筆，都看過了。` : '這一頁沒有讀到內容。'; pass.firstChild.textContent = left.length ? '這一頁其他的都對，看下一頁' : '看下一頁'; }
  const pass = h('button', {class: 'pri', onclick: guard(approve)}, '這一頁其他的都對，看下一頁', h('kbd', {}, 'Enter'));
  async function approve() {
    if (pass.disabled) return;
    if (dirty()) return say('這一頁有還沒存的修改。請先存起來或取消。');
    const left = open(), unseen = left.filter((r) => !seen.has(r.id));
    if (unseen.length) { cardOf.get(unseen[0].id).scrollIntoView({block: 'start'}); select(unseen[0]); return say(`還有 ${unseen.length} 筆沒有看到。已經捲到第一筆，看完再按一次。`); }
    if (!original) return say('左邊的原檔還沒有顯示。請等它出來再確認。');
    if (original.missed?.length && !warned) { warned = true; missTip.scrollIntoView(); return say(`原檔有 ${original.missed.length} 處的字，右邊找不到。確定都不需要時，再按一次。`); }
    if (original.textless && !warned) { warned = true; return say('這一頁是影像，程式不能替你找漏讀的字。請看左邊有沒有沒框到的字。沒有時，再按一次。', 10000); }
    pass.disabled = true;
    try {
      const go = left.filter(full), rest = left.length - go.length;
      if (go.length) {
        const res = await send(go.map((r) => decide(r, 'approve', '整頁對照過原檔')));
        if (res.errors.length) { project = await api('/project'); await show(); return say(`有 ${res.errors.length} 筆在你打開之後改變了，沒有通過。已經重新載入，請再看一次。`, 12000); }
      }
      project = await api('/project'); drawTop();
      if (rest) { await show(); return say(`有 ${rest} 張表沒有顯示完，沒有算成看過。`); }
      track('pass'); gotoNext();
    } finally { pass.disabled = false; }
  }

  // 補上漏讀的內容
  const addBox = h('div'); let drawing = false, draft = null;
  function add(pre = {}) {
    draft = {region: pre.region, range: pre.range, line: pre.line};
    const type = h('select', {onchange: () => { hint.hidden = type.value === 'text'; }}, h('option', {value: 'text'}, '文字'), h('option', {value: 'table'}, '表格'));
    const box = h('textarea', {rows: 4}, pre.text || ''), reason = h('input', {type: 'text', value: REASONS.add, required: true, maxlength: 500}), bad = h('div', {class: 'err', role: 'alert'});
    const hint = h('div', {class: 'sub', hidden: true}, '第一列是表頭。一列寫一行，欄與欄之間用 Tab 或 | 分開。可以直接從 Excel 貼上。');
    const where = h('div', {class: 'sub'});
    const el = h('form', {class: 'edit', oninput: () => { el.dataset.dirty = '1'; }, onsubmit: guard(async (e) => {
      e.preventDefault(); bad.textContent = '';
      if (!box.value.trim()) { bad.textContent = '請寫下漏讀的內容。'; return; }
      let payload = {origin: 'native', role: 'body', text: box.value.trim()};
      if (type.value === 'table') { const rows = box.value.replace(/\n+$/, '').split('\n').map((l) => l.split(l.includes('\t') ? '\t' : '|').map((c) => c.trim())), cols = Math.max(...rows.map((r) => r.length));
        payload = {origin: 'native', rows: rows.length, cols, header_rows: rows.length > 1 ? 1 : 0, cells: rows.flatMap((r, i) => Array.from({length: cols}, (_, j) => ({row: i, col: j, text: r[j] || ''})))}; }
      const locator = {page: n, ...(draft.region ? {region: draft.region} : {}), ...(draft.range ? {range: draft.range} : {}), ...(draft.line ? {anchor: `line:${draft.line}-${draft.line}`} : {})};
      const res = await send([], [{source, type: `core/node.${type.value}@0`, payload, locator, reason: reason.value.trim(), reviewer: who}]);
      if (res.errors.length) { bad.textContent = problem(res.errors[0]); return; }
      drawing = false; ctx.after(res, {id: res.additions[0].id});
    })}, h('strong', {}, '補上漏讀的內容'), where, h('label', {}, '種類', type), hint, h('label', {}, '原檔的字', box), h('label', {}, '原因', reason), bad,
      h('div', {class: 'row'}, h('button', {class: 'pri'}, '存起來'), h('button', {type: 'button', onclick: stop}, '取消')));
    const place = () => { where.textContent = draft.region ? '位置：左邊紅框的地方。可以重新拖曳。' : draft.range ? `位置：${draft.range}` : draft.line ? `位置：第 ${draft.line} 行` : original?.kind === 'image' ? '在左邊拖曳，框出它的位置。不框也可以存。' : original ? '點左邊的格子或行，指出位置。不指也可以存。' : ''; left.querySelector('.rubber')?.remove();
      if (draft.region) left.querySelector('.pg')?.append(boxAt(h('div', {class: 'rubber'}), draft.region)); };
    addBox.place = place; drawing = true; left.querySelector('.pg')?.classList.add('draw'); edits.add(el); addBox.replaceChildren(el); place(); box.focus(); addBox.scrollIntoView({block: 'nearest'});
    function stop() { if (el.dataset.dirty && !confirm('不要剛才寫的內容嗎？')) return; drawing = false; draft = null; left.querySelector('.rubber')?.remove(); left.querySelector('.pg')?.classList.remove('draw'); addBox.replaceChildren(); }
    el.addEventListener('keydown', (e) => { if (e.key === 'Escape') stop(); });
  }

  // 左邊
  const boxAt = (el, [x0, y0, x1, y1]) => { Object.assign(el.style, {left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%`}); return el; };
  function drawLeft() {
    const o = original, sw = (c, t) => h('span', {}, h('i', {class: 'sw ' + c}), t);
    if (o.state === 'failed') { left.replaceChildren(h('div', {class: 'wait'}, h('p', {}, o.message), h('div', {class: 'row'}, h('a', {class: 'btn', href: `/api/files/${source}`, download: ''}, '下載原檔'), h('button', {onclick: () => load(true)}, '再試一次')), h('p', {}, '請打開下載的原檔，和右邊對照。'))); return; }
    const missOf = (m) => () => (drawing && draft ? (Object.assign(draft, {region: m.region, range: m.range, line: m.line}), addBox.place()) : add(m));
    if (o.kind === 'image') {
      const pg = h('div', {class: 'pg'}, h('img', {src: o.image, alt: `原檔的${data.label}`, draggable: 'false', onerror: () => { left.replaceChildren(h('div', {class: 'wait'}, '畫面載入失敗。', h('a', {href: `/api/files/${source}`, download: ''}, '下載原檔'))); }}));
      const same = {};
      for (const g of groups) for (const p of g.head?.places || []) if (p.region) {
        const whole = p.region[2] - p.region[0] > 0.98 && p.region[3] - p.region[1] > 0.98, k = p.region.join(); if (same[k]) continue; same[k] = 1;
        const b = boxAt(h('button', {class: `blk ${g.quiet ? 'quiet' : ''} ${p.region[0] > 0.05 ? 'out' : ''}`, 'aria-label': `第 ${g.no} 塊：${(textOf(now(g.head)) || kindName(g.head)).slice(0, 40)}`, onclick: () => fromLeft(g)}, h('span', {}, String(g.no))), p.region);
        blocks.set(b, {group: g}); whole ? pg.querySelector('img').after(b) : pg.append(b); }
      for (const g of groups) for (const r of g.items) if (r.kind === 'ocr' && g.head.places[0]?.region) for (const l of now(r).lines || []) { // 圖片裡讀到的每一行
        const [a, b, c, d] = g.head.places[0].region, [x0, y0, x1, y1] = l.bbox; const el = boxAt(h('i', {class: 'blk', style: {borderWidth: '1px', pointerEvents: 'none'}, 'aria-hidden': 'true'}), [a + (c - a) * x0, b + (d - b) * y0, a + (c - a) * x1, b + (d - b) * y1]); pg.append(el); }
      for (const m of o.missed) pg.append(boxAt(h('button', {class: 'blk miss', 'aria-label': `沒有讀到：${m.text.slice(0, 60)}。按下去補上`, onclick: missOf(m)}, h('span', {}, '？')), m.region));
      let from = null; const at = (e) => { const b = pg.getBoundingClientRect(); return [(e.clientX - b.left) / b.width, (e.clientY - b.top) / b.height].map((v) => Math.min(1, Math.max(0, Math.round(v * 1e4) / 1e4))); };
      pg.addEventListener('pointerdown', (e) => { if (!drawing) return; e.preventDefault(); from = at(e); pg.setPointerCapture(e.pointerId); });
      pg.addEventListener('pointermove', (e) => { if (!from) return; const t = at(e); draft.region = [Math.min(from[0], t[0]), Math.min(from[1], t[1]), Math.max(from[0], t[0]), Math.max(from[1], t[1])]; addBox.place(); });
      pg.addEventListener('pointerup', () => { if (!from) return; from = null; const r = draft.region; if (r && (r[2] - r[0] < 0.005 || r[3] - r[1] < 0.005)) { draft.region = undefined; addBox.place(); } });
      left.replaceChildren(pg); size();
      if (drawing) { pg.classList.add('draw'); addBox.place?.(); }
    } else if (o.kind === 'grid') {
      const miss = new Map(o.missed.map((m) => [m.range, m])), off = {r: new Set(o.hidden_rows), c: new Set(o.hidden_cols)}, wide = Math.max(1, ...o.rows.map((r) => r[1].length));
      const covers = {}, spans = {}; for (const [r0, c0, r1, c1] of o.merged) { spans[`${r0},${c0}`] = [r1 - r0 + 1, c1 - c0 + 1]; for (let r = r0; r <= r1 && r - r0 < 500; r++) for (let c = c0; c <= c1; c++) if (r !== r0 || c !== c0) covers[`${r},${c}`] = 1; }
      left.replaceChildren(o.hidden ? h('div', {class: 'tip'}, '這張表在原檔是隱藏的，平台預設不讀。') : '', h('table', {class: 'grid'}, h('thead', {}, h('tr', {}, h('th', {}), Array.from({length: wide}, (_, i) => h('th', {}, letter(i + 1))))),
        h('tbody', {}, o.rows.map(([r, vs]) => h('tr', {}, h('th', {}, String(r)), Array.from({length: wide}, (_, i) => { const c = i + 1, a = letter(c) + r, m = miss.get(a), sp = spans[`${r},${c}`]; if (covers[`${r},${c}`]) return null;
          return h('td', {'data-r': r, 'data-c': c, rowspan: sp && sp[0] > 1 ? sp[0] : null, colspan: sp && sp[1] > 1 ? sp[1] : null, class: [m ? 'miss' : '', off.r.has(r) || off.c.has(c) ? 'off' : ''].join(' ').trim() || null, title: m ? '右邊找不到這一格的字。點一下補上' : off.r.has(r) || off.c.has(c) ? '隱藏的列或欄' : null,
            onclick: () => { if (drawing) { draft.range = a; return addBox.place(); } if (m) return add(m); const hit = data.records.filter((x) => x.places.some((p) => { const q = rangeOf(p.range); return q && r >= q.r0 && r <= q.r1 && c >= q.c0 && c <= q.c1; })).sort((x, y) => (x.stage === 'extract') - (y.stage === 'extract'))[0]; if (hit) { select(hit); cardOf.get(hit.id).scrollIntoView({block: 'nearest'}); } }}, vs[i] || ''); }))))),
        o.rows.length ? '' : h('p', {class: 'wait'}, '這張表是空的，或它的內容是圖表。請下載原檔對照。'), o.total_rows > (o.rows.at(-1)?.[0] || 0) ? h('p', {class: 'wait'}, `只顯示前 ${o.rows.at(-1)[0]} 列，原檔共 ${o.total_rows} 列。其他的請下載原檔對照。`) : '');
    } else {
      const miss = new Map(o.missed.map((m) => [m.line, m]));
      left.replaceChildren(h('ol', {class: 'lines'}, o.lines.map((t, i) => { const k = o.first + i, m = miss.get(k); return h('li', {'data-n': k, class: m ? 'miss' : null, title: m ? '右邊找不到這一行。點一下補上' : null, onclick: () => { if (drawing) { draft.line = k; return addBox.place(); } if (m) return add(m); const hit = data.records.filter((x) => x.stage === 'extract' && x.places.some((p) => p.lines && k >= p.lines[0] && k <= p.lines[1])).at(-1); if (hit) { select(hit); cardOf.get(hit.id).scrollIntoView({block: 'nearest'}); } }}, h('b', {}, String(k)), h('span', {}, t || ' ')); })));
    }
    legend.replaceChildren(...(o.kind === 'image' ? [sw('', '讀到了，也寫成句子'), sw('quiet', '讀到了，沒有寫成句子（標題正常）')] : []), ...(o.textless ? [] : [sw('miss', '原檔有這些字，右邊找不到')]), sw('on', '正在看的'));
    missTip.replaceChildren(o.missed.length ? h('div', {class: 'tip'}, h('strong', {}, `原檔有 ${o.missed.length} 處的字，右邊找不到。`), ' 可能是漏讀，也可能是讀錯。', h('div', {}, o.missed.slice(0, 30).map((m) => h('div', {class: 'row'}, h('span', {}, `「${m.text.slice(0, 80)}」`), h('button', {onclick: () => add(m)}, '補上')))), o.missed.length > 30 ? `還有 ${o.missed.length - 30} 處，請看左邊。` : '') :
      o.textless ? h('div', {class: 'sub', style: {marginBottom: '8px'}}, '這一頁是影像。程式不能替你找漏讀的字，請自己看左邊有沒有沒框到的字。') : '');
    if (sel) { const r = byId.get(sel); sel = null; select(r); }
    if (addBox.firstChild) addBox.place();
  }
  const size = () => { const pg = left.querySelector('.pg'), t = left.querySelector('.grid,.lines'); if (pg) pg.style.width = `${zoom * 100}%`; if (t) t.style.zoom = zoom; };
  const zoomBy = (d) => { zoom = Math.min(4, Math.max(0.5, zoom + d)); size(); };
  const load = guard(async (retry) => {
    left.replaceChildren(h('p', {class: 'wait'}, '正在把原檔轉成畫面。第一次打開時，可能要等幾十秒…'));
    for (let q = retry ? '?retry=1' : ''; ; q = '') { const o = await api(`/pages/${source}/${n}/original${q}`); if (!el.isConnected && original !== null) return; if (o.state !== 'working') { original = {missed: [], ...o}; return drawLeft(); } await new Promise((d) => setTimeout(d, 900)); if (view !== el) return; }
  });

  const idx = file.pages.findIndex((p) => p.page === n), flat = allPages(), at = flat.findIndex((p) => p.source === source && p.page === n);
  const go = (d) => { if (flat[at + d]) location.hash = href(flat[at + d]); else say(d > 0 ? '這是最後一頁。' : '這是第一頁。'); };
  const el = h('div', {class: 'work'},
    h('section', {class: 'left', 'aria-label': '原檔'}, h('div', {class: 'row'}, h('strong', {}, data.filename), LEVEL(data.classification), h('span', {class: 'sp'}), h('button', {onclick: () => zoomBy(-0.25), 'aria-label': '縮小'}, '－'), h('button', {onclick: () => zoomBy(0.25), 'aria-label': '放大'}, '＋'), h('a', {class: 'btn', href: `/api/files/${source}`, download: ''}, '下載原檔'),
      h('nav', {class: 'pages', 'aria-label': '這個檔的頁', style: {width: '100%', maxHeight: '76px', overflow: 'auto'}}, file.pages.map((p) => pageLink({...p, source}, p.page === n)))), left, legend),
    h('section', {class: 'right', 'aria-label': '平台讀到的內容'}, h('div', {class: 'head'}, h('div', {}, '和左邊的原檔比，內容對嗎？錯的先改正或刪掉。'), info, addBox), list,
      h('div', {class: 'foot'}, pass, h('button', {onclick: () => go(-1)}, '上一頁', h('kbd', {}, '←')), h('button', {onclick: () => go(1)}, '下一頁', h('kbd', {}, '→')), h('button', {onclick: () => add()}, '補上漏讀的內容', h('kbd', {}, 'A')), h('span', {class: 'sub'}, h('kbd', {}, '↑↓'), ' 選一筆 ', h('kbd', {}, 'E'), ' 改正 ', h('kbd', {}, 'X'), ' 刪掉'))));
  el.restore = (top, id, old) => { for (const i of old) if (byId.has(i)) seen.add(i); list.scrollTop = top; const r = byId.get(id); if (r) { select(r); cardOf.get(id).scrollIntoView({block: 'nearest'}); } counts(); };
  el.keys = (e) => {
    const order = groups.flatMap((g) => [...g.items, ...g.facts]), i = order.findIndex((r) => r.id === sel);
    const pick = (r) => { if (r) { select(r); const c = cardOf.get(r.id); c.scrollIntoView({block: 'nearest'}); c.focus({preventScroll: true}); } };
    const f = {Enter: () => approve(), ArrowLeft: () => go(-1), ArrowRight: () => go(1), ArrowDown: () => pick(order[i + 1] || order[i]), ArrowUp: () => pick(order[Math.max(0, i - 1)]), a: () => add(),
      e: () => { const c = cardOf.get(sel); (c?.querySelector('[data-key=e]') || c?.querySelector('.cells td button'))?.click(); }, x: () => cardOf.get(sel)?.querySelector('[data-key=x]')?.click(), '+': () => zoomBy(0.25), '-': () => zoomBy(-0.25)}[e.key.length === 1 ? e.key.toLowerCase() : e.key];
    if (f) { e.preventDefault(); guard(f)(); }
  };
  el.stale = new Set(data.records.filter((r) => r.stale).map((r) => r.id));
  el.start = () => { counts(); if (!el.again) track('open'); load(); const first = groups.flatMap((g) => [...g.items, ...g.facts]).find((r) => open().includes(r)); if (first && data.records.some((r) => r.decision)) cardOf.get(first.id).scrollIntoView({block: 'start'}); };
  el.leave = () => { track('leave'); watch.disconnect(); };
  const seenAgain = () => { if (view === el) document.hidden ? track('leave') : (since = Date.now()); };
  document.addEventListener('visibilitychange', seenAgain);
  el.off = () => document.removeEventListener('visibilitychange', seenAgain);
  return el;
}

// ---- 跨頁的主題 ----
const wherePages = (at) => h('span', {class: 'sub'}, at.slice(0, 6).map((p, i) => [i ? '、' : '', h('a', {href: href(p)}, `${p.filename} ${p.label}`)]), at.length > 6 ? ` 等 ${at.length} 頁` : '');
let topicAt = -1;
async function topicsView() {
  const {topics} = await api('/topics');
  if (!topics.length) return h('div', {class: 'sheet'}, h('h1', {}, '跨頁的主題'), h('p', {}, '還沒有主題。'));
  const pane = h('div'), nav = h('nav', {'aria-label': '主題'}), open = (t) => [t, ...t.points].filter((r) => r.id && r.editable && !r.stale && !r.decision && r.status !== 'human');
  topicAt = topicAt < 0 ? Math.max(0, topics.findIndex((t) => open(t).length)) : Math.min(topicAt, topics.length - 1);
  let shown = 0, seen = new Set(), watch;
  const ctx = {select: () => {}, after: guard(async (res) => { const x = res.errors[0]; say(x ? problem(x) : '存好了。', x ? 12000 : 2500); project = await api('/project'); drawTop(); show(); }),
    extra: (r) => r.basis ? h('details', {}, h('summary', {}, `根據 ${r.basis.length} 個句子`), r.basis.map((b) => h('div', {class: 'mem'}, h('span', {}, b.text), wherePages(b.at)))) : ''};
  async function approve() {
    const t = topics[topicAt], left = open(t);
    if (dirty()) return say('有還沒存的修改。請先存起來或取消。');
    if (shown < t.members.length) return say('句子還沒有全部顯示。請先按「顯示全部」。');
    const unseen = left.filter((r) => !seen.has(r.id)); if (unseen.length) { pane.querySelector(`[data-end="${CSS.escape(unseen[0].id)}"]`)?.scrollIntoView({block: 'center'}); return say(`還有 ${unseen.length} 筆沒有看到。已經捲過去，看完再按一次。`); }
    if (left.length) { const res = await send(left.map((r) => decide(r, 'approve', '對照過出處'))); if (res.errors.length) { say('有內容在你打開之後改變了。已經重新載入，請再看一次。', 12000); return show(); } }
    project = await api('/project'); drawTop(); const next = [...topics.keys()].map((i) => (topicAt + 1 + i) % topics.length).find((i) => i !== topicAt && open(topics[i]).length);
    if (next === undefined) { say('主題都看完了。'); return show(); } topicAt = next; show();
  }
  function draw() {
    const t = topics[topicAt], end = (r) => { const i = h('i', {'data-end': r.id, style: {display: 'block', height: '1px'}}); watch.observe(i); return i; };
    watch?.disconnect(); seen = new Set();
    const label = now(t).label || '（沒有名稱）', members = h('div'), body = h('div', {class: 'list'});
    watch = new IntersectionObserver((es) => { for (const e of es) if (e.isIntersecting) seen.add(e.target.dataset.end); }, {root: body});
    const slot = h('div'), drop = new Set();
    const more = (all) => { const to = all ? t.members.length : Math.min(100, t.members.length); shown = to;
      members.replaceChildren(...t.members.slice(0, to).map((m) => h('label', {class: 'mem'}, h('input', {type: 'checkbox', checked: m.kept, disabled: !t.id || t.decision?.action === 'reject', onchange: (e) => { e.target.checked === m.kept ? drop.delete(m.id) : drop.add(m.id); regroup(); }}), h('span', {style: m.rejected ? {textDecoration: 'line-through'} : {}}, m.text), wherePages(m.at))),
        to < t.members.length ? h('button', {onclick: () => more(true)}, `顯示全部 ${t.members.length} 句`) : ''); };
    const name = h('input', {type: 'text', value: label, 'aria-label': '主題名稱', maxlength: 200, disabled: !t.id, oninput: () => regroup()});
    function regroup() {
      if (!drop.size && name.value === label) return slot.replaceChildren();
      if (slot.firstChild) return;
      const reason = h('input', {type: 'text', value: '不屬於這個主題', required: true}), bad = h('div', {class: 'err', role: 'alert'});
      const f = h('form', {class: 'edit', 'data-dirty': '1', onsubmit: guard(async (e) => { e.preventDefault(); const v = structuredClone(t.payload); v.label = name.value.trim(); v.members = t.members.filter((m) => m.kept !== drop.has(m.id)).map((m) => m.id);
        if (!v.members.length) { bad.textContent = '至少留一句。整個主題都不要時，請用「刪掉」。'; return; }
        const res = await send([decide(t, 'correct', reason.value.trim(), v)]); if (res.errors.length) { bad.textContent = problem(res.errors[0]); return; } ctx.after(res); })},
        h('label', {}, '原因', reason), bad, h('div', {class: 'row'}, h('button', {class: 'pri'}, '存起來'), h('button', {type: 'button', onclick: () => draw()}, '取消')));
      edits.add(f); slot.replaceChildren(f);
    }
    more(false);
    if (t.stale || t.points.some((p) => p.stale)) body.append(h('div', {class: 'tip'}, '這個主題有內容還沒套用你的修改，之後會重寫。建議先套用，再看主題。 ', h('a', {href: '#/publish'}, '去套用')));
    put(body, h('div', {class: 'row'}, h('h1', {}, '主題：'), name, t.id ? status(t) : '', t.new ? h('span', {class: 'new'}, '套用後新出現') : ''), t.decision ? h('div', {class: 'sub'}, `${t.decision.reviewer}，${time(t.decision.at)}：${t.decision.reason}`) : '', slot,
      h('h2', {}, `一、整理的重點對不對？（${t.points.length}）`), t.points.map((r) => { const c = card(r, ctx); c.append(wherePages(r.at), end(r)); return c; }), t.points.length ? '' : h('p', {class: 'sub'}, '這個主題沒有重點。'),
      h('h2', {}, `二、這些句子該不該放在一起？（${t.members.length}）`), h('p', {class: 'sub'}, '不該放在這裡的，取消勾選。句子本身寫錯時，請點頁碼，到那一頁改。'), members, t.id ? end(t) : '');
    pane.replaceChildren(body, h('div', {class: 'foot'}, h('button', {class: 'pri', onclick: guard(approve)}, open(t).length ? '這個主題其他的都對，看下一個' : '看下一個', h('kbd', {}, 'Enter')), h('span', {class: 'sub'}, `第 ${topicAt + 1} 個，共 ${topics.length} 個`)));
    nav.replaceChildren(...topics.map((x, i) => h('button', {'aria-current': i === topicAt ? 'true' : null, onclick: () => { if (dirty() && !confirm('有還沒存的修改。要離開嗎？')) return; topicAt = i; draw(); }}, open(x).length ? '' : '✓ ', now(x).label || '（沒有名稱）', h('span', {class: 'sub'}, ` ${x.members.length} 句`), x.new || x.points.some((p) => p.new) ? h('span', {class: 'new'}, '新') : '')));
  }
  const el = h('div', {class: 'topics'}, nav, pane); el.start = draw;
  el.keys = (e) => { const f = {Enter: approve, ArrowRight: () => { topicAt = Math.min(topics.length - 1, topicAt + 1); draw(); }, ArrowLeft: () => { topicAt = Math.max(0, topicAt - 1); draw(); }}[e.key]; if (f && !dirty()) { e.preventDefault(); guard(f)(); } };
  return el;
}

// ---- 待確認的決定 ----
async function pendingView() {
  const {items} = await api('/unconfirmed');
  const done = guard(async (res) => { const x = res.errors[0]; say(x ? problem(x) : '處理好了。', 6000); project = await api('/project'); drawTop(); show(); });
  const close = (d) => ({target_id: d.target_id, fingerprint: d.fingerprint, action: d.by_human ? 'reject' : 'approve', reason: '已經確認，不再沿用', reviewer: who});
  return h('div', {class: 'sheet'}, h('h1', {}, '待確認'), h('p', {}, '檔案換了新版，或內容重新產生之後，平台找不到這些決定原本說的是哪一筆。請你判斷。全部處理完才能發佈。'),
    items.length ? '' : h('div', {class: 'box'}, '沒有需要確認的決定。'),
    items.map((d) => h('div', {class: 'box'}, h('div', {}, h('strong', {}, `${d.filename}${d.pages.length ? `，第 ${d.pages.join('、')} 頁` : ''}`), `　${d.reviewer} 在 ${time(d.at)} ${d.by_human ? '補上' : d.action === 'reject' ? '刪掉' : '改正'}了這一筆${KINDS[d.kind] || '內容'}。原因：${d.reason}`),
      h('p', {class: 'tx'}, d.by_human ? '補上的內容：' : '原本：', textOf(d.before)), d.value ? h('p', {class: 'tx'}, '改成：', textOf(d.value)) : '',
      d.candidates.length ? h('div', {}, h('h3', {}, '現在的檔案有這些相同的內容。是哪一筆？'), d.candidates.map((r) => h('div', {class: 'mem'}, h('span', {}, textOf(now(r)) || kindName(r)), wherePages(r.at),
        h('button', {onclick: guard(async () => { const first = await send([{...decide(r, d.action, d.reason, d.value)}]); if (first.errors.length) return done(first); done(await send([close(d)])); })}, '用在這一筆')))) : h('p', {class: 'sub'}, '現在的檔案找不到相同的內容。還需要這個決定時，請先到那一頁重新改一次。'),
      h('div', {class: 'row'}, h('a', {class: 'btn', href: `#/page/${d.source}/${d.pages[0] || 1}`}, '看那一頁'), h('button', {onclick: guard(async () => done(await send([close(d)])))}, '不再需要這個決定')))));
}

// ---- 套用與發佈 ----
async function publishView() {
  const g = await api('/gate'), busy = project.job?.state === 'running', step = (n, t, ...k) => h('section', {class: 'box'}, h('h2', {style: {marginTop: 0}}, `${n}. ${t}`), k);
  const all = g.policy === 'all', left = g.pages.reduce((a, p) => a + p.count, 0) + g.topics;
  const newest = g.versions[0], fresh = newest && !newest.current && !newest.released_at;
  return h('div', {class: 'sheet'}, h('h1', {}, '套用與發佈'), h('p', {}, '改正之後，平台要重新做受影響的部分。做完再發佈新的版本，最後開放給 agent 使用。'),
    step(1, '套用修改', h('p', {}, g.waiting ? `有修改還沒有套用。平台要重做 ${g.waiting} 份工作，之後還會有新寫出來的內容要看。` : '沒有要套用的修改。'),
      h('button', {class: g.waiting ? 'pri' : '', disabled: busy || !g.waiting, onclick: () => startJob('apply')}, '套用修改')),
    step(2, '看完該看的內容', h('p', {}, all ? '這個 project 規定：每一筆內容都要有人看過，才能發佈。' : '這個 project 沒有規定要全部看過。沒有看過的內容也會發佈，並標成「沒有人看過」。'),
      g.failed ? h('p', {class: 'err'}, `有 ${g.failed} 份工作處理失敗，那些內容還是舊的。請告訴平台的管理者。`) : '',
      g.unconfirmed ? h('p', {class: 'err'}, `還有 ${g.unconfirmed} 個決定需要確認。`, h('a', {href: '#/pending'}, '去確認')) : '',
      left ? h('div', {}, h('p', {class: all ? 'err' : ''}, `還有 ${left} 筆沒有人看過：`), h('div', {class: 'pages wide'}, g.pages.map((p) => h('a', {href: href(p)}, `${p.filename} ${p.label}：${p.count} 筆`)), g.topics ? h('a', {href: '#/topics'}, `跨頁的主題：${g.topics} 筆`) : '')) : h('p', {}, '都看過了。')),
    step(3, '發佈新的版本', g.ready ? '' : h('p', {class: 'err'}, g.waiting ? '請先套用修改。' : g.unconfirmed ? '請先處理待確認的決定。' : '請先看完上面列出的內容。'), h('button', {class: g.ready && !fresh ? 'pri' : '', disabled: busy || !g.ready, onclick: () => startJob('publish')}, '發佈')),
    step(4, '開放給 agent', h('p', {}, 'agent 只讀得到「使用中」的版本。開放舊的版本，就是退回去。'), g.versions.length ? h('table', {class: 'plain'}, h('thead', {}, h('tr', {}, ['版本', '發佈時間', '狀態', ''].map((t) => h('th', {scope: 'col'}, t)))),
      h('tbody', {}, g.versions.map((v) => h('tr', {}, h('td', {}, v.version), h('td', {}, time(v.published_at)), h('td', {}, v.current ? '使用中' : v.released_at ? '之前開放過' : '還沒有開放'), h('td', {}, v.current ? '' : h('button', {class: v === newest && fresh ? 'pri' : '', disabled: busy, onclick: guard(async () => {
        if (!confirm(`把 ${v.version} 開放給 agent？之後 agent 讀到的就是這個版本。`)) return; await api('/releases', {artifact: v.artifact, version: v.version, by: who}); if (project.job && project.job.state !== 'running') { dismissed = project.job.id; sessionStorage.setItem('job', dismissed); drawJob(project.job); } say('開放了。agent 現在讀到這個版本。'); show(); })}, '開放給 agent'))))))
      : h('p', {}, '還沒有版本。'), g.versions.filter((v) => v.released_at).length > 1 ? h('p', {}, h('a', {href: '#/compare'}, '比較兩個版本')) : ''));
}

// ---- 比較 ----
function marked(a, b) {  // 標出 a 和 b 不同的那一段
  if (!b) return [a];
  let i = 0, j = 0; const n = Math.min(a.length, b.length);
  while (i < n && a[i] === b[i]) i++; while (j < n - i && a[a.length - 1 - j] === b[b.length - 1 - j]) j++;
  return [a.slice(0, i), h('mark', {}, a.slice(i, a.length - j)), a.slice(a.length - j)];
}
const PARTS = {topics: '主題與句子的關係', insights: '重點', evidence: '句子', sheets: '表格的列', sheet_cards: '表格的說明'};
async function compareView() {
  const {versions} = await api('/gate'), open = versions.filter((v) => v.released_at);
  if (open.length < 2) return h('div', {class: 'sheet'}, h('h1', {}, '比較前後'), h('div', {class: 'box'}, '要有兩個開放過的版本才能比較。校驗前先開放一個版本，校驗後再開放一個。現在有 ' + open.length + ' 個。'));
  const name = open[0].artifact, mine = open.filter((v) => v.artifact === name), pick = (i) => h('select', {}, mine.map((v, k) => h('option', {value: v.version, selected: k === i ? '' : null}, `${v.version}（${time(v.published_at)}${v.current ? '，使用中' : ''}）`)));
  const old = pick(mine.length - 1), fresh = pick(0), out = h('div'), text = h('input', {type: 'text', placeholder: '例如：額定電流', 'aria-label': '要找的字', style: {flex: 1, minWidth: '220px'}});
  const tables = h('select', {'aria-label': '表格'}), where = h('input', {type: 'text', placeholder: '內容要包含的字，可以不寫', 'aria-label': '內容要包含的字'}), column = h('select', {'aria-label': '欄'});
  let shapes = null;
  const head = () => [h('h3', {}, `校驗前 ${old.value}`), h('h3', {}, `校驗後 ${fresh.value}`)];
  const shown = (r) => { if (!r.values) return r.text.replace(/^〔[^〕]*〕\n/, '').replace(/\n參照 [^\n]*$/, ''); const cs = (shapes || [])[tables.value || 0]?.columns || [];
    return Object.entries(r.values).filter(([k]) => !['row', 'page', 'source'].includes(k)).map(([k, v]) => `${cs.find((c) => c.name === k)?.label || k}：${v ?? '（空白）'}`).join('；'); };
  const side = (s) => s.result.error ? h('p', {class: 'err'}, `這個版本查不到：${plain(s.result.error)}`) : s.rows.length ? s.rows.map((r) => h('div', {class: 'hit' + (r.same ? '' : ' only')}, shown(r), h('div', {class: 'sub'}, r.same ? '' : '只有這一邊有。', r.at.map((a) => `${a.filename} ${a.label}`).join('、')))) : h('p', {}, '沒有結果。');
  const query = async (tool, args) => { out.replaceChildren(h('p', {class: 'wait'}, '查詢中…')); const r = await api('/compare', {artifact: name, left: old.value, right: fresh.value, tool, args}); const [a, b] = head();
    out.replaceChildren(h('p', {class: 'sub'}, '這是 agent 用同一個查詢會拿到的結果。粉紅色的只有一邊有。'), h('div', {class: 'two'}, h('div', {}, a, side(r.left)), h('div', {}, b, side(r.right)))); };
  const search = guard(async (e) => { e?.preventDefault(); if (text.value.trim()) await query('search', {text: text.value.trim(), top_k: 8}); });
  const loadTables = async () => { if (shapes) return; const r = await api('/compare', {artifact: name, left: old.value, right: fresh.value, tool: 'describe', args: {}});
    shapes = (r.right.result.items?.[0].content.parts || []).filter((p) => p.type === 'rdb' && !p.name.startsWith('okf_')).flatMap((p) => p.tables.map((t) => ({part: p.name, ...t})));
    tables.replaceChildren(...shapes.map((t, i) => h('option', {value: i}, `${t.columns.filter((c) => c.label && !['row', 'page', 'source'].includes(c.name)).slice(0, 4).map((c) => c.label).join('、') || t.table}（${t.rows} 列）`))); cols(); };
  const cols = () => { const t = shapes[tables.value || 0]; column.replaceChildren(...(t?.columns || []).filter((c) => c.type === 'text' && c.name !== 'source').map((c) => h('option', {value: c.name}, c.label || c.name))); };
  tables.addEventListener('change', cols);
  const select = guard(async (e) => { e.preventDefault(); const t = shapes[tables.value || 0]; if (!t) return out.replaceChildren(h('p', {}, '這個版本沒有可以查詢的表格。只有清單形式的試算表會變成可以查詢的表格。')); await query('select', {part: t.part, table: t.table, limit: 50, ...(t.columns.some((c) => c.name === 'row') ? {order_by: [['row', 'asc']]} : {}), ...(where.value.trim() && column.value ? {where: [[column.value, 'contains', where.value.trim()]]} : {})}); });
  const diff = guard(async () => { out.replaceChildren(h('p', {class: 'wait'}, '比對中…')); const d = await api(`/diff?artifact=${enc(name)}&left=${enc(old.value)}&right=${enc(fresh.value)}`);
    const what = (b) => b.added ? `${b.reviewer} 補上「${b.what.before.slice(0, 60)}」` : b.action === 'reject' ? `${b.reviewer} 刪掉「${b.what.before.slice(0, 60)}」` : `${b.reviewer} 改正「${b.what.before.slice(0, 60)}」`;
    out.replaceChildren(h('p', {}, `不同的有 ${d.total} 筆，相同的有 ${d.same} 筆。`, d.total > d.changes.length ? `只列前 ${d.changes.length} 筆。` : ''), d.total ? h('table', {class: 'plain'}, h('thead', {}, h('tr', {}, ['校驗前', '校驗後', '為什麼不同'].map((t) => h('th', {scope: 'col', style: {width: '33%'}}, t)))),
      h('tbody', {}, d.changes.map((c) => h('tr', {}, h('td', {class: 'tx'}, h('div', {class: 'sub'}, PARTS[c.part] || c.part), c.before ? marked(c.before, c.after) : h('span', {class: 'sub'}, '（沒有）')), h('td', {class: 'tx'}, c.after ? marked(c.after, c.before) : h('span', {class: 'sub'}, '（沒有）')),
        h('td', {}, c.because.length ? c.because.map((b) => h('div', {}, what(b), h('div', {class: 'sub'}, `原因：${b.reason}`))) : h('span', {class: 'sub'}, '沒有直接對應的決定。可能是檔案換了新版，或重新產生時寫法不同。')))))) : ''); });
  const how = {diff: [h('p', {class: 'sub'}, '列出兩個版本不同的內容，以及是誰的哪個決定造成的。')], search: [h('form', {class: 'row', onsubmit: search}, text, h('button', {class: 'pri'}, '找'))], select: [h('form', {class: 'row', onsubmit: select}, tables, column, where, h('button', {class: 'pri'}, '查'))]};
  const form = h('div'), tabs = h('div', {class: 'row'}); let at = 'diff';
  const turn = guard(async (k) => { at = k; draw(); out.replaceChildren(); if (k === 'diff') await diff(); if (k === 'select') await loadTables(); });
  const draw = () => { tabs.replaceChildren(...[['diff', '全部的差異'], ['search', '文字搜尋'], ['select', '查表格']].map(([k, t]) => h('button', {class: k === at ? 'pri' : '', 'aria-pressed': String(k === at), onclick: () => turn(k)}, t))); form.replaceChildren(...how[at]); };
  for (const s of [old, fresh]) s.addEventListener('change', () => { shapes = null; turn(at); });
  const el = h('div', {class: 'sheet', style: {maxWidth: '1400px'}}, h('h1', {}, '比較前後'), h('div', {class: 'box row'}, h('label', {}, '校驗前 ', old), h('label', {}, '校驗後 ', fresh)), tabs, h('div', {style: {margin: '10px 0'}}, form), out);
  el.start = () => turn('diff');
  return el;
}

// ---- 換頁 ----
const route = () => { const p = location.hash.replace(/^#\/?/, '').split('/'); return p[0] ? p.map(decodeURIComponent) : ['files']; };
function swap(el) { view?.leave?.(); view?.off?.(); view = el; edits.clear(); $('main').replaceChildren(el); drawTop(); el.start?.(); }
let turn = 0, stay = '';
const show = guard(async () => {
  const mine = ++turn, [k, a, b] = route();
  try {
    if (!project || k === 'files') project = await api('/project');
    const el = k === 'page' ? await pageView(a, b) : k === 'topics' ? await topicsView() : k === 'pending' ? await pendingView() : k === 'publish' ? await publishView() : k === 'compare' ? await compareView() : filesView();
    if (mine === turn) { swap(el); stay = location.hash; }
  } catch (e) {
    if (!(e instanceof Failed)) throw e;
    if (mine === turn) { view = null; $('main').replaceChildren(h('div', {class: 'sheet'}, h('div', {class: 'tip'}, e.message), h('a', {href: '#/files'}, '回到檔案清單'))); }
  }
});
addEventListener('hashchange', () => { if (location.hash === stay) return; if (dirty() && !confirm('有還沒存的修改。要離開嗎？')) { history.replaceState(null, '', stay || '#/files'); return; } edits.clear(); show(); });
addEventListener('beforeunload', (e) => { if (dirty()) e.preventDefault(); });
addEventListener('pagehide', () => view?.leave?.());
addEventListener('keydown', (e) => {
  if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || e.isComposing || document.querySelector('dialog[open]')) return;
  const t = e.target; if (t.closest('input,textarea,select,summary,a') || (t.closest('button') && ['Enter', ' '].includes(e.key))) return;
  view?.keys?.(e);
});
(async () => {
  const token = /(?:^#|&)token=([^&]+)/.exec(location.hash)?.[1];
  if (token) {
    history.replaceState(null, '', location.pathname + '#/files');  // 權杖不留在網址列與瀏覽紀錄
    const r = await fetch('/api/session', {method: 'POST', headers: {Authorization: `Bearer ${decodeURIComponent(token)}`}}).catch(() => null);
    if (!r?.ok) { $('main').replaceChildren(h('p', {class: 'wait'}, '權杖不正確。請用啟動時印出的完整網址打開。')); return; }
  }
  if (!who) await askName(true);
  await show(); poll();
})();
