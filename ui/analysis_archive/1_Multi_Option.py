"""Ticket triage: ask several small questions about one support message."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import common as U

h = U.setup("Ticket triage", "🎫", "one ticket in · clear routing suggestions out")
st.markdown("### One ticket, three answers")
st.write("Start with the sample double-charge message or write your own. The app asks the model to suggest a team, next step, and urgency; a person confirms the recommendation before action.")
st.caption("Demo story: the message and answer choices go in → the model scores each choice → the app displays the strongest suggestions → a support person checks and acts on them.")

ROUTE = {"Billing": "Billing queue", "Technical": "Tech support", "Account": "Accounts team", "Other": "General desk"}
NEXT = {"No action": "Send a standard reply", "Request info": "Ask the customer for details", "Escalate": "Send to a senior agent", "Refund": "Open a refund case"}
SAMPLES = U.get("/tickets/sample", n=14, seed=11)

with st.form("ticket_triage"):
    pick = st.selectbox("Start with a sample ticket (or write your own)", ["Write my own"] + [f"{x['ticket_id']} · {x['text']}" for x in SAMPLES])
    sample = next((x for x in SAMPLES if pick.startswith(x["ticket_id"])), None)
    ticket = st.text_area("Ticket message", value=sample["text"] if sample else "My account was debited twice for the same payment. Please fix this today.", height=95)

    with st.expander("Add a question or change its options"):
        st.caption("Write one option per line as **Label: when to choose it**. Give the model at least two options.")
        custom_on = st.checkbox("Ask one extra question")
        custom_question = st.text_input("Extra question", "Which team should own this ticket?")
        custom_text = st.text_area("Options", "Card services: lost, stolen or blocked cards\nLoans desk: EMI, interest or loan questions\nFraud desk: unauthorised activity or chargebacks\nOther: anything else", height=100)

    submitted = st.form_submit_button("Analyze ticket", type="primary", use_container_width=True)

if submitted:
    if not ticket.strip():
        st.warning("Add a ticket message first.")
    else:
        options = {}
        if custom_on:
            for line in custom_text.splitlines():
                if ":" in line:
                    label, description = line.split(":", 1)
                    if label.strip() and description.strip():
                        options[label.strip()] = description.strip()
            if len(options) < 2:
                st.error("Add at least two options in the format Label: description.")
                st.stop()
        with st.spinner("Reading the ticket…"):
            result = U.post("/decide/ticket", dict(text=ticket.strip(), questions=["department", "action", "urgency"],
                                                   custom=dict(question=custom_question.strip(), options=options) if custom_on else None))
        st.session_state["ticket_triage_result"] = {"result": result, "sample": sample, "ticket": ticket.strip()}

saved = st.session_state.get("ticket_triage_result")
if saved:
    result, sample = saved["result"], saved["sample"]
    ans = result["answers"]
    st.markdown("### Suggested handling")
    dept = ans["department"]["choice"]
    action = ans["action"]["choice"]
    urgency = ans["urgency"]["choice"]
    rows = [("Team", ROUTE.get(dept, dept)), ("Next step", NEXT.get(action, action)), ("Urgency", f"{urgency} · follow up {U.URGENCY_SLA.get(urgency, 'according to team policy')}")]
    if "custom" in ans:
        rows.append((custom_question if custom_on else "Extra question", ans["custom"]["choice"]))
    st.dataframe(pd.DataFrame(rows, columns=["Question", "Suggested answer"]), hide_index=True, use_container_width=True)
    st.caption(f"{len(ans)} answers in one request · confidence is shown per answer · {'simulated' if h['simulated'] else 'measured'} model time {result['ms']} ms")

    custom_label = next((q for q in ans if q not in ("department", "action", "urgency")), None)
    flow_steps = [
        {"title": "1 · Ticket arrives", "value": saved["ticket"], "detail": "Input: the customer's message."},
        {"title": "2 · Model compares options", "value": f"{len(ans)} suggestions", "detail": "Input: message + option descriptions. Output: selected choices and scores."},
        {"title": "3 · App prepares a route", "value": f"{ROUTE.get(dept, dept)} → {NEXT.get(action, action)}", "detail": f"Output: proposed urgency {urgency}; this is a recommendation."},
        {"title": "4 · Person handles it", "value": "Review, confirm, or change", "detail": "A support person verifies the route and takes the customer-facing action."},
    ]
    if custom_label:
        flow_steps[2]["detail"] += f" · {custom_label}: {ans[custom_label]['choice']}"
    st.markdown("### ▶ Play the ticket pipeline")
    st.caption("Play the four steps: message in → model suggestions → proposed route → person reviews and acts.")
    if st.button("▶ Play routing", key="ticket_flow_play", type="primary"):
        U.play_flow(flow_steps, delay=0.95)
    else:
        U.flow(flow_steps)

    question_names = {"department": "Team", "action": "Next step", "urgency": "Urgency"}
    selected = st.selectbox("See how the options scored", list(ans), format_func=lambda q: question_names.get(q, custom_question if custom_on else "Extra question"))
    answer = ans[selected]
    fig = go.Figure(go.Bar(x=list(answer["probabilities"].values()), y=list(answer["probabilities"].keys()), orientation="h",
                           marker_color=[U.BLUE if x == answer["choice"] else "#d8dee9" for x in answer["probabilities"]],
                           text=[f"{p:.0%}" for p in answer["probabilities"].values()], textposition="outside", cliponaxis=False))
    fig.update_layout(height=max(150, 55 * len(answer["probabilities"])), margin=dict(l=0, r=35, t=8, b=0),
                      xaxis=dict(range=[0, 1.15], visible=False), yaxis=dict(autorange="reversed"), showlegend=False)
    st.plotly_chart(fig, use_container_width=True)
    st.caption(f"Highlighted option: **{answer['choice']}** · confidence {answer['confidence']:.0%}. Confidence is certainty, not a reason or a guarantee of correctness.")

    if sample:
        st.caption("This sample has synthetic reference labels. They are useful for a demo, not a measure of real bank performance.")
    with st.expander("What was sent to the model"):
        st.json(result["request"])
    st.caption("The model returns choices and scores, not explanations. A real support workflow should let a person review uncertain tickets.")

st.divider()
st.subheader("Held-out benchmark: Laya vs TF-IDF")
benchmark = U.get("/eval/ticket-benchmark")
if not benchmark["available"]:
    st.info("No benchmark report yet. From the project folder, run `DS_ADAPTER=laya python scripts/benchmark_tickets.py`. It evaluates a stratified held-out split against TF-IDF + logistic regression trained with 50, 100, or all available labels.")
else:
    st.caption(f"Zero-shot Laya on {benchmark['n']} tickets; stratified 80/20 split, seed {benchmark['seed']}. All values are held-out results.")
    for q, result in benchmark["questions"].items():
        st.markdown(f"**{q.title()}**")
        rows = [{"Method": "Laya · zero-shot", **result["laya_zero_shot"]}]
        rows.extend({"Method": f"TF-IDF · {n}", **m} for n, m in result["baseline"].items())
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    st.caption("Calibration uses multiclass Brier score and top-confidence ECE. Synthetic ticket labels are illustrative, not production accuracy.")

with st.expander("Option-count sensitivity (live model calls)"):
    st.caption("Restricts the department choices to 2, 3, then 4 while always retaining the true label. No baseline retraining is involved.")
    option_n = st.slider("Tickets to sample for each option count", 10, 100, 25, 5, key="ticket_option_n")
    if st.button("Run option-count comparison", key="ticket_option_eval"):
        with st.spinner("Testing option counts…"):
            S = st.session_state
            S["ticket_option_result"] = U.call("GET", "/eval/option-count", params={"n": option_n})
    option_result = st.session_state.get("ticket_option_result")
    if option_result:
        st.dataframe(pd.DataFrame(option_result["rows"]), hide_index=True, use_container_width=True)
        st.caption(f"{option_result['usage']['model_calls']} model calls · labels and options are synthetic demo data.")
