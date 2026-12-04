import os
import sys
D=os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0,D); sys.dont_write_bytecode=True; sys.stdout.reconfigure(encoding="utf-8")
import rk_catalogue as c
ITEMS=[{"item_id":"1","name":'GI Pipe 1" Heavy (Tata)',"rate":900,"unit":"nos","status":"active"},
 {"item_id":"2","name":'GI Pipe 2" Medium',"rate":1500,"unit":"nos","status":"active"},
 {"item_id":"3","name":'GI Pipe 2" Heavy',"rate":1800,"unit":"nos","status":"active"},
 {"item_id":"4","name":"MS Elbow 25mm","rate":40,"unit":"nos","status":"active"},
 {"item_id":"5","name":'Zoloto Ball Valve 1"',"rate":700,"unit":"nos","status":"active"},
 {"item_id":"6","name":'Zoloto Ball Valve 1-1/2"',"rate":1200,"unit":"nos","status":"active"},
 {"item_id":"7","name":"Butterfly Valve 100mm PN16 Audco","rate":5000,"unit":"nos","status":"active"},
 {"item_id":"8","name":"Ball Valve 1\" Leader","rate":300,"unit":"nos","status":"active"},
 {"item_id":"9","name":"TMT Bar 12mm Fe500D","rate":60,"unit":"kg","status":"active"}]
class Cat(c.BooksCatalogue):
    def _search(self, q):   # Books-like: every query word must appear in name
        ws=q.lower().split(); return [i for i in ITEMS if all(w in i["name"].lower() for w in ws)]
picked=[]
def picker(line, items):
    picked.append([i["name"] for i in items]); return None
cat=Cat(picker=picker)
L=lambda **k: dict({"quantity":"10","unit":"nos","confidence":"high"},**k)
cases=[(L(source_text='1 inch GI pipe heavy',product="GI pipe",size="25mm",grade="heavy"),"1"),
 (L(source_text='1" elbow',product="MS welded elbow",size="25mm"),"4"),
 (L(source_text="zoloto ball valve 1.5 inch",product="ball valve",size="40mm",brand="Zoloto"),"6"),
 (L(source_text="zoloto ball valve 1 inch",product="ball valve",size="25mm",brand="Zoloto"),"5"),
 (L(source_text="butterfly valve 4\"",product="butterfly valve",size="100mm",grade="PN16"),"7"),
 (L(source_text="12mm tmt",product="TMT bar",size="12mm",grade="Fe500D",unit="kg"),"9"),
 (L(source_text="PPR pipe 20mm",product="PPR pipe",size="20mm"),None),
 (L(source_text="GI pipe 2 inch",product="GI pipe",size="50mm"),"ambiguous"),
 (L(source_text="GI pipe 3 inch",product="GI pipe",size="80mm"),None)]
for line,exp in cases:
    st,it,cands=c.match_item(line,cat)
    got = it["item_id"] if it else (st if st=="ambiguous" else None)
    ok = got==exp
    print("OK " if ok else "FAIL", line["source_text"], "->", st, it and it["name"], [x["name"] for x in cands][:2]); assert ok
print("picker asked for:", picked)
# picker that chooses -> accepted only if in list
cat2=Cat(picker=lambda line, items: items[1]["item_id"])
st,it,_=c.match_item(L(source_text="GI pipe 2 inch",product="GI pipe",size="50mm"),cat2); assert st=="proposed"; print("OK AI tie-break ->", it["name"])
cat3=Cat(picker=lambda line, items: "999")
st,it,_=c.match_item(L(source_text="GI pipe 2 inch",product="GI pipe",size="50mm"),cat3); assert st=="ambiguous"; print("OK AI invented id rejected")
# draft + line items: unit mismatch stays a real item
norm=lambda u: {"nos":"nos","pcs":"pcs","kg":"kg"}.get(str(u).lower(),"")
state={"lines":[L(source_text='1" elbow',product="MS welded elbow",size="25mm",unit="pcs"),
                L(source_text="PPR pipe 20mm",product="PPR pipe",size="20mm"),
                L(source_text='1 inch GI pipe heavy',product="GI pipe",size="25mm",grade="heavy")],"enquiry_id":"enq_abc"}
lab=lambda l: f"{l.get('size')} {l.get('product')} – {l.get('quantity')} {l.get('unit')}"
d=c.build_draft(state, lab, norm, {"nos","pcs","kg"}, Cat(), ask_rates=False)
print(d["text"])
items=c.books_line_items(d["priced"], state["lines"], lab, d["pending"], identified=d["identified"])
for li in items: print(li)
assert items[0].get("item_id")=="4" and "name" not in items[0] and items[0]["rate"]==40
assert items[1]["name"].startswith("NOT IN ITEM MASTER") and "item_id" not in items[1]
assert items[2].get("item_id")=="1"
print("ALL OK")
