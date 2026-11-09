from pathlib import Path
p=Path('outputs/opportunity-engine')
def w(n,s):
 f=p/n;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(s.lstrip('\n'))
w('app/api/inbox.py','''
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import get_session
from app.models import RawItem, Source

router = APIRouter(prefix="/api", tags=["inbox"])
DB = Annotated[Session, Depends(get_session)]


class ItemSummary(BaseModel):
    id: uuid.UUID
    source: str
    title: str
    url: str
    author: str | None
    published_at: datetime | None
    fetched_at: datetime
    excerpt: str


class ItemDetail(ItemSummary):
    content: str
    metadata: dict


class ItemPage(BaseModel):
    items: list[ItemSummary]
    total: int
    page: int
    page_size: int


class SourceSummary(BaseModel):
    id: uuid.UUID
    name: str
    count: int


def summary(item, source):
    return dict(id=item.id, source=source, title=item.title, url=item.url,
                author=item.author, published_at=item.published_at,
                fetched_at=item.fetched_at, excerpt=item.content[:240])


@router.get("/sources", response_model=list[SourceSummary])
def sources(session: DB):
    try:
        rows = session.execute(select(Source.id, Source.name, func.count(RawItem.id))
            .outerjoin(RawItem, RawItem.source_id == Source.id)
            .group_by(Source.id, Source.name).order_by(Source.name)).all()
        return [SourceSummary(id=id, name=name, count=count) for id, name, count in rows]
    except SQLAlchemyError:
        raise HTTPException(503, "The inbox is temporarily unavailable. Please try again.") from None


@router.get("/items", response_model=ItemPage)
def items(session: DB, q: str = Query(default="", max_length=200),
          source: uuid.UUID | None = None, page: int = Query(default=1, ge=1, le=100000),
          page_size: int = Query(default=20, ge=1, le=100)):
    conditions = []
    if q.strip():
        conditions.append(or_(RawItem.title.icontains(q.strip(), autoescape=True),
                              RawItem.content.icontains(q.strip(), autoescape=True)))
    if source:
        conditions.append(RawItem.source_id == source)
    try:
        total = session.scalar(select(func.count()).select_from(RawItem).where(*conditions))
        rows = session.execute(select(RawItem, Source.name)
            .join(Source, Source.id == RawItem.source_id).where(*conditions)
            .order_by(RawItem.fetched_at.desc(), RawItem.id.desc())
            .offset((page - 1) * page_size).limit(page_size)).all()
        return ItemPage(items=[ItemSummary(**summary(item, name)) for item, name in rows],
                        total=total, page=page, page_size=page_size)
    except SQLAlchemyError:
        raise HTTPException(503, "The inbox is temporarily unavailable. Please try again.") from None


@router.get("/items/{item_id}", response_model=ItemDetail)
def item_detail(item_id: uuid.UUID, session: DB):
    try:
        row = session.execute(select(RawItem, Source.name)
            .join(Source, Source.id == RawItem.source_id).where(RawItem.id == item_id)).first()
    except SQLAlchemyError:
        raise HTTPException(503, "The inbox is temporarily unavailable. Please try again.") from None
    if row is None:
        raise HTTPException(404, "Item not found")
    item, name = row
    return ItemDetail(**summary(item, name), content=item.content, metadata=item.metadata_)
''')
w('app/static/index.html','''
<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Opportunity Inbox</title><link rel="stylesheet" href="/static/style.css"><script defer src="/static/inbox.js"></script></head>
<body>
<header><a class="brand" href="/">◈ <span>Opportunity Engine</span></a><span class="local">LOCAL WORKSPACE</span></header>
<main>
<section class="heading"><div><p class="eyebrow">DISCOVER / COLLECTED SOURCES</p><h1>Your discovery inbox<span>.</span></h1><p class="intro">A closer look at what’s changing. Explore the source material before turning it into ideas.</p></div><div class="metric"><strong id="count">—</strong><span>collected items</span></div></section>
<section class="workspace">
<aside><p class="eyebrow">YOUR SOURCES</p><nav id="sources" aria-label="Filter by source"></nav><div class="note"><span class="dot"></span><strong>Evidence comes first</strong><p>These are collected articles and posts. Analysis and opportunity ideas come later.</p></div></aside>
<section class="feed" aria-label="Collected items"><form id="search"><label class="sr-only" for="query">Search titles and collected text</label><input id="query" maxlength="200" type="search" placeholder="Search titles and collected text…"><button type="submit">Search <span aria-hidden="true">↗</span></button></form>
<div class="feed-label"><span id="results-label">Loading your inbox…</span><span>NEWEST COLLECTED FIRST</span></div>
<div id="status" role="status" aria-live="polite"></div><div id="items"></div>
<div class="pagination"><button id="prev" type="button">← Previous</button><span id="page-label"></span><button id="next" type="button">Next →</button></div></section>
</section><footer>Collected material, ready for a closer look.<button id="refresh" type="button">Refresh inbox ↻</button></footer>
</main>
<dialog id="detail" aria-labelledby="detail-title"><div class="dialog-top"><span class="eyebrow">SOURCE MATERIAL</span><button id="close" aria-label="Close item details">✕</button></div><div id="detail-body"></div></dialog>
</body></html>
''')
w('app/static/style.css','''
:root{font-family:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#23362f;background:#f6f7f3;font-synthesis:none}*{box-sizing:border-box}body{margin:0}header{height:88px;border-bottom:1px solid #dce2d9;display:flex;align-items:center;justify-content:space-between;padding:0 5vw;background:#fbfcf8}.brand{color:#244d3d;text-decoration:none;font-weight:700;display:flex;align-items:center;gap:12px;font-size:23px}.brand span{font-size:17px}.local,.eyebrow{font-size:10px;letter-spacing:1.7px;font-weight:700;color:#738078}.local{border:1px solid #d8e0d6;padding:8px 11px;border-radius:4px}main{max-width:1320px;margin:auto;padding:60px 5vw 20px}.heading{display:flex;justify-content:space-between;gap:30px;margin-bottom:48px;align-items:center}h1{font-size:clamp(32px,4vw,48px);line-height:1.15;letter-spacing:-2px;font-weight:550;margin:16px 0}h1 span{color:#5d9472}.intro{color:#788078;line-height:1.7;max-width:620px;font-size:14px}.metric{min-width:145px;border-left:1px solid #d8ded3;padding-left:35px;display:flex;flex-direction:column;gap:7px}.metric strong{font-size:46px;font-weight:500;letter-spacing:-2px}.metric span{font-size:12px;color:#748075}.workspace{display:grid;grid-template-columns:220px minmax(0,1fr);gap:40px}aside>.eyebrow{margin:0 0 19px}nav{display:flex;flex-direction:column;gap:7px}button,input{font:inherit}button{cursor:pointer}nav button{border:0;background:transparent;display:flex;justify-content:space-between;text-align:left;padding:13px 12px;border-radius:6px;color:#647268;font-size:13px;gap:12px}nav button.active{background:#e4eddf;color:#2f563b;font-weight:650}nav button:hover{background:#eaf0e6}.badge{font-size:11px;font-variant-numeric:tabular-nums;opacity:.7}.note{margin-top:42px;border-top:1px solid #dbe2d5;padding:25px 8px;font-size:11px;color:#657564;line-height:1.7}.note strong{font-size:12px;color:#50654f}.note p{margin-top:8px}.dot{display:inline-block;width:6px;height:6px;background:#7e9f70;border-radius:50%;margin-right:8px}form{display:flex;gap:10px}input{min-width:0;width:100%;background:#fff;border:1px solid #dbe0d6;border-radius:6px;padding:14px 16px;color:#263e32;font-size:13px}form button{background:#294f3e;border:0;border-radius:6px;color:#fff;padding:12px 20px;font-size:12px;white-space:nowrap}form button span{margin-left:15px}.feed-label{display:flex;justify-content:space-between;gap:15px;margin:25px 0 14px;color:#7e887f;font-size:10px;letter-spacing:1px}.feed-label span:first-child{letter-spacing:0;font-size:12px;color:#546550}.card{background:#fff;border:1px solid #e0e5db;padding:22px 25px;margin-bottom:12px;border-radius:8px;transition:border-color .15s,transform .15s}.card:hover{border-color:#a8bda0;transform:translateY(-1px)}.card-meta{display:flex;gap:10px;align-items:center;font-size:11px;color:#899183}.source-tag{font-size:10px;font-weight:700;letter-spacing:.4px;color:#5c7850;background:#edf2e8;padding:5px 8px;border-radius:3px}.card-title{background:none;border:0;padding:0;color:#263f32;text-align:left;font-size:18px;line-height:1.45;font-weight:600;margin:12px 0 8px;display:block;width:100%}.excerpt{font-size:12px;line-height:1.7;color:#7a8377;margin:0 0 15px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.card-bottom{display:flex;justify-content:space-between;gap:10px;color:#939b8b;font-size:10px}.card-bottom a{color:#577348;text-decoration:none}.pagination{display:flex;justify-content:space-between;align-items:center;margin:25px 0;font-size:12px;color:#78816f}.pagination button,#refresh{border:0;background:none;color:#5d7452;padding:8px}.pagination button:disabled{opacity:.35;cursor:default}footer{display:flex;justify-content:space-between;border-top:1px solid #dce2d7;padding-top:20px;margin-top:32px;color:#8a9382;font-size:11px;align-items:center}#status:not(:empty){padding:40px 20px;text-align:center;border:1px dashed #cdd8c5;border-radius:8px;color:#6c7c62;font-size:14px}dialog{border:1px solid #d7dfd0;border-radius:12px;width:min(780px,calc(100% - 32px));max-height:90vh;padding:30px;color:#263c30;background:#fcfdf9}dialog::backdrop{background:#172c23a6;backdrop-filter:blur(3px)}.dialog-top{display:flex;justify-content:space-between;align-items:center}.dialog-top button{border:0;background:#edf1e7;color:#5c6e51;border-radius:50%;width:32px;height:32px}dialog h2{font-size:27px;line-height:1.3;letter-spacing:-.7px;margin:24px 0 16px}dialog .byline{font-size:12px;color:#788371;line-height:1.8}dialog .body{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.85;font-size:15px;border-top:1px solid #dce4d5;padding-top:24px;margin-top:24px}dialog .original{display:inline-block;color:white;background:#2b523e;border-radius:5px;padding:12px 17px;text-decoration:none;margin-top:10px;font-size:12px}.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}:focus-visible{outline:3px solid #88a66b;outline-offset:3px}@media(max-width:760px){header{height:70px}.local{display:none}main{padding-top:35px}.heading{margin-bottom:25px}.metric{display:none}.workspace{grid-template-columns:1fr;gap:22px}nav{flex-direction:row;flex-wrap:wrap;gap:5px}nav button{padding:10px}.note{display:none}.feed-label span:last-child{display:none}.card{padding:18px}.card-title{font-size:17px}footer{gap:10px}.heading .intro{font-size:13px}h1{letter-spacing:-1.3px}}
''')
w('app/static/inbox.js','''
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
  history.replaceState(null,'',`/?${params}`);
  try {
    const [sources, data] = await Promise.all([api('/api/sources'),api(`/api/items?${params}`)]);
    if(current !== requestNumber) return;
    const total = sources.reduce((sum,s)=>sum+s.count,0); $('count').textContent=total;
    $('sources').replaceChildren();
    for(const s of [{id:'',name:'All sources',count:total}, ...sources]) {
      const b=node('button', s.id===source?'active':''); b.type='button'; b.setAttribute('aria-pressed',String(s.id===source));
      b.append(node('span','',s.name),node('span','badge',String(s.count))); b.onclick=()=>selectSource(s.id); $('sources').append(b);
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
    const discussion=item.metadata.discussion_url; if(discussion) $('detail-body').append(link(discussion,'original','View discussion ↗'));
  } catch(error) { if(current===detailNumber){ const h=node('h2','',error.message);h.id='detail-title';$('detail-body').replaceChildren(h); } }
}
$('search').onsubmit=event=>{event.preventDefault();page=1;load();};
$('prev').onclick=()=>{page--;load();}; $('next').onclick=()=>{page++;load();}; $('refresh').onclick=()=>load();
$('close').onclick=()=>{$('detail').close();detailNumber++;};
$('detail').addEventListener('cancel',()=>{detailNumber++;});
load();
''')
f=p/'app/main.py';s=f.read_text().replace('from contextlib import asynccontextmanager','from contextlib import asynccontextmanager\nfrom pathlib import Path').replace('from fastapi import FastAPI','from fastapi import FastAPI\nfrom fastapi.responses import FileResponse\nfrom fastapi.staticfiles import StaticFiles').replace('from app.api.health import router','from app.api.health import router\nfrom app.api.inbox import router as inbox_router').replace('    return application','''    application.include_router(inbox_router)
    static = Path(__file__).parent / "static"
    application.mount("/static", StaticFiles(directory=static), name="static")

    @application.get("/", include_in_schema=False)
    def inbox():
        return FileResponse(static / "index.html")

    return application''');f.write_text(s)
