import os
import csv, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.dont_write_bytecode = True; sys.stdout.reconfigure(encoding="utf-8")
import rk_items, rk_catalogue as c, rk_steel_salesiq_bot as b
rows=list(csv.DictReader(open(sys.argv[1],encoding="utf-8-sig")))
rk_items.INDEX.build([{"item_id":r["Item ID"],"name":r["Item Name"],"status":r["Status"].lower(),"rate":0,"unit":r["Usage unit"]} for r in rows])
cat=c.BooksCatalogue(picker=lambda l,i: None, index=rk_items.INDEX, reader=lambda l: None, aliases=b.alias_lookup)
L=lambda p,sz,src: {"product":p,"size":sz,"quantity":"10","unit":"pcs","confidence":"high","source_text":src}
state={"role":"customer","customer_name":"Test Traders","customer_phone":"9999999999","payment_mode":"Credit","enquiry_id":"abc123",
       "lines":[L("ms reducer","150x100mm","ms reducer 150x100"),L("xyzzy widget","","xyzzy widget"),
                L("gi elbow","25mm","gi lbo 25"),L("purple unicorn pump","","purple unicorn pump")]}
state["lines"][2].update(zoho_item_id="4284605000000999999", zoho_item_name="GI ELBOW 25MM", zoho_rate=0); state["lines"][0].update(zoho_item_id="4284605000000888888", zoho_item_name="MS REDUCER 150X100MM", zoho_rate=0)
d=c.build_draft(state,b.line_label,b._norm_unit,b.ALLOWED_UNITS,cat)
print(b.customer_confirm_text(state,d).split("\n\nName")[0])
saved={}; comments=[]; REFUSE_PAYMENT=False
class W:
    def __init__(s,note=None): pass
    def find_or_create_customer(s,*a,**k): return "C1", False
    def save_estimate(s,cid,ref,items,notes,eid,extra):
        saved.setdefault("extras",[]).append(extra)
        if REFUSE_PAYMENT and any(f["api_name"]=="cf_payment_terms" for f in extra.get("custom_fields",[])):
            raise c.BooksError("Zoho Books refused the request: Illegal value specified for a Dropdown field","120124")
        saved["items"]=items; saved["notes"]=notes; return {"estimate_id":"E1","estimate_number":"EST-00099","created":True,"status":"draft"}
    def submit_estimate(s,eid): return True, ""
    def comment_estimate(s,eid,t): comments.append(t)
b.BooksWriter=W; b.books_write_enabled=lambda: True; b.create_crm_deal=lambda *a: ""
ok,msg=b.create_zoho_estimate(state,d,lambda *a,**k:None,allow_pending=True)
print("\nok:",ok,msg)
print("estimate lines:",json.dumps([x.get("item_id") or x.get("name") for x in saved["items"]]))
assert len(saved["items"])==2 and not any("NOT IN ITEM MASTER" in str(x.get("name")) for x in saved["items"])
print("\nchat note:\n"+state["important_note"]); assert comments and "xyzzy" in comments[0] and "unicorn" in comments[0]
cf={f["api_name"]:f["value"] for f in saved["extras"][-1]["custom_fields"]}
print("\nItem Unmapped field:\n"+cf["cf_item_unmapped"])
assert cf["cf_payment_terms"]=="Credit" and "xyzzy" in cf["cf_item_unmapped"] and "unicorn" in cf["cf_item_unmapped"]
assert "IMPORTANT" not in cf["cf_item_unmapped"] and "RK Steel team" not in cf["cf_item_unmapped"]
# Books refuses the payment value: the estimate is still saved, and keeps the Item Unmapped field
REFUSE_PAYMENT=True; saved.clear()
ok2,_=b.create_zoho_estimate(dict(state,zoho_estimate={}),d,lambda *a,**k:None,allow_pending=True)
last=saved["extras"][-1]["custom_fields"]; print("payment refused ->", ok2, [f["api_name"] for f in last])
assert ok2 and len(saved["extras"])==2 and [f["api_name"] for f in last]==["cf_item_unmapped"]
REFUSE_PAYMENT=False
# none available
st2={**state,"lines":[L("xyzzy widget","","xyzzy widget")],"zoho_estimate":{}}
d2=c.build_draft(st2,b.line_label,b._norm_unit,b.ALLOWED_UNITS,cat)
print("\nnone available:", b.create_zoho_estimate(st2,d2,lambda *a,**k:None,allow_pending=True))
print("\nhandoff note has it:", "IMPORTANT NOTE" in b.handoff_note(state,"x"))
print("ALL OK")
