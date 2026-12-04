import os
import csv, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.dont_write_bytecode = True; sys.stdout.reconfigure(encoding="utf-8")
import rk_items, rk_catalogue as c, rk_steel_salesiq_bot as b
rows=list(csv.DictReader(open(sys.argv[1],encoding="utf-8-sig")))
raw=[{"item_id":r["Item ID"],"name":r["Item Name"],"status":r["Status"].lower(),"rate":float(r["Rate"].replace("INR ","").replace(",","") or 0) if r["Rate"].startswith("INR") else 0,"unit":r["Usage unit"]} for r in rows]
rk_items.INDEX.build(raw)
# excluded test items never appear
assert not rk_items.INDEX.rank({"product":"keyboard"}) and not rk_items.INDEX.rank({"product":"smartphone"}); print("OK test items excluded")
reads=[]
def reader(line): reads.append(line.get("product")); return {"type":"sluice valve","size":"80mm"} if "gear" in line.get("product","") else None
cat=c.BooksCatalogue(picker=lambda l,i: None, index=rk_items.INDEX, reader=reader, aliases=b.alias_lookup)
L=lambda p,sz,q="10",u="pcs",br="",src=None: {"product":p,"size":sz,"brand":br,"quantity":q,"unit":u,"confidence":"high","source_text":src or f"{p} {sz} {br}".strip()}
state={"role":"customer","customer_name":"Test","customer_phone":"9999999999","payment_mode":"Credit",
       "lines":[L("ballencing valve","50mm",br="zoloto"),L("gi nippal","2 inch"),L("gear valve","3\""),L("xyzzy widget","")]}
d=c.build_draft(state,b.line_label,b._norm_unit,b.ALLOWED_UNITS,cat)
print("identified:",{k:v["item_name"] for k,v in d["identified"].items()}); print("options:",{k:[o["name"] for o in v] for k,v in d["options"].items()})
txt=b.customer_confirm_text(state,d); print(txt)
assert "2A)" in txt and "CALL" in txt
state["item_options"]={str(k):v for k,v in d["options"].items()}; state["awaiting"]="customer_confirm"
b.details_gate=lambda payload, st, after, prefix="": {"gate":after,"prefix":prefix}
r=b.apply_item_choices({}, state, "2b")
print("after 2b:", r); assert state["lines"][1]["zoho_item_id"]
d2=c.build_draft(state,b.line_label,b._norm_unit,b.ALLOWED_UNITS,cat)
print(b.customer_confirm_text(state,d2))
li=c.books_line_items(d2["priced"],state["lines"],b.line_label,d2["pending"],d2["identified"])
print(json.dumps([{k:x.get(k) for k in ("item_id","name")} for x in li],ensure_ascii=False))
assert any(x.get("item_id")==state["lines"][1]["zoho_item_id"] for x in li)
# alias learned -> next time same words go straight to the chosen item
st,it,_=c.match_item(dict(L("gi nippal","2 inch")),cat); print("alias:",st,it and it["name"]); assert st=="proposed"
# qty change keeps the pick
nl=b.apply_line_changes(state["lines"],{"update":[{"no":2,"quantity":"20"}]}); assert nl[1].get("zoho_item_id"); 
nl=b.apply_line_changes(state["lines"],{"update":[{"no":2,"size":"1 inch"}]}); assert not nl[1].get("zoho_item_id"); print("OK pick kept on qty change, dropped on size change")
print("call:", bool(b._CALL_TEAM.fullmatch("call")), bool(b._CALL_TEAM.fullmatch("talk to your team")), bool(b._CALL_TEAM.fullmatch("call me after delivery")))
print("ALL OK")
