"""Order page for now: dispatch status buttons are off, one 'Confirm order' button marks a Draft Sales Order Confirmed."""
import os, sys
D = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, D)
sys.dont_write_bytecode = True; sys.stdout.reconfigure(encoding="utf-8")
os.environ.update(ZOHO_BOOKS_ORG_ID="1", ZOHO_CLIENT_ID="c", ZOHO_CLIENT_SECRET="c" * 20, ZOHO_BOOKS_REFRESH_TOKEN="r",
                  PUBLIC_BASE_URL="https://x", PORTAL_SECRET="p" * 30)
os.environ.pop("PORTAL_DISPATCH_BUTTONS", None)
import logging; logging.disable(logging.CRITICAL)
import flask
import rk_catalogue as c, rk_portal as p

SO = {"salesorder_id": "9", "salesorder_number": "SO-00022", "customer_id": "77", "customer_name": "apoorav test",
      "status": "draft", "total": 0, "line_items": [], "custom_fields": []}
calls = []


def fake(self, method, path, params=None, body=None):
    calls.append((method, path))
    if path == "/salesorders/9/status/open":
        SO["status"] = "open"
        return {"code": 0}
    return {"salesorder": SO}


c.BooksWriter._call = fake
app = flask.Flask(__name__)
admin = {"k": "portal", "r": "admin", "n": "Admin", "ph": "1111"}

with app.test_request_context():
    page = p.detail_page("tok", admin, "9").get_data(as_text=True)
    assert "Confirm order" in page and "Dispatch status" not in page and "name=status" not in page, page
    print("OK draft order: only 'Confirm order', no dispatch status buttons")

    r = p.update_status("tok", admin, "9", {"status": "Delivered"})
    assert r.status_code == 403 and not any(m == "PUT" for m, _ in calls)
    print("OK dispatch status can't be changed while the buttons are off")

    r = p.confirm_order("tok", admin, "9")
    assert r.status_code == 303 and ("POST", "/salesorders/9/status/open") in calls and SO["status"] == "open"
    print("OK 'Confirm order' marks the Sales Order Confirmed in Books")

    page = p.detail_page("tok", admin, "9").get_data(as_text=True)
    assert "✓ Confirmed" in page and "Confirm order" not in page
    calls.clear()
    p.confirm_order("tok", admin, "9")                      # double tap: nothing sent again
    assert ("POST", "/salesorders/9/status/open") not in calls
    print("OK confirmed order shows 'Confirmed'; a second tap does nothing")
print("ALL OK")
