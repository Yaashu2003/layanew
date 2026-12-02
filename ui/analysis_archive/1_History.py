"""Searchable case history for supervisors and system administrators."""
import sys,pathlib,datetime
import pandas as pd
import streamlit as st
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent))
import common as U

U.setup("Case history","🗂️","Find prior tickets, decisions, and review notes.")
cases=U.call("GET","/cases/inbox")
if not cases: st.info("Saved tickets will appear here after they are evaluated in Ticket inbox."); st.stop()
needle=st.text_input("Search tickets or case ID")
statuses=["All","Needs review","In progress","Resolved"]
status=st.selectbox("Status",statuses)
filtered=[c for c in cases if (status=="All" or c["status"]==status) and needle.casefold() in (c["ticket"]+c["id"]).casefold()]
st.caption(f"{len(filtered)} matching cases · saved versions are retained when a case is re-evaluated")
if filtered:
    options=[f"{c['status']} · {c['ticket'][:90]} · {c['id']}" for c in filtered]
    i=st.selectbox("Case",range(len(filtered)),format_func=lambda x:options[x]); case=filtered[i]
    st.markdown("### Customer message"); st.write(case["ticket"])
    st.markdown(f"**Status:** {case['status']} · **Version:** {case['version']}")
    history=U.call("GET",f"/cases/{case['id']}/versions")
    for v in reversed(history):
        when=datetime.datetime.fromtimestamp(v["created"]).astimezone().strftime("%Y-%m-%d %H:%M")
        with st.expander(f"Version {v['version']} · {when}"+(f" · {v['reviewer']}" if v.get("reviewer") else ""),expanded=(v["version"]==case["version"])):
            st.write(v["ticket"])
            if v.get("note"): st.caption("Review note: "+v["note"])
            try:
                a=__import__("json").loads(v["answer_json"])["answers"]
                st.dataframe(pd.DataFrame([{"Question":k,"Suggestion":x["choice"],"Confidence":f"{x['confidence']:.0%}"} for k,x in a.items()]),hide_index=True,use_container_width=True)
            except (ValueError,KeyError,TypeError): st.caption("No model answer stored for this version.")
else: st.info("No cases match those filters.")
