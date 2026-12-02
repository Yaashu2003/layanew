"""Counterfactual lab: make a small change and see whether the suggested action moves."""
import time
import plotly.graph_objects as go
import pandas as pd
import streamlit as st
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import common as U

h = U.setup("Counterfactual lab", "🔬", "change a detail · compare the suggested action")
st.caption("A what-if check shows how the model responds to changed information. It does not prove that a detail causes fraud.")
th = U.th_dict(); S = st.session_state

CASES = U.get("/cases")["cases"]
case_map = {c["case"]: c for c in CASES}
LABELS = {
    "A": "₹48,000 · new payee · 02:14",
    "B": "₹9,000 · new payee · 19:00",
    "C": "₹1,320 · utility bill",
    "E": "Choose a real stream event…",
}
case = st.selectbox("Choose a starting example", list(LABELS), format_func=LABELS.get)
ref = {}
ev = None
if case == "E":
    events = [e for e in U.get("/timeline", scenario="burst", window=0, approve_below=.3, block_above=.8, min_conf=.25)["events"] if e["kind"] != "legit"][:40]
    if not events:
        st.warning("There are no stream events to show.")
        st.stop()
    event_labels = {f"{e['event_id']} · {e['text']}": e["event_id"] for e in events}
    selected_event = st.selectbox("Transaction", list(event_labels))
    ref = {"event_id": event_labels[selected_event]}
    ev = U.get(f"/event/{ref['event_id']}")["event"]
else:
    c = case_map[case]
    ref = {"attrs": {**c["attrs"], "is_credit": 0}, "summary": c["text"]}

orig = U.post("/counterfactual", {**ref, "th": th})
oa = orig["attrs"]
sig = f"{case}:{ref.get('event_id', '')}"
source_attrs = tuple(sorted(oa.items()))
if S.get("cf_sig") != sig or S.get("cf_source_attrs") != source_attrs:
    S.update(cf_sig=sig, cf_amount=int(oa["amount"]), cf_hour=int(oa["hour"]),
             cf_np=bool(oa["new_payee"]), cf_geo=bool(oa["geo_mismatch"]), cf_story=None, cf_flip=None,
             cf_source_attrs=source_attrs)

if case in ("A", "B", "C"):
    captions = {"A": "Make the high-risk payment look safer, one detail at a time.",
                "B": "See what extra signal moves this new-payee payment toward Block.",
                "C": "See what changes make a routine bill look unusual."}
    st.markdown(f"**Guided example** · {captions[case]}")
    if st.button("▶ Play the story", type="primary"):
        story = U.post("/counterfactual/story", {**ref, "case": case, "th": th})
        S["cf_story"] = (sig, story)
        story_steps = [{"title": step["step"], "value": step["outcome"].upper(),
                        "detail": f"Risk {step['p_risk']:.2f}" + (" · decision changed here" if step.get("flipped") else ""),
                        "tone": step["outcome"], "flipped": bool(step.get("flipped"))}
                       for step in story["steps"]]
        U.play_flow(story_steps, delay=1.2)
        flips = [p for p in story["steps"] if p.get("flipped")]
        if flips:
            st.success("Decision changed after: " + "; then ".join(p["step"] for p in flips))
        else:
            st.info("The decision stayed the same through this example.")

with st.expander("Change the transaction details", expanded=True):
    a, b, c, d, e = st.columns([2.5, 2, 1.5, 1.7, 1])
    amount = a.slider("Amount (₹)", 0, 100000, key="cf_amount", step=500)
    hour = b.slider("Hour", 0, 23, key="cf_hour")
    npay = c.checkbox("New payee", key="cf_np")
    geo = d.checkbox("Location mismatch", key="cf_geo")
    if e.button("Reset"):
        S.update(cf_amount=int(oa["amount"]), cf_hour=int(oa["hour"]), cf_np=bool(oa["new_payee"]), cf_geo=bool(oa["geo_mismatch"]))
        st.rerun()

attrs = dict(amount=int(amount), hour=int(hour), new_payee=int(npay), geo_mismatch=int(geo), is_credit=int(oa.get("is_credit", 0)))
changed = [k for k in ("amount", "hour", "new_payee", "geo_mismatch") if attrs[k] != oa[k]]
if ev:
    customer_id = ev["customer_id"]
    now = U.post("/counterfactual", dict(attrs=attrs, customer_id=customer_id, th=th))
    orig = U.post("/counterfactual", dict(attrs=oa, customer_id=customer_id, summary=ev["text"], th=th))
else:
    now = U.post("/counterfactual", dict(attrs=attrs, summary=ref.get("summary"), th=th))
flipped = orig["outcome"] != now["outcome"]

st.markdown("### What changed in the result")
before, arrow, after = st.columns([1, .25, 1])
before.metric("Before", orig["outcome"].capitalize())
before.caption(f"Risk {orig['p_risk']:.2f}")
arrow.markdown("<div style='text-align:center;font-size:2rem;padding-top:0.4rem'>→</div>", unsafe_allow_html=True)
change_in_risk = now["p_risk"] - orig["p_risk"]
after.metric("After", now["outcome"].capitalize(),
             f"{change_in_risk:+.2f} risk" if abs(change_in_risk) > 0.0005 else "No risk change",
             delta_color="inverse" if abs(change_in_risk) > 0.0005 else "off")
after.caption(f"Risk {now['p_risk']:.2f}")
if flipped:
    st.success("The suggested decision changed.")
if changed:
    names = {"amount": "Amount", "hour": "Time", "new_payee": "Payee", "geo_mismatch": "Location"}
    st.write("Changed: " + " · ".join(f"**{names[k]}** {oa[k]} → {attrs[k]}" for k in changed))
else:
    st.caption("Change an amount, time, payee, or location above to compare a what-if version.")

fig = go.Figure()
for outcome, color in (("approve", U.GREEN), ("review", U.AMBER), ("block", U.RED)):
    fig.add_bar(y=[outcome.capitalize()], x=[now["probs"][outcome]], orientation="h", name="After", marker_color=color,
                text=[f"{now['probs'][outcome]:.0%}"], textposition="outside", showlegend=False)
    fig.add_scatter(y=[outcome.capitalize()], x=[orig["probs"][outcome]], mode="markers",
                    marker=dict(symbol="line-ns", size=18, line=dict(width=3, color="#293241")), showlegend=False)
fig.update_layout(height=185, barmode="overlay", margin=dict(l=0, r=30, t=5, b=5),
                  xaxis=dict(range=[0, 1.15], visible=False), yaxis=dict(autorange="reversed"))
st.plotly_chart(fig, use_container_width=True)
st.caption("Colored bars show the changed version. Dark marks show the starting probabilities.")

with st.expander("Other answers from this same request"):
    x, y = st.columns(2)
    x.metric("Fraud signal", "Yes" if now["is_fraud"] else "No", f"P(yes) {now['p_fraud']:.0%}")
    y.metric("Follow-up urgency", now["severity"], f"level {now['severity_score']:.1f} of 3")
    st.caption("These are model scores, not explanations. Application rules decide what action to take.")

with st.expander("Explore more"):
    st.caption("These optional checks use extra model requests. They measure sensitivity, not causation.")
    args = dict(attrs=attrs, th=th) if not ev else dict(attrs=attrs, customer_id=ev["customer_id"], th=th)
    sens_stamp = (sig, tuple(sorted(attrs.items())), tuple(sorted(th.items())))
    if st.button("Show which single detail changes risk most"):
        S["cf_sens"] = (sens_stamp, U.post("/counterfactual/sensitivity", args))
    if S.get("cf_sens") and S["cf_sens"][0] == sens_stamp:
        variants = S["cf_sens"][1]["variants"]
        variants = sorted(variants, key=lambda v: abs(v["d_p_risk"]), reverse=True)
        st.dataframe(pd.DataFrame([{"Detail": v["change"].replace("_", " ").title(), "Risk change": f"{v['d_p_risk']:+.2f}", "What-if": str(v["to"])} for v in variants]), hide_index=True, use_container_width=True)
    if st.button("Find a small change that flips the decision"):
        S["cf_flip"] = (sens_stamp, U.post("/counterfactual/smallest-flip", args))
    if S.get("cf_flip") and S["cf_flip"][0] == sens_stamp:
        flips = S["cf_flip"][1]["top"]
        if flips:
            best = flips[0]
            st.success("Try: " + " · ".join(f"{c['attr'].replace('_', ' ')} {c['from']} → {c['to']}" for c in best["changes"]) + f" → {best['outcome'].capitalize()}")
        else:
            st.info("No single or paired change in the search flipped this decision.")

st.caption("Synthetic demo data · the mock is a stand-in for Laya. Each changed version is a separate model request.")

st.divider()
st.subheader("Text and information counterfactuals")
st.caption("These probes change language or reveal one context fact at a time. They measure sensitivity, not causation.")
tab_text, tab_info = st.tabs(["Ticket wording", "Missing information"])

with tab_text:
    ticket_text = st.text_area("Ticket to probe", "My payment is stuck and was debited twice. Please refund urgently.", key="cf_ticket_text")
    ticket_questions = st.multiselect("Questions to compare", ["department", "action", "urgency"], default=["department", "action", "urgency"], key="cf_ticket_questions")
    if st.button("▶ Play wording simulation", key="run_text_cf", type="primary"):
        if not ticket_questions:
            st.warning("Choose at least one question.")
        elif not ticket_text.strip():
            st.warning("Enter a ticket message.")
        else:
            with st.spinner("Comparing text variants…"):
                S["cf_text_result"] = U.post("/counterfactual/text", {"text": ticket_text.strip(), "questions": ticket_questions})
                S["cf_text_animate"] = True
    tr = S.get("cf_text_result")
    if tr:
        st.caption(f"{tr['usage']['requests']} requests · {tr['usage']['model_calls']} model calls · {tr['usage']['cache_hits']} cache hits")
        if not tr["variants"]:
            st.info("No supported phrase was present, so no wording variants were generated.")
        else:
            vi = st.selectbox("Choose a wording change", range(len(tr["variants"])),
                              format_func=lambda i: tr["variants"][i]["edit"], key="cf_text_variant")
            variant = tr["variants"][vi]
            changed = [f"{q}: {z['from']} → {z['to']}" for q, z in variant["comparison"].items()]
            text_steps = [
                {"title": "Original ticket", "value": tr["original_text"]},
                {"title": "One phrase changed", "value": variant["edit"], "detail": variant["text"]},
                {"title": "Laya’s routing", "value": " · ".join(changed),
                 "detail": "Green means the answer stayed the same; a flip means the suggestion changed."},
            ]
            replay_text = st.button("▶ Play these 3 steps", key="replay_text_cf")
            if S.pop("cf_text_animate", False) or replay_text:
                U.play_flow(text_steps, delay=1.25)
            else:
                U.flow(text_steps)
            qid = st.selectbox("See probability change for", list(tr["original_answers"]), key="cf_text_question")
            before = tr["original_answers"][qid]
            after = variant["answers"][qid]
            a, b = st.columns(2)
            a.metric(f"Before · {qid}", before["choice"])
            a.caption(f"Confidence {before['confidence']:.0%}")
            b.metric(f"After · {qid}", after["choice"],
                     "Answer changed" if before["choice"] != after["choice"] else "Same answer")
            b.caption(f"Confidence {after['confidence']:.0%}")
            options = list(before["probabilities"])
            fig = go.Figure()
            fig.add_bar(name="Before", y=options, x=[before["probabilities"][o] for o in options], orientation="h", marker_color="#aab4c3")
            fig.add_bar(name="After", y=options, x=[after["probabilities"].get(o, 0) for o in options], orientation="h", marker_color=U.BLUE)
            fig.update_layout(barmode="group", height=max(210, 48 * len(options)), xaxis=dict(range=[0, 1], title="Model score"),
                              yaxis=dict(autorange="reversed"), margin=dict(l=10, r=15, t=25, b=15), legend=dict(orientation="h"))
            st.plotly_chart(fig, use_container_width=True)
        st.caption(tr["interpretation"])

with tab_info:
    st.write("Start with a hypothetical prompt that hides the customer context, then add one known fact per request.")
    if st.button("▶ Play information simulation", key="run_info_cf", type="primary"):
        body = {"attrs": attrs, "customer_id": ev["customer_id"] if ev else None, "summary": ref.get("summary")}
        with st.spinner("Adding context facts one at a time…"):
            S["cf_info_result"] = U.post("/counterfactual/information", body)
            S["cf_info_animate"] = True
    ir = S.get("cf_info_result")
    if ir:
        st.caption(f"Starting answer: **{ir['masked_answer']['choice']}** · confidence {ir['masked_answer']['confidence']:.0%} · {ir['usage']['requests']} requests")
        facts = ir["variants"]
        selected = st.selectbox("Add one fact", range(len(facts)), format_func=lambda i: facts[i]["fact"], key="cf_info_fact")
        fact = facts[selected]
        info_steps = [
            {"title": "Start with limited context", "value": ir["masked_answer"]["choice"], "detail": f"Payment details only · confidence {ir['masked_answer']['confidence']:.0%}."},
            {"title": "Reveal one known fact", "value": fact["fact"], "detail": str(fact["value"])},
            {"title": "Ask Laya again", "value": fact["to"], "detail": f"Confidence {ir['masked_answer']['confidence'] + fact['confidence_shift']:.0%}."},
            {"title": "Compare the answers", "value": "Answer changed" if fact["flipped"] else "Same answer", "detail": f"{fact['from']} → {fact['to']} · sensitivity check, not proof of cause."},
        ]
        replay_info = st.button("▶ Play these 4 steps", key="replay_info_cf")
        if S.pop("cf_info_animate", False) or replay_info:
            U.play_flow(info_steps, delay=1.15)
        else:
            U.flow(info_steps)
        names = ["No customer facts"] + [v["fact"] for v in facts]
        shifts = [0.0] + [v["confidence_shift"] for v in facts]
        colors = ["#aab4c3"] + [U.GREEN if not v["flipped"] else U.AMBER for v in facts]
        fig = go.Figure(go.Bar(x=shifts, y=names, orientation="h", marker_color=colors,
                               text=[f"{v:+.0%}" for v in shifts], textposition="outside", cliponaxis=False))
        fig.add_vline(x=0, line_color="#788392", line_width=1)
        fig.update_layout(title="How each fact shifts confidence", height=260, xaxis=dict(title="Confidence change", tickformat=".0%"),
                          yaxis=dict(autorange="reversed"), margin=dict(l=15, r=35, t=40, b=15))
        st.plotly_chart(fig, use_container_width=True)
        st.caption(ir["interpretation"])
