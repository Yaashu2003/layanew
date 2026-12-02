"""Section 3 - Confidence: when to trust an answer, when to send it to a person."""
import plotly.graph_objects as go, streamlit as st
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import common as U

h = U.setup("Confidence scores", "🎚️", "unsure cases go to a person instead of being guessed")
st.markdown("Laya returns a **confidence** with every Choice and Score answer: how concentrated its probabilities are (flat = unsure, sharp = sure). "
            "Confidence is **not** proof the answer is right. It only helps if it lines up with how often the model is actually right, which has to be **measured on labelled data**. "
            "Checkpoints are reported to ship over-confident, so this page also fits a one-number correction (temperature scaling).")
q = st.radio("Question", ["decision", "anomaly", "department", "action", "urgency"], horizontal=True, format_func=str.capitalize)
m = U.get("/metrics/confidence", question=q, min_conf=st.session_state.min_conf)

t = st.columns(6)
t[0].metric("Accuracy", f"{m['accuracy']:.1%}"); t[1].metric("Mean confidence", f"{m['mean_conf']:.2f}"); t[2].metric("Low-confidence share", f"{m['low_conf_share']:.1%}", help=f"Below the sidebar minimum ({st.session_state.min_conf:.2f}).")
t[3].metric("Right when confident", f"{m['acc_confident']:.1%}" if m["acc_confident"] is not None else "-", help="Confidence 0.5 or more.")
t[4].metric("Right when unsure", f"{m['acc_unsure']:.1%}" if m["acc_unsure"] is not None else "-", help="Confidence under 0.5.")
t[5].metric("Calibration error (ECE)", f"{m['ece_before']:.3f}", delta=f"{m['ece_after'] - m['ece_before']:+.3f} after fix", delta_color="inverse", help="Lower is better. Held-out 20% of events.")

a, b = st.columns(2)
with a:
    fig = go.Figure(); fig.add_scatter(x=[0, 1], y=[0, 1], line=dict(color=U.GREY, dash="dot"), name="Perfect")
    for nm, key, col in (("As returned", "rel_before", U.RED), (f"After temperature fix (T={m['temperature']})", "rel_after", U.GREEN)):
        r = m[key]; fig.add_scatter(x=[x["conf"] for x in r], y=[x["acc"] for x in r], mode="lines+markers", name=nm, line=dict(color=col, width=3), marker=dict(size=[6 + min(x["n"], 200) / 20 for x in r]))
    fig.update_layout(title="Reliability curve (held-out events): stated probability vs how often it is right", height=340, margin=dict(l=0, r=0, t=40, b=0), xaxis=dict(title="Probability Laya gave its choice", range=[0, 1]), yaxis=dict(title="How often that choice was right", range=[0, 1]), legend=dict(orientation="h", y=-0.3))
    st.plotly_chart(fig, use_container_width=True)
    st.caption(f"ECE {m['ece_before']:.3f} → {m['ece_after']:.3f} · Brier {m['brier_before']:.3f} → {m['brier_after']:.3f}. Marker size = number of events. Below the diagonal = over-confident. "
               "Temperature scaling is one number; it cannot fix errors that come from noisy labels or missing information.")
with b:
    xs = [i / 20 + .025 for i in range(20)]
    fig = go.Figure(go.Bar(x=xs, y=m["conf_hist"], marker_color=U.BLUE)); fig.add_vline(x=st.session_state.min_conf, line_color=U.AMBER, line_width=3, annotation_text="minimum confidence")
    fig.update_layout(title="How confident is Laya? (0 = flat, 1 = certain)", height=340, margin=dict(l=0, r=0, t=40, b=0), xaxis_title="confidence", yaxis_title="events"); st.plotly_chart(fig, use_container_width=True)

a, b = st.columns(2)
with a:
    bd = [x for x in m["bands"] if x["acc"] is not None]
    fig = go.Figure(go.Bar(x=[x["band"] for x in bd], y=[x["acc"] for x in bd], marker_color=U.BLUE, text=[f"n={x['n']}" for x in bd], textposition="outside"))
    fig.update_layout(title="Accuracy by confidence band (should rise to the right)", height=320, margin=dict(l=0, r=0, t=40, b=0), yaxis=dict(range=[0, 1.1], tickformat=".0%"), xaxis_title="confidence band"); st.plotly_chart(fig, use_container_width=True)
with b:
    fig = go.Figure(); fig.add_scatter(x=m["coverage"], y=m["cov_acc"], mode="lines+markers", line=dict(color=U.BLUE, width=3))
    fig.add_vline(x=m["auto_share"], line_color=U.AMBER, line_width=3, annotation_text=f"your minimum: {m['auto_share']:.0%} auto")
    fig.update_layout(title="Coverage vs accuracy: the more you automate, the lower the accuracy", height=320, margin=dict(l=0, r=0, t=40, b=0), xaxis=dict(title="share decided automatically (most confident first)", tickformat=".0%"), yaxis=dict(title="accuracy of those", tickformat=".0%"))
    st.plotly_chart(fig, use_container_width=True)
st.success(f"At minimum confidence **{st.session_state.min_conf:.2f}**: **{m['auto_share']:.0%}** of events are decided automatically at **{(m['auto_accuracy'] or 0):.1%}** accuracy; "
           f"**{1 - m['auto_share']:.0%}** go to a person. Move the sidebar slider to trade workload against errors.")

sc = m["scatter"]
fig = go.Figure(go.Scatter(x=sc["conf"], y=sc["top"], mode="markers", marker=dict(color=[U.GREEN if o else U.RED for o in sc["ok"]], size=6, opacity=.55)))
fig.add_vline(x=st.session_state.min_conf, line_color=U.AMBER)
fig.update_layout(title="Each dot is an event: green = Laya right, red = wrong", height=320, margin=dict(l=0, r=0, t=40, b=0), xaxis_title="confidence (concentration)", yaxis_title="probability of chosen option")
st.plotly_chart(fig, use_container_width=True)

if q == "decision":
    d = m["drift"]; st.subheader("Drift monitor (drift scenario, rolling 100 events)")
    fig = go.Figure(); fig.add_scatter(x=d["t"], y=d["conf"], name="Mean confidence", line=dict(color=U.BLUE, width=3)); fig.add_scatter(x=d["t"], y=d["acc"], name="Accuracy", line=dict(color=U.RED, width=3))
    fig.add_scatter(x=d["t"], y=d["low"], name="Low-confidence share", line=dict(color=U.AMBER, width=3)); fig.add_hline(y=d["baseline_conf"] * .85, line_dash="dot", line_color=U.GREY, annotation_text="alert line: 15% below normal-day confidence")
    fig.update_layout(height=320, margin=dict(l=0, r=0, t=10, b=0), xaxis_title="seconds", yaxis_range=[0, 1.05], legend=dict(orientation="h", y=-0.3)); st.plotly_chart(fig, use_container_width=True)
    alert = next((t_ for t_, c_ in zip(d["t"], d["conf"]) if c_ < d["baseline_conf"] * .85), None)
    (st.error if alert else st.info)(f"Confidence dropped below the alert line at about {alert:.0f} s: drift is visible from confidence alone, before accuracy can be measured." if alert else "No drift alert.")
