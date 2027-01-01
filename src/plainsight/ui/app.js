'use strict';
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let S = null;                 // server state
let lastId = null;            // id of the report on screen, for the export links
let kind = 'company';
const KIND_LABEL = {company:'Company', product:'Product', service:'Service / app', place:'Place', person:'Person'};
const KIND_HINT = {company:'e.g. the name of a brand or business', product:'e.g. a specific product or model', service:'e.g. an app, website or subscription', place:'e.g. a restaurant, shop or venue', person:'e.g. a politician, executive or public figure'};
const MODE_HINT = {
  curated:'Reads only vetted sources: regulators, certifiers, rating projects, established newsrooms, and the subject\'s own pages.',
  custom:'Reads only the sites you list in Settings (plus the subject\'s own pages).',
  open:'Searches the whole web. Forum and social posts are shown as UNVERIFIED reports and never count toward the score.'};
const PROV_HINT = {
  ollama:'Runs on your computer, free. Install from ollama.com, then pick a model (e.g. qwen3:8b).',
  openai:'OpenAI, or anything OpenAI-compatible: set the Base URL for OpenRouter, Groq, LM Studio (http://localhost:1234/v1), vLLM...',
  anthropic:'Claude models via the Anthropic API.'};
const BASE_DEFAULT = {ollama:'http://localhost:11434', openai:'https://api.openai.com/v1', anthropic:'https://api.anthropic.com'};
const STAT = {confirmed:'confirmed', self_reported:'company says', reported:'unverified report', disputed:'sources disagree', unknown:'no evidence'};
const MARK = {ok:['✓','Fits you','g-ok'], hit:['✗','Conflicts','g-hit'], partial:['~','Partly','g-partial'], disputed:['!','Sources disagree','g-disputed'], unknown:['?','No evidence','g-unknown']};
const TIER_LABEL = {primary:'official legal doc', official:'company site', registry:'regulator / certifier', reference:'reference', news:'news', user:'your source', community:'forum / social', unvetted:'unvetted'};

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
function toast(msg) { const t = document.createElement('div'); t.className = 'toast'; t.textContent = msg; document.body.append(t); setTimeout(() => t.remove(), 2200); }
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
const scoreColor = n => n == null ? 'var(--dim)' : n >= 65 ? 'var(--good)' : n >= 40 ? 'var(--mid)' : 'var(--bad)';

/* ---------- tabs ---------- */
function show(tab) {
  $$('#nav button').forEach(b => b.classList.toggle('on', b.dataset.tab === tab));
  ['check','profile','settings','history'].forEach(t => $('#tab-' + t).hidden = t !== tab);
  if (tab === 'history') loadHistory();
  if (tab === 'settings') loadModels();
}
$('#nav').onclick = e => { if (e.target.dataset.tab) show(e.target.dataset.tab); };
$('#theme').onclick = () => { document.documentElement.classList.toggle('light'); localStorage.theme = document.documentElement.classList.contains('light') ? 'light' : 'dark'; };
if (localStorage.theme === 'light') document.documentElement.classList.add('light');

/* ---------- init ---------- */
async function firstRunCheck() {
  const l = S.config.llm; let msg = '';
  if (l.provider === 'ollama') {
    try { const m = await api('/api/ollama-models');
      if (!m.length) msg = 'No local AI was found. Install <a href="https://ollama.com" target="_blank" rel="noopener noreferrer">Ollama</a> and download a model (for example <code>ollama pull qwen3:8b</code>), or switch to an API key under <b>Settings</b>.';
      else if (!m.includes(l.model)) msg = `The model <b>${esc(l.model)}</b> isn't installed in Ollama. Installed: ${m.map(esc).join(', ')}. Pick one under <b>Settings</b>.`;
    } catch {}
  } else if (!l.api_key_set && !l.api_key_env && !/localhost|127\.0\.0\.1/.test(l.base_url)) {
    msg = `No API key is set for <b>${esc(l.provider)}</b>. Add one under <b>Settings</b>, or switch to a local model.`;
  }
  $('#setup').innerHTML = msg ? `<div class="note">${msg}</div>` : '';
}

async function init() {
  S = await api('/api/state');
  $('#ver').textContent = 'v' + S.version;
  renderKinds(); renderPresets(); renderCats(); renderCustoms(); renderSettings(); updateAIPill(); renderWho();
  $('#instr').value = S.profile.instructions || '';
  firstRunCheck();
  $('#mode').value = S.config.sources.mode; $('#modehint').textContent = MODE_HINT[$('#mode').value];
  if (!S.profile.presets.length && !Object.keys(S.profile.stances).length && !Object.keys(S.profile.care).length)
    $('#result').innerHTML = '<div class="note">New here? Open <b>My values</b> and pick a preset or two first, otherwise every category uses neutral defaults.</div>';
}
function updateAIPill() { const l = S.config.llm; $('#aipill').textContent = `AI: ${l.provider} · ${l.model}`; }

/* Whose values these are. Hidden on a single-person install; on a shared one it shows the
   detected person and (from the owner's own devices) lets the owner look at somebody else's. */
function renderWho() {
  const w = $('#who'), people = S.people || [];
  if (people.length < 2) { w.hidden = true; return; }
  w.innerHTML = people.map(p => `<option value="${esc(p.slug)}"${p.slug === S.user ? ' selected' : ''}>${esc(p.name)}</option>`).join('');
  w.hidden = false;
  w.disabled = !S.can_switch;
  w.title = S.can_switch ? 'Whose values are being shown' : 'This device is recognised — switching is only possible from the owner\'s devices';
  w.onchange = async () => {
    try { await api('/api/user', {slug: w.value}); location.reload(); }
    catch (err) { toast(err.message || 'Could not switch'); w.value = S.user; }
  };
}

/* ---------- check ---------- */
function renderKinds() {
  $('#kinds').innerHTML = S.kinds.map(k => `<label><input type="radio" name="kind" value="${k}" ${k === kind ? 'checked' : ''}><span>${KIND_LABEL[k]}</span></label>`).join('');
  $$('input[name=kind]').forEach(r => r.onchange = () => { kind = r.value; kindChanged(); });
  kindChanged();
}
function kindChanged() {
  $('#name').placeholder = KIND_HINT[kind]; $('#nearw').hidden = kind !== 'place'; $('#sitew').hidden = kind === 'place';
  $('#namel').textContent = {company:'Company name', product:'Product name', service:'Service name', place:'Place name', person:'Person name'}[kind];
}
$('#mode').onchange = () => $('#modehint').textContent = MODE_HINT[$('#mode').value];

$('#cf').onsubmit = async e => {
  e.preventDefault();
  const body = {name:$('#name').value, kind, site:$('#site').value, near:$('#near').value, mode:$('#mode').value};
  if (kind === 'place' && !body.near.trim()) { $('#near').focus(); return toast('Add a city or area so I can find the right place.'); }
  $('#go').disabled = true; $('#result').innerHTML = ''; $('#run').hidden = false; $('#log').textContent = ''; $('#bar').style.width = '2%'; $('#runlabel').textContent = 'Starting...';
  let finished = false;
  try {
    const res = await fetch('/api/check', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
    const rd = res.body.getReader(), dec = new TextDecoder(); let buf = '';
    for (;;) {
      const {value, done} = await rd.read(); if (done) break;
      buf += dec.decode(value, {stream:true}); let i;
      while ((i = buf.indexOf('\n')) >= 0) { const line = buf.slice(0, i); buf = buf.slice(i + 1); if (line.trim()) { finished = handle(JSON.parse(line)) || finished; } }
    }
    if (!finished) showErr('The server stopped responding before finishing. Check that plainsight is still running, then try again.');
  } catch (err) { showErr('Lost connection to plainsight (' + err.message + '). Is it still running? Restart it with `plainsight serve`.'); }
  $('#go').disabled = false; $('#run').hidden = true;
};
function showErr(m) { $('#result').innerHTML = `<div class="err">${esc(m)}</div>`; }
function handle(m) {
  if (m.type === 'log') { const l = $('#log'); l.textContent += m.message + '\n'; l.scrollTop = l.scrollHeight; }
  else if (m.type === 'progress') { $('#bar').style.width = (100 * (m.done + .3) / m.total) + '%'; $('#runlabel').textContent = m.label ? `${m.label}...` : 'Working...'; }
  else if (m.type === 'error') { showErr(m.message); return true; }
  else if (m.type === 'result') { lastId = m.id || null; renderReport(m.report); return true; }
  return false;
}

function exportBar() {
  if (!lastId) return '';
  const id = encodeURIComponent(lastId);
  return `<div class="exbar"><span class="muted small">Export this result:</span>
    <a class="btn ghost small" href="/api/export?id=${id}&fmt=pdf">PDF</a>
    <a class="btn ghost small" href="/api/export?id=${id}&fmt=txt">Text</a>
    <a class="btn ghost small" href="/api/export?id=${id}&fmt=md">Markdown</a>
    <span class="muted small">Saved on this computer. No data leaves it.</span></div>`;
}
function renderReport(r, container = '#result') {
  const s = r.subject;
  const unknownCount = r.categories.reduce((n, c) => n + c.concerns.filter(k => k.outcome === 'unknown').length, 0);
  let h = exportBar() + `<div class="card"><div class="hero"><div class="big" style="color:${scoreColor(r.overall)}">${r.overall ?? '–'}<small>/100</small></div>
    <div><div class="verdict">${esc(r.verdict)}</div><div class="muted">${esc(s.name)} <span class="tier">${esc(s.kind)}</span>${s.parent ? ' · owned by ' + esc(s.parent) : ''}</div>
    <div class="muted small">${esc(r.source_mode)} sources · ${esc(r.model)}</div></div></div>`;
  if (r.deal_breakers.length) h += `<div class="breakers"><b>⚑ Deal-breakers hit</b><ul style="margin:6px 0 0;padding-left:20px">${r.deal_breakers.map(d => `<li>${esc(d.question)}</li>`).join('')}</ul></div>`;
  if (r.summary) h += `<p class="summary">${esc(r.summary)}</p>`;
  const v = r.verification || {};
  if (v.model) h += `<p class="vsum">Double-checked with ${esc(v.model)}: ${v.checked || 0} quotes checked, ${v.rejected || 0} removed, ${v.flipped || 0} reversed, ${v.adjusted || 0} downgraded to partial${v.cached ? ` (${v.cached} reused from earlier checks)` : ''}.</p>`;
  h += `<p class="hint">"Fit" means how well the sourced facts line up with <i>your</i> settings. It is not a judgement of the company.</p></div>`;
  r.warnings.forEach(w => h += `<div class="note">${esc(w)}</div>`);
  h += `<div class="legend"><span><b class="g-ok">✓</b> fits you</span><span><b class="g-hit">✗</b> conflicts</span><span><b class="g-partial">~</b> partly</span><span><b class="g-disputed">!</b> sources disagree</span><span><b class="g-unknown">?</b> no evidence</span></div>`;
  r.categories.forEach((c, i) => {
    const sc = c.score;
    const known = c.concerns.filter(k => k.outcome !== 'unknown'), unk = c.concerns.filter(k => k.outcome === 'unknown');
    const fmap = Object.fromEntries(c.facts.map(f => [f.fact_id, f]));
    h += `<div class="cat ${i === 0 ? 'open' : ''}"><header onclick="this.parentNode.classList.toggle('open')"><div class="t"><h3>${esc(c.name)}</h3>
      <p>care ${c.care}/5 · evidence found for ${Math.round(c.coverage * 100)}% of questions</p></div>
      <div class="sc" style="color:${scoreColor(sc)}">${sc ?? 'n/a'}<small>fit</small></div></header>
      <div class="meter"><i style="width:${sc ?? 0}%;background:${scoreColor(sc)}"></i></div><div class="facts">`;
    known.forEach(k => h += factHtml(k, fmap[k.fact_id]));
    if (!known.length) h += `<p class="muted small" style="margin:10px 0">No sourced answers for this category's questions.</p>`;
    if (unk.length) h += `<details class="unknown"><summary>${unk.length} question${unk.length > 1 ? 's' : ''} with no evidence found</summary>${unk.map(k => factHtml(k, fmap[k.fact_id])).join('')}</details>`;
    h += `</div></div>`;
  });
  if (r.alternatives && (r.alternatives.length || r.alt_note)) {
    h += `<div class="card"><h3>Alternatives</h3><p class="hint" style="margin:2px 0 8px">Named in the sources below. These are suggestions, not scored or vetted, so check them with the same tool.</p>`;
    r.alternatives.forEach(a => { h += `<div class="alt"><b>${esc(a.name)}</b> <span class="muted">${esc(a.why)}</span>` +
      a.sources.slice(0, 3).map(e => `<div class="src" style="margin:3px 0 0 0;font-size:12px"><span class="tier t-${esc(e.tier)}">${esc(TIER_LABEL[e.tier] || e.tier)}</span><a href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">${esc((e.title || e.url).slice(0, 70))}</a></div>`).join('') + '</div>'; });
    if (r.alt_note) h += `<p class="hint">${esc(r.alt_note)}</p>`;
    h += '</div>';
  }
  h += `<p class="hint">Unverified forum/social reports are shown for context and are never counted in the score. ${unknownCount ? unknownCount + ' questions had no evidence; that lowers coverage, not the score.' : ''}</p>`;
  $(container).innerHTML = h;
  window.scrollTo({top: $(container).offsetTop - 70, behavior: 'smooth'});
}
function factHtml(k, f) {
  const [sym, lab, cls] = MARK[k.outcome] || MARK.unknown;
  let h = `<div class="fact"><div class="fh"><b class="${cls}" title="${lab}" style="width:16px">${sym}</b><div class="q">${esc(k.question)}${k.deal_breaker ? ' <span title="deal-breaker">⚑</span>' : ''}</div>
    <div class="muted small" style="text-align:right">${k.answer !== 'unknown' ? esc(k.answer) + ' · ' : ''}${esc(STAT[k.status] || k.status)}</div></div>`;
  (f?.evidence || []).slice(0, 3).forEach(e => h += `<div class="ev"><blockquote>${e.structured ? '' : '“'}${esc(e.quote)}${e.structured ? '' : '”'}</blockquote>
    <div class="src"><span class="tier t-${esc(e.tier)}">${esc(TIER_LABEL[e.tier] || e.tier)}</span><a href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">${esc((e.title || e.url).slice(0, 70))}</a>
    ${e.structured ? '<span class="chk-badge" title="Calculated directly from the registry\'s own records; no AI reading involved">▦ computed from registry data</span>' : e.checked ? '<span class="chk-badge" title="Re-read in context by the checking AI">✓ double-checked</span>' : '<span class="chk-badge no" title="Not re-checked">unchecked</span>'}</div>
    ${e.note ? `<div class="adj">${esc(e.note)}</div>` : ''}</div>`);
  const rej = f?.rejected || [];
  if (rej.length) h += `<details class="rej"><summary>${rej.length} quote${rej.length > 1 ? 's' : ''} removed by the double-check</summary>` +
    rej.map(e => `<div class="ev"><blockquote>“${esc(e.quote)}”</blockquote><div class="src"><span class="tier t-${esc(e.tier)}">${esc(TIER_LABEL[e.tier] || e.tier)}</span><a href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">${esc((e.title || e.url).slice(0, 70))}</a></div><div class="adj">${esc(e.note || 'Does not answer this question.')}</div></div>`).join('') + '</details>';
  return h + '</div>';
}

/* ---------- profile ---------- */
let saveTimer = null;
async function flushProfile() {
  clearTimeout(saveTimer); saveTimer = null;
  S.profile.instructions = $('#instr').value;
  try { S.profile = await api('/api/profile', S.profile); } catch (e) { toast('Could not save: ' + e.message); throw e; }
}
function saveProfile() { clearTimeout(saveTimer); saveTimer = setTimeout(() => flushProfile().then(renderPresets).catch(() => {}), 400); }
function careOf(id) { return S.profile.care[id] ?? S.default_care; }
function stanceOf(f) { return S.profile.stances[f.id] ?? f.default; }
function renderPresets() {
  $('#presets').innerHTML = Object.entries(S.presets).map(([n, p]) => { const on = S.profile.presets.includes(n);
    return `<div class="preset ${on ? 'on' : ''}"><b>${esc(n.replace(/_/g, ' '))}</b><span class="muted small">${esc(p.description)}</span><br>
    <button class="btn ${on ? '' : 'ghost'} small" data-p="${esc(n)}" title="${on ? 'Click to switch this preset off and undo what it changed' : 'Apply this preset'}">${on ? 'On ✓ (click to undo)' : 'Apply'}</button></div>`; }).join('');
  $$('#presets button').forEach(b => b.onclick = async () => {
    const name = b.dataset.p, wasOn = S.profile.presets.includes(name);
    try { await flushProfile(); S.profile = await api('/api/profile/preset', {name}); } catch (e) { return toast('Could not change preset: ' + e.message); }
    renderPresets(); renderCats();
    toast((wasOn ? 'Removed ' : 'Applied ') + name.replace(/_/g, ' ') + (wasOn ? ' (values you changed by hand were kept)' : ''));
  });
}
const openCats = new Set();
function renderCats() {
  $('#cats').innerHTML = S.categories.map(c => {
    const care = careOf(c.id), nOn = c.facts.filter(f => stanceOf(f) !== 0).length;
    return `<div class="card cc ${care === 0 ? 'c0' : ''} ${openCats.has(c.id) ? 'open' : ''}" data-c="${c.id}" style="border-left-color:${care ? 'var(--acc)' : 'var(--line)'}">
      <div class="cc-head"><div class="t"><h3>${esc(c.name)} ${c.custom ? '<span class="tier">your category</span>' : ''}</h3><div class="muted small">${esc(c.blurb)} · ${nOn}/${c.facts.length} questions active</div></div>
      <input type="range" min="0" max="5" value="${care}" class="care" data-c="${c.id}"><output>${care}</output></div>
      <div class="cc-body">${c.custom ? `<div style="margin:2px 0 10px"><button class="btn danger small" data-delcat="${esc(c.id)}">Remove this category</button></div>` : ''}${c.facts.map(f => {
        const st = stanceOf(f), db = S.profile.deal_breakers.includes(f.id);
        return `<div class="pf"><div class="q">${esc(f.q)} <small>(${f.applies.map(a => KIND_LABEL[a]?.split(' ')[0] || a).join(', ')})</small></div>
          <span class="db ${db ? 'on' : ''}" data-d="${f.id}" title="Deal-breaker: if this conflicts, the verdict becomes Deal-breaker">⚑</span>
          <div class="seg" data-f="${f.id}"><button data-v="-1" class="m ${st < 0 ? 'on' : ''}">avoid</button><button data-v="0" class="z ${st === 0 ? 'on' : ''}">don't care</button><button data-v="1" class="p ${st > 0 ? 'on' : ''}">want</button></div></div>`;
      }).join('')}</div></div>`;
  }).join('');
  $$('.cc-head').forEach(h => h.onclick = e => { if (e.target.tagName === 'INPUT') return; const c = h.parentNode; c.classList.toggle('open'); c.classList.contains('open') ? openCats.add(c.dataset.c) : openCats.delete(c.dataset.c); });
  $$('input.care').forEach(r => { r.oninput = () => { r.nextElementSibling.textContent = r.value; }; r.onchange = () => { S.profile.care[r.dataset.c] = +r.value; saveProfile(); r.closest('.cc').classList.toggle('c0', +r.value === 0); }; });
  $$('.seg button').forEach(b => b.onclick = () => { const id = b.parentNode.dataset.f; S.profile.stances[id] = +b.dataset.v; b.parentNode.querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); saveProfile(); });
  $$('.db').forEach(d => d.onclick = () => { const id = d.dataset.d, a = S.profile.deal_breakers; const i = a.indexOf(id); i >= 0 ? a.splice(i, 1) : a.push(id); d.classList.toggle('on'); saveProfile(); });
  $$('#cats [data-delcat]').forEach(b => b.onclick = async e => {
    e.stopPropagation();
    if (!confirm('Remove this category? Its questions and any settings for them are deleted.')) return;
    S.profile.custom_categories = (S.profile.custom_categories || []).filter(c => c.id !== b.dataset.delcat);
    try { S.profile = await api('/api/profile', S.profile); S = await api('/api/state'); renderCats(); renderPresets(); renderCustoms(); toast('Category removed'); }
    catch (err) { toast('Could not remove: ' + err.message); }
  });
}
function renderCustoms() {
  $('#customs').innerHTML = S.profile.custom_questions.map((c, i) => `<div class="pf"><div class="q">${esc(c.q)}</div>
    <span class="db ${c.deal_breaker ? 'on' : ''}" data-i="${i}" data-act="db" title="Deal-breaker">⚑</span>
    <div class="seg"><button data-i="${i}" data-v="-1" class="m ${c.stance < 0 ? 'on' : ''}">avoid</button><button data-i="${i}" data-v="1" class="p ${c.stance > 0 ? 'on' : ''}">want</button></div>
    <button class="btn danger small" data-i="${i}" data-act="rm">✕</button></div>`).join('') || '<p class="muted small" style="margin:0">None yet.</p>';
  $$('#customs [data-act=rm]').forEach(b => b.onclick = () => { S.profile.custom_questions.splice(+b.dataset.i, 1); renderCustoms(); saveProfile(); });
  $$('#customs [data-act=db]').forEach(b => b.onclick = () => { const c = S.profile.custom_questions[+b.dataset.i]; c.deal_breaker = !c.deal_breaker; renderCustoms(); saveProfile(); });
  $$('#customs .seg button').forEach(b => b.onclick = () => { S.profile.custom_questions[+b.dataset.i].stance = +b.dataset.v; renderCustoms(); saveProfile(); });
}
$('#cadd').onclick = () => { const q = $('#cq').value.trim(); if (!q) return; S.profile.custom_questions.push({q, stance:-1, deal_breaker:false}); $('#cq').value = ''; renderCustoms(); saveProfile(); };
$('#ccadd').onclick = async () => {
  const name = $('#ccname').value.trim();
  const qs = $('#ccq').value.split('\n').map(x => x.trim()).filter(Boolean);
  if (!name || !qs.length) return toast('Give the category a name and at least one question.');
  const before = (S.profile.custom_categories || []).length;
  S.profile.custom_categories = [...(S.profile.custom_categories || []), {name, facts: qs.map(q => ({q}))}];
  try {
    S.profile = await api('/api/profile', S.profile);
    S = await api('/api/state');
    const added = (S.profile.custom_categories || []).length > before;
    $('#ccmsg').textContent = added ? 'Added. Toggle each question below (they start as "don\'t care").'
                                     : 'That name is already used by a category, so nothing was added.';
    if (added) { $('#ccname').value = ''; $('#ccq').value = ''; }
    renderCats(); renderPresets(); renderCustoms();
  } catch (e) { toast('Could not add: ' + e.message); }
};
$('#instr').oninput = saveProfile;
$('#presetreset').onclick = async () => { if (!confirm('Reset all your values, presets and custom questions?')) return; clearTimeout(saveTimer); S.profile = await api('/api/profile/reset', {}); $('#instr').value = ''; renderPresets(); renderCats(); renderCustoms(); toast('Reset'); };

/* ---------- settings ---------- */
function renderSettings() {
  const c = S.config;
  $('#prov').innerHTML = S.providers.map(p => `<option>${p}</option>`).join(''); $('#prov').value = c.llm.provider;
  $('#sprov').innerHTML = ['yahoo','bing','brave','searxng','none'].map(p => `<option>${p}</option>`).join(''); $('#sprov').value = c.sources.search_provider;
  $('#model').value = c.llm.model; $('#burl').value = c.llm.base_url; $('#akenv').value = c.llm.api_key_env; $('#akey').value = '';
  $('#smode').value = c.sources.mode; $('#maxd').value = c.sources.max_docs_per_category; $('#csites').value = c.sources.custom_sites.join('\n');
  $('#addcur').checked = c.sources.add_to_curated; $('#surl').value = c.sources.searxng_url; $('#skey').value = '';
  $('#fkenv').value = c.sources.fec_api_key_env; $('#fkey').value = ''; $('#cmail').value = c.sources.contact_email;
  $('#fkeyhint').textContent = c.sources.fec_api_key_set ? 'A key is saved. Leave blank to keep it, or type "__clear__" to remove it.' : '';
  const off = new Set(c.sources.disabled_sites);
  $('#curlist').innerHTML = S.curated.map(x => `<div class="src-row ${off.has(x.domain) ? 'off' : ''}"><input type="checkbox" class="cur" data-d="${esc(x.domain)}" id="cur-${esc(x.domain)}" ${off.has(x.domain) ? '' : 'checked'}>
    <label class="t" for="cur-${esc(x.domain)}" style="margin:0;cursor:pointer"><span class="d">${esc(x.domain)}</span> <span class="tier t-${x.tier}">${x.tier}</span><div class="nt">${esc(x.note || '')}</div></label></div>`).join('');
  $$('.cur').forEach(cb => cb.onchange = () => cb.closest('.src-row').classList.toggle('off', !cb.checked));
  const vf = c.verify; $('#vOn').checked = vf.enabled; const same = !vf.provider && !vf.model; $('#vSame').checked = same;
  $('#vprov').innerHTML = S.providers.map(p => `<option>${p}</option>`).join(''); $('#vprov').value = vf.provider || c.llm.provider;
  $('#vmodel').value = vf.model; $('#vburl').value = vf.base_url; $('#vkenv').value = vf.api_key_env; $('#vkey').value = '';
  $('#vkeyhint').textContent = vf.api_key_set ? 'A key is saved. Leave blank to keep it, or type "__clear__" to remove it.' : '';
  verifyToggle();
  const al = c.alternatives; $('#altOn').checked = al.enabled; $('#altAT').checked = al.use_alternativeto; $('#altWeb').checked = al.use_web_search; $('#altMax').value = al.max_results; altToggle();
  provChanged(); keyHints();
}
function verifyToggle() {
  const on = $('#vOn').checked, same = $('#vSame').checked;
  $('#vOpts').style.opacity = on ? 1 : .45; $$('#vOpts input,#vOpts select,#vOpts button').forEach(i => i.disabled = !on);
  $('#vOther').hidden = same;
  const p = $('#vprov').value; $('#vkey').disabled = $('#vkenv').disabled = !on || p === 'ollama';
}
$('#vOn').onchange = verifyToggle; $('#vSame').onchange = verifyToggle; $('#vprov').onchange = verifyToggle;
function altToggle() { const on = $('#altOn').checked; $('#altOpts').style.opacity = on ? 1 : .45; $$('#altOpts input').forEach(i => i.disabled = !on); }
$('#altOn').onchange = altToggle;
function provChanged() { const p = $('#prov').value; $('#provhint').textContent = PROV_HINT[p]; $('#burl').placeholder = BASE_DEFAULT[p]; $('#akey').disabled = $('#akenv').disabled = p === 'ollama'; $('#akey').placeholder = p === 'ollama' ? 'not needed for local models' : 'sk-...'; }
function keyHints() { $('#akeyhint').textContent = S.config.llm.api_key_set ? 'A key is saved. Leave blank to keep it, or type "__clear__" to remove it.' : ''; $('#skeyhint').textContent = S.config.sources.search_api_key_set ? 'A key is saved. Leave blank to keep it.' : ''; }
$('#prov').onchange = () => { provChanged(); const d = {ollama:'qwen3:8b-q4_K_M', openai:'gpt-4o-mini', anthropic:'claude-sonnet-4-5'}; if (!$('#model').value || Object.values(d).includes($('#model').value)) $('#model').value = d[$('#prov').value]; loadModels(); };
function form() {
  const curated = new Set(S.curated.map(x => x.domain));
  const disabled = [...S.config.sources.disabled_sites.filter(d => !curated.has(d)), ...$$('.cur').filter(cb => !cb.checked).map(cb => cb.dataset.d)];
  const vs = $('#vSame').checked;
  return {verify:{enabled:$('#vOn').checked, provider: vs ? '' : $('#vprov').value, model: vs ? '' : $('#vmodel').value, base_url: vs ? '' : $('#vburl').value,
      api_key: vs ? '' : $('#vkey').value, api_key_env: vs ? '' : $('#vkenv').value},
    alternatives:{enabled:$('#altOn').checked, use_alternativeto:$('#altAT').checked, use_web_search:$('#altWeb').checked, max_results:+$('#altMax').value || 5},
    llm:{provider:$('#prov').value, model:$('#model').value, base_url:$('#burl').value, api_key:$('#akey').value, api_key_env:$('#akenv').value},
    sources:{mode:$('#smode').value, max_docs_per_category:+$('#maxd').value || 6, custom_sites:$('#csites').value, add_to_curated:$('#addcur').checked,
      search_provider:$('#sprov').value, search_api_key:$('#skey').value, searxng_url:$('#surl').value, disabled_sites:disabled, fec_api_key:$('#fkey').value, fec_api_key_env:$('#fkenv').value, contact_email:$('#cmail').value}};
}
$('#saveset').onclick = async () => {
  try { S.config = await api('/api/config', form()); renderSettings(); updateAIPill(); firstRunCheck(); $('#mode').value = S.config.sources.mode; $('#modehint').textContent = MODE_HINT[$('#mode').value]; $('#saveres').textContent = 'Saved ✓'; setTimeout(() => $('#saveres').textContent = '', 2500); }
  catch (e) { $('#saveres').textContent = 'Could not save: ' + e.message; }
};
$('#vtest').onclick = async () => {
  const el = $('#vtestres'); el.className = 'small muted'; el.textContent = 'Testing...'; $('#vtest').disabled = true;
  try { const r = await api('/api/doctor', {...form(), which:'verify'}); el.className = 'small ' + (r.ok ? 'g-ok' : 'g-hit'); el.textContent = (r.ok ? '✓ ' : '✗ ') + r.message; }
  catch (e) { el.className = 'small g-hit'; el.textContent = '✗ ' + e.message; }
  $('#vtest').disabled = false;
};
$('#test').onclick = async () => {
  const el = $('#testres'); el.className = 'small muted'; el.textContent = 'Testing...'; $('#test').disabled = true;
  try { const r = await api('/api/doctor', form()); el.className = 'small ' + (r.ok ? 'g-ok' : 'g-hit'); el.textContent = (r.ok ? '✓ ' : '✗ ') + r.message; }
  catch (e) { el.className = 'small g-hit'; el.textContent = '✗ ' + e.message; }
  $('#test').disabled = false;
};
async function loadModels() { if ($('#prov').value !== 'ollama') { $('#mlist').innerHTML = ''; return; } try { const m = await api('/api/ollama-models'); $('#mlist').innerHTML = m.map(x => `<option value="${esc(x)}">`).join(''); } catch {} }

/* ---------- history ---------- */
async function loadHistory() {
  const h = await api('/api/history');
  $('#hist').innerHTML = h.length ? h.map(x => `<div class="hist" data-id="${x.id}"><div class="t"><b>${esc(x.name)}</b> <span class="tier">${esc(x.kind)}</span>
    <div class="muted small">${new Date(x.saved_at * 1000).toLocaleString()} · ${esc(x.mode)} · ${esc(x.verdict)}</div></div>
    <div class="n" style="color:${scoreColor(x.overall)}">${x.overall ?? '–'}</div><span class="dl"><a class="btn ghost small" title="Download as PDF" href="/api/export?id=${x.id}&fmt=pdf">PDF</a><a class="btn ghost small" title="Download as text" href="/api/export?id=${x.id}&fmt=txt">TXT</a><a class="btn ghost small" title="Download as Markdown" href="/api/export?id=${x.id}&fmt=md">MD</a></span><button class="btn danger small" data-del="${x.id}">✕</button></div>`).join('') : '<p class="muted" style="margin:0">Nothing yet. Run a check and it will appear here.</p>';
  $$('#hist .hist').forEach(r => r.onclick = async e => {
    if (e.target.closest('.dl')) return;            // the download links handle themselves
    if (e.target.dataset.del) { await api('/api/history/delete', {id: e.target.dataset.del}); return loadHistory(); }
    const d = await api('/api/history/' + r.dataset.id); lastId = r.dataset.id; show('check'); renderReport(d.report);
  });
}

init().catch(e => { document.body.insertAdjacentHTML('afterbegin', `<div class="err" style="margin:20px">Could not load plainsight: ${esc(e.message)}</div>`); });
