const $ = id => document.getElementById(id);
let source = new URLSearchParams(location.search).get('source') || '';
let page = Math.max(1, Number(new URLSearchParams(location.search).get('page')) || 1);
let requestNumber = 0;
let detailNumber = 0;
$('query').value = new URLSearchParams(location.search).get('q') || '';
const date = value => value ? new Date(value).toLocaleDateString(undefined, {year:'numeric',month:'short',day:'numeric'}) : 'Date unavailable';
function node(tag, cls, text) { const el = document.createElement(tag); if(cls) el.className = cls; if(text !== undefined) el.textContent = text; return el; }
function safeUrl(value) { try { const u = new URL(value); return ['https:','http:'].includes(u.protocol) && !u.username && !u.password ? u : null; } catch { return null; } }
function link(value, cls, text) { const u = safeUrl(value); if(!u) return node('span', cls, 'Source link unavailable'); const a = node('a', cls, text); a.href = u.href; a.target='_blank'; a.rel='noopener noreferrer'; return a; }
async function api(path) { const r = await fetch(path); if(!r.ok) throw new Error(r.status === 404 ? 'This item could not be found.' : 'Unable to load the inbox. Please try Refresh inbox.'); return r.json(); }
function selectSource(id) { source=id; page=1; load(); }
async function load() {
  const current = ++requestNumber;
  $('items').replaceChildren(); $('status').textContent='Loading collected items…'; $('prev').disabled=true; $('next').disabled=true;
  const params = new URLSearchParams({page:String(page), q:$('query').value.trim()}); if(source) params.set('source',source);
  history.replaceState(null,'',`/posts?${params}`);
  try {
    const [sources, data] = await Promise.all([api('/api/sources'),api(`/api/items?${params}`)]);
    if(current !== requestNumber) return;
    const total = sources.reduce((sum,s)=>sum+s.count,0); $('count').textContent=total;
    $('sources').replaceChildren();
    for(const s of [{id:'',name:'All sources',count:total}, ...sources.filter(s => s.count > 0 || s.availability === 'implemented')]) {
      const b=node('button', s.id===source?'active':''); b.type='button'; b.setAttribute('aria-pressed',String(s.id===source));
      b.append(node('span','',s.name + (s.enabled === false ? ' · Paused' : '')),node('span','badge',String(s.count))); b.onclick=()=>selectSource(s.id); $('sources').append(b);
    }
    $('results-label').textContent=`${data.total} ${data.total===1?'item':'items'}${source?' in this source':''}`;
    $('status').textContent=data.items.length ? '' : data.total ? 'No items on this page. Use Previous to go back.' : 'No items found. Try another search or source.';
    for(const item of data.items) {
      const card=node('article','card'); const meta=node('div','card-meta'); meta.append(node('span','source-tag',item.source),node('span','',date(item.published_at)));
      const title=node('button','card-title',item.title); title.type='button'; title.onclick=()=>showDetail(item.id);
      const bottom=node('div','card-bottom'); bottom.append(node('span','',`Collected ${date(item.fetched_at)}`),link(item.url,'','Open source ↗'));
      card.append(meta,title,node('p','excerpt',item.excerpt || 'Link post · Open the original source to read more.'),bottom); $('items').append(card);
    }
    const pages=Math.max(1,Math.ceil(data.total/data.page_size)); $('page-label').textContent=`Page ${page} of ${pages}`;
    $('prev').disabled=page<=1; $('next').disabled=page>=pages;
  } catch(error) { if(current!==requestNumber)return; $('status').textContent=error.message; $('results-label').textContent='Inbox unavailable'; $('page-label').textContent=''; }
}
async function showDetail(id) {
  const current=++detailNumber;
  $('detail-body').replaceChildren(node('h2','', 'Loading item…')); $('detail-body').firstChild.id='detail-title'; $('detail').showModal();
  try {
    const item=await api(`/api/items/${id}`); if(current!==detailNumber)return;
    const title=node('h2','',item.title); title.id='detail-title';
    const byline=node('p','byline',`${item.source} · ${date(item.published_at)}${item.author?' · '+item.author:''}`);
    const body=node('div','body', item.content || 'No article text was included with this post. Open the original source to read the full article.');
    $('detail-body').replaceChildren(title,byline,link(item.url,'original','Read original source ↗'),body);
    if (item.metadata.evidence_limit) $('detail-body').append(node('p','byline',item.metadata.evidence_limit));
    if (item.metadata.feed_published) $('detail-body').append(node('p','byline',`Feed published: ${item.metadata.feed_published} · Updated: ${item.metadata.feed_updated || 'unknown'}`));
    const discussion=item.metadata.discussion_url; if(discussion) $('detail-body').append(link(discussion,'original','View discussion ↗'));
  } catch(error) { if(current===detailNumber){ const h=node('h2','',error.message);h.id='detail-title';$('detail-body').replaceChildren(h); } }
}
$('search').onsubmit=event=>{event.preventDefault();page=1;load();};
$('prev').onclick=()=>{page--;load();}; $('next').onclick=()=>{page++;load();}; $('refresh').onclick=()=>load();
$('close').onclick=()=>{$('detail').close();detailNumber++;};
$('detail').addEventListener('cancel',()=>{detailNumber++;});
load();

let sourceSettingsRequest = 0;
async function showSources() {
  const current = ++sourceSettingsRequest;
  if (!$('source-settings').open) $('source-settings').showModal();
  $('source-status').textContent = 'Loading sources…';
  $('source-controls').replaceChildren();
  try {
    const sources = await api('/api/sources');
    if (current !== sourceSettingsRequest) return;
    const discovery = sources.filter(s => s.purpose === 'discovery');
    const implemented = discovery.filter(s => s.availability === 'implemented');
    $('source-status').textContent = `${implemented.length} of ${discovery.length} discovery families have collectors · ${implemented.filter(s => s.enabled).length} enabled. Coverage is limited to the surfaces listed below.`;
    for (const s of sources) {
      const row = node('div', 'source-control');
      const info = node('div');
      const checked = s.last_checked_at ? new Date(s.last_checked_at).toLocaleString() : 'Never';
      info.append(node('strong', '', s.name), node('p', 'byline', `${s.purpose === 'research' ? 'Research only' : 'Discovery'} · ${s.availability === 'planned' ? 'Planned' : s.availability} · ${s.count} saved · Last checked: ${checked}`));
      info.append(node('p', 'byline', [s.hunters.join(' / '), s.surface].filter(Boolean).join(' · ')));
      if (s.access_note) info.append(node('p', 'byline', s.access_note));
      const available = s.availability === 'implemented';
      const toggle = node('button', '', available ? (s.enabled ? 'Pause' : 'Enable') : 'Planned');
      toggle.disabled = !available;
      toggle.type = 'button';
      toggle.setAttribute('aria-label', `${s.enabled ? 'Pause' : 'Enable'} ${s.name}`);
      toggle.onclick = async () => {
        toggle.disabled = true;
        $('source-status').textContent = `Saving ${s.name}…`;
        try {
          const response = await fetch(`/api/sources/${s.id}`, {
            method: 'PATCH', headers: {'Content-Type': 'application/json', 'X-Requested-With': 'OpportunityEngine'},
            body: JSON.stringify({enabled: !s.enabled})
          });
          if (!response.ok) throw new Error('Could not save source settings. Please try again.');
          s.enabled = (await response.json()).enabled;
          toggle.textContent = s.enabled ? 'Pause' : 'Enable';
          toggle.setAttribute('aria-label', `${s.enabled ? 'Pause' : 'Enable'} ${s.name}`);
          $('source-status').textContent = `${s.name} ${s.enabled ? 'enabled' : 'paused'}.`;
          load();
        } catch (error) { $('source-status').textContent = error.message; }
        finally { toggle.disabled = false; }
      };
      row.append(info, toggle); $('source-controls').append(row);
    }
  } catch (error) { if(current === sourceSettingsRequest) $('source-status').textContent = error.message; }
}
$('manage-sources').onclick = showSources;
$('close-sources').onclick = () => { sourceSettingsRequest++; $('source-settings').close(); };
$('source-settings').addEventListener('cancel', () => { sourceSettingsRequest++; });

$('close-history').onclick = () => $('history').close();
$('snapshot-history').onclick = async () => {
  $('history').showModal(); $('history-body').textContent = 'Loading snapshots…';
  try {
    const snapshots = await api('/api/snapshots');
    $('history-body').replaceChildren();
    if (!snapshots.length) $('history-body').textContent = 'No snapshots collected yet.';
    for (const s of snapshots) {
      const section = node('section', 'card');
      section.append(node('h3','',`${s.source} · ${s.country} · ${s.surface}`),
        node('p','byline',`${new Date(s.captured_at).toLocaleString()} · ${s.entries.length} entries · ${s.complete ? 'Parsed without errors' : 'Partial snapshot'}`),
        node('p','byline',s.previous_at ? `Compared with ${new Date(s.previous_at).toLocaleString()}` : 'No comparable earlier snapshot.'));
      for (const e of s.entries) {
        let metric = e.rank ? `#${e.rank}` : `Reported traffic: ${e.traffic || 'unknown'}`;
        if (e.rank_change !== null) metric += ` · Rank change: ${e.rank_change > 0 ? '+' : ''}${e.rank_change}`;
        if (e.absent_previously) metric += ' · Absent from previous sample';
        const row = node('p','byline'); row.append(link(e.url,'',e.title),node('span','',` — ${metric}`));
        section.append(row);
      }
      section.append(link(s.evidence_url,'','Original feed ↗')); $('history-body').append(section);
    }
  } catch (error) { $('history-body').textContent = error.message; }
};

let runsRequest = 0;
async function loadRuns() {
  const current = ++runsRequest;
  try {
    const runs = await api('/api/runs');
    if (current !== runsRequest) return;
    $('run-history').replaceChildren();
    if (!runs.length) $('run-history').textContent = 'No runs yet. The worker starts one every few hours.';
    for (const run of runs) {
      const counts = Object.entries(run.tasks).map(([state, n]) => `${n} ${state}`).join(' · ') || 'no tasks';
      const card = node('section', 'card');
      card.append(node('h3', '', `${run.status} · ${new Date(run.created_at).toLocaleString()}`),
        node('p','byline',`${run.workflow} · ${run.stage ? 'stage ' + run.stage : 'finished'} · ${counts}`));
      const detail = node('p','byline','');
      card.append(detail);
      api(`/api/runs/${run.id}`).then(full => {
        for (const task of full.tasks) {
          const result = task.output ? `${task.output.inserted ?? 0} new · ${task.output.duplicates ?? 0} duplicates` : task.last_error || 'waiting';
          detail.append(node('span','',`${task.key.split(':').pop()}: ${task.status} · ${result}`), node('br'));
        }
      }).catch(() => {});
      $('run-history').append(card);
    }
  } catch (error) { if(current === runsRequest) $('run-history').textContent = error.message; }
}
$('collection-controls').onclick = () => { $('collection-dialog').showModal(); loadRuns(); };
$('close-collection').onclick = () => $('collection-dialog').close();
$('refresh-runs').onclick = loadRuns;
$('collect-form').onsubmit = async event => {
  event.preventDefault(); $('collect-submit').disabled = true;
  $('collect-status').textContent = 'Queued. The worker picks the run up within a few seconds.';
  try {
    const response = await fetch('/api/runs', {method:'POST',
      headers:{'Content-Type':'application/json','X-Requested-With':'OpportunityEngine'},
      body:JSON.stringify({country:$('collect-country').value.toUpperCase(), limit:Number($('collect-limit').value)})});
    const result = await response.json();
    if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Invalid collection settings.');
    $('collect-status').textContent = 'Run queued. Progress appears below; refresh the inbox once tasks succeed.';
    setTimeout(loadRuns, 3000); setTimeout(() => { loadRuns(); load(); }, 12000);
  } catch(error) { $('collect-status').textContent = `${error.message} Check run history before retrying.`; }
  finally { $('collect-submit').disabled=false; loadRuns(); }
};
