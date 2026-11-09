const $ = id => document.getElementById(id);
const VIEWS = [['new', 'New'], ['interesting', 'Interesting'], ['parked', 'Parked'], ['rejected', 'Not interesting'], ['all', 'All']];
const VERDICTS = [['interesting', 'Interesting'], ['not_interesting', 'Not interesting'], ['park', 'Park']];
const VERDICT_LABEL = Object.fromEntries(VERDICTS);
let view = new URLSearchParams(location.search).get('view') || 'new';
let requestNumber = 0;
let poll = null;
const date = value => new Date(value).toLocaleDateString(undefined, {year: 'numeric', month: 'short', day: 'numeric'});
const words = value => value.replaceAll('_', ' ');
function node(tag, cls, text) { const el = document.createElement(tag); if (cls) el.className = cls; if (text !== undefined) el.textContent = text; return el; }
function safeUrl(value) { try { const u = new URL(value); return ['https:', 'http:'].includes(u.protocol) && !u.username && !u.password ? u : null; } catch { return null; } }
function link(value, text) { const u = safeUrl(value); if (!u) return node('span', '', 'Source link unavailable'); const a = node('a', '', text); a.href = u.href; a.target = '_blank'; a.rel = 'noopener noreferrer'; return a; }
async function api(path, options) {
  const r = await fetch(path, options);
  if (!r.ok) throw new Error(r.status === 404 ? 'This opportunity could not be found.' : 'Something went wrong. Please try again.');
  return r.json();
}

function renderViews() {
  $('views').replaceChildren();
  for (const [id, name] of VIEWS) {
    const b = node('button', id === view ? 'active' : '', name); b.type = 'button'; b.setAttribute('aria-pressed', String(id === view));
    b.onclick = () => { view = id; load(); }; $('views').append(b);
  }
}

async function load() {
  const current = ++requestNumber;
  renderViews();
  history.replaceState(null, '', `/opportunities?view=${view}`);
  $('items').replaceChildren(); $('status').textContent = 'Loading opportunities…';
  try {
    const items = await api(`/api/opportunities?view=${view}`);
    if (current !== requestNumber) return;
    $('count').textContent = items.length;
    $('status').textContent = items.length ? '' : 'Nothing here yet. New ideas appear after the next run.';
    for (const item of items) {
      const card = node('article', 'card');
      const meta = node('div', 'card-meta');
      meta.append(node('span', 'source-tag', words(item.opportunity_type)), node('span', '', `${item.sources} ${item.sources === 1 ? 'source' : 'sources'} · ${item.observations} ${item.observations === 1 ? 'observation' : 'observations'}`), node('span', '', date(item.created_at)));
      if (view === 'all') meta.append(node('span', 'status-tag', words(item.status)));
      const title = node('button', 'card-title', item.title); title.type = 'button'; title.onclick = () => showDetail(item.id);
      card.append(meta, title, node('p', 'excerpt', item.summary));
      $('items').append(card);
    }
  } catch (e) { if (current === requestNumber) $('status').textContent = e.message; }
}

function field(label, value) { const wrap = node('div', 'field'); wrap.append(node('p', 'eyebrow', label), node('p', '', value)); return wrap; }

function renderDetail(opp) {
  const body = $('detail-body'); body.replaceChildren();
  const h = node('h2', '', opp.title); h.id = 'detail-title';
  body.append(h, node('p', 'byline', `${words(opp.opportunity_type)} · ${words(opp.status)} · ${opp.sources} ${opp.sources === 1 ? 'source' : 'sources'}`), node('p', 'lead', opp.summary));
  const grid = node('div', 'fields');
  grid.append(
    field('WHO', opp.target_user), field('PROBLEM OR BEHAVIOUR', opp.problem_or_behavior),
    field('HOW IT WORKS', opp.proposed_mechanism), field('WHY NOW', opp.why_now),
    field('FIRST USERS', opp.distribution_hypothesis), field('WHO PAYS', opp.monetization_hypothesis),
    field('SMALLEST TEST', opp.time_to_test));
  body.append(grid);

  const evidence = node('section', 'evidence'); evidence.append(node('p', 'eyebrow', 'EVIDENCE'));
  for (const e of opp.evidence) {
    const item = node('div', 'evidence-item');
    item.append(node('strong', '', e.title));
    if (e.evidence_quote) item.append(node('blockquote', '', `“${e.evidence_quote}”`));
    const src = node('p', 'byline'); src.append(`${e.source} · ${date(e.observed_at)} · `, link(e.source_url, 'Open source ↗'));
    item.append(src); evidence.append(item);
  }
  body.append(evidence);
  body.append(researchSection(opp));

  const form = node('form', 'feedback'); form.append(node('p', 'eyebrow', 'YOUR DECISION'));
  const label = node('label', 'sr-only', 'Reason'); label.htmlFor = 'reason';
  const reason = node('textarea'); reason.id = 'reason'; reason.maxLength = 2000; reason.rows = 3; reason.placeholder = 'Why? (optional, but it teaches the system)';
  const buttons = node('div', 'verdicts');
  const status = node('p', 'byline'); status.setAttribute('role', 'status');
  for (const [verdict, name] of VERDICTS) {
    const b = node('button', `verdict ${verdict}`, name); b.type = 'button';
    b.onclick = async () => {
      buttons.querySelectorAll('button').forEach(x => x.disabled = true); status.textContent = 'Saving…';
      try {
        const updated = await api(`/api/opportunities/${opp.id}/feedback`, {
          method: 'POST', headers: {'Content-Type': 'application/json', 'X-Requested-With': 'OpportunityEngine'},
          body: JSON.stringify({verdict, reason: reason.value}),
        });
        renderDetail(updated); load();
      } catch (e) { status.textContent = e.message; buttons.querySelectorAll('button').forEach(x => x.disabled = false); }
    };
    buttons.append(b);
  }
  form.append(label, reason, buttons, status);
  body.append(form);

  if (opp.feedback.length) {
    const past = node('section', 'history'); past.append(node('p', 'eyebrow', 'EARLIER DECISIONS'));
    for (const f of opp.feedback) past.append(node('p', 'byline', `${date(f.created_at)} · ${VERDICT_LABEL[f.verdict]}${f.reason ? ` — ${f.reason}` : ''}`));
    body.append(past);
  }
}

function researchSection(opp) {
  const section = node('section', 'research'); section.append(node('p', 'eyebrow', 'RESEARCH'));
  clearTimeout(poll);
  if (opp.researching) {
    section.append(node('p', 'byline', 'Researching… questions and findings appear here as they finish.'));
    poll = setTimeout(async () => { if ($('detail').open) { try { renderDetail(await api(`/api/opportunities/${opp.id}`)); } catch {} } }, 5000);
  } else if (!opp.research.length) {
    section.append(node('p', 'byline', 'Not researched yet. Marking it interesting starts research.'));
  }
  for (const q of opp.research) {
    const item = node('div', 'research-item');
    const head = node('p', 'byline', `${words(q.question_type)}${q.confidence ? ` · ${q.confidence} confidence` : ''}${q.status === 'pending' ? ' · waiting' : ''}`);
    item.append(head, node('strong', '', q.question));
    if (q.finding) item.append(node('p', '', q.finding));
    for (const s of q.sources) {
      const src = node('p', 'byline'); src.append(`“${s.quote}” — `, link(s.url, s.title || 'source'));
      item.append(src);
    }
    section.append(item);
  }
  if (!opp.researching) {
    const again = node('button', 'verdict', opp.research.length ? 'Research again' : 'Research now'); again.type = 'button';
    again.onclick = async () => {
      again.disabled = true;
      try { renderDetail(await api(`/api/opportunities/${opp.id}/research`, {method: 'POST', headers: {'X-Requested-With': 'OpportunityEngine'}})); }
      catch (e) { again.disabled = false; section.append(node('p', 'byline', e.message)); }
    };
    section.append(again);
  }
  return section;
}

async function showDetail(id) {
  $('detail-body').replaceChildren(node('p', 'byline', 'Loading…')); $('detail').showModal();
  try { renderDetail(await api(`/api/opportunities/${id}`)); }
  catch (e) { $('detail-body').replaceChildren(node('p', 'byline', e.message)); }
}

$('close').onclick = () => { clearTimeout(poll); $('detail').close(); };
load();
