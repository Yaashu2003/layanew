"""Persistent ticket inbox and immutable decision history (SQLite)."""
import json, sqlite3, time, uuid
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "runtime" / "cases.db"

def connect():
    DB.parent.mkdir(exist_ok=True)
    c=sqlite3.connect(DB, timeout=20); c.row_factory=sqlite3.Row
    c.execute("""create table if not exists cases(id text primary key, created real not null, updated real not null,
      customer text not null, status text not null, version integer not null, current_json text not null)""")
    c.execute("""create table if not exists case_versions(id integer primary key autoincrement, case_id text not null,
      version integer not null, created real not null, ticket text not null, request_json text not null,
      answer_json text not null, reviewer text, note text, unique(case_id,version))""")
    c.commit(); return c

def create(ticket, request, answer, customer=""):
    cid=uuid.uuid4().hex[:12]; now=time.time(); current={"ticket":ticket,"request":request,"answer":answer}
    with connect() as c:
        c.execute("insert into cases values(?,?,?,?,?,?,?)",(cid,now,now,customer,"Needs review",1,json.dumps(current)))
        c.execute("insert into case_versions(case_id,version,created,ticket,request_json,answer_json) values(?,?,?,?,?,?)",(cid,1,now,ticket,json.dumps(request),json.dumps(answer)))
    return get(cid)

def get(cid):
    with connect() as c:
        row=c.execute("select * from cases where id=?",(cid,)).fetchone()
        if not row:return None
        d=dict(row); d.update(json.loads(d.pop("current_json"))); return d

def list_cases(limit=250):
    with connect() as c: ids=[r[0] for r in c.execute("select id from cases order by updated desc limit ?",(limit,))]
    return [get(i) for i in ids]

def update(cid, status=None, reviewer=None, note=None, ticket=None, request=None, answer=None):
    now=time.time()
    with connect() as c:
        row=c.execute("select * from cases where id=?",(cid,)).fetchone()
        if not row:return None
        d=dict(row); current=json.loads(d["current_json"]); version=d["version"]
        changed=any(x is not None for x in (ticket,request,answer))
        if changed:
            version+=1; current.update({k:v for k,v in (("ticket",ticket),("request",request),("answer",answer)) if v is not None})
            c.execute("insert into case_versions(case_id,version,created,ticket,request_json,answer_json,reviewer,note) values(?,?,?,?,?,?,?,?)",
              (cid,version,now,current["ticket"],json.dumps(current["request"]),json.dumps(current["answer"]),reviewer,note))
        elif reviewer is not None or note is not None:
            c.execute("update case_versions set reviewer=coalesce(?,reviewer),note=coalesce(?,note) where case_id=? and version=?",(reviewer,note,cid,version))
        c.execute("update cases set updated=?,status=coalesce(?,status),version=?,current_json=? where id=?",(now,status,version,json.dumps(current),cid))
    return get(cid)

def versions(cid):
    with connect() as c:return [dict(r) for r in c.execute("select version,created,ticket,request_json,answer_json,reviewer,note from case_versions where case_id=? order by version",(cid,))]
