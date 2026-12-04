import os
import csv, sys, time
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import rk_items
rows=list(csv.DictReader(open(sys.argv[1],encoding="utf-8-sig")))
raw=[{"item_id":r["Item ID"],"name":r["Item Name"],"status":r["Status"].lower(),"rate":r["Rate"].replace("INR ",""),"unit":r["Usage unit"]} for r in rows]
t=time.time(); n=rk_items.INDEX.build(raw); print("built",n,int((time.time()-t)*1000),"ms")
Q=[("gi nippal","2 inch","",""),("flanch ms","4\"","",""),("ball valve","1 inch","zolato",""),("butterfly valve","100mm","",""),
   ("gear valve","3\"","",""),("ballencing valve","50mm","zoloto",""),("gi lbo","25","",""),("gi band","1\"","",""),
   ("stener y","25mm","",""),("teplone tape","","",""),("pvc tee","50mm","",""),("cpvc elbow","3/4\"","",""),
   ("gi red socket","4x3 inch","",""),("ms reducer","150x100mm","",""),("foot valve","2\"","kartar",""),
   ("nrv","50mm","",""),("gi nipple","50mm","","150mm"),("fastner","10x100","",""),("sluice valve","125mm","sant",""),
   ("pipe","2 inch","",""),("assentric reducer","150x100","",""),("mseal","","",""),("thermocol","25mm","","")]
for p,sz,b,ln in Q:
    r=rk_items.INDEX.rank({"product":p,"size":sz,"brand":b,"length":ln},limit=4)
    print(f"\n> {p} | {sz} | {b} {ln}")
    for s,it in r: print(f"   {s:5}  {it['name']}")
