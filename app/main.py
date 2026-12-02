"""Local FastAPI bridge for the Laya Decision Desk. Docs at /docs."""
import json
from typing import Any, Optional
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
from . import features as F, policy as P, anomaly as AN, counterfactual as CF, sim
from . import text_counterfactual as TCF
from .gateway import gateway, stats_if_initialized
from . import case_store as Cases
from . import ops_store as Ops

app = FastAPI(title="Laya Decision Desk API", version="1.0",
              description="Application layer around a decision model (Laya, or a clearly-labelled mock). The model answers; the application carries out the decision.")


class Th(BaseModel):
    approve_below: float = 0.30
    block_above: float = 0.80
    min_conf: float = 0.25
    flag_line: float = 0.50
    confident_at: float = 0.40
    def d(self): return self.model_dump()


class EventRef(BaseModel):
    event_id: Optional[str] = None
    attrs: Optional[dict] = None          # amount, hour, new_payee, geo_mismatch, is_credit
    customer_id: Optional[str] = None
    summary: Optional[str] = None
    history_days_override: Optional[int] = Field(None, ge=0, le=36500)
    th: Th = Th()
    amount_grid: Optional[list[int]] = None


def resolve(r: EventRef):
    """Return (attrs, baseline, summary, truth-row-or-None)."""
    if r.event_id:
        tx = F.transactions(); row = tx[tx.event_id == r.event_id]
        if row.empty: raise HTTPException(404, "unknown event_id")
        e = row.iloc[0]; base = F.baseline_of(e.customer_id)
        if r.history_days_override is not None: base["history_days"] = r.history_days_override
        return F.attrs_of(e), base, r.summary or e.text, e
    if not r.attrs: raise HTTPException(422, "give event_id or attrs")
    a = {"is_credit": 0, **r.attrs}
    base = F.baseline_of(r.customer_id)
    if r.history_days_override is not None: base["history_days"] = r.history_days_override
    return a, base, r.summary, None


@app.get("/health")
def health():
    s = stats_if_initialized()
    # Health must remain available even when optional numerical backends such as
    # scikit-learn's native Isolation Forest extension cannot load on a machine.
    try:
        meta = json.loads(sim.CACHE.read_text(encoding="utf-8"))["meta"]
    except (OSError, KeyError, ValueError):
        meta = {"adapter": s["adapter"], "simulated": s["simulated"]}
    return dict(status="ok", cache_adapter=meta["adapter"], cache_simulated=meta["simulated"], **s)

@app.post("/warmup")
def warmup():
    """The launcher loads the one Laya checkpoint used by this English-first console."""
    try:
        return gateway().warmup()
    except Exception as exc:
        raise HTTPException(503, f"Decision model could not start ({type(exc).__name__}). Check runtime/api-error.log.")


@app.get("/options")
def options(): return F.option_sets()


@app.get("/cases")
def cases(): return F.cases()

@app.get("/tickets")
def tickets(status: Optional[str] = None, limit: int = 250):
    rows=Cases.list_cases(limit)
    return [x for x in rows if status is None or x["status"]==status]

@app.get("/tickets/sample")
def tickets_sample(n: int = 8, seed: Optional[int] = None):
    return F.tickets().sample(n, random_state=seed)[["ticket_id", "customer_id", "text", "label_dept", "label_action", "label_urgency", "ambiguous"]].to_dict("records")

@app.get("/tickets/{ticket_id}")
def ticket_detail(ticket_id: str):
    row=Cases.get(ticket_id)
    if not row: raise HTTPException(404,"unknown ticket")
    return {**row,"history":Cases.versions(ticket_id)}

@app.get("/tickets/{ticket_id}/history")
def ticket_history(ticket_id: str):
    row=Cases.get(ticket_id)
    if not row: raise HTTPException(404,"unknown ticket")
    customer=row.get("customer","");tx=F.transactions()
    history=tx[tx.customer_id.eq(customer)].sort_values("ts",ascending=False).head(30) if customer else tx.head(0)
    return {"customer_id":customer,"transactions":history[["event_id","ts","amount","text","truth_decision"]].to_dict("records")}

class TicketAction(BaseModel):
    action: str
    actor: str = "Operations"
    reason: str = ""
    team: Optional[str] = None
    destination: Optional[str] = None
    note: str = ""
    reference: Optional[str] = None
    requested_resolution: Optional[str] = None
    evidence_summary: Optional[str] = None
    evidence_files: list[str] = Field(default_factory=list)

@app.post("/tickets/{ticket_id}/action")
def ticket_action(ticket_id: str,r: TicketAction):
    if r.action not in ("Approve","Reject","Escalate","Reroute","Add note"):
        raise HTTPException(422,"unsupported ticket action")
    if r.action in ("Reject","Reroute") and not r.reason.strip(): raise HTTPException(422,"a reason is required")
    status={"Approve":"Resolved","Reject":"Resolved","Escalate":"In progress","Reroute":"In progress"}.get(r.action)
    saved=Cases.update(ticket_id,status=status,reviewer=r.actor,note=(r.reason+" "+r.note).strip() or None)
    if not saved: raise HTTPException(404,"unknown ticket")
    Ops.audit(ticket_id,r.action,r.actor,r.reason,{
        "team":r.team,"destination":r.destination,"note":r.note,"reference":r.reference,
        "requested_resolution":r.requested_resolution,"evidence_summary":r.evidence_summary,
        "evidence_files":r.evidence_files,
    })
    return saved

@app.get("/blocks")
def list_blocks(limit: int = 1000):
    if not Ops.blocks(1):
        tx=F.transactions()
        for e in tx[tx.truth_decision.eq("block")].to_dict("records"):
            pat=e.get("pattern");reason="Looks like card testing" if pat=="card_testing" else "Unusual location" if e.get("geo_mismatch") else "Night-time" if int(e.get("hour",12))<5 else "New payee + large amount"
            Ops.block(e["event_id"],e.get("customer_id","Unknown"),e.get("amount",0),reason,e)
    return Ops.blocks(limit)

@app.get("/blocks/reasons")
def block_reasons():
    return [{"code":"new_payee_large","label":"New payee + large amount","meaning":"A new recipient and an amount outside the usual range."},{"code":"unusual_location","label":"Unusual location","meaning":"The payment location differs from the customer's usual pattern."},{"code":"night_time","label":"Night-time","meaning":"The payment arrived outside the customer's usual hours."},{"code":"rapid_repeats","label":"Rapid repeated payments","meaning":"Several payments arrived close together."},{"code":"card_testing","label":"Looks like card testing","meaning":"Small test payments may precede a larger payment."}]

class BlockAction(BaseModel):
    action: str
    actor: str = "Operations"
    reason: str = Field(min_length=1)
    team: Optional[str] = None
    destination: Optional[str] = None

class PaymentAction(BaseModel):
    action: str
    actor: str = "Operations"
    reason: str = Field(min_length=1)

@app.post("/payments/{payment_id}/action")
def payment_action(payment_id: str, r: PaymentAction):
    if r.action not in ("Approve", "Review", "Reject"):
        raise HTTPException(422, "action must be Approve, Review, or Reject")
    Ops.audit(payment_id, r.action, r.actor, r.reason, {"source": "payment_review"})
    return {"ok": True, "payment_id": payment_id, "action": r.action}

@app.post("/blocks/{payment_id}/action")
def block_action(payment_id: str,r: BlockAction):
    if r.action not in ("Release","Keep blocked","Close case","Escalate","Watch","Hold all payments","Freeze account","Unfreeze account","Contact customer","Dismiss"):
        raise HTTPException(422,"unsupported blocked-payment action")
    if r.action=="Release": Ops.block_action(payment_id,"Released",r.actor,r.reason)
    elif r.action=="Close case": Ops.block_action(payment_id,"Closed (payment remains blocked)",r.actor,r.reason)
    else: Ops.audit(payment_id,r.action,r.actor,r.reason,{"team":r.team,"destination":r.destination})
    return {"ok":True,"action":r.action,"payment_id":payment_id}

@app.get("/users/{user_id}/blocks")
def user_blocks(user_id: str): return [x for x in list_blocks(10000) if x.get("customer")==user_id]

@app.get("/users/{user_id}/history")
def user_history(user_id: str, limit: int = 100):
    tx=F.transactions()
    history=tx[tx.customer_id.astype(str).eq(user_id)].sort_values("ts",ascending=False).head(max(1,min(limit,500)))
    columns=[c for c in ("event_id","ts","amount","kind","pattern","text") if c in history.columns]
    return {"customer_id":user_id,"transactions":history[columns].to_dict("records")}

@app.post("/blocks/{payment_id}/counterfactual")
def blocked_counterfactual(payment_id: str):
    attrs,baseline,summary,_=resolve(EventRef(event_id=payment_id))
    return CF.sensitivity(attrs,baseline,summary=summary)

@app.post("/users/{user_id}/action")
def user_action(user_id: str,r: BlockAction):
    if r.action not in ("Watch","Hold all payments","Freeze account","Contact customer","Dismiss","Unfreeze account"):
        raise HTTPException(422,"unsupported user action")
    Ops.audit(user_id,r.action,r.actor,r.reason)
    return {"ok":True,"user":user_id,"action":r.action}

@app.get("/audit")
def audit_log(limit: int = 1000): return Ops.audit_rows(limit)

@app.get("/models")
def models():
    path=F.DATA.parent.parent/"models"/"registry.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"live":"v1","versions":[]}


# ------------------------------------------------------------------ section 1
@app.get("/timeline")
def timeline(scenario: str = "normal", approve_below: float = 0.30, block_above: float = 0.80, min_conf: float = 0.25,
             timeout: bool = False, service_s: float = 6.0, window: int = 0):
    return sim.timeline(scenario, dict(approve_below=approve_below, block_above=block_above, min_conf=min_conf), timeout, service_s, window)


@app.get("/event/{event_id}")
def event(event_id: str, flag_line: float = 0.5):
    tx, _, _ = sim.frames(); r = tx[tx.event_id == event_id]
    if r.empty: raise HTTPException(404)
    e = r.iloc[0]; base = F.baseline_of(e.customer_id); a = F.attrs_of(e)
    return dict(event=e[["event_id", "text", "kind", "pattern", "truth_decision", "truth_anomaly", "customer_id", "scenario"]].to_dict(), attrs=a, baseline=base,
                stat_score=AN.stat_score(a, base), if_score=float(e.if_score), decision=dict(choice=e.dec, probs=dict(zip(("Approve", "Review", "Block"), e.dec_probs)),
                confidence=float(e.dec_conf), p_risk=float(e.p_risk)), anomaly=dict(choice=e.anom, probs=dict(zip(("Normal", "Unusual", "Suspicious", "Insufficient information"), e.anom_probs)), confidence=float(e.anom_conf)))


# ------------------------------------------------------------------ section 2
class DecideReq(BaseModel):
    text: str
    customer_id: Optional[str] = None
    questions: list[str] = ["department", "action", "urgency"]
    custom: Optional[dict] = None          # {"question": "...", "options": {"label": "description"}}
    shuffle_seed: Optional[int] = None
    case_id: Optional[str] = None

@app.post("/decide/payment")
def decide_payment(r: EventRef):
    attrs, baseline, summary, _ = resolve(r)
    state = F.tx_state(attrs, baseline, summary)
    result = gateway().decide(state, F.questions(["decision"]), tag="payment")
    answer = result["answers"]["decision"]
    route = P.route(answer, r.th.d())
    return {"laya": answer, **route, "routing": result.get("routing"), "ms": result["ms"], "cache_hit": result["cache_hit"]}


class PaymentDecisionBatch(BaseModel):
    items: list[EventRef] = Field(min_length=1, max_length=100)


@app.post("/decide/payment/batch")
def decide_payment_batch(r: PaymentDecisionBatch):
    """Score the live synthetic transaction stream as a real Laya batch."""
    payload = []
    for item in r.items:
        attrs, baseline, summary, _ = resolve(item)
        payload.append({"state": F.tx_state(attrs, baseline, summary),
                        "questions": F.questions(["decision"])})
    results = gateway().decide_batch(payload, tag="payment-stream")
    out = []
    for result in results:
        answer = result["answers"]["decision"]
        route = P.route(answer, r.items[len(out)].th.d())
        out.append({"laya": answer, **route, "routing": result.get("routing"),
                    "ms": result["ms"], "cache_hit": result["cache_hit"]})
    return out


@app.post("/decide/ticket")
def decide_ticket(r: DecideReq):
    q = F.questions(r.questions, r.custom)
    if r.shuffle_seed is not None:
        import random
        rng = random.Random(r.shuffle_seed)
        for k, v in q.items():
            if v["type"] == "choice":
                items = list(v["criteria"].items()); rng.shuffle(items); v["criteria"] = dict(items)
    res = gateway().decide({"body": r.text}, q, tag="ticket")
    request=dict(state={"body": r.text}, questions=q)
    saved=(Cases.update(r.case_id,ticket=r.text,request=request,answer=res) if r.case_id else Cases.create(r.text,request,res,customer=r.customer_id or ""))
    if not saved: raise HTTPException(404,"unknown case")
    return dict(request=request, **res, case_id=saved["id"], case_version=saved["version"])


class CaseUpdate(BaseModel):
    status: Optional[str] = None
    reviewer: Optional[str] = None
    note: Optional[str] = None
    ticket: Optional[str] = None
    request: Optional[dict] = None
    answer: Optional[dict] = None

@app.get("/cases/inbox")
def case_inbox(): return Cases.list_cases()

@app.get("/cases/{case_id}/versions")
def case_versions(case_id: str):
    if not Cases.get(case_id): raise HTTPException(404,"unknown case")
    return Cases.versions(case_id)

@app.patch("/cases/{case_id}")
def case_update(case_id: str, r: CaseUpdate):
    if r.status not in (None,"Needs review","In progress","Resolved"):
        raise HTTPException(422,"status must be Needs review, In progress, or Resolved")
    saved=Cases.update(case_id,**r.model_dump())
    if not saved: raise HTTPException(404,"unknown case")
    return saved


@app.get("/metrics/tickets")
def m_tickets(): return sim.ticket_metrics()


@app.get("/eval/option-count")
def e_opt(n: int = 200): return dict(rows=sim.option_count_eval(n), usage=gateway().stats())


@app.get("/eval/order-bias")
def e_ord(n: int = 150): return sim.order_bias_eval(n)


@app.get("/eval/ticket-benchmark")
def ticket_benchmark():
    path = F.DATA.parent / "runtime" / "ticket_benchmark.json"
    if not path.exists():
        return {"available": False}
    import json
    return {"available": True, **json.loads(path.read_text(encoding="utf-8"))}


# ------------------------------------------------------------------ section 3
@app.get("/metrics/confidence")
def m_conf(question: str = "decision", min_conf: float = 0.25):
    if question not in sim.QTAB: raise HTTPException(422, "question must be one of " + ", ".join(sim.QTAB))
    return sim.confidence_metrics(question, min_conf)


# ------------------------------------------------------------------ section 4
@app.get("/cold-customer")
def cold_customer():
    c = F.customers(); return dict(customer_id=c[c.history_days < 30].index[0])


@app.get("/metrics/anomaly")
def m_anom(flag_line: float = 0.5, confident_at: float = 0.40, min_conf: float = 0.25):
    return sim.anomaly_metrics(flag_line, dict(confident_at=confident_at, min_conf=min_conf))


@app.get("/eval/cold-anomaly")
def cold_anomaly_report():
    path = F.DATA.parent / "runtime" / "cold_anomaly_200.json"
    if not path.exists():
        return {"available": False}
    import json
    report = json.loads(path.read_text(encoding="utf-8"))
    return {"available": True, **{k: v for k, v in report.items() if k != "events"}}


@app.post("/anomaly")
def anomaly(r: EventRef):
    a, base, summ, row = resolve(r); th = r.th.d()
    st = F.tx_state(a, base, summ)
    res = gateway().decide(st, F.questions(["anomaly"]), tag="anomaly")
    an = res["answers"]["anomaly"]; ss = AN.stat_score(a, base); flag = ss >= th["flag_line"]
    if_mode, if_reason = AN.iforest_mode()
    return dict(stat_score=ss, if_score=AN.iforest_score(a, base), iforest_mode=if_mode, iforest_note=if_reason,
                flagged=flag, laya=an, combined=P.combine(flag, an, th), baseline=base,
                z=round(AN.robust_z(a["amount"], base, a.get("is_credit")), 2), request=dict(state=st), ms=res["ms"], cache_hit=res["cache_hit"])


# ------------------------------------------------------------------ section 5
@app.post("/counterfactual")
def cf_eval(r: EventRef):
    a, base, summ, _ = resolve(r); return CF.evaluate(a, base, r.th.d(), summ)


@app.post("/counterfactual/sensitivity")
def cf_sens(r: EventRef):
    a, base, summ, _ = resolve(r); return CF.sensitivity(a, base, r.th.d(), summ)


class StoryReq(EventRef):
    case: Optional[str] = None
    steps: Optional[list] = None


@app.post("/counterfactual/story")
def cf_story(r: StoryReq):
    a, base, summ, _ = resolve(r); steps = r.steps or CF.STORIES.get(r.case or "")
    if not steps: raise HTTPException(422, "give steps or a case A/B/C")
    return CF.story(a, base, steps, r.th.d(), summ)


@app.post("/counterfactual/smallest-flip")
def cf_flip(r: EventRef):
    a, base, summ, _ = resolve(r); return CF.smallest_flip(a, base, r.th.d(), summ, r.amount_grid)


@app.post("/counterfactual/heatmap")
def cf_heat(r: EventRef):
    a, base, summ, _ = resolve(r); return CF.heatmap(a, base, r.th.d())


@app.post("/counterfactual/information")
def cf_information(r: EventRef):
    a, base, summ, _ = resolve(r)
    return CF.information_sensitivity(a, base, summ)


class TextCFReq(BaseModel):
    text: str = Field(min_length=1)
    questions: list[str] = ["department", "action", "urgency"]


@app.post("/counterfactual/text")
def cf_text(r: TextCFReq):
    if not r.questions or any(q not in F.TICKET_QUESTIONS for q in r.questions):
        raise HTTPException(422, "questions must be selected from " + ", ".join(F.TICKET_QUESTIONS))
    return TCF.evaluate(r.text, r.questions)


@app.get("/counterfactual/golden")
def cf_golden(approve_below: float = 0.30, block_above: float = 0.80, min_conf: float = 0.25):
    key = tuple(sorted(dict(approve_below=approve_below, block_above=block_above, min_conf=min_conf).items()))
    return sim.golden_eval(key)


# ------------------------------------------------------------------ console
@app.get("/console/stats")
def c_stats(): return gateway().stats()


@app.get("/console/calls")
def c_calls(n: int = 15, detail: bool = False):
    out = []
    for c in list(gateway().recent)[:n]:
        out.append(c if detail else {k: c[k] for k in ("ts", "tag", "adapter", "nq", "ms", "hit")})
    return out


@app.post("/console/reset")
def c_reset(): gateway().reset_counters(); gateway().cache.clear(); return {"ok": True}
