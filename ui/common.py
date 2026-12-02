"""Shared UI helpers: API client, colours, sidebar controls, honesty banner, backend console."""
import os, time, html
import json
import requests, streamlit as st, plotly.graph_objects as go
import streamlit.components.v1 as components

API = os.getenv("DS_API", "http://127.0.0.1:8000")
GREEN, RED, AMBER, BLUE, GREY = "#2e9e5b", "#d64545", "#d9962b", "#3b78d8", "#8a8f98"
OUT_COL = dict(approve=GREEN, review=AMBER, block=RED, investigate=AMBER)
OUT_ICON = dict(approve="✔ Approve", review="👤 Review", block="🛡 Block", investigate="🔍 Investigate")
URGENCY_SLA = {"Low": "within 48 h", "Medium": "within 24 h", "Moderate": "within 24 h", "High": "within 4 h", "Critical": "within 1 h"}  # application rule, not Laya


def call(method, path, **kw):
    t0 = time.perf_counter()
    try:
        r = requests.request(method, API + path, timeout=120, **kw); r.raise_for_status()
    except Exception as e:
        st.error(f"Backend not reachable at {API} ({e}). Start it with `./run.sh` or `uvicorn app.main:app`.")
        st.stop()
    st.session_state["last_rtt_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return r.json()


@st.cache_data(ttl=300, show_spinner=False)
def get(path, **params): return call("GET", path, params=params)
def post(path, body): return call("POST", path, json=body)


def th_dict():
    s = st.session_state
    return dict(approve_below=s.get("approve_below", 0.30), block_above=s.get("block_above", 0.80), min_conf=s.get("min_conf", 0.25),
                flag_line=s.get("flag_line", 0.50), confident_at=s.get("confident_at", 0.40))


def setup(title, icon, what):
    st.set_page_config(page_title=f"{title} · Decision Stream", page_icon=icon, layout="wide")
    st.markdown(PAGE_CSS, unsafe_allow_html=True)
    h = call("GET", "/health")
    st.title(f"{icon} {title}")
    st.caption(what)
    return h


def console(h=None):
    """Backend console: what the backend is doing right now."""
    h = h or call("GET", "/console/stats")
    st.markdown("### Backend console")
    c1, c2 = st.columns(2)
    c1.metric("Model calls", h["model_calls"]); c2.metric("Cache hits", h["cache_hits"])
    c1.metric("p50 ms", h["p50_ms"] if h["p50_ms"] is not None else "-"); c2.metric("p95 ms", h["p95_ms"] if h["p95_ms"] is not None else "-")
    st.caption(f"Adapter: **{h['adapter']}** · latency is {h['latency_is']} · est. compute ${h['est_compute_cost_usd']:.5f} · errors {h['errors']}")
    rtt = st.session_state.get("last_rtt_ms")
    if rtt is not None: st.caption(f"Last API round trip: {rtt} ms (browser app to backend and back)")
    with st.expander("Call log and last request"):
        calls = call("GET", "/console/calls", params=dict(n=12))
        if calls:
            st.dataframe([dict(tag=c["tag"], questions=c["nq"], ms=c["ms"], cache="hit" if c["hit"] else "call") for c in calls], hide_index=True, use_container_width=True)
            last = call("GET", "/console/calls", params=dict(n=1, detail=True))[0]
            st.caption("Exact request sent to the model, and what came back:")
            st.json({"request": last["request"], "answers": last["answers"]}, expanded=False)
        else:
            st.caption("No calls yet.")


def prob_bars(answer, title=None, colors=None, height=190):
    opts = list(answer["probabilities"]); vals = [answer["probabilities"][o] for o in opts]
    best = answer["choice"]
    col = [(colors or {}).get(o, BLUE) if o == best else GREY for o in opts]
    fig = go.Figure(go.Bar(x=vals, y=opts, orientation="h", marker_color=col, text=[f"{v:.0%}" for v in vals], textposition="outside", cliponaxis=False))
    fig.update_layout(height=height, margin=dict(l=0, r=30, t=26 if title else 4, b=0), title=dict(text=title, font=dict(size=13)) if title else None,
                      xaxis=dict(range=[0, 1.15], visible=False), yaxis=dict(autorange="reversed"), showlegend=False)
    return fig


def tile(col, label, value, help=None): col.metric(label, value, help=help)
def chip(outcome): return f":{ {'approve':'green','review':'orange','block':'red','investigate':'orange'}[outcome] }[{OUT_ICON[outcome]}]"



# ---------------------------------------------------------------------------------------------
# Visual language shared with decision-stream-simulator.html (control-room look).
# Blue = Laya, green / amber / red = outcomes only, grey = neutral.
# ---------------------------------------------------------------------------------------------
TOKENS_CSS = """
:root{--bg:#eef1f5;--panel:#ffffff;--canvas:#fafbfd;--ink:#13202f;--mute:#566579;--line:#d5dce5;
 --jev:#2563eb;--on-jev:#ffffff;--good:#15803d;--warn:#b45309;--crit:#c62828;
 --font:'IBM Plex Sans',system-ui,-apple-system,'Segoe UI',sans-serif;--mono:'IBM Plex Mono',ui-monospace,Menlo,monospace}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#0b1119;--panel:#131b27;--canvas:#0e1621;--ink:#e6edf6;--mute:#93a2b5;--line:#243245;
 --jev:#6ea4ff;--on-jev:#0b1220;--good:#4ade80;--warn:#fbbf24;--crit:#f87171;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#0b1119;--panel:#131b27;--canvas:#0e1621;--ink:#e6edf6;--mute:#93a2b5;--line:#243245;
 --jev:#6ea4ff;--on-jev:#0b1220;--good:#4ade80;--warn:#fbbf24;--crit:#f87171;color-scheme:dark}
"""

COMPONENT_BASE_CSS = """
*{box-sizing:border-box}
html,body{margin:0;background:transparent;color:var(--ink);font:13.5px/1.4 var(--font)}
.btn{font:inherit;color:var(--ink);background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:5px 12px;cursor:pointer;line-height:1.2}
.btn:hover{border-color:var(--mute)}.btn.pri{background:var(--jev);border-color:var(--jev);color:var(--on-jev)}
.btn:disabled{opacity:.4;cursor:default}.btn:focus-visible{outline:2px solid var(--jev);outline-offset:2px}
select.btn{padding:5px 6px}
.clk{font:500 12px var(--mono);color:var(--mute)}
.sp{flex:1 1 10px}
"""

PAGE_CSS = """<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@500&family=IBM+Plex+Sans:wght@400;500;600&display=swap');
.stApp, .stApp p, .stApp label, .stApp li, .stApp h1, .stApp h2, .stApp h3, .stApp h4, [data-testid="stCaptionContainer"]{font-family:'IBM Plex Sans',system-ui,sans-serif}
.stApp h1{font-weight:600;letter-spacing:-.01em;font-size:1.7rem}
.stApp h2, .stApp h3{font-weight:600;letter-spacing:-.005em}
[data-testid="stMetric"]{border:1px solid rgba(128,140,160,.30);border-radius:10px;padding:8px 12px;background:rgba(128,140,160,.05)}
[data-testid="stMetricValue"]{font-family:'IBM Plex Mono',ui-monospace,monospace;font-weight:500;font-variant-numeric:tabular-nums}
[data-testid="stMetricLabel"] p{font-size:.78rem;opacity:.8}
[data-testid="stPlotlyChart"], [data-testid="stDataFrame"]{border:1px solid rgba(128,140,160,.30);border-radius:10px;padding:4px;overflow:hidden}
[data-testid="stExpander"] details{border-radius:10px;border-color:rgba(128,140,160,.30)}
.stButton>button{border-radius:8px}
</style>"""


def _theme():
    """'light' / 'dark' when Streamlit can tell us, else None (the component then follows the OS)."""
    try:
        t = st.context.theme.type
        return t if t in ("light", "dark") else None
    except Exception:
        return None


def _page(body_html, css, js="", theme=None):
    attr = f' data-theme="{theme}"' if theme else ""
    return (f'<!doctype html><html{attr}><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@500&family=IBM+Plex+Sans:wght@400;500;600&display=swap">'
            f'<style>{TOKENS_CSS}{COMPONENT_BASE_CSS}{css}</style></head><body>{body_html}<script>{js}</script></body></html>')


def _json(obj):
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


# ---------------------------------------------------------------------------------------------
# Pipeline flow: cards joined by connector lines, a packet travels along each one.
# Same call signatures as before: flow(steps) shows it finished, play_flow(steps) animates it.
# step = {title, value, detail?, tone?: approve|review|block, icon?: db|bolt|check|person|shield|funnel|bubble, flipped?: bool}
# ---------------------------------------------------------------------------------------------
def _icon_for(step, i):
    if step.get("icon"):
        return step["icon"]
    tone = step.get("tone")
    if tone == "approve": return "check"
    if tone in ("review", "investigate"): return "person"
    if tone == "block": return "shield"
    t = str(step.get("title", "")).lower()
    if any(w in t for w in ("laya", "model", "ask")): return "bolt"
    if i == 0: return "db"
    if any(w in t for w in ("review", "team", "agent", "person")): return "person"
    return "bubble"


def flow_height(steps):
    n = max(1, len(steps)); cpl = max(10, int(max(150, (1040 - (n - 1) * 44) / n) / 7.4))
    lines = lambda s: max(1, -(-len(str(s or "")) // cpl))
    body = max(lines(s.get("value")) * 20 + (lines(s.get("detail")) * 16 if s.get("detail") else 0) for s in steps)
    return int(min(540, 52 + 84 + body + 30))


_FLOW_CSS = """
body{padding:2px 2px 4px}
.bar{display:flex;gap:8px;align-items:center;margin:0 0 8px;flex-wrap:wrap}
.stage{position:relative;border:1px solid var(--line);border-radius:10px;background-color:var(--canvas);padding:16px 14px;
 background-image:radial-gradient(var(--line) 1.1px,transparent 1.3px);background-size:24px 24px;background-position:12px 12px}
.row{position:relative;display:grid;gap:44px;z-index:1}
.card{--a:var(--mute);position:relative;border:1.5px solid var(--line);border-radius:10px;padding:12px;min-width:0;overflow-wrap:anywhere;
 background:color-mix(in srgb,var(--a) 7%,var(--panel));transition:opacity .3s,border-color .3s,box-shadow .3s}
.card[data-s=off]{opacity:.38}
.card[data-s=done]{border-color:color-mix(in srgb,var(--a) 55%,var(--line))}
.card[data-s=on]{border-color:var(--a);box-shadow:0 0 0 3px color-mix(in srgb,var(--a) 20%,transparent)}
.hd{display:flex;align-items:center;gap:7px;margin-bottom:6px}
.ic{width:20px;height:20px;flex:none;color:var(--a);fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.ic.f{fill:currentColor;stroke:none}
.lab{font-size:10.5px;letter-spacing:.07em;color:var(--mute);text-transform:uppercase;font-weight:600}
.nw{margin-left:auto;font:500 10px var(--mono);color:var(--a);opacity:0}.card[data-s=on] .nw{opacity:1}
.ti{font-weight:600;font-size:13px;margin-bottom:4px}
.va{font-size:13.5px}
.va.t{display:inline-block;font-weight:600;font-size:12px;letter-spacing:.05em;text-transform:uppercase;color:var(--a);border:1.5px solid var(--a);border-radius:99px;padding:1px 10px}
.de{color:var(--mute);font-size:11.5px;margin-top:6px}
svg#lk{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:0;overflow:visible}
.pk{position:absolute;left:0;top:0;width:22px;height:15px;border-radius:3.5px;border:1.6px solid var(--pc,var(--mute));background:var(--panel);
 opacity:0;z-index:2;pointer-events:none;box-shadow:0 0 0 5px color-mix(in srgb,var(--pc,var(--mute)) 20%,transparent)}
.pk::before,.pk::after{content:"";position:absolute;left:4px;height:1.4px;background:var(--pc,var(--mute))}
.pk::before{top:3.5px;width:12px}.pk::after{top:8px;width:8px}
@media (max-width:640px){.row{grid-template-columns:minmax(0,1fr)!important;gap:34px}}
"""

_FLOW_JS = r"""
const S=__STEPS__,DELAY=__DELAY__,AUTO=__AUTO__,n=S.length,NS='http://www.w3.org/2000/svg';
const REDUCE=matchMedia('(prefers-reduced-motion: reduce)').matches;
const IC={check:'M5 12.5l4.5 4.5L19 7.5',shield:'M12 3l7 2.5v6c0 4.5-3 7.8-7 9.5-4-1.7-7-5-7-9.5v-6z M9 9.5l6 6M15 9.5l-6 6',
 person:'M10 4.8a3.2 3.2 0 1 0 0 6.4a3.2 3.2 0 1 0 0-6.4z M3.5 20c.8-4 3.2-6 6.5-6s5.7 2 6.5 6 M17 12.5a3 3 0 1 0 0 6a3 3 0 1 0 0-6z M19.2 18.7l2.3 2.3',
 bolt:'M13 2L5 13.5h5.5L9.5 22 19 9.5h-5.8z',db:'M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3z M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6 M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3',
 funnel:'M3 4h18l-7 8.5V20l-4-2v-5.5z',bubble:'M4 5h16v11h-9l-4 4v-4H4z'};
const TONE={approve:'--good',review:'--warn',investigate:'--warn',block:'--crit'};
const $=id=>document.getElementById(id),row=$('row'),stage=$('stage'),lk=$('lk'),pk=$('pk'),clk=$('clk'),go=$('go'),pv=$('pv'),nx=$('nx');
const accent=s=>s.tone?'var('+TONE[s.tone]+')':(s.icon==='bolt'?'var(--jev)':'var(--mute)');
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
row.style.gridTemplateColumns='repeat('+n+',minmax(0,1fr))';
const cards=S.map((s,i)=>{const c=document.createElement('div');c.className='card';c.style.setProperty('--a',accent(s));
 const hd=document.createElement('div');hd.className='hd';
 const sv=document.createElementNS(NS,'svg');sv.setAttribute('viewBox','0 0 24 24');sv.setAttribute('class','ic'+(s.icon==='bolt'?' f':''));
 const p=document.createElementNS(NS,'path');p.setAttribute('d',IC[s.icon]||IC.bubble);sv.appendChild(p);hd.appendChild(sv);
 const lb=document.createElement('span');lb.className='lab';lb.textContent='Step '+(i+1);hd.appendChild(lb);
 const nw=document.createElement('span');nw.className='nw';nw.textContent='NOW';hd.appendChild(nw);c.appendChild(hd);
 const ti=document.createElement('div');ti.className='ti';ti.textContent=s.title;c.appendChild(ti);
 const va=document.createElement('div');va.className='va'+(s.tone?' t':'');va.textContent=s.value;c.appendChild(va);
 if(s.detail){const de=document.createElement('div');de.className='de';de.textContent=s.detail;c.appendChild(de)}
 row.appendChild(c);return c});
let cur=-1,run=0;
function pcol(i){const a=accent(S[i]);if(a!=='var(--mute)')return a;for(let j=0;j<i;j++)if(S[j].icon==='bolt')return 'var(--jev)';return 'var(--mute)'}
function pts(i){const sr=stage.getBoundingClientRect(),a=cards[i].getBoundingClientRect(),b=cards[i+1].getBoundingClientRect();
 if(Math.abs(a.top-b.top)<8)return[{x:a.right-sr.left+3,y:a.top+a.height/2-sr.top},{x:b.left-sr.left-3,y:b.top+b.height/2-sr.top}];
 return[{x:a.left+a.width/2-sr.left,y:a.bottom-sr.top+3},{x:b.left+b.width/2-sr.left,y:b.top-sr.top-3}]}
function el(t,at){const e=document.createElementNS(NS,t);for(const k in at)e.setAttribute(k,at[k]);return e}
function drawLinks(){lk.innerHTML='';for(let i=0;i<n-1;i++){const[p,q]=pts(i),done=cur>=i+1,fl=S[i+1].flipped&&done,col=done?accent(S[i+1]):'var(--line)';
 const ln=el('line',{x1:p.x,y1:p.y,x2:q.x,y2:q.y,'stroke-width':fl?3:1.8,'stroke-linecap':'round'});ln.style.stroke=col;if(!done)ln.setAttribute('stroke-dasharray','5 5');lk.appendChild(ln);
 const ang=Math.atan2(q.y-p.y,q.x-p.x),ux=Math.cos(ang),uy=Math.sin(ang),bx=q.x-ux*9,by=q.y-uy*9;
 const ar=el('polygon',{points:q.x+','+q.y+' '+(bx-uy*4.5)+','+(by+ux*4.5)+' '+(bx+uy*4.5)+','+(by-ux*4.5)});ar.style.fill=col;lk.appendChild(ar);
 if(fl){const t=el('text',{x:(p.x+q.x)/2,y:(p.y+q.y)/2-10,'text-anchor':'middle','font-size':'10.5','font-weight':'700'});t.style.fill=col;t.textContent='flips';lk.appendChild(t)}}}
function setState(k){cur=k;cards.forEach((c,j)=>c.dataset.s=k>=n?'done':(j<k?'done':(j===k?'on':'off')));
 clk.textContent=k<0?'Step 0 of '+n:(k>=n?'All '+n+' steps shown':'Step '+(k+1)+' of '+n);
 drawLinks()}
function travel(i,id){return new Promise(res=>{if(REDUCE){res();return}const[p,q]=pts(i),dur=Math.max(350,DELAY*.5),t0=performance.now();
 pk.style.setProperty('--pc',pcol(i+1));pk.style.opacity=1;
 (function f(now){if(id!==run){pk.style.opacity=0;res();return}const u=Math.min(1,(now-t0)/dur),e=u*u*(3-2*u);
  pk.style.transform='translate('+(p.x+(q.x-p.x)*e-11)+'px,'+(p.y+(q.y-p.y)*e-7.5)+'px)';
  if(u<1)requestAnimationFrame(f);else{pk.style.opacity=0;res()}})(t0)})}
async function play(){const id=++run;go.textContent='↻ Replay';setState(-1);await sleep(300);
 for(let i=0;i<n;i++){if(id!==run)return;if(i>0){await travel(i-1,id);if(id!==run)return}setState(i);if(i<n-1)await sleep(DELAY*.5)}
 if(id===run)setState(n)}
go.onclick=play;
pv.onclick=()=>{run++;pk.style.opacity=0;setState(Math.max(0,(cur>=n?n:cur)-1))};
nx.onclick=()=>{run++;pk.style.opacity=0;if(cur<n-1)setState(cur+1);else setState(n)};
new ResizeObserver(drawLinks).observe(stage);addEventListener('resize',drawLinks);
if(document.fonts&&document.fonts.ready)document.fonts.ready.then(drawLinks);
setState(AUTO?-1:n);if(AUTO){go.textContent='↻ Replay';setTimeout(play,150)}
"""

_FLOW_BODY = """<div class="bar"><button class="btn pri" id="go">▶ Play</button><button class="btn" id="pv" aria-label="Previous step">‹ Prev</button><button class="btn" id="nx" aria-label="Next step">Next ›</button>
<span class="sp"></span><span class="clk" id="clk"></span></div>
<div class="stage" id="stage"><svg id="lk" aria-hidden="true"></svg><div class="row" id="row" role="list"></div><div class="pk" id="pk"></div></div>"""


def flow_html(steps, autoplay=False, delay=1.0, theme=None):
    steps = [dict(s, icon=_icon_for(s, i), flipped=bool(s.get("flipped"))) for i, s in enumerate(steps)]
    clean = [{k: (str(v) if k in ("title", "value", "detail") and v is not None else v) for k, v in s.items() if k in
              ("title", "value", "detail", "tone", "icon", "flipped")} for s in steps]
    js = (_FLOW_JS.replace("__STEPS__", _json(clean)).replace("__DELAY__", str(int(delay * 1000))).replace("__AUTO__", "true" if autoplay else "false"))
    return _page(_FLOW_BODY, _FLOW_CSS, js, theme)


def flow(steps, active=None):
    """Finished pipeline (all steps shown). Has its own ▶ Play button to replay the journey."""
    components.html(flow_html(steps, autoplay=False, theme=_theme()), height=flow_height(steps))


def play_flow(steps, delay=1.0):
    """Animated pipeline: a packet travels card to card. Runs in the browser, so the page does not block."""
    components.html(flow_html(steps, autoplay=True, delay=delay, theme=_theme()), height=flow_height(steps))


# ---------------------------------------------------------------------------------------------
# Architecture diagram (replaces the graphviz chart on the Overview page)
# ---------------------------------------------------------------------------------------------
_ARCH_SVG = """
<svg viewBox="0 0 960 270" style="width:100%;display:block" role="img" aria-label="Architecture: event source to FastAPI backend to Laya to application policy, which routes to Approve, Review or Block. The backend also feeds the Streamlit UI.">
<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 1L10 5L0 9z" style="fill:context-stroke"/></marker></defs>
<style>
.nd{fill:var(--panel);stroke:var(--line);stroke-width:1.5}.t1{font:600 13px var(--font);fill:var(--ink)}.t2{font:400 11px var(--font);fill:var(--mute)}
.lk{fill:none;stroke:var(--mute);stroke-width:1.8;stroke-dasharray:5 5;animation:fl 1.2s linear infinite}
@keyframes fl{to{stroke-dashoffset:-20}}@media (prefers-reduced-motion:reduce){.lk{animation:none}}
.ic{fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
</style>
<rect class="nd" x="10" y="75" width="140" height="90" rx="10"/><text class="t1" x="80" y="135" text-anchor="middle">Event source</text><text class="t2" x="80" y="152" text-anchor="middle">transactions, tickets</text>
<g class="ic" style="stroke:var(--mute)"><path transform="translate(67 84) scale(1.1)" d="M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3z M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6 M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/></g>
<rect class="nd" x="195" y="75" width="175" height="90" rx="10"/><text class="t1" x="282" y="125" text-anchor="middle">FastAPI backend</text><text class="t2" x="282" y="143" text-anchor="middle">features · policy · cache</text>
<circle cx="480" cy="120" r="44" style="fill:color-mix(in srgb,var(--jev) 12%,transparent);stroke:var(--jev);stroke-width:2"/>
<path transform="translate(458 98) scale(1.8)" d="M13 2L5 13.5h5.5L9.5 22 19 9.5h-5.8z" style="fill:var(--jev)"/>
<text class="t1" x="480" y="188" text-anchor="middle">Laya decision model</text><text class="t2" x="480" y="205" text-anchor="middle">choice · score · noul</text>
<rect class="nd" x="585" y="75" width="150" height="90" rx="10"/><text class="t1" x="660" y="118" text-anchor="middle">Application policy</text><text class="t2" x="660" y="136" text-anchor="middle">thresholds</text><text class="t2" x="660" y="151" text-anchor="middle">minimum confidence</text>
<g><rect x="810" y="14" width="140" height="52" rx="9" style="fill:color-mix(in srgb,var(--good) 10%,transparent);stroke:var(--good);stroke-width:1.5"/><path transform="translate(822 28) scale(1)" d="M5 12.5l4.5 4.5L19 7.5" class="ic" style="stroke:var(--good)"/><text class="t1" x="852" y="45" >Approve</text></g>
<g><rect x="810" y="94" width="140" height="52" rx="9" style="fill:color-mix(in srgb,var(--warn) 10%,transparent);stroke:var(--warn);stroke-width:1.5"/><path transform="translate(822 108)" d="M10 4.8a3.2 3.2 0 1 0 0 6.4a3.2 3.2 0 1 0 0-6.4z M3.5 20c.8-4 3.2-6 6.5-6s5.7 2 6.5 6" class="ic" style="stroke:var(--warn)"/><text class="t1" x="852" y="125">Review</text></g>
<g><rect x="810" y="174" width="140" height="52" rx="9" style="fill:color-mix(in srgb,var(--crit) 10%,transparent);stroke:var(--crit);stroke-width:1.5"/><path transform="translate(822 188)" d="M12 3l7 2.5v6c0 4.5-3 7.8-7 9.5-4-1.7-7-5-7-9.5v-6z M9 9.5l6 6M15 9.5l-6 6" class="ic" style="stroke:var(--crit)"/><text class="t1" x="852" y="205">Block</text></g>
<rect class="nd" x="195" y="198" width="175" height="56" rx="10"/><text class="t1" x="282" y="223" text-anchor="middle">Streamlit UI</text><text class="t2" x="282" y="240" text-anchor="middle">5 sections + console</text>
<path class="lk" d="M150 120H193" marker-end="url(#ah)"/><path class="lk" d="M370 120H431" marker-end="url(#ah)"/><path class="lk" d="M524 120H583" marker-end="url(#ah)"/>
<path class="lk" d="M735 120H772M772 40V200" /><path class="lk" d="M772 40H808" style="stroke:var(--good)" marker-end="url(#ah)"/><path class="lk" d="M772 120H808" style="stroke:var(--warn)" marker-end="url(#ah)"/><path class="lk" d="M772 200H808" style="stroke:var(--crit)" marker-end="url(#ah)"/>
<path class="lk" d="M282 165V196" style="stroke-dasharray:3 4;animation:none" marker-end="url(#ah)"/>
</svg>"""


def arch_diagram(height=290):
    components.html(_page(f'<div style="border:1px solid var(--line);border-radius:10px;background:var(--canvas);padding:8px">{_ARCH_SVG}</div>', "body{padding:2px}", "", _theme()), height=height)
