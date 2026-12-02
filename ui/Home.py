"""Decision Desk — Laya operations dashboard."""
from __future__ import annotations

import json
import io
import math
import os
import pathlib
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
import streamlit.components.v1 as components

ROOT = pathlib.Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
DATA = ROOT / "data" / "historical_payments.csv"
MODELS = ROOT / "models"
REGISTRY = MODELS / "registry.json"
sys.path.insert(0, str(ROOT))

st.set_page_config(page_title="Laya · Decision Desk", page_icon="◆", layout="wide")
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&display=swap');
.stApp,.stApp p,.stApp label,.stApp h1,.stApp h2,.stApp h3{font-family:'DM Sans',system-ui,sans-serif}
:root{--text-color:#18181b;--background-color:#f4f4f5;--secondary-background-color:#fff;--primary-color:#18181b;color-scheme:light}
html,body,[data-testid="stAppViewContainer"],[data-testid="stMain"]{background:#f4f4f5!important;color:#18181b!important}
.stApp{color:#18181b}
[data-testid="stMain"],[data-testid="stMain"] p,[data-testid="stMain"] label,[data-testid="stMain"] span,[data-testid="stMain"] h1,[data-testid="stMain"] h2,[data-testid="stMain"] h3,[data-testid="stMain"] [data-testid="stMarkdownContainer"] p,[data-testid="stMain"] [data-testid="stCaptionContainer"] p{color:#18181b!important}
.stTabs [data-baseweb="tab"]{color:#3f3f46!important}
.block-container{padding-top:1.6rem;max-width:1420px}
section[data-testid="stSidebar"]{background:#111318;border-right:1px solid #292c33} section[data-testid="stSidebar"] *{color:#f2f3f5!important}
section[data-testid="stSidebar"] button{color:#fff!important;background:#292d36!important}
section[data-testid="stSidebar"] [data-testid="stRadio"] label{padding:7px 9px;border-radius:8px}
section[data-testid="stSidebar"] [data-testid="stRadio"] label:hover{background:#242831}
section[data-testid="stSidebar"] [data-testid="stExpander"]{background:#191c23;border:1px solid #343943;border-radius:10px;overflow:hidden}
section[data-testid="stSidebar"] [data-testid="stExpander"] details>summary{background:#191c23!important;color:#f2f3f5!important}
section[data-testid="stSidebar"] [data-testid="stExpander"] details>summary p,section[data-testid="stSidebar"] [data-testid="stExpander"] details>summary span{color:#f2f3f5!important}
[data-testid="stMetric"]{background:#fff!important;border:1px solid #e0e3e8;border-radius:12px;padding:13px 16px;box-shadow:0 1px 2px #10182808}
[data-testid="stMetricLabel"], [data-testid="stMetricLabel"] p{color:#52525b!important}
[data-testid="stMetricValue"], [data-testid="stMetricValue"] div{color:#18181b!important;font-weight:650;letter-spacing:-.03em}
.eyebrow{font-size:.72rem;letter-spacing:.1em;text-transform:uppercase;font-weight:700;color:#667085}
.plain{background:#fff;border:1px solid #e0e3e8;border-radius:12px;padding:15px 17px;margin:.5rem 0 1rem;line-height:1.65}
.dark-callout{background:#20242c;color:#fff;border-radius:12px;padding:16px 19px;font-weight:550;margin:10px 0}
.muted{color:#667085} h1{letter-spacing:-.035em!important} h2,h3{letter-spacing:-.02em!important}
.status-ok,.status-off{border-radius:8px;padding:8px 10px;font-size:.84rem;font-weight:600;margin:.4rem 0}
.status-ok{background:#193627;color:#d4f5df}.status-off{background:#292d36;color:#e5e7eb}
.status-warm{background:#3b3217;color:#fff0bd;border-radius:8px;padding:8px 10px;font-size:.84rem;font-weight:600;margin:.4rem 0}
div[data-testid="stTabs"] button{font-weight:550}
div.stButton>button[kind="primary"]{background:#344054;border-color:#344054;color:#fff}
div.stButton>button{border-radius:8px;min-height:2.45rem}
[data-testid="stDownloadButton"] button{background:#fff!important;color:#18181b!important;border:1px solid #c8cdd5!important;opacity:1!important}
[data-testid="stDataFrame"],[data-testid="stPlotlyChart"]{border-radius:12px;overflow:hidden}
</style>""", unsafe_allow_html=True)

API_BASE = os.getenv("DS_API", "http://127.0.0.1:8000").rstrip("/")
FLOW_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="laya-flow")

@st.cache_data(ttl=8, show_spinner=False)
def check_api():
    try:
        response = requests.get(f"{API_BASE}/health", timeout=1.5)
        response.raise_for_status()
        return response.json()
    except requests.RequestException:
        return None

def api_post(path, body):
    response = requests.post(f"{API_BASE}{path}", json=body, timeout=120)
    response.raise_for_status()
    return response.json()

def api_get(path, *, params=None, timeout=8):
    response = requests.get(f"{API_BASE}{path}", params=params, timeout=timeout)
    response.raise_for_status()
    return response.json()

def safe_int(value, default=0):
    """Convert optional CSV values safely, including pandas NaN/NA values."""
    if value is None or pd.isna(value):
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default

def grievance_archive(packet, evidence_files):
    """Create a local download bundle; nothing is submitted to an external portal."""
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("grievance.json", json.dumps(packet, ensure_ascii=False, indent=2, default=str))
        for upload in evidence_files or []:
            safe_name = pathlib.Path(upload.name.replace("\\", "/")).name or "evidence.bin"
            archive.writestr(f"evidence/{safe_name}", upload.getvalue())
    return data.getvalue()

def set_open_ticket(widget_key):
    """Keep the ticket detail pane synchronized with its queue selector."""
    ticket_id=st.session_state.get(widget_key)
    if ticket_id:
        st.session_state["selected_ticket_id"]=str(ticket_id)

def light_table(*args, **kwargs):
    if args and isinstance(args[0],pd.DataFrame):
        args=(args[0].rename(columns={c:c.replace("jev_","laya_") for c in args[0].columns if c.startswith("jev_")}),*args[1:])
    return st.dataframe(*args, **kwargs)

@st.cache_data
def load_data():
    d = pd.read_csv(DATA, parse_dates=["date", "label_date"])
    d["reviewer_action"] = d["reviewer_action"].fillna("")
    if "customer_id" not in d:
        d["customer_id"] = [f"C-{(i % 500) + 1:04d}" for i in range(len(d))]
    return d

def registry_read():
    MODELS.mkdir(parents=True, exist_ok=True)
    if not REGISTRY.exists():
        payload = {"live_version":"v7", "previous_live":"v6", "versions":[
            {"version":"v7","date":"2026-11-29","status":"Live","training_start":"2026-10-16","training_end":"2026-11-22","fraud_found":73,"live_found":72,"genuine_held":4.8,"recommendation":"Go live"},
            {"version":"v6","date":"2026-11-28","status":"Retired","training_start":"2026-10-15","training_end":"2026-11-21","fraud_found":72,"live_found":75,"genuine_held":5.1,"recommendation":"Keep current"},
            {"version":"v5","date":"2026-11-27","status":"Retired","training_start":"2026-10-14","training_end":"2026-11-20","fraud_found":75,"live_found":75,"genuine_held":5.3,"recommendation":"Keep current"}]}
        REGISTRY.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return json.loads(REGISTRY.read_text(encoding="utf-8"))

def registry_write(r):
    REGISTRY.write_text(json.dumps(r, indent=2), encoding="utf-8")

def style_chart(fig, height=300):
    fig.update_layout(template="plotly_white",height=height, margin=dict(l=8,r=12,t=32,b=12), paper_bgcolor="rgba(0,0,0,0)",plot_bgcolor="rgba(0,0,0,0)",font=dict(color="#3f3f46",size=11),legend=dict(orientation="h",y=1.14,font=dict(color="#3f3f46")),title_font=dict(color="#18181b"),xaxis=dict(showgrid=False,tickfont=dict(color="#52525b"),title_font=dict(color="#3f3f46")),yaxis=dict(gridcolor="#e4e4e7",zeroline=False,tickfont=dict(color="#52525b"),title_font=dict(color="#3f3f46")))
    return fig

df = load_data()
api_status = check_api()
model_ready = bool(api_status and api_status.get("ready"))
with st.sidebar:
    st.markdown("## ◆ Laya")
    st.caption("Decision Desk")
    st.caption("Payments · 60-day history")
    if api_status and api_status.get("ready") and api_status.get("adapter")=="laya":
        st.markdown('<div class="status-ok">Laya model connected</div>',unsafe_allow_html=True)
        if api_status.get("cache_simulated"):
            st.caption("New live decisions use Laya. Historical dashboard scores still use the mock cache until it is rebuilt.")
        else:
            st.caption("Payment and ticket decisions use Laya")
    elif api_status and api_status.get("simulated"):
        st.markdown('<div class="status-warm">Laya unavailable · offline fallback</div>',unsafe_allow_html=True)
        st.caption("Saved workflows and review actions remain available")
    elif api_status:
        st.markdown('<div class="status-warm">Decision API online · Laya is warming</div>',unsafe_allow_html=True)
        st.caption("The launcher loads the model before analysis")
    else:
        st.markdown('<div class="status-off">Decision API is offline</div>',unsafe_allow_html=True)
    if "flow_running" not in st.session_state: st.session_state["flow_running"]=False
    if st.button(("Ⅱ  Pause transaction flow" if st.session_state["flow_running"] else "▶  Play transaction flow"),type="primary",width="stretch",key="global_flow_toggle"):
        st.session_state["flow_running"]=not st.session_state["flow_running"]
        if st.session_state["flow_running"]:
            st.session_state.pop("flow_error",None);st.session_state["flow_failed"]=False
        st.rerun()
    with st.expander("Transaction flow settings"):
        st.selectbox("Traffic profile",["Typical day","Elevated review volume","Higher risk mix"],key="flow_scenario")
        st.select_slider("Payments per second",options=[3,10,20,28,40,50],value=10,key="flow_rate")
        st.caption("These settings apply to Play transaction flow and the Overview live view.")
        if st.button("Clear flow session",disabled=st.session_state["flow_running"],key="clear_simulation"):
            for key in ("flow_events","flow_blocks","flow_inference_queue","flow_batch_ids","flow_batch_context","flow_count","flow_error","flow_failed"):
                st.session_state.pop(key,None)
            st.rerun()
    section=st.radio("Workspace",["Overview","Payments","Ticket desk","Blocked","Reports and learning","Audit log"],label_visibility="collapsed",key="main_section")
    page={"Overview":"Home","Payments":"Payments","Ticket desk":"Ticket Routing","Blocked":"Blocked","Reports and learning":"Daily Learning","Audit log":"Audit Log"}[section]
    with st.expander("Automation rules"):
        st.caption("Payment decision settings")
        st.slider("Approve below risk",0.0,1.0,.30,.01,key="approve_line")
        st.slider("Review unusual payments above",0.0,1.0,.50,.01,key="flag_line")
        st.slider("Block above risk",0.0,1.0,.80,.01,key="block_line")
    with st.expander("Service details"):
        st.caption(f"API: {API_BASE}")
        st.caption(f"Payment sample: {len(df):,} rows · local CSV")
        if api_status:
            st.caption(f"Adapter: {api_status.get('adapter','starting')} · ready: {api_status.get('ready',False)}")

today = df.date.max().normalize()
latest = df[df.date.eq(today)]
prior = df[df.date.eq(today - pd.Timedelta(days=1))]
max_settled = today - pd.Timedelta(days=7)
settled = df[(df.date <= max_settled) & (df.label_date <= today) & df.final_label.notna()].copy()

def intro(title, subtitle):
    st.title(title)
    st.caption(subtitle)
    live_kpis()

@st.fragment(run_every="1s")
def live_kpis():
    events=st.session_state.setdefault("flow_events",[])
    future=st.session_state.get("flow_future")
    if future is not None and future.done():
        ids=st.session_state.pop("flow_batch_ids",[])
        batch_context=st.session_state.pop("flow_batch_context",{})
        st.session_state.pop("flow_future",None)
        try:
            scored=future.result()
            by_id={e["Transaction"]:e for e in events}
            for tid,result in zip(ids,scored):
                event=by_id.get(tid)
                if event is None:continue
                action=result.get("outcome","review").title()
                event.update({"Risk":round(float(result.get("p_risk") or 0),3),"Decision":action,
                              "Confidence":float(result.get("laya",{}).get("confidence",0)),
                              "Reviewer status":"Waiting" if action=="Review" else "Auto"})
                if action=="Block":
                    context=batch_context.get(tid,{})
                    st.session_state.setdefault("flow_blocks",[]).append({"id":tid,"customer":event["Customer"],"amount":event["Amount (₹)"],"at":pd.Timestamp.now().timestamp(),"reason":"Laya flagged unusual payment activity","status":"Blocked","attrs":context.get("attrs"),"summary":context.get("summary")})
        except (requests.RequestException,ValueError,KeyError):
            for event in events:
                if event["Transaction"] in ids:event.update({"Decision":"Failed","Reviewer status":"Failed"})
            st.session_state["flow_error"]="Laya could not score a transaction batch. The flow has paused; check the service status before restarting."
            st.session_state["flow_failed"]=True
            st.session_state["flow_running"]=False
    if st.session_state.get("flow_running"):
        rng=np.random.default_rng()
        profile=st.session_state.get("flow_scenario","Typical day")
        count=min(100,int(st.session_state.get("flow_rate",10)))
        queue=st.session_state.setdefault("flow_inference_queue",[])
        if len(queue)>=1000:
            st.session_state["flow_running"]=False
            st.session_state["flow_error"]="The Laya scoring queue reached 1,000 payments. Playback paused so the local model can catch up."
        else:
            count=min(count,1000-len(queue))
        start=st.session_state.get("flow_count",0)+1
        customer_nums=rng.integers(1,501,size=count)
        frauds=rng.random(count)<(.035 if profile=="Higher risk mix" else .013)
        attrs=[]
        for i in range(count):
            risk_boost=(profile=="Higher risk mix" and rng.random()<.35) or (profile=="Elevated review volume" and rng.random()<.28)
            attrs.append({"amount":int(rng.lognormal(7,1.05)*(3.2 if frauds[i] or risk_boost else 1)),
                          "hour":int(rng.integers(0,24) if frauds[i] else rng.integers(7,23)),
                          "new_payee":int(frauds[i] or rng.random()<.12),
                          "geo_mismatch":int((frauds[i] and rng.random()<.55) or rng.random()<.025),"is_credit":0})
        for i,a in enumerate(attrs):
            n=start+i;customer=f"C-{customer_nums[i]:04d}"
            events.append({"Transaction":"TX-%06d"%n,"Type":"Payment","Amount (₹)":a["amount"],
                           "Risk":None,"Decision":"Scoring","Confidence":None,"Fraud label":bool(frauds[i]),
                           "Customer":customer,"Reviewer status":"Scoring"})
            queue.append({"id":"TX-%06d"%n,"attrs":a,"customer_id":customer,"fraud":bool(frauds[i])})
        st.session_state["flow_count"]=start+len(attrs)-1
    queue=st.session_state.setdefault("flow_inference_queue",[])
    if st.session_state.get("flow_future") is None and queue and not st.session_state.get("flow_failed"):
        batch=queue[:min(10,len(queue))]
        del queue[:len(batch)]
        items=[{"attrs":x["attrs"],"customer_id":x["customer_id"],
                "summary":f"Synthetic live payment of ₹{x['attrs']['amount']:,}",
                "th":{"approve_below":float(st.session_state.get("approve_line",.30)),
                      "block_above":float(st.session_state.get("block_line",.80)),"min_conf":.25}} for x in batch]
        st.session_state["flow_batch_ids"]=[x["id"] for x in batch]
        st.session_state["flow_batch_context"]={x["id"]:{"attrs":x["attrs"],"summary":f"Synthetic live payment of ₹{x['attrs']['amount']:,}"} for x in batch}
        st.session_state["flow_future"]=FLOW_EXECUTOR.submit(api_post,"/decide/payment/batch",{"items":items})
    del events[:-5000]
    total=len(events);pending=sum(e["Reviewer status"]=="Waiting" for e in events);blocked=sum(e["Decision"]=="Block" for e in events);automated=sum(e["Decision"] in ("Approve","Block") for e in events);scoring=sum(e["Decision"]=="Scoring" for e in events)
    if not total:
        total=len(latest);pending=int(latest.jev_action.eq("review").sum());blocked=int(latest.jev_action.eq("block").sum());automated=int(latest.jev_action.isin(["approve","block"]).sum())
    cols=st.columns(5)
    cols[0].metric("Transactions",f"{total:,}")
    cols[1].metric("Scoring with Laya",f"{scoring:,}")
    cols[2].metric("Handled automatically",f"{(automated/max(1,total-scoring)):.0%}")
    cols[3].metric("Waiting for a person",f"{pending:,}")
    cols[4].metric("Blocked",f"{blocked:,}")
    if st.session_state.get("flow_running"):
        st.caption(f"Flow running · {st.session_state.get('flow_rate',10)} payments per second")
    if st.session_state.get("flow_error"):
        st.warning(st.session_state["flow_error"])
    if events:
        with st.expander("Latest transactions",expanded=False):
            light_table(pd.DataFrame(events[-8:][::-1]),hide_index=True,width="stretch")

@st.fragment(run_every="1s")
def payment_flow_view():
    """Render the Overview diagram from the same events as Play transaction flow."""
    events=st.session_state.get("flow_events",[])
    payload=json.dumps(events[-200:],ensure_ascii=False,default=str).replace("</","<\\/")
    template=(ASSETS/"payment_flow.html").read_text(encoding="utf-8")
    flow_html=template.replace("__FLOW_EVENTS__",payload).replace("__FLOW_RUNNING__",str(bool(st.session_state.get("flow_running"))).lower())
    components.html(flow_html,height=610,scrolling=False)

def daily_learning():
    intro("Daily learning", "Laya improves from settled outcomes and your team's decisions. Nothing goes live without approval.")
    tabs=st.tabs(["Yesterday vs today","Versions","Team feedback","Data"])
    with tabs[0]:
        r=registry_read(); st.markdown(f'<div class="plain"><b>Running version {r["live_version"]}</b> · trained on settled payments · numbers refresh every morning</div>',unsafe_allow_html=True)
        def summary(x):
            n=len(x); held=x.jev_action.isin(["review","investigate"]).sum(); approved=(x.reviewer_action=="approve").sum()
            return n,int(held), (100*approved/held if held else 0), x.loc[x.jev_action.isin(["review","investigate"]),"amount"].sum()
        n,h,pct,val=summary(latest); pn,ph,ppct,pval=summary(prior)
        cols=st.columns(4)
        for c,label,value,delta in zip(cols,["Payments","Held for a person","Held, then approved by people","Value held (₹)"],[f"{n:,}",f"{h:,}",f"{pct:.0f}%",f"₹{val/100000:.1f} lakh"],[f"{n-pn:+,} vs yesterday",f"{h-ph:+,} vs yesterday",f"{pct-ppct:+.0f} pts vs yesterday",f"₹{(val-pval)/100000:+.1f} lakh"]): c.metric(label,value,delta)
        st.markdown(f'<div class="plain"><b>In plain words:</b> your team looked at {h:,} payments today. People approved {pct:.0f}% of the ones Laya held. Fraud takes days to confirm, so the most recent days can look better than they are.</div>',unsafe_allow_html=True)
        dates=sorted(df.date.unique())[-14:]; rows=[]
        for day in dates:
            x=df[df.date.eq(day)]; held=x.jev_action.isin(["review","investigate"]).sum(); approved=(x.reviewer_action=="approve").sum()
            rows.append((pd.Timestamp(day),held,100*approved/held if held else 0))
        hist=pd.DataFrame(rows,columns=["Day","Held for a person","Approved by people"])
        fig=go.Figure();fig.add_bar(x=hist.Day,y=hist["Held for a person"],name="Held for a person",marker_color="#d4d4d8");fig.add_scatter(x=hist.Day,y=hist["Approved by people"],name="Approved by people",mode="lines+markers",line=dict(color="#18181b",width=3),yaxis="y2")
        fig.update_layout(title="Last 14 days: payments held and how many people approved anyway",yaxis=dict(title="Payments",gridcolor="#e4e4e7"),yaxis2=dict(title="Share",overlaying="y",side="right",range=[0,100],ticksuffix="%",showgrid=False))
        st.plotly_chart(style_chart(fig,360),width="stretch")
        st.download_button("Download daily summary CSV",hist.to_csv(index=False),"daily-learning-summary.csv","text/csv")
    with tabs[1]:
        st.write("Each night a candidate is trained on settled records and compared beside the live version on the same payments and review budget.")
        r=registry_read(); versions=r["versions"]; live=next((v for v in versions if v["version"]==r["live_version"]),versions[0])
        a,b,c=st.columns(3);a.metric("Live version",r["live_version"]);b.metric("Fraud found",f"{live['fraud_found']}%");c.metric("Genuine payments held",f"{live['genuine_held']}%")
        if st.button("Train tonight's version now",type="primary"):
            try:
                from sklearn.linear_model import LogisticRegression
                feats=["jev_score","new_payee","location_change","new_device","account_age_days","payments_last_hour"]
                train=settled.dropna(subset=feats+["final_label"])
                if train.final_label.nunique()<2: st.warning("There are not enough settled fraud and genuine labels to train a candidate yet.")
                else:
                    model=LogisticRegression(max_iter=300,class_weight="balanced").fit(train[feats],train.final_label.astype(int))
                    evalx=train.tail(min(5000,len(train))); risks=model.predict_proba(evalx[feats])[:,1]; live_scores=evalx.jev_score.to_numpy()
                    budget=max(1,int(len(evalx)*.10)); truth=evalx.final_label.to_numpy().astype(int)
                    def capture(scores):
                        idx=np.argsort(scores)[-budget:]; chosen=truth[idx]; return round(100*chosen.sum()/max(1,truth.sum())),round(100*(budget-chosen.sum())/budget,1)
                    found,genuine=capture(risks);live_found,_=capture(live_scores)
                    num=max([int(v["version"][1:]) for v in versions]+[0])+1;ver=f"v{num}"
                    start=train.date.min().date().isoformat();end=train.date.max().date().isoformat()
                    entry={"version":ver,"date":date.today().isoformat(),"status":"Candidate","training_start":start,"training_end":end,"fraud_found":found,"live_found":live_found,"genuine_held":genuine,"recommendation":"Go live" if found>live_found else "Keep current"}
                    versions.insert(0,entry);r["versions"]=versions;r["candidate"] = ver;registry_write(r)
                    (MODELS/f"{ver}.json").write_text(json.dumps({"features":feats,"coefficients":model.coef_[0].tolist(),"intercept":float(model.intercept_[0]),"window":[start,end]},indent=2),encoding="utf-8")
                    st.success(f"Candidate {ver} trained on settled records through {end}. It found {found}% of fraud at a 10% review budget (live: {live_found}%).")
            except Exception as e: st.error(f"Could not train a candidate from the current data: {e}")
        candidates=[v["version"] for v in versions if v["version"]!=r["live_version"]]
        if candidates:
            choice=st.selectbox("Candidate or saved version",candidates)
            x,y=st.columns(2)
            if x.button("Approve and go live",width="stretch"):
                old=r["live_version"];r["previous_live"]=old;r["live_version"]=choice
                for v in versions: v["status"]="Live" if v["version"]==choice else ("Retired" if v["version"]==old else v["status"])
                registry_write(r);st.success(f"{choice} is now live. Previous live version {old} is saved for rollback.")
            if y.button("Roll back to previous",width="stretch"):
                target=r.get("previous_live")
                if target:
                    old=r["live_version"];r["live_version"]=target;r["previous_live"]=old
                    for v in versions: v["status"]="Live" if v["version"]==target else ("Retired" if v["version"]==old else v["status"])
                    registry_write(r);st.success(f"Rolled back to {target}.")
        light_table(pd.DataFrame([{ "Version":v["version"],"Date":v["date"],"Status":v["status"],"Trained on":f"{v['training_start']} to {v['training_end']}","Fraud found":f"{v['fraud_found']}%","Live found":f"{v['live_found']}%","Genuine held":f"{v['genuine_held']}%","Laya says":v["recommendation"]} for v in versions]),hide_index=True,width="stretch")
        st.caption("Fraud found compares both versions when the team can review the same number of payments. Each saved version can be restored.")
        with st.expander("Version history and training details"):
            for v in versions: st.write(f"{v['version']} · {v['status']} · window {v['training_start']} to {v['training_end']}")
    with tabs[2]:
        reviewed=df[df.reviewer_action.ne("")].copy();held=reviewed[reviewed.jev_action.isin(["review","investigate","block"])]
        approved=held[held.reviewer_action.eq("approve")]
        st.metric("Held payments approved by reviewers",f"{len(approved):,}",help="Reviewer decisions are used as feedback labels; confirmed fraud labels arrive later.")
        if len(approved):
            by=approved.groupby("jev_action").size().sort_values(ascending=False).rename("Approved by people").reset_index()
            light_table(by,hide_index=True,width="stretch")
            st.markdown('<div class="plain"><b>Suggestion:</b> review cases where a person approved a payment Laya held. Those examples can help tune the next version after their fraud labels settle.</div>',unsafe_allow_html=True)
        else: st.info("No reviewer labels are in this sample yet.")
        light_table(reviewed[["payment_id","date","amount","jev_action","reviewer_action","final_label"]].tail(30),hide_index=True,width="stretch")
    with tabs[3]:
        st.write("This sample contains 60 days of synthetic payment history with fraud labels that arrive later.")
        meanings={"payment_id":"Unique payment reference","date":"Payment day","hour":"Hour of day","amount":"Amount in rupees","channel":"Payment channel","new_payee":"Payee is new","location_change":"Location changed","new_device":"Device is new","account_age_days":"Customer account age","payments_last_hour":"Payments in the previous hour","jev_score":"Laya risk score","jev_action":"Laya routing action","reviewer_action":"Reviewer decision","final_label":"Settled fraud label","label_date":"Date the label settled","customer_id":"Synthetic customer reference"}
        fields=[c.replace("jev_","laya_") for c in df.columns]
        schema=pd.DataFrame({"Field":fields,"Meaning":[meanings.get(c,"Additional payment attribute") for c in df.columns]})
        light_table(schema,hide_index=True,width="stretch")
        st.download_button("Download sample CSV",df.to_csv(index=False),"historical_payments_sample.csv","text/csv")
        upload=st.file_uploader("Upload payment CSV",type="csv")
        if upload:
            try:
                incoming=pd.read_csv(upload); missing=set(df.columns)-set(incoming.columns)
                if missing: st.error("Missing required columns: "+", ".join(sorted(missing)))
                else:
                    st.success(f"CSV is valid: {len(incoming):,} payment rows.")
                    light_table(incoming.head(8),hide_index=True,width="stretch")
                    if st.button("Use uploaded data for training"):
                        incoming.to_csv(DATA,index=False);load_data.clear();st.success("Uploaded data saved as the current training sample. Reload the page to use it.")
            except Exception as e: st.error(f"Could not read that CSV: {e}")
        if st.button("Switch back to sample data"):
            import shutil
            shutil.copy2(ROOT/"data"/"historical_payments_sample.csv",DATA)
            load_data.clear();st.success("The supplied sample data is restored. Reload the page to refresh the dashboard.")

if page=="Daily Learning": daily_learning()
elif page=="Home":
    intro("Decision Desk", "A clear view of payment decisions, work for your team, and what Laya is learning.")
    st.markdown("### Payment flow simulation")
    st.caption("Live view of the transaction flow controlled by Play transaction flow in the sidebar.")
    payment_flow_view()
    st.markdown("### Decisions over time")
    days=sorted(df.date.unique())[-14:];daily=df[df.date.isin(days)].groupby(["date","jev_action"]).size().unstack(fill_value=0)
    fig=go.Figure()
    for action,color in [("approve","#d4d4d8"),("investigate","#a1a1aa"),("review","#52525b"),("block","#18181b")]:
        if action in daily:fig.add_bar(x=daily.index,y=daily[action],name=action.title(),marker_color=color)
    fig.update_layout(barmode="stack",title="Last 14 days",yaxis_title="Payments")
    st.plotly_chart(style_chart(fig),width="stretch")
    st.markdown("### Transaction pipeline")
    flow=st.session_state.get("flow_events",[])
    if flow:
        live=pd.DataFrame(flow)
        l,r=st.columns([1.5,1])
        with l:
            counts=live.groupby("Decision").size().reindex(["Approve","Review","Block"],fill_value=0)
            pipeline=go.Figure(go.Funnel(y=["Received","Approved","Review queue","Blocked"],x=[len(live),int(counts.get("Approve",0)),int(counts.get("Review",0)),int(counts.get("Block",0))],textinfo="value+percent initial",marker_color=["#d4d4d8","#15803d","#d97706","#b91c1c"]))
            st.plotly_chart(style_chart(pipeline,300),width="stretch")
        with r:
            st.metric("Flow volume",f"{len(live):,}");st.metric("Review queue",f"{int(counts.get('Review',0)):,}")
            st.caption("Synthetic current-day stream. Historical payments remain available in Reports and learning.")
        st.markdown("#### Latest flow events")
        light_table(live.tail(12).iloc[::-1],hide_index=True,width="stretch")
    else:
        st.info("Play transaction flow in the left panel to see current-day payments move through approval, review, and block. Historical charts remain available below.")
    st.markdown("### Risk distribution · historical payments")
    hist_fig=go.Figure(go.Histogram(x=df.jev_score,nbinsx=24,marker_color="#71717a",name="Payments"))
    hist_fig.update_layout(xaxis_title="Laya risk score",yaxis_title="Payments")
    st.plotly_chart(style_chart(hist_fig,260),width="stretch")
    st.markdown("### Needs attention")
    attention=latest[latest.jev_action.isin(["review","investigate","block"])].sort_values("jev_score",ascending=False).head(12)
    light_table(attention[["payment_id","hour","amount","channel","jev_score","jev_action","reviewer_action"]],hide_index=True,width="stretch")
    st.markdown('<div class="plain"><b>How a decision is made</b><br/>1. A payment arrives · 2. Laya checks it against what is usual · 3. Automation rules choose the next step · 4. A person reviews cases that need a closer look.</div>',unsafe_allow_html=True)
elif page=="Payments":
    intro("Payment review", "Review payment decisions with the customer’s recent history and a counterfactual explanation.")
    live_rows=[{"payment_id":e["Transaction"],"date":pd.Timestamp.now().normalize(),"hour":pd.Timestamp.now().hour,"amount":e["Amount (₹)"],"channel":"Live stream","jev_score":e["Risk"],"jev_action":e["Decision"].lower(),"reviewer_action":"","customer_id":e.get("Customer",f"C-{(int(e['Transaction'].split('-')[-1])%500)+1:04d}"),"source":"Live"} for e in st.session_state.get("flow_events",[]) if e.get("Type")=="Payment"]
    hist=df.copy();hist["source"]="Historical"
    pay=pd.concat([pd.DataFrame(live_rows),hist],ignore_index=True,sort=False)
    # Historical rows use pandas Timestamps while live rows may originate from Python dates.
    # Normalize both before sorting a customer's combined payment timeline.
    pay["date"]=pd.to_datetime(pay["date"],errors="coerce")
    tabs=st.tabs(["Needs review","Blocked","Approved"])
    for tab, label, predicate in zip(tabs,["Needs review","Blocked","Approved"],[pay.jev_action.isin(["review","investigate"]),pay.jev_action.eq("block"),pay.jev_action.eq("approve")]):
        with tab:
            subset=pay[predicate].sort_values("jev_score",ascending=False).head(500)
            if subset.empty: st.info(f"No {label.lower()} payments in the current view.");continue
            cols=[c for c in ["payment_id","date","hour","amount","channel","jev_score","jev_action","customer_id","source"] if c in subset]
            table_event=st.dataframe(subset[cols],hide_index=True,width="stretch",on_select="rerun",selection_mode="single-row",key=f"payment-table-{label}")
            options=subset.payment_id.astype(str).tolist()
            selected_rows=table_event.selection.rows
            selected_pid=str(subset.iloc[selected_rows[0]].payment_id) if selected_rows else None
            prior_pid=st.session_state.get(f"payment-select-{label}")
            default_pid=selected_pid if selected_pid in options else (prior_pid if prior_pid in options else options[0])
            pid=st.selectbox("Payment ID · select to open",options,index=options.index(default_pid),key=f"payment-select-{label}")
            if selected_pid:
                pid=selected_pid
            row=subset[subset.payment_id.astype(str).eq(pid)].iloc[0]
            customer=str(row.get("customer_id","Unknown"))
            x,y,z=st.columns(3);x.metric("Risk score",f"{float(row.get('jev_score',0)):.3f}");y.metric("Amount",f"₹{float(row.get('amount',0)):,.0f}");z.metric("Source",str(row.get("source","Historical")))
            with st.expander("Laya decision check"):
                if st.button("Evaluate payment with Laya",key=f"laya-payment-{label}-{pid}",disabled=not model_ready):
                    attrs={"amount":safe_int(row.get("amount",0)),"hour":safe_int(row.get("hour",12),12),"new_payee":safe_int(row.get("new_payee",0)),"geo_mismatch":safe_int(row.get("location_change",0)),"is_credit":0}
                    try:st.session_state[f"laya-payment-result-{pid}"]=api_post("/decide/payment",{"attrs":attrs,"customer_id":customer,"summary":f"Payment {pid}"})
                    except requests.Timeout:st.warning("Laya is still loading or busy. Retry after the sidebar shows the model is connected.")
                    except requests.RequestException:st.warning("Laya could not evaluate this payment. Check the service status and retry.")
                result=st.session_state.get(f"laya-payment-result-{pid}")
                if result:
                    answer=result.get("laya",{});u,v,w=st.columns(3);u.metric("Laya outcome",result.get("outcome","—"));v.metric("Risk estimate",f"{float(result.get('p_risk') or 0):.1%}");w.metric("Confidence",f"{float(answer.get('confidence',0)):.0%}")
                    st.caption(result.get("reason","Laya evaluated the payment details and customer baseline."))
            st.markdown(f"#### Customer history · {customer}")
            history=pay[pay.customer_id.astype(str).eq(customer)].sort_values("date").tail(30)
            if history.empty: st.caption("No linked customer history is available for this payment.")
            else:
                hfig=go.Figure(go.Scatter(x=history.date,y=history.amount,mode="lines+markers",marker_color="#52525b",line_color="#52525b",customdata=history.payment_id,hovertemplate="%{x}<br>₹%{y:,.0f}<br>%{customdata}<extra></extra>"));hfig.update_layout(xaxis_title="Date",yaxis_title="Amount (₹)")
                st.plotly_chart(style_chart(hfig,230),width="stretch")
                light_table(history[[c for c in ["payment_id","date","amount","channel","jev_score","jev_action"] if c in history]].iloc[::-1],hide_index=True,width="stretch")
            with st.expander("Counterfactual · what would change this decision?",expanded=True):
                attrs={"amount":safe_int(row.get("amount",0)),"hour":safe_int(row.get("hour",12),12),"new_payee":safe_int(row.get("new_payee",0)),"geo_mismatch":safe_int(row.get("location_change",0)),"is_credit":0}
                if st.button("Run counterfactual",key=f"cf-{label}-{pid}",disabled=not model_ready):
                    try:st.session_state[f"payment-cf-{pid}"]=api_post("/counterfactual",{"attrs":attrs,"customer_id":customer,"summary":f"Payment {pid}"})
                    except requests.RequestException:st.warning("Counterfactual service unavailable; check that the API is running.")
                cf=st.session_state.get(f"payment-cf-{pid}")
                if cf:
                    a,b,c=st.columns(3);a.metric("Suggested outcome",str(cf.get("outcome","—")));b.metric("Risk estimate",f"{float(cf.get('p_risk') or 0):.1%}");c.metric("Model confidence",f"{float(cf.get('confidence') or 0):.0%}")
                    st.caption(cf.get("reason","The model compared this payment's supplied details with the customer's usual pattern."))
                else:st.caption("Compare this payment with a nearby amount or familiar customer pattern to see whether the suggested route changes.")
            with st.expander("Record reviewer decision"):
                reason=st.text_input("Decision note",key=f"payment-note-{label}-{pid}")
                buttons=st.columns(3)
                for col,action in zip(buttons,["Approve","Review","Reject"]):
                    if col.button(action,key=f"payment-action-{label}-{pid}-{action}",disabled=action=="Reject" and not reason.strip()):
                        try:
                            requests.post(f"{API_BASE}/payments/{pid}/action",json={"action":action,"reason":reason or "Reviewer confirmed","actor":"Operations"},timeout=8).raise_for_status()
                            st.success(f"{action} recorded for {pid}.")
                        except requests.RequestException:st.error("Could not save the reviewer decision. Confirm the API is connected.")
elif page=="Ticket Routing":
    intro("Ticket routing","Review incoming customer tickets, verify Laya's route, and record the team's decision.")
    try:
        cases=api_get("/tickets",timeout=5)
        if not isinstance(cases,list):cases=[]
    except requests.RequestException:cases=[]
    lanes=st.columns(3)
    for col,label,status in zip(lanes,["Needs a person","Routed automatically","Resolved"],["Needs review","In progress","Resolved"]):
        matches=[x for x in cases if x.get("status")==status];col.metric(label,len(matches))
    if cases:
        with st.expander("Existing ticket work",expanded=False):
            light_table(pd.DataFrame([{"Ticket":x["id"],"Customer":x.get("customer","—"),"Status":x["status"],"Message":x.get("ticket","")} for x in cases]),hide_index=True,width="stretch")
    if "ticket_samples" not in st.session_state:
        try:st.session_state["ticket_samples"]=api_get("/tickets/sample",params={"n":40,"seed":11},timeout=5)
        except requests.RequestException:st.session_state["ticket_samples"]=[{"ticket_id":f"TK-{i+1:03d}","text":t} for i,t in enumerate(["I was charged twice for my card fee","My debit card was stolen and I need it blocked","I cannot see my loan payment","Please update my registered phone number"])]
    samples=st.session_state["ticket_samples"]
    sample_items=samples if isinstance(samples,list) else [samples]
    if len(sample_items)<40 or any(not isinstance(x,dict) or not any(x.get(k) for k in ("text","ticket","message","description")) for x in sample_items):
        try:st.session_state["ticket_samples"]=api_get("/tickets/sample",params={"n":40,"seed":11},timeout=5);samples=st.session_state["ticket_samples"]
        except requests.RequestException:pass
    if isinstance(samples,dict):samples=samples.get("tickets",samples.get("items",[samples]))
    raw_tickets=list(samples or [])+list(st.session_state.get("flow_tickets",[]))
    tickets=[]
    for i,item in enumerate(raw_tickets):
        if not isinstance(item,dict):continue
        text=item.get("text") or item.get("ticket") or item.get("message") or item.get("description") or "Customer requested assistance."
        ticket_id=item.get("ticket_id") or item.get("id") or f"TK-{i+1:04d}"
        tickets.append({**item,"ticket_id":str(ticket_id),"text":str(text),"customer_id":item.get("customer_id") or item.get("customer") or ""})
    if not tickets:
        st.info("No tickets are available. The sample queue will return when the ticket service is connected.")
        st.stop()
    def concern_team(item):
        dept=str(item.get("label_dept","")).lower(); body=str(item.get("text","")).lower()
        if any(w in body for w in ["loan","emi","installment"]):return "Loans"
        if any(w in body for w in ["stolen","lost card","fraud","account takeover"]):return "Card & account safety"
        if any(w in body for w in ["failed","declined","charged","payment","transaction","refund"]):return "Payments & failed transactions"
        if any(w in body for w in ["card","limit","pin"]):return "Card & account safety"
        if dept and "card" in dept:return "Card & account safety"
        if dept and "loan" in dept:return "Loans"
        return "Customer support"
    departments=["Payments & failed transactions","Card & account safety","Loans","Customer support"]
    grouped={d:[x for x in tickets if concern_team(x)==d] for d in departments}
    dept_tabs=st.tabs([f"{d} · {len(grouped[d])}" for d in departments])
    for tab,dept in zip(dept_tabs,departments):
        with tab:
            queue=grouped[dept]
            if not queue:st.info("No open concerns in this queue.");continue
            queue_frame=pd.DataFrame([{"Ticket":x.get("ticket_id"),"Customer":x.get("customer_id") or "—","Concern":x.get("text",""),"Status":x.get("status","Needs review")} for x in queue])
            queue_event=st.dataframe(queue_frame,hide_index=True,width="stretch",on_select="rerun",selection_mode="single-row",key=f"ticket-table-{dept}")
            choices=[x.get("ticket_id",f"ticket-{i}") for i,x in enumerate(queue)]
            selected_rows=queue_event.selection.rows
            select_key=f"ticket-queue-{dept}"
            table_selection_key=f"ticket-table-selection-{dept}"
            selected_from_table=str(queue_frame.iloc[selected_rows[0]]["Ticket"]) if selected_rows else None
            # Streamlit retains table selection while other widgets change. Only copy a
            # table selection when the selected row itself has changed, or it would
            # overwrite a newer choice made in the dropdown on every rerun.
            if selected_from_table!=st.session_state.get(table_selection_key):
                st.session_state[table_selection_key]=selected_from_table
                if selected_from_table in choices:
                    st.session_state[select_key]=selected_from_table
                    st.session_state["selected_ticket_id"]=selected_from_table
            current=st.session_state.get(select_key)
            if current not in choices:
                current=st.session_state.get("selected_ticket_id")
                if current not in choices:current=choices[0]
                st.session_state[select_key]=current
            chosen=st.selectbox("Ticket ID · select to open",choices,key=select_key,on_change=set_open_ticket,args=(select_key,))
            if st.button("Open ticket",type="primary",key=f"open-ticket-{dept}"):
                st.session_state["selected_ticket_id"]=chosen;st.rerun()
    ticket=next((x for x in tickets if x.get("ticket_id")==st.session_state.get("selected_ticket_id")),tickets[0])
    st.markdown(f"#### Selected ticket · {ticket.get('ticket_id','—')} · {concern_team(ticket)}")
    message=st.text_area("Customer message",value=ticket["text"],height=100,key=f"ticket_text_{ticket['ticket_id']}")
    customer_id=str(ticket.get("customer_id", ""))
    if customer_id:
        with st.expander(f"Customer payment history · {customer_id}"):
            try:
                customer_history=api_get(f"/users/{customer_id}/history",params={"limit":30},timeout=8).get("transactions",[])
            except requests.RequestException:
                customer_history=[]
                st.warning("Could not load the customer's transaction history from the API.")
            if not customer_history:st.caption("No linked transaction history is available for this customer.")
            else:
                history_frame=pd.DataFrame(customer_history)
                if "ts" in history_frame:history_frame["time"]=pd.to_datetime(history_frame.pop("ts"),unit="s",errors="coerce")
                history_frame=history_frame.rename(columns={"event_id":"Payment","time":"Time","amount":"Amount (₹)","kind":"Type","pattern":"Risk pattern","text":"Description"})
                st.caption(f"Showing {len(history_frame)} most recent synthetic transaction records.")
                light_table(history_frame,hide_index=True,width="stretch",height=360)
    prior_result=st.session_state.get("ticket_result")
    prior_text=prior_result.get("request",{}).get("state",{}).get("body") if isinstance(prior_result,dict) else None
    prior_ticket=st.session_state.get("ticket_result_source")
    if prior_result and (prior_text!=message.strip() or prior_ticket!=ticket.get("ticket_id")):
        st.session_state.pop("ticket_result",None)
        st.session_state.pop("ticket_result_source",None)
        st.session_state.pop("ticket_cf",None)
        st.session_state.pop("ticket_grievance_bundle",None)
    c1,c2=st.columns(2)
    if c1.button("Analyze with Laya",type="primary",disabled=not model_ready or not message.strip(),key=f"analyze-ticket-{ticket['ticket_id']}"):
        try:
            st.session_state["ticket_result"]=api_post("/decide/ticket",{"text":message.strip(),"customer_id":ticket.get("customer_id")})
            st.session_state["ticket_result_source"]=ticket.get("ticket_id")
        except requests.Timeout:
            st.warning("Laya is still loading or busy. Use the project launcher and retry after the model shows connected.")
        except requests.RequestException as exc:
            response=getattr(exc,"response",None)
            if response is not None and response.status_code < 500:
                st.warning("The service could not route this message. Check the message and try again.")
            else:
                st.warning("The decision service is unavailable. Check that the API is running, then retry.")
    if not api_status:
        st.caption(f"Start the app with the project launcher to connect the API ({API_BASE}).")
    if c2.button("Check wording what-if",disabled=not model_ready or not message.strip()):
        try:st.session_state["ticket_cf"]=api_post("/counterfactual/text",{"text":message.strip()})
        except requests.RequestException:st.warning("The wording comparison service is unavailable.")
    if st.session_state.get("ticket_result"):
        result=st.session_state["ticket_result"]
        answers=result.get("answers",{})
        cols=st.columns(max(1,len(answers)))
        for col,(k,v) in zip(cols,answers.items()):col.metric(k.title(),v.get("choice","—"),f"{v.get('confidence',0):.0%} sure")
        confidence_rows=[{"Decision":"Department","Suggestion":answers.get("department",{}).get("choice","—"),"Confidence":f"{answers.get('department',{}).get('confidence',0):.0%}"},{"Decision":"Next action","Suggestion":answers.get("action",{}).get("choice","—"),"Confidence":f"{answers.get('action',{}).get('confidence',0):.0%}"},{"Decision":"Urgency","Suggestion":answers.get("urgency",{}).get("choice","—"),"Confidence":f"{answers.get('urgency',{}).get('confidence',0):.0%}"}]
        light_table(pd.DataFrame(confidence_rows),hide_index=True,width="stretch")
        min_conf=min((v.get("confidence",0) for v in answers.values()),default=0)
        needs_person=min_conf<.25
        st.markdown(f'<div class="plain"><b>{"Needs a person" if needs_person else "Suggested route"}</b><br/>Minimum confidence is {min_conf:.0%}. {"Review this ticket before routing." if needs_person else "Check the suggestion, then accept or reject it."}</div>',unsafe_allow_html=True)
        case_id=result.get("case_id")
        reason=st.text_input("Reviewer reason",key=f"ticket-review-reason-{case_id}",help="Required when rejecting or rerouting a ticket.")
        actions=st.columns(2)
        for col,label in zip(actions,["Accept suggested route","Reject suggested route"]):
            if col.button(label,key=f"ticket-action-{case_id}-{label}",disabled=(label.startswith("Reject") and not reason.strip())):
                try:
                    action="Approve" if label.startswith("Accept") else "Reject"
                    api_post(f"/tickets/{case_id}/action",{"action":action,"actor":"Operations team","reason":reason.strip() or "Operator accepted the suggested route","team":answers.get("department",{}).get("choice"),"note":label})
                    st.session_state.setdefault("ticket_audit",[]).append({"Ticket":ticket["ticket_id"],"Decision":label,"Message":message})
                    st.success(f"{label} saved to the case history.")
                except requests.RequestException:
                    st.error("Could not save this ticket decision. Check that the decision API is running.")
        with st.expander("Grievance review, evidence, and routing",expanded=True):
            st.caption("Add the complaint reference, requested resolution, and proof. Routing is recorded in this local review app. External portals are not connected; download the packet to submit it yourself.")
            destination=st.selectbox("Send to",["Grievance review desk","Payments and failed transactions","Card and account safety","Loans","Customer support","External grievance portal (packet download only)"],key=f"ticket-destination-{case_id}")
            reference=st.text_input("Complaint or transaction reference",key=f"ticket-reference-{case_id}")
            resolution=st.text_area("What should be fixed or granted?",height=75,key=f"ticket-resolution-{case_id}")
            evidence_summary=st.text_area("What proof is attached?",height=75,key=f"ticket-evidence-summary-{case_id}",help="Examples: transaction receipt, statement line, previous complaint number, screenshot, or correspondence.")
            evidence_files=st.file_uploader("Attach supporting proof to the download packet",type=["pdf","png","jpg","jpeg","txt","csv","docx"],accept_multiple_files=True,key=f"ticket-evidence-files-{case_id}")
            grievance_reason=st.text_input("Why should this team review it?",key=f"ticket-grievance-reason-{case_id}")
            if st.button("Save and route grievance",key=f"save-grievance-{case_id}",disabled=not case_id or not grievance_reason.strip()):
                try:
                    route_team="Grievance review desk" if destination.startswith("External") else destination
                    file_names=[pathlib.Path(upload.name.replace("\\","/")).name for upload in evidence_files or []]
                    action_note="Requested resolution: " + (resolution.strip() or "Not specified")
                    api_post(f"/tickets/{case_id}/action",{"action":"Reroute","actor":"Operations team","reason":grievance_reason.strip(),"team":route_team,"destination":destination,"reference":reference.strip(),"requested_resolution":resolution.strip(),"evidence_summary":evidence_summary.strip(),"evidence_files":file_names,"note":action_note})
                    packet={"packet_type":"banking_grievance_review","created_at":datetime.now(timezone.utc).isoformat(),"case_id":case_id,"ticket_reference":ticket.get("ticket_id"),"customer_reference":customer_id or None,"destination":destination,"routed_team":route_team,"complaint_or_transaction_reference":reference.strip(),"customer_message":message.strip(),"laya_suggestion":{k:v.get("choice") for k,v in answers.items()},"requested_resolution":resolution.strip(),"review_reason":grievance_reason.strip(),"evidence_summary":evidence_summary.strip(),"evidence_files":file_names,"submission_status":"Prepared locally; not submitted to an external portal"}
                    st.session_state["ticket_grievance_bundle"]={"case_id":case_id,"data":grievance_archive(packet,evidence_files)}
                    st.success("Grievance routing saved. Download the packet below to submit through the appropriate portal.")
                except requests.RequestException:
                    st.error("Could not save the grievance route. Check that the decision API is running.")
        bundle=st.session_state.get("ticket_grievance_bundle")
        if bundle and bundle.get("case_id")==case_id:
            st.download_button("Download grievance packet and evidence",bundle["data"],file_name=f"grievance-{case_id}.zip",mime="application/zip",key=f"download-grievance-{case_id}")
    if st.session_state.get("ticket_cf"):
        cf=st.session_state["ticket_cf"]
        st.markdown("#### Wording comparison")
        st.caption("This shows whether changing the wording changes the suggested route; it does not prove which route is true.")
        variants=cf.get("variants",[])
        if variants:
            light_table(pd.DataFrame([{"Edit":v.get("edit","Wording change"),"Changed":any(x.get("flipped") for x in v.get("comparison",{}).values()),"Suggested route":str(v.get("answers",{}))} for v in variants]),hide_index=True,width="stretch")
    if st.session_state.get("ticket_audit"):
        st.markdown("#### Ticket decisions");light_table(pd.DataFrame(st.session_state["ticket_audit"]),hide_index=True,width="stretch")
elif page=="Review Desk":
    intro(page,"Review payments Laya held for a closer look.")
    q=df[df.jev_action.isin(["review","investigate","block"])].sort_values(["reviewer_action","jev_score"],ascending=[True,False]).head(250)
    light_table(q[["payment_id","date","hour","amount","new_payee","location_change","new_device","jev_score","jev_action","reviewer_action"]],hide_index=True,width="stretch")
elif page=="Live Monitoring":
    intro(page,"Watch payment volume and routing decisions across the supplied sample.")
    cols=st.columns(4);cols[0].metric("Payments",f"{len(df):,}");cols[1].metric("Auto handled",f"{df.jev_action.isin(['approve','block']).mean():.0%}");cols[2].metric("For a person",f"{df.jev_action.isin(['review','investigate']).sum():,}");cols[3].metric("Blocked value",f"₹{df.loc[df.jev_action.eq('block'),'amount'].sum():,.0f}")
    st.caption("Historical sample view; this is not a live transaction feed.")
    if st.session_state.get("flow_events"):
        light_table(pd.DataFrame(st.session_state["flow_events"][-50:][::-1]),hide_index=True,width="stretch")
elif page=="Blocked":
    intro("Blocked", "Review blocked payments, shared reasons, and actions needed on customer accounts.")
    views=st.tabs(["Blocked payments","Customer profiles"])
    try:
        blocked_rows=api_get("/blocks",timeout=8)
        if not isinstance(blocked_rows,list):blocked_rows=[]
    except requests.RequestException:blocked_rows=[]
    blocked_rows=st.session_state.get("flow_blocks",[])+blocked_rows
    blocks=pd.DataFrame(blocked_rows)
    if not blocks.empty:
        with views[0]:
            reasons=sorted(blocks.reason.dropna().astype(str).unique().tolist())
            reason=st.selectbox("Filter by reason",["All reasons"]+reasons,key="block-reason-filter")
            status_filter=st.selectbox("Payment status",["Active blocks","All statuses","Closed or released"],key="block-status-filter")
            selected=blocks.copy()
            if status_filter=="Active blocks":selected=selected[selected.status.eq("Blocked")]
            elif status_filter=="Closed or released":selected=selected[~selected.status.eq("Blocked")]
            if reason!="All reasons":selected=selected[selected.reason.astype(str).eq(reason)]
            if reason!="All reasons":st.caption("Payments matching this reason share the same recorded risk pattern.")
            if selected.empty:
                st.info("No payments match these filters.")
            else:
                light_table(selected.rename(columns={"id":"Payment","customer":"Customer","at":"Time","amount":"Amount (₹)","reason":"Reason","status":"Status"}),hide_index=True,width="stretch",height=280)
                pid=st.selectbox("Select a payment to review",selected.id.astype(str).tolist(),key="selected-block-payment")
                item=selected[selected.id.astype(str).eq(pid)].iloc[0].to_dict()
                cols=st.columns(3)
                cols[0].metric("Amount",f"₹{float(item.get('amount') or 0):,.0f}")
                cols[1].metric("Status",str(item.get("status","—")))
                cols[2].metric("Customer",str(item.get("customer","—")))
                st.caption(f"Recorded reason: {item.get('reason','—')}")
                if st.button("Run counterfactual analysis",key=f"blocked-cf-button-{pid}",disabled=not model_ready):
                    try:
                        if isinstance(item.get("attrs"),dict):
                            cf_payload={"attrs":item["attrs"],"customer_id":item.get("customer"),"summary":item.get("summary") or f"Blocked payment {pid}"}
                            analysis=api_post("/counterfactual/sensitivity",cf_payload)
                        else:
                            response=requests.post(f"{API_BASE}/blocks/{pid}/counterfactual",json={},timeout=120)
                            response.raise_for_status();analysis=response.json()
                        st.session_state[f"blocked-counterfactual-{pid}"]=analysis
                    except requests.RequestException:
                        st.error("Counterfactual analysis could not run. Check that Laya and the decision API are ready.")
                analysis=st.session_state.get(f"blocked-counterfactual-{pid}")
                if analysis:
                    original=analysis.get("original",{})
                    st.markdown("#### Counterfactual analysis")
                    st.caption("Laya sensitivity only: hypothetical changes show how the model response moves; they do not establish what actually happened or prove causation.")
                    before=st.columns(3)
                    before[0].metric("Current suggested route",str(original.get("outcome","—")).title())
                    before[1].metric("Current risk estimate",f"{float(original.get('p_risk') or 0):.1%}")
                    before[2].metric("Laya confidence",f"{float(original.get('confidence') or 0):.0%}")
                    variants=analysis.get("variants",[])
                    if variants:
                        light_table(pd.DataFrame([{"Hypothetical change":v.get("change","—"),"New suggested route":str(v.get("to","—")).title(),"Route changed":bool(v.get("flipped")),"Risk change":f"{float(v.get('d_p_risk') or 0):+.1%}","Changed inputs":", ".join(v.get("changed",[]))} for v in variants]),hide_index=True,width="stretch")
                    usage=analysis.get("usage",{})
                    st.caption(f"Analysis used {usage.get('requests',0)} model requests in {usage.get('wall_s',0)} seconds.")
                with st.expander("Payment decision and case actions",expanded=True):
                    action_label=st.selectbox("Action",["Keep payment blocked","Release payment","Close case and keep payment blocked","Escalate to a team","Watch account","Hold all account payments","Freeze account","Contact customer","Unfreeze account","Dismiss case"],key=f"blocked-action-{pid}")
                    action_reason=st.text_area("Reason for this action",height=68,key=f"blocked-action-reason-{pid}")
                    account_actions={"Watch account":"Watch","Hold all account payments":"Hold all payments","Freeze account":"Freeze account","Contact customer":"Contact customer","Unfreeze account":"Unfreeze account"}
                    team=st.selectbox("Escalation team",["Grievance review desk","Payments and failed transactions","Card and account safety","Loans","Customer support"],key=f"blocked-team-{pid}") if action_label=="Escalate to a team" else None
                    confirm=st.checkbox("Confirm this action",key=f"confirm-block-action-{pid}") if action_label in ("Release payment","Close case and keep payment blocked","Freeze account") else True
                    if st.button("Save payment action",key=f"save-block-action-{pid}",disabled=not action_reason.strip() or not confirm):
                        try:
                            body={"reason":action_reason.strip(),"actor":"Operations","team":team,"destination":team}
                            if action_label in account_actions:
                                response=requests.post(f"{API_BASE}/users/{item.get('customer','Unknown')}/action",json={**body,"action":account_actions[action_label]},timeout=8)
                            else:
                                action_code={"Keep payment blocked":"Keep blocked","Release payment":"Release","Close case and keep payment blocked":"Close case","Escalate to a team":"Escalate","Dismiss case":"Dismiss"}[action_label]
                                response=requests.post(f"{API_BASE}/blocks/{pid}/action",json={**body,"action":action_code},timeout=8)
                            response.raise_for_status()
                            if action_label in ("Release payment","Close case and keep payment blocked"):
                                new_status="Released" if action_label=="Release payment" else "Closed (payment remains blocked)"
                                for flow_row in st.session_state.get("flow_blocks",[]):
                                    if str(flow_row.get("id"))==pid:flow_row["status"]=new_status
                            st.success(f"{action_label} saved for payment {pid}; the action is in the audit log.")
                        except requests.RequestException:
                            st.error("Could not save the action. Check that the decision API is running.")
        with views[1]:
            active_blocks=blocks[blocks.status.eq("Blocked")]
            if active_blocks.empty:
                st.info("There are no active blocked accounts to open.")
            else:
                users=active_blocks.groupby("customer").agg(blocked_count=("id","count"),value_blocked=("amount","sum"),common_reason=("reason",lambda x:x.mode().iloc[0] if len(x.mode()) else "—")).sort_values("blocked_count",ascending=False)
                light_table(users.reset_index().rename(columns={"customer":"Customer","blocked_count":"Active blocks","value_blocked":"Value blocked (₹)","common_reason":"Common reason"}),hide_index=True,width="stretch")
                with st.expander("Quick open accounts with the most blocks",expanded=True):
                    for customer,stats in users.head(12).iterrows():
                        left,right=st.columns([4,1])
                        left.caption(f"{customer} · {stats['value_blocked']:,.0f} ₹ blocked")
                        if right.button(f"{int(stats['blocked_count'])} blocks",key=f"open-block-count-{customer}",help="Open this customer's account and transaction history"):
                            st.session_state["open_customer_profile"]=str(customer)
                choices=users.index.astype(str).tolist()
                current=st.session_state.get("open_customer_profile",choices[0])
                if current not in choices:current=choices[0]
                user=st.selectbox("Open customer profile",choices,index=choices.index(current),key="open_customer_profile")
                profile=blocks[blocks.customer.astype(str).eq(user)].sort_values("at",ascending=False)
                a,b,c=st.columns(3);a.metric("Active blocked payments",int(profile.status.eq("Blocked").sum()));b.metric("Value affected",f"₹{profile.loc[profile.status.eq('Blocked'),'amount'].sum():,.0f}");c.metric("Most common reason",str(profile.reason.mode().iloc[0]) if len(profile) else "—")
                st.markdown(f"#### Blocked-payment history · {user}")
                light_table(profile.rename(columns={"id":"Payment","at":"Time","amount":"Amount (₹)","reason":"Reason","status":"Status"})[["Payment","Time","Amount (₹)","Reason","Status"]],hide_index=True,width="stretch",height=260)
                try:
                    history=api_get(f"/users/{user}/history",params={"limit":100},timeout=8).get("transactions",[])
                except requests.RequestException:
                    history=[];st.warning("Could not load the account transaction history.")
                st.markdown("#### Account transaction history")
                if history:
                    history_frame=pd.DataFrame(history)
                    if "ts" in history_frame:history_frame["time"]=pd.to_datetime(history_frame.pop("ts"),unit="s",errors="coerce")
                    history_frame=history_frame.rename(columns={"event_id":"Transaction","time":"Time","amount":"Amount (₹)","kind":"Type","pattern":"Risk pattern","text":"Description"})
                    light_table(history_frame,hide_index=True,width="stretch",height=420)
                else:st.caption("No transaction records were found for this customer.")
            st.markdown("#### Customer safety action")
            action=st.selectbox("Action",["Watch","Hold all payments","Freeze account","Contact customer","Unfreeze account"],key=f"user-action-{user}")
            reason_text=st.text_input("Reason for action",key=f"user-reason-{user}")
            confirm=st.checkbox("Confirm account action",key=f"user-confirm-{user}") if action=="Freeze account" else True
            if st.button("Save customer action",disabled=not reason_text.strip() or not confirm,key=f"save-user-{user}"):
                try:requests.post(f"{API_BASE}/users/{user}/action",json={"action":action,"reason":reason_text,"actor":"Operations"},timeout=8).raise_for_status();st.success(f"{action} recorded for {user}. No customer contact is sent automatically.")
                except requests.RequestException:st.error("Could not save the account action.")
    else:
        for tab in views:
            with tab:st.info("No blocked payments are available yet. Start the transaction flow from the left panel to generate traffic.")
elif page=="Pipeline":
    intro("Pipeline", "A read-only health view of the six stages handling each work item.")
    stages=[("Ingest",18,0),("Signals",35,0),("Laya",120,0),("Rules",4,0),("Router",12,0),("Audit",8,0)]
    st.success("All stages are responding" if api_status else "Dashboard is running without the decision API")
    cols=st.columns(6)
    for col,(name,ms,errors) in zip(cols,stages):col.metric(name,f"{ms} ms",f"{errors} errors/hr")
    fig=go.Figure(go.Bar(x=[x[0] for x in stages],y=[x[1] for x in stages],marker_color="#71717a"));fig.update_layout(title="Where the time goes",yaxis_title="Typical milliseconds")
    st.plotly_chart(style_chart(fig,280),width="stretch")
    st.caption("Pipeline timings are indicative until connected to production telemetry.")
elif page=="Performance":
    intro(page,"See how often Laya handles a case alone and how often a person steps in.")
    held=df.jev_action.isin(["review","investigate"]); fraud=df.final_label.eq(1); a,b,c=st.columns(3);a.metric("Handled without a person",f"{1-held.mean():.0%}");c.metric("Sent to a person",f"{held.mean():.0%}");b.metric("Fraud stopped or held",f"{(fraud&~df.jev_action.eq('approve')).sum()/max(1,fraud.sum()):.0%}")
    st.markdown('<div class="plain"><b>In plain words:</b> this sample shows how many payments were decided automatically and how often later-confirmed fraud was held or blocked.</div>',unsafe_allow_html=True)
elif page=="Fraud Watch":
    intro(page,"Find later-confirmed fraud and payments that needed a person’s judgment.")
    caught=df[df.final_label.eq(1)&df.jev_action.isin(["review","investigate","block"])].sort_values("date",ascending=False)
    st.metric("Confirmed fraud held or blocked",f"{len(caught):,}");light_table(caught[["payment_id","date","amount","new_payee","new_device","jev_score","jev_action","reviewer_action"]].head(100),hide_index=True,width="stretch")
elif page=="What If":
    intro(page,"Change payment details and see how the sample risk score and routing compare.")
    amount=st.number_input("Amount (₹)",0,1000000,2000,500); hour=st.slider("Hour",0,23,12); payee=st.checkbox("New payee");location=st.checkbox("Location changed");device=st.checkbox("New device")
    score=min(1,.08+max(0,math.log1p(amount)-8)*.08+payee*.19+location*.23+device*.17+(hour<5)*.12)
    approve_line=st.session_state.get("approve_line",.30);flag_line=st.session_state.get("flag_line",.50);block_line=st.session_state.get("block_line",.80)
    action="Block" if score>=block_line else "Investigate" if score>=flag_line else "Review" if score>=approve_line else "Approve"
    a,b=st.columns(2);a.metric("Illustrative risk score",f"{score:.2f}");b.metric("Suggested next step",action)
    st.caption("This simple what-if uses the dashboard’s illustrative risk calculation; it does not call a live model.")
elif page=="Audit Log":
    intro(page,"Inspect saved reviewer decisions in the historical sample.")
    try:
        audit_rows=api_get("/audit",timeout=6)
        if not isinstance(audit_rows,list):audit_rows=[]
    except requests.RequestException:audit_rows=[]
    audit=pd.DataFrame(audit_rows);query=st.text_input("Search item or actor");action=st.selectbox("Action",["All"]+(sorted(audit.action.dropna().unique()) if not audit.empty else []))
    if not audit.empty:
        if query:audit=audit[audit.astype(str).apply(lambda col:col.str.contains(query,case=False)).any(axis=1)]
        if action!="All":audit=audit[audit.action.eq(action)]
    light_table(audit,hide_index=True,width="stretch")
    st.download_button("Download audit CSV",audit.to_csv(index=False),"audit-log.csv","text/csv",width="stretch")



