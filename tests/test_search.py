import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.dont_write_bytecode = True; sys.stdout.reconfigure(encoding="utf-8")
import rk_catalogue as c, rk_portal as p
SOS=[{"salesorder_id":"1","salesorder_number":"SO-00123","customer_name":"Sharma Steel Traders","reference_number":"WA-AB12CD","salesperson_name":"Ravi Kumar","date":"2026-12-01","total":1000,"status":"open"},
     {"salesorder_id":"2","salesorder_number":"SO-00124","customer_name":"Gupta Pipes","reference_number":"EST-00045","salesperson_name":"Amit","date":"2026-12-01","total":500,"status":"open","custom_fields":[{"api_name":"cf_dispatch_status","value":"Packed"}]}]
calls=[]
def fake(self, method, path, params=None, body=None):
    params=params or {}; calls.append({k:v for k,v in params.items() if k not in("page","per_page","sort_column","sort_order")})
    if "search_text" in params:   # Books: whole number / words only
        t=params["search_text"].lower(); rows=[s for s in SOS if t in (s["salesorder_number"].lower(), s["reference_number"].lower()) or any(w.startswith(t) for w in s["customer_name"].lower().split())]
    elif "salesorder_number_contains" in params: rows=[s for s in SOS if params["salesorder_number_contains"].lower() in s["salesorder_number"].lower()]
    elif "reference_number_contains" in params: rows=[s for s in SOS if params["reference_number_contains"].lower() in s["reference_number"].lower()]
    elif "customer_name_contains" in params: rows=[s for s in SOS if params["customer_name_contains"].lower() in s["customer_name"].lower()]
    else: rows=SOS
    return {"salesorders":rows,"page_context":{"has_more_page":False}}
c.BooksWriter._call=fake; p.BooksWriter._call=fake
w=c.BooksWriter(note=lambda *a:None)
for q,exp in [("SO-00123","1"),("123","1"),("SO123","1"),("so 123","1"),("so-123","1"),("00123","1"),("124","2"),("Sharma","1"),("steel trad","1"),("ab12","1"),("EST-00045","2"),("xyz",None)]:
    calls.clear(); r,_=w.list_salesorders(q)
    ids=[x["salesorder_id"] for x in r]; ok = (ids==[exp]) if exp else not ids
    print(("OK " if ok else "FAIL"), repr(q), ids); assert ok
# page messages (list_page builds a Flask response, so it needs an app context)
import flask
_ctx = flask.Flask(__name__).app_context(); _ctx.push()
p.portal_settings=lambda: {"secret":"x"*30,"hours":12,"pdf_hours":72,"field":"cf_dispatch_status","statuses":["Pending","Packed"],"base":"https://x"}
class A(dict): pass
html=p.list_page("tok",{"r":"salesperson","sp":"Amit"},{"q":"123"}); body=html.get_data(as_text=True) if hasattr(html,"get_data") else str(html)
assert "belong to another salesperson" in body; print("OK salesperson hint")
html=p.list_page("tok",{"r":"admin"},{"q":"123","st":"Packed"}); body=html.get_data(as_text=True) if hasattr(html,"get_data") else str(html)
assert "different dispatch status" in body and "Show all statuses" in body; print("OK status hint")
html=p.list_page("tok",{"r":"admin"},{"q":"123"}); body=html.get_data(as_text=True) if hasattr(html,"get_data") else str(html)
assert "SO-00123" in body; print("OK admin finds 123")
print("ALL OK")
