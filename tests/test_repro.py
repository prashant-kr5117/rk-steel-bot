import csv, sys, json, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.dont_write_bytecode = True; sys.stdout.reconfigure(encoding="utf-8")
import logging; logging.basicConfig(level=logging.ERROR)
import rk_items, rk_catalogue as c, rk_steel_salesiq_bot as b
rows=list(csv.DictReader(open(sys.argv[1],encoding="utf-8-sig")))
rk_items.INDEX.build([{"item_id":r["Item ID"],"name":r["Item Name"],"status":r["Status"].lower(),"rate":float(r["Rate"][4:].replace(",","")) if r["Rate"].startswith("INR") else 0,"unit":r["Usage unit"]} for r in rows])
b.books_configured=lambda: True; c.books_configured=lambda: True
b.item_catalogue=lambda note: c.BooksCatalogue(note=note, picker=lambda l,i: None, index=rk_items.INDEX, reader=lambda l: None, aliases=b.alias_lookup)
L=lambda p,sz,q,u,src: {"product":p,"size":sz,"quantity":q,"unit":u,"confidence":"high","source_text":src,"brand":"","grade":"","length":""}
st={"role":"customer","customer_name":"apoorav chaudhary","customer_phone":"+917827243099","customer_email":"x@example.com","payment_mode":"Approval","enquiry_id":"e1",
 "lines":[L("oil can kuppi","250 ml","1","nos","OIL CAN/KUPPI | MS,250 ML | 1 Nos."),L("ss coupling","63mm","100","nos","SS COUPLING 63MM"),
          L("upright sprinkler","15mm","10","nos","F.B. UPRIGHT SPRINKLER 15MM"),L("zoloto ball valve screwed","25mm","40","nos","ZOLOTO BALL VALVE 25MM (SCREWED) ART NO-1088"),
          L("zoloto butterfly valve","80mm","10","nos","ZOLOTO BUTTERFLY VALVES 80MM (ART NO-1078)"),L("zoloto butterfly valve","50mm","10","nos","ZOLOTO BUTTER FLY VALVE 50MM (ART NO-1078)")]}
d=c.build_draft(st,b.line_label,b._norm_unit,b.ALLOWED_UNITS,b.item_catalogue(None))
print("priced",[(n,p["item_name"],p["rate"]) for n,p in d["priced"]]); print("pending",d["pending"]); print("identified",list(d["identified"]))
saved={}
class W:
    def __init__(s,note=None,as_submitter=False): pass
    def find_or_create_customer(s,*a,**k): return "C1", False
    def save_estimate(s,cid,ref,items,notes,eid,extra): saved["items"]=items; return {"estimate_id":"E1","estimate_number":"EST-1","created":True,"status":"draft"}
    def submit_estimate(s,eid): return True,""
    def comment_estimate(s,eid,t): pass
b.BooksWriter=W; b.books_write_enabled=lambda: True
print(b.create_zoho_estimate(json.loads(json.dumps(st)),d,lambda *a,**k:None,allow_pending=True))
print(json.dumps(saved.get("items"),ensure_ascii=False,indent=0)[:1500])
