import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.dont_write_bytecode = True; sys.stdout.reconfigure(encoding="utf-8")
os.environ.update(DELIVERED_WHATSAPP_NUMBERS="9876543210", DISPATCH_WEBHOOK_SECRET="s"*30, PUBLIC_BASE_URL="https://bot.example",
                  PORTAL_SECRET="p"*30, ZOHO_BOOKS_ORG_ID="1", ZOHO_CLIENT_ID="c", ZOHO_CLIENT_SECRET="c", ZOHO_BOOKS_REFRESH_TOKEN="r")
import rk_steel_salesiq_bot as b, rk_portal, rk_dispatch
from flask import Flask
app = Flask(__name__)
sent, comments, crm = [], [], []
b.send_template = lambda to, params, note=None, template=None: (sent.append((to, params, template)) or (True, "id1"))
b.wa_configured = lambda: True
SO = {"salesorder_id": "77", "salesorder_number": "SO-00123", "customer_name": "Sharma Steel",
      "custom_fields": [{"api_name": "cf_dispatch_status", "value": "Delivered"}]}
class W:
    def __init__(s, note=None, as_submitter=False): pass
    def get_salesorder(s, i): return dict(SO)
    def comment_salesorder(s, i, t): comments.append(t)
b.BooksWriter = W
os.environ["DISPATCH_MODE"] = "cloudapi"
b.MEMORY_SEGMENT._d.clear()
with app.test_request_context("/p/x/so/77/status", method="POST"):
    rk_portal.ON_STATUS_CHANGE("77", dict(SO), "Dispatched", "Delivered")      # order page change
print("order page ->", sent[-1]); to, params, tpl = sent[-1]
assert to == "919876543210" and params[0] == "SO-00123" and params[1] == "Sharma Steel" and "/pdf/" in params[2] and tpl == "order_delivered"
claims = rk_portal.verify(params[2].rsplit("/pdf/", 1)[1]); print("pdf link opens order:", claims.get("so")); assert claims["so"] == "77"
# Books workflow fires for the same change -> no second message
with app.test_request_context("/zoho/salesorder/delivered?key=" + "s"*30, method="POST", json={"salesorder": {"salesorder_id": "77"}}):
    from flask import request
    r, code = b.delivered_webhook(request); print("books webhook (same order) ->", code, r.get_json())
assert len(sent) == 1
# other status: nothing
with app.test_request_context("/p", method="POST"):
    rk_portal.ON_STATUS_CHANGE("78", dict(SO, salesorder_id="78"), "Packed", "Dispatched")
assert len(sent) == 1; print("non-delivered status -> no message")
# Books-only change for a new order
SO.update(salesorder_id="79", salesorder_number="SO-00125")
with app.test_request_context("/zoho/salesorder/delivered?key=" + "s"*30, method="POST", json={"salesorder": {"salesorder_id": "79"}}):
    r, code = b.delivered_webhook(request); print("books webhook (new order) ->", code, r.get_json()["sent"])
assert len(sent) == 2 and sent[-1][1][0] == "SO-00125"
# wrong key
with app.test_request_context("/zoho/salesorder/delivered?key=bad", method="POST", json={}):
    r, code = b.delivered_webhook(request); assert code == 404
# CRM mode
os.environ["DISPATCH_MODE"] = "crm"; b.crm_enabled = lambda: True
class C:
    def __init__(s, note=None): pass
    def notify_delivered_contact(s, no, cu, link): crm.append((no, cu, link)); return 1, []
b.CrmWriter = C
with app.test_request_context("/p", method="POST"):
    rk_portal.ON_STATUS_CHANGE("80", dict(SO, salesorder_id="80", salesorder_number="SO-00126"), "Dispatched", "Delivered")
print("crm mode ->", crm[-1][:2]); assert crm[-1][0] == "SO-00126"
print("Books comments:", comments[:1])
print("ALL OK")
