"""SQLite records for operator actions and blocked payment releases."""
import json, sqlite3, time, uuid
from pathlib import Path

DB=Path(__file__).resolve().parent.parent/"runtime"/"ops.db"

def connect():
    DB.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(DB,timeout=20);c.row_factory=sqlite3.Row
    c.execute("create table if not exists audit(id text primary key, at real, actor text, item text, action text, reason text, details text)")
    c.execute("create table if not exists blocks(id text primary key, customer text, amount real, at real, reason text, status text, details text)")
    c.commit();return c

def audit(item,action,actor="Operations",reason="",details=None):
    with connect() as c:c.execute("insert into audit values(?,?,?,?,?,?,?)",(uuid.uuid4().hex,time.time(),actor,item,action,reason,json.dumps(details or {})))

def audit_rows(limit=1000):
    with connect() as c:return [dict(x) for x in c.execute("select * from audit order by at desc limit ?",(limit,))]

def blocks(limit=1000):
    with connect() as c:return [dict(x) for x in c.execute("select * from blocks order by at desc limit ?",(limit,))]

def block(item,customer,amount,reason,details=None):
    with connect() as c:c.execute("insert or ignore into blocks values(?,?,?,?,?,?,?)",(item,customer,float(amount),time.time(),reason,"Blocked",json.dumps(details or {})))

def block_action(item,status,actor,reason):
    with connect() as c:c.execute("update blocks set status=? where id=?",(status,item))
    audit(item,status,actor,reason)
