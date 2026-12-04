import sys, json, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.dont_write_bytecode = True; sys.stdout.reconfigure(encoding="utf-8")
import rk_steel_salesiq_bot as b
mails=[]
class App:
    def email(self):
        class E:
            def send_mail(_, m): mails.append(m); return {}
        return E()
class SDK:
    @staticmethod
    def initialize(**k): return App()
b.zcatalyst_sdk=SDK
class C:
    def __init__(s,note=None): pass
    def create_callback_task(s,subj,desc): return "T77"
b.CrmWriter=C; b.crm_enabled=lambda: True
NOTE="⚠️ IMPORTANT NOTE – items NOT in our item list (not included in the estimate):\n1. xyzzy widget – 10 pcs\nRK Steel team: check these items and contact the customer / add them to the estimate if available."
b.item_catalogue=lambda note: None; b.build_draft=lambda *a,**k: {"priced":[],"pending":[]}
def cz(state, draft, note, allow_pending=False):
    state["important_note"]=NOTE; state["zoho_estimate"]={"estimate_number":"EST-00099"}; return True, "ok"
b.create_zoho_estimate=cz; b.send_pending_response=lambda rid, r: True
st={"role":"customer","customer_name":"Test Traders","customer_phone":"9999999999","lines":[{"source_text":"xyzzy widget","product":"xyzzy widget","quantity":"10","unit":"pcs"},{"source_text":"gi lbo 25","product":"gi elbow","quantity":"5","unit":"pcs"}]}
# 1. not configured -> no mail, reason recorded
os.environ.pop("SUPER_ADMIN_EMAILS",None); b.create_job("k1", json.loads(json.dumps(st)), "")
r=json.loads(b.PHOTO_RESULTS.get("k1")["cache_value"]); print("unconfigured:", r["admin_mail"]); assert not r["admin_mail"]["sent"] and not mails
# 2. configured
os.environ["SUPER_ADMIN_EMAILS"]="boss@example.com, owner@example.com"; os.environ["MAIL_FROM_EMAIL"]="bot@example.com"
b.create_job("k2", json.loads(json.dumps(st)), "")
r=json.loads(b.PHOTO_RESULTS.get("k2")["cache_value"]); print("configured:", r["admin_mail"]["sent"])
m=mails[0]; print("TO:", m["to_email"], "\nSUBJECT:", m["subject"], "\n"+m["content"])
assert m["to_email"]==["boss@example.com","owner@example.com"] and "T77" in m["content"] and "EST-00099" in m["content"]
# 3. background thread gets request headers
from zcatalyst_sdk._thread_util import ZCThreadUtil
ZCThreadUtil().put_value("catalyst_headers", {"x":"1"}); got=[]
import threading; ev=threading.Event()
b.start_background(lambda: (got.append(ZCThreadUtil().get_value("catalyst_headers")), ev.set())); ev.wait(2)
print("headers in job thread:", got); assert got==[{"x":"1"}]
print("ALL OK")
