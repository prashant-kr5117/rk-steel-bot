import os, sys; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.dont_write_bytecode=True; sys.stdout.reconfigure(encoding="utf-8")
import rk_pricelist as pl
rows=[["RK Steel price list"],["Item Name","Description","Rate","Unit"],
      ['GI Pipe 1" Heavy','Tata, 6 m length, ISI','950','nos'],
      ["MS Elbow 25mm","Forged, 90 degree","40","nos"],
      ["New Valve 2\"","Brass ball valve, full bore","800","nos"],
      ["Old Item","","100","nos"]]
items,probs=pl.read_price_rows(rows); print(items); assert items[0]["description"]=="Tata, 6 m length, ISI" and items[0]["name"]=='GI Pipe 1" Heavy'
books=[{"item_id":"1","name":'GI Pipe 1" Heavy',"rate":900,"unit":"nos","description":""},
       {"item_id":"2","name":"MS Elbow 25mm","rate":40,"unit":"nos","description":"old text"},
       {"item_id":"3","name":"Old Item","rate":100,"unit":"nos","description":"keep me"}]
plan=pl.plan_changes(items,books)
for u in plan["update"]: print(u)
for c in plan["create"]: print(c)
assert plan["update"][0]["fields"]=={"rate":950.0,"description":"Tata, 6 m length, ISI"}
assert plan["update"][1]["fields"]=={"description":"Forged, 90 degree"}
assert plan["create"][0]["fields"]["description"]=="Brass ball valve, full bore"
assert plan["same"]==1   # empty description never clears
print(pl.preview_text(plan,probs))
# sheet with only a Description column as the name
i2,_=pl.read_price_rows([["Description","Rate"],["TMT 12mm","60"]]); assert i2[0]["name"]=="TMT 12mm"; print("OK description-only sheet")
print("ALL OK")
