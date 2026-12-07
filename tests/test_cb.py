import os
import sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.dont_write_bytecode = True; sys.stdout.reconfigure(encoding="utf-8")
import rk_steel_salesiq_bot as b
tasks=[]
class C:
    def __init__(s,note=None): pass
    def create_callback_task(s,subj,desc): tasks.append((subj,desc)); return "T1"
b.CrmWriter=C
NOTE="⚠️ IMPORTANT NOTE – items NOT in our item list (not included in the estimate):\n1. xyzzy widget – 10 pcs\nRK Steel team: check these items and contact the customer / add them to the estimate if available."
def run(crm, ok=True, msg="ok"):
    tasks.clear(); b.crm_enabled=lambda: crm
    b.item_catalogue=lambda note: None
    b.build_draft=lambda *a,**k: {"priced":[],"pending":[]}
    def cz(state, draft, note, allow_pending=False):
        state["important_note"]=NOTE; state["zoho_estimate"]={"estimate_number":"EST-00099"} if ok else {}; return ok, msg
    b.create_zoho_estimate=cz
    sent=[]; b.send_pending_response=lambda rid, r: sent.append(r) or True
    st={"role":"customer","customer_name":"Test Traders","customer_phone":"9999999999","lines":[{"source_text":"xyzzy widget","product":"xyzzy widget","quantity":"10","unit":"pcs"}]}
    b.create_job("k1", st, "")
    res=json.loads(b.PHOTO_RESULTS.get("k1")["cache_value"])
    return sent[0], tasks, res
r,t,res=run(True); print(r["action"], "|", " /// ".join(r["replies"])); print("TASK:", t[0][0]); assert t and len(r["replies"])==2 and "📞" in r["replies"][1] and res["callback_task"]["id"]=="T1" and r["action"]=="reply"
r,t,res=run(False); print("\nno CRM ->", r["action"], "|", r["replies"][0][-90:]); assert not t and r["action"]=="forward"
r,t,res=run(True, ok=False, msg="none of the items are in the Books item list"); print("\nnone available ->", r["action"], "| task:", t[0][0]); assert t and r["action"]=="forward"
print("ALL OK")
r,t,res=run(True, ok=False, msg="Zoho Books refused the request: something"); print("estimate failed ->", r["action"], "|", " /// ".join(r["replies"])); assert len(r["replies"])==2 and "did not match our inventory" in r["replies"][1] and "confirm them to you" in r["replies"][1]
print("ALL OK 2")
