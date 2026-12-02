"""Section 4 - Contextual anomaly detection: statistical detector + Laya's read of the event, combined by a rule."""
import pandas as pd, plotly.graph_objects as go, streamlit as st
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import common as U

h = U.setup("Anomaly detection", "🚨", "a numbers-based detector plus Laya's reading of the event")
st.info("Follow one payment through four steps: payment details → unusual-pattern check → model reading → review or investigation by a person. The story changes only how much customer history is provided.", icon="🧩")
confident_at = st.slider("Laya counts as 'confident' at confidence ≥", 0.0, 1.0, 0.40, 0.05, key="confident_at")
th = U.th_dict()

PRESETS = {
    "Grocery payment, 13:10": dict(attrs=dict(amount=480, hour=13, new_payee=0, geo_mismatch=0, is_credit=0), summary="UPI payment Rs 480 to grocery store, 13:10"),
    "Night transfer to a new payee": dict(attrs=dict(amount=48000, hour=2, new_payee=1, geo_mismatch=0, is_credit=0), summary="UPI transfer Rs 48,000 to new payee, 02:14"),
    "Test payments, then 25,000": dict(attrs=dict(amount=1, hour=15, new_payee=1, geo_mismatch=0, is_credit=0), summary="Test payments Rs 1, Rs 1, Rs 1, then Rs 25,000"),
    "Salary credit 62,000": dict(attrs=dict(amount=62000, hour=10, new_payee=0, geo_mismatch=0, is_credit=1), summary="Salary credit Rs 62,000 from employer"),
}


def show_history_story(results, animate=False):
    for item in results:
        days, res = item["days"], item["result"]
        st.markdown(f"#### {item['label']}")
        steps = [
            {"title": "Payment", "value": item["summary"], "detail": f"Customer history: {days} days"},
            {"title": "Number check", "value": "Flagged" if res["flagged"] else "Looks routine",
             "detail": f"Score {res['stat_score']:.2f} · line {th['flag_line']:.2f}"},
            {"title": "Laya reads context", "value": res["laya"]["choice"],
             "detail": f"Confidence {res['laya']['confidence']:.2f}"},
            {"title": "What happens", "value": res["combined"]["outcome"].replace("_", " ").title(),
             "detail": res["combined"]["why"], "tone": res["combined"]["outcome"]},
        ]
        if animate: U.play_flow(steps, delay=0.95)
        else: U.flow(steps)


st.divider()
st.subheader("▶ Play: the same payment, three levels of history")
st.write("Demo story: the payment and customer history go in → the detector checks numerical patterns → the model labels the event → the app routes uncertainty or risk to a person. Compare **7, 90, then 365 days** of history; only that input changes.")
story_case = st.selectbox("Choose a payment story", ["Test payments, then 25,000", "Night transfer to a new payee", "Grocery payment, 13:10"], key="anomaly_story_case")
story_summary = PRESETS[story_case]["summary"]
if st.button("▶ Play all three pipelines", type="primary", key="play_anomaly_story"):
    story_customer = U.get("/cold-customer")["customer_id"]
    rows = []
    progress = st.progress(0, text="Starting the simulation")
    for i, (days, label) in enumerate(((7, "7 days · little history"), (90, "90 days · some history"), (365, "365 days · longer history"))):
        progress.progress(i / 3, text=f"Running {label.lower()} pipeline…")
        res = U.post("/anomaly", {"attrs": PRESETS[story_case]["attrs"], "summary": story_summary,
                                  "customer_id": story_customer, "history_days_override": days, "th": th})
        rows.append({"days": days, "label": label, "summary": story_summary, "result": res})
        progress.progress((i + 1) / 3, text=f"Finished {i + 1} of 3 pipelines")
    st.session_state["anomaly_story_result"] = {"case": story_case, "rows": rows}
    progress.empty()
    show_history_story(rows, animate=True)
elif st.session_state.get("anomaly_story_result", {}).get("case") == story_case:
    show_history_story(st.session_state["anomaly_story_result"]["rows"])

st.subheader("Try an event")
c1, c2 = st.columns([2, 1])
pick = c1.radio("Example", list(PRESETS) + ["Build my own"], horizontal=True)
cold = c2.checkbox("Customer has under 30 days of history", help="New customers have no baseline; Laya should say 'Insufficient information'.")
if pick == "Build my own":
    a = st.columns(4); amount = a[0].number_input("Amount (Rs)", 0, 1000000, 9000, 500); hour = a[1].slider("Hour", 0, 23, 19)
    npay = a[2].checkbox("New payee", True); geo = a[3].checkbox("Location mismatch")
    ev = dict(attrs=dict(amount=amount, hour=hour, new_payee=int(npay), geo_mismatch=int(geo), is_credit=0), summary=None)
else:
    ev = PRESETS[pick]
body = dict(attrs=ev["attrs"], summary=ev["summary"], th=th,
            customer_id=U.get("/cold-customer")["customer_id"] if cold else None)
body_stamp = (tuple(sorted(ev["attrs"].items())), ev["summary"], body["customer_id"], tuple(sorted(th.items())))
if st.session_state.get("anomaly_event_stamp") != body_stamp:
    st.session_state["anomaly_event_result"] = U.post("/anomaly", body)
    st.session_state["anomaly_event_stamp"] = body_stamp
r = st.session_state["anomaly_event_result"]
b = r["baseline"]
if cold:
    st.caption(f"Baseline in the request: median Rs {b['median']:,}, usual hours {b['hour_from']:02d}-{b['hour_to']:02d}, history {b['history_days']} days.")
else:
    st.caption(f"Baseline in the request: median Rs {b['median']:,}, spread Rs {b['mad']:,}, usual hours {b['hour_from']:02d}-{b['hour_to']:02d}, history {b['history_days']} days.")
event_steps = [
    {"title": "Payment arrives", "value": ev["summary"] or f"Rs {ev['attrs']['amount']:,} at {ev['attrs']['hour']:02d}:00", "detail": f"Customer history: {b['history_days']} days."},
    {"title": "Number check", "value": "Flagged" if r["flagged"] else "Looks routine", "detail": f"Anomaly score {r['stat_score']:.2f}; flag line {th['flag_line']:.2f}."},
    {"title": "Laya reads context", "value": r["laya"]["choice"], "detail": f"Confidence {r['laya']['confidence']:.0%}."},
    {"title": "App chooses next step", "value": r["combined"]["outcome"].replace("_", " ").title(), "detail": r["combined"]["why"], "tone": r["combined"]["outcome"]},
]
st.markdown("### ▶ Follow this event")
st.caption("Each stage appears in order. The last card shows the app’s action.")
if st.button("▶ Play anomaly pipeline", type="primary", key="play_anomaly_event"):
    U.play_flow(event_steps, delay=1.05)
else:
    U.flow(event_steps)
a, bcol, c = st.columns(3)
with a:
    st.markdown("**1 · Statistical detector**")
    fig = go.Figure(go.Indicator(mode="gauge+number", value=r["stat_score"], gauge=dict(axis=dict(range=[0, 1]), bar=dict(color=U.BLUE), threshold=dict(line=dict(color=U.RED, width=4), value=th["flag_line"]))))
    fig.update_layout(height=190, margin=dict(l=10, r=10, t=20, b=0)); st.plotly_chart(fig, use_container_width=True)
    st.caption(f"{'FLAGGED' if r['flagged'] else 'Not flagged'} (line {th['flag_line']:.2f}) · robust z = {r['z']} · {r['iforest_mode']} score {r['if_score']:.2f}")
with bcol:
    st.markdown("**2 · Laya reads the event**")
    st.plotly_chart(U.prob_bars(r["laya"], colors={"Normal": U.GREEN, "Unusual": U.AMBER, "Suspicious": U.RED, "Insufficient information": U.GREY}, height=200), use_container_width=True, key="anb")
    st.caption(f"Choice **{r['laya']['choice']}** · confidence {r['laya']['confidence']:.2f}")
with c:
    st.markdown("**3 · Combined outcome**")
    out = r["combined"]["outcome"]; st.markdown(f"## {U.chip(out)}"); st.caption(r["combined"]["why"])
    st.caption({"approve": "Payment goes through.", "investigate": "A fraud analyst opens a case.", "review": "A human reviewer picks it up.", "block": "Payment stopped, customer alerted."}[out])
with st.expander("The combining rule (application logic)"):
    st.dataframe(pd.DataFrame([["Flags", "Suspicious (confident)", "Block"], ["Does not flag", "Suspicious", "Investigate"], ["Flags", "Normal", "Investigate"], ["Does not flag", "Normal (confident)", "Approve"],
                               ["Any", "Unusual", "Investigate"], ["Any", "Insufficient information, or low confidence, or timeout", "Review"]], columns=["Detector", "Laya says", "Outcome"]), hide_index=True, use_container_width=True)
    with st.expander("Request sent to the model"): st.json(r["request"])

st.divider(); st.subheader("How well does it work? (5,000 synthetic events)")
m = U.get("/metrics/anomaly", flag_line=th["flag_line"], confident_at=confident_at, min_conf=th["min_conf"])
if m.get("iforest_mode") != "Isolation Forest":
    st.info("Isolation Forest is unavailable because Windows blocked scikit-learn's native extension; the demo uses the statistical score in that comparison instead.")
t = st.columns(4)
t[0].metric("Needless investigations", m["needless"], help="Legitimate events sent to an analyst.")
t[1].metric("Fraud only Laya caught", m["caught_only_by_laya"], help="Detector quiet, Laya suspicious (for example card testing).")
t[2].metric("Fraud only the detector caught", m["caught_only_by_detector"])
t[3].metric("Detector flags overruled by Laya", m["laya_overrides_detector"], help="Detector flags a legitimate event but Laya says Normal. Reads zero here because the detector already ignores the amount on incoming credits (as in the spec), so large salary credits are never flagged in the first place.")
rows = [{"Approach": k, "Precision": v["precision"], "Recall": v["recall"], "F1": v["f1"], "Flagged": v["flagged"], "False positives": v["false_positives"], "Fraud missed": v["missed"]} for k, v in m["prf"].items()]
st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
st.caption("Positive = a synthetic fraud event. 'Combined (block or investigate)' sends more to analysts, so recall rises and precision falls.")

a, b = st.columns(2)
with a:
    fig = go.Figure(); cols = [U.BLUE, U.AMBER, U.GREEN]
    for (nm, cv), col in zip(m["curves"].items(), cols): fig.add_scatter(x=cv["fpr"], y=cv["tpr"], name=f"{nm} (AUC {cv['auc']})", line=dict(color=col, width=3))
    fig.add_scatter(x=[0, 1], y=[0, 1], line=dict(color=U.GREY, dash="dot"), showlegend=False)
    fig.update_layout(title="ROC curve: fraud vs not", height=330, margin=dict(l=0, r=0, t=40, b=0), xaxis_title="false positive rate", yaxis_title="true positive rate", legend=dict(orientation="h", y=-0.35)); st.plotly_chart(fig, use_container_width=True)
with b:
    fig = go.Figure()
    for (nm, cv), col in zip(m["curves"].items(), cols): fig.add_scatter(x=cv["rec"], y=cv["prec"], name=nm, line=dict(color=col, width=3))
    fig.update_layout(title="Precision-recall curve", height=330, margin=dict(l=0, r=0, t=40, b=0), xaxis_title="recall", yaxis_title="precision", legend=dict(orientation="h", y=-0.35)); st.plotly_chart(fig, use_container_width=True)

a, b = st.columns(2)
with a:
    ag = m["agreement"]; cols_ = [k for k in ag if k != list(ag)[0]]; z = [ag[k] for k in cols_]; y = ag[list(ag)[0]]
    z = [[z[j][i] for j in range(len(cols_))] for i in range(len(y))]
    fig = go.Figure(go.Heatmap(z=z, x=cols_, y=y, text=z, texttemplate="%{text}", colorscale=[[0, "#f1f4fa"], [1, U.BLUE]], showscale=False))
    fig.update_layout(title="Detector vs Laya: agreement matrix", height=300, margin=dict(l=0, r=0, t=40, b=0), yaxis=dict(autorange="reversed")); st.plotly_chart(fig, use_container_width=True)
with b:
    fl = pd.DataFrame(m["flows"]); n1 = list(fl.flag.unique()); n2 = list(fl.anom.unique()); n3 = list(fl.combined.unique())
    names = n1 + n2 + ["→ " + x.capitalize() for x in n3]; ix = {k: i for i, k in enumerate(n1)} | {k: len(n1) + i for i, k in enumerate(n2)} | {"→ " + k.capitalize(): len(n1) + len(n2) + i for i, k in enumerate(n3)}
    s, t_, v = [], [], []
    for (f_, a_), g in fl.groupby(["flag", "anom"]): s.append(ix[f_]); t_.append(ix[a_]); v.append(int(g.n.sum()))
    for (a_, c_), g in fl.groupby(["anom", "combined"]): s.append(ix[a_]); t_.append(ix["→ " + c_.capitalize()]); v.append(int(g.n.sum()))
    ncol = [U.GREY] * len(n1) + [U.BLUE] * len(n2) + [U.OUT_COL.get(x, U.GREY) for x in n3]
    fig = go.Figure(go.Sankey(node=dict(label=names, color=ncol, pad=14), link=dict(source=s, target=t_, value=v)))
    fig.update_layout(title="Flow: detector → Laya → final outcome", height=300, margin=dict(l=0, r=0, t=40, b=0)); st.plotly_chart(fig, use_container_width=True)

a, b = st.columns(2)
with a:
    sc = pd.DataFrame(m["scatter"]); fig = go.Figure()
    for k, col in (("legit", U.GREEN), ("ambiguous", U.AMBER), ("fraud", U.RED)):
        d = sc[sc.kind == k]; fig.add_scatter(x=d.hour, y=d.amount.clip(lower=1), mode="markers", name=k, marker=dict(color=col, size=6, opacity=.55))
    fig.update_layout(title="Amount vs hour of day", height=320, margin=dict(l=0, r=0, t=40, b=0), yaxis=dict(type="log", title="amount (Rs, log scale)"), xaxis_title="hour", legend=dict(orientation="h", y=-0.25)); st.plotly_chart(fig, use_container_width=True)
with b:
    fig = go.Figure(); fig.add_histogram(x=m["dist"]["legit"], name="legit", marker_color=U.GREEN, opacity=.65, nbinsx=25); fig.add_histogram(x=m["dist"]["fraud"], name="fraud", marker_color=U.RED, opacity=.65, nbinsx=25)
    fig.add_vline(x=th["flag_line"], line_color=U.AMBER, line_width=3, annotation_text="flag line"); fig.update_layout(barmode="overlay", title="Detector score by true class", height=320, margin=dict(l=0, r=0, t=40, b=0), legend=dict(orientation="h", y=-0.25))
    st.plotly_chart(fig, use_container_width=True)
st.subheader("Cold start: customers with little history")
cs = pd.DataFrame(m["cold"]).rename(columns=dict(group="Group", n="Events", laya_insufficient="Laya says 'Insufficient information'", fraud_to_a_person="Fraud sent to a person"))
st.dataframe(cs, hide_index=True, use_container_width=True)
st.caption("With no baseline, a numbers-based detector has nothing to compare against. Laya can say it lacks information, which routes the case to a person instead of guessing.")
st.markdown("**Detector-only vs combined routing by customer history**")
st.dataframe(pd.DataFrame(m["cold_comparison"]).rename(columns={
    "group": "History group", "n": "Events", "detector_wrong_auto": "Detector wrong auto-decisions",
    "combined_wrong_auto": "Combined wrong auto-decisions", "wrong_auto_decisions_avoided": "Wrong autos avoided by review",
    "wrong_auto_decisions_avoided_by_insufficient": "Wrong autos avoided by insufficient-info review",
    "human_reviews": "Sent to a person", "extra_human_reviews_per_1000": "Reviews per 1,000",
    "insufficient_rate": "Laya insufficient rate", "insufficient_reviews_per_1000": "Insufficient cases reviewed / 1,000",
}), hide_index=True, use_container_width=True)
st.caption("Detector-only means flag → block and no flag → approve. Combined review and investigate outcomes count as a person-handled case; metrics use the synthetic reference decisions.")
real_eval = U.get("/eval/cold-anomaly")
if real_eval["available"]:
    st.markdown("**Real Laya · 200-event cold-start evaluation**")
    st.caption(f"Adapter: {real_eval['adapter']} · {real_eval['sample']} · detector flag line {real_eval['flag_line']:.2f}")
    st.dataframe(pd.DataFrame(real_eval["metrics"]).rename(columns={
        "group": "History group", "n": "Events", "insufficient_rate": "Laya insufficient rate",
        "answer_accuracy_excluding_abstentions": "Anomaly accuracy when answered",
        "accuracy_including_abstention_class": "Accuracy including abstention label",
        "detector_wrong_auto": "Detector wrong auto-decisions", "combined_wrong_auto": "Combined wrong auto-decisions",
        "wrong_auto_decisions_avoided": "Wrong autos avoided by review", "human_reviews": "Sent to a person",
        "human_reviews_per_1000": "Reviews per 1,000",
    }), hide_index=True, use_container_width=True)
    total = sum(x["n"] for x in real_eval["metrics"])
    abstained = sum(round(x["insufficient_rate"] * x["n"]) for x in real_eval["metrics"])
    reviewed = sum(x["human_reviews"] for x in real_eval["metrics"])
    st.caption(f"Synthetic reference labels and one fixed random sample. Laya abstained on {abstained}/{total}; combined routing sent {reviewed}/{total} cases to a person.")
