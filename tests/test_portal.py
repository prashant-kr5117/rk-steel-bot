import sys, os, time
D=os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, D); sys.dont_write_bytecode=True; sys.stdout.reconfigure(encoding="utf-8")
os.environ.pop("PORTAL_SECRET", None); os.environ["ZOHO_CLIENT_SECRET"]="abc123secretvalue"; os.environ["ZOHO_BOOKS_REFRESH_TOKEN"]="1000.refresh.token"
import importlib, rk_portal as p
os.environ["PUBLIC_BASE_URL"]="https://x"
link=p.portal_link("admin","+919811111111","T")
tok=link.split("/p/")[1]
# simulate a restart / second instance: new random ephemeral secret
p._EPHEMERAL_SECRET="different"
assert p.verify(tok) and p.secret_source()=="derived"; print("OK link survives restart (derived key)")
os.environ["PORTAL_SECRET"]="short"; assert p.secret_source()=="derived"
os.environ["PORTAL_SECRET"]="x"*30; assert p.verify(tok) is None and p.secret_source()=="PORTAL_SECRET"; print("OK PORTAL_SECRET used when set")
os.environ.pop("PORTAL_SECRET")
import rk_catalogue as c
calls=[]
SO={"salesorder_id":"9","customer_id":"77","line_items":[{"a":1},{"b":2}],"custom_fields":[{"api_name":"cf_dispatch_status","customfield_id":"555","value":"Pending"}]}
FIELDS={"fields":[{"api_name":"cf_dispatch_status","data_type":"dropdown","values":[{"name":"Pending "},{"name":"Ready to Dispatch "},{"name":"Packed "},{"name":"Dispatched"},{"name":"Delivered "}]}]}
def mk(fail_first):
    def fake(self, method, path, params=None, body=None):
        if path=="/settings/fields": return FIELDS
        calls.append((method, path, body))
        if path.endswith("/customfields"): raise c.BooksError("Zoho Books refused the request: Invalid URL Passed","x")
        if fail_first and "api_name" in str(body): raise c.BooksError("Zoho Books refused the request: Invalid value for Dispatch Status","x")
        return {"salesorder":dict(SO)}
    return fake
c.BooksWriter._call=mk(False); calls.clear()
c.BooksWriter(note=lambda *a:None).set_salesorder_field("9","cf_dispatch_status","Packed",so=SO)
assert len(calls)==1 and calls[0][2]["customer_id"]=="77" and "line_items" not in calls[0][2]; print("OK first try:", calls[0][1], calls[0][2])
assert calls[0][2]["custom_fields"][0]["value"]=="Packed "; print("OK sends the Books option exactly ('Packed ' with its trailing space)")
assert c.same_option("Ready to Dispatch ","ready to  dispatch") and p.dispatch_status(SO,"cf_dispatch_status")=="Pending"
SO2=dict(SO,custom_fields=[{"api_name":"cf_dispatch_status","value":"Delivered "}]); assert p.dispatch_status(SO2,"cf_dispatch_status")=="Delivered"
assert "Ready to Dispatch" in p.portal_settings()["statuses"]; print("OK statuses match the Books field")
c.BooksWriter._call=mk(True); calls.clear()
c.BooksWriter(note=lambda *a:None).set_salesorder_field("9","cf_dispatch_status","Packed",so=SO)
assert calls[1][2]["custom_fields"][0]["customfield_id"]=="555"; print("OK falls back to customfield_id")
def allfail(self, method, path, params=None, body=None):
    if path=="/settings/fields": return FIELDS
    if path.endswith("/customfields"): raise c.BooksError("Zoho Books refused the request: Invalid URL Passed","x")
    raise c.BooksError("Zoho Books refused the request: Ready for Dispatch is not a valid option","x")
c.BooksWriter._call=allfail
try: c.BooksWriter(note=lambda *a:None).set_salesorder_field("9","cf_dispatch_status","Packed",so=SO)
except c.BooksError as e: print("OK error shown:", e.user_message); assert "Invalid URL" not in e.user_message
print("ALL OK")
