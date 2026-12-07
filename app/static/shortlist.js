const $ = id => document.getElementById(id);
let weeksBack = Number(new URLSearchParams(location.search).get('weeks_back')) || 0;
const date = value => new Date(value).toLocaleDateString(undefined, {month: 'short', day: 'numeric'});
const words = value => value.replaceAll('_', ' ');
function node(tag, cls, text) { const el = document.createElement(tag); if (cls) el.className = cls; if (text !== undefined) el.textContent = text; return el; }
function safeUrl(value) { try { const u = new URL(value); return ['https:', 'http:'].includes(u.protocol) && !u.username && !u.password ? u : null; } catch { return null; } }
function link(value, text) { const u = safeUrl(value); if (!u) return node('span', '', text); const a = node('a', '', text); a.href = u.href; a.target = '_blank'; a.rel = 'noopener noreferrer'; return a; }
function field(label, value) { const wrap = node('div', 'field'); wrap.append(node('p', 'eyebrow', label), node('p', '', value)); return wrap; }

function section(title, empty, rows) {
  const s = node('section', 'shortlist-section');
  s.append(node('h2', '', title));
  if (!rows.length) s.append(node('p', 'byline', empty)); else s.append(...rows);
  return s;
}

function pickCard(p, n) {
  const card = node('article', 'card');
  const meta = node('div', 'card-meta');
  meta.append(node('span', 'source-tag', words(p.opportunity_type)), node('span', '', `${p.sources} ${p.sources === 1 ? 'source' : 'sources'} · ${p.observations} evidence`), node('span', 'status-tag', words(p.status)));
  const title = node('a', 'card-title', `${n}. ${p.title}`); title.href = '/opportunities?view=all';
  const grid = node('div', 'fields');
  grid.append(field('WHY NOW', p.why_now), field('WHO MIGHT CARE', p.target_user), field('HOW IT MAKES MONEY', p.monetization_hypothesis), field('CHEAPEST TEST', p.time_to_test), field('BIGGEST UNKNOWN', p.biggest_unknown));
  card.append(meta, title, node('p', 'lead', p.summary), grid);
  if (p.check && p.check.outcome === 'passed') {
    const note = node('div', 'check-note passed');
    for (const [label, text] of [['Crowded', p.check.crowded_reason], ['Doable', p.check.doable_reason]]) { const l = node('p'); l.append(node('strong', '', `${label}: `), text); note.append(l); }
    card.append(note);
  } else if (p.check && p.check.outcome === 'unchecked') card.append(node('div', 'check-note', 'Not fully checked.'));
  return card;
}

function line(main, detail) {
  const row = node('div', 'shortlist-line'); row.append(node('strong', '', main));
  if (detail) row.append(detail instanceof Node ? detail : node('span', '', detail));
  return row;
}

function yieldTable(rows) {
  const t = node('table', 'yield');
  const head = node('tr'); for (const h of ['Source', 'Items', 'Observations', 'Used in ideas']) head.append(node('th', '', h));
  t.append(head);
  for (const r of rows) { const tr = node('tr'); tr.append(node('td', '', r.source), node('td', '', r.items), node('td', '', r.observations), node('td', '', r.used)); t.append(tr); }
  return t;
}

async function load() {
  history.replaceState(null, '', weeksBack ? `/shortlist?weeks_back=${weeksBack}` : '/shortlist');
  $('newer').disabled = weeksBack === 0;
  $('sections').replaceChildren(); $('status').textContent = 'Loading the shortlist…';
  try {
    const r = await fetch(`/api/shortlist?weeks_back=${weeksBack}`);
    if (!r.ok) throw new Error('The shortlist could not be loaded. Please try again.');
    const s = await r.json();
    $('status').textContent = '';
    $('range').textContent = `${date(s.since)} – ${date(s.until)}. Ideas you marked interesting come first, then those backed by the most independent sources.`;
    $('spent').textContent = `$${Number(s.spent_usd).toFixed(2)}`;
    $('sections').append(
      section('Strongest opportunities', 'No open ideas were proposed, backed or decided this week.', s.strongest.map((p, i) => pickCard(p, i + 1))),
      section('Odd experiments worth a look', 'None this week.', s.experiments.map((p, i) => pickCard(p, i + 1))),
      section('Evidence got stronger', 'No older idea gained evidence this week.', s.strengthened.map(o => line(o.title, `+${o.new_observations} evidence · ${words(o.status)}`))),
      section('Observations that did not become ideas', 'Every observation this week fed an idea.', s.unused_observations.map(o => {
        const d = node('span'); d.append(o.evidence_quote ? `“${o.evidence_quote}” — ` : '', link(o.source_url, o.source)); return line(o.title, d);
      })),
      section('Rejected or parked', 'Nothing was rejected or parked this week.', s.decided.map(d => line(d.title, `${d.verdict === 'park' ? 'Parked' : 'Not interesting'} ${date(d.decided_at)}${d.reason ? ` — ${d.reason}` : ''}`))),
      section('Rejected by the app this week', 'The app rejected nothing this week.', s.screened_out.map(o => line(o.title, `${date(o.decided_at)} — ${o.reason}`))),
      section('Where the evidence came from', 'Nothing was collected this week.', s.sources.length ? [yieldTable(s.sources)] : []),
    );
  } catch (e) { $('status').textContent = e.message; }
}

$('older').onclick = () => { weeksBack += 1; load(); };
$('newer').onclick = () => { weeksBack = Math.max(0, weeksBack - 1); load(); };
load();
