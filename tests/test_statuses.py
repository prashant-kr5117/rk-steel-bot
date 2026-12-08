"""Dispatch status buttons come from the Books dropdown field's options; tapping one saves it."""
import os, sys
D = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, D)
sys.dont_write_bytecode = True; sys.stdout.reconfigure(encoding="utf-8")
os.environ.update(ZOHO_BOOKS_ORG_ID="1", ZOHO_CLIENT_ID="c", ZOHO_CLIENT_SECRET="c" * 20, ZOHO_BOOKS_REFRESH_TOKEN="r",
                  PUBLIC_BASE_URL="https://x", PORTAL_SECRET="p" * 30,
                  DISPATCH_STATUSES="Pending,Packed,Delivered", PORTAL_DISPATCH_BUTTONS="1")
import flask
import rk_catalogue as c, rk_portal as p

# Books field settings: real options differ from DISPATCH_STATUSES; one is inactive; order field respected.
FIELDS = {"code": 0, "fields": [
    {"api_name": "cf_other", "values": [{"name": "X"}]},
    {"api_name": "cf_dispatch_status", "data_type": "dropdown", "values": [
        {"name": "Delivered", "order": 4}, {"name": "Order Received", "order": 1},
        {"name": "In Transit", "order": 3}, {"name": "Material Ready", "order": 2},
        {"name": "Old Stage", "order": 5, "is_active": False}]}]}
SO = {"salesorder_id": "9", "salesorder_number": "SO-00009", "customer_id": "77", "customer_name": "Sharma Steel",
      "total": 100, "line_items": [], "custom_fields": [{"api_name": "cf_dispatch_status", "value": "In Transit"}]}
calls, changes, settings_ok = [], [], [True]


def fake(self, method, path, params=None, body=None):
    calls.append((method, path, body))
    if path.startswith("/settings/"):
        if not settings_ok[0]:
            raise c.BooksError("Zoho Books refused the request: not allowed", "x")
        return FIELDS if path == "/settings/fields" else {"code": 0}
    if method == "PUT":
        return {"salesorder": SO}
    return {"salesorder": SO}


c.BooksWriter._call = fake
p.ON_STATUS_CHANGE = lambda so_id, so, old, new: changes.append((old, new))
app = flask.Flask(__name__)

with app.test_request_context():
    st, src = p.dispatch_statuses(refresh=True)
    assert st == ["Order Received", "Material Ready", "In Transit", "Delivered"] and src == "books", (st, src)
    print("OK options from Books, in Books order, inactive left out:", st)

    claims = {"k": "portal", "r": "admin", "n": "Admin", "ph": "1111"}
    page = p.detail_page("tok", claims, "9").get_data(as_text=True)
    for s in st:
        assert f">{s}<" in page or f"✓ {s}<" in page, s
    assert "✓ In Transit" in page and "value='Delivered'" in page and "<select" not in page
    print("OK one button per option; current one marked")

    calls.clear()
    r = p.update_status("tok", claims, "9", {"status": "Delivered"})
    assert r.status_code == 303 and "done=Delivered" in r.headers["Location"]
    put = [x for x in calls if x[0] == "PUT"][0]
    assert put[2]["custom_fields"][0] == {"api_name": "cf_dispatch_status", "value": "Delivered"}
    assert changes == [("In Transit", "Delivered")]
    print("OK tapping Delivered saves it in Books and fires the delivered hook")

    page = p.detail_page("tok", claims, "9").get_data(as_text=True)
    calls.clear()
    page = p.update_status("tok", claims, "9", {"status": "Packed"}).get_data(as_text=True)
    assert not any(x[0] == "PUT" for x in calls) and "not an option" in page
    print("OK a value that is not a Books option is refused, nothing saved")


    settings_ok[0] = False
    st, src = p.dispatch_statuses(refresh=True)
    assert st == ["Pending", "Packed", "Delivered"] and src == "DISPATCH_STATUSES setting", (st, src)
    print("OK falls back to DISPATCH_STATUSES when Books field settings can't be read")

# Token without the settings scope: settings refused, options come from the Sales Order edit page instead.
EDIT = {"code": 0, "custom_fields": [{"api_name": "cf_dispatch_status", "label": "Dispatch Status", "data_type": "dropdown",
                                      "values": [{"name": "Booked", "order": 1}, {"name": "Delivered", "order": 2}]}]}
def fake2(self, method, path, params=None, body=None):
    if path.startswith("/settings/"):
        raise c.BooksError("Zoho Books refused the request: You are not authorized to perform this operation", "x")
    if path == "/salesorders/editpage":
        return EDIT
    return {"salesorder": SO}
c.BooksWriter._call = fake2
with app.test_request_context():
    st, src = p.dispatch_statuses(refresh=True, so_id="9")
    assert st == ["Booked", "Delivered"] and src == "books", (st, src)
    assert any("editpage: ok, 2 options" in a for a in p._STATUS_CACHE["attempts"]), p._STATUS_CACHE["attempts"]
    print("OK options read from the Sales Order edit page when settings are refused")
    EDIT["custom_fields"][0]["values"] = []
    st, src = p.dispatch_statuses(refresh=True, so_id="9")
    tried = p._STATUS_CACHE["attempts"]
    assert src != "books" and any("refused - Zoho Books refused" in a for a in tried), tried
    assert any("salesorder_id=9" in a for a in tried), tried
    print("OK every failed source is recorded:")
    for a in tried:
        print("   ", a)

assert c._field_options({"options": ["A", "B", "a"]}) == ["A", "B"]
assert c._field_options({"values": [{"value": "Z", "is_active": True}]}) == ["Z"]
print("ALL OK")

# Books stores options with a trailing space ("Delivered "): the page shows "Delivered", Books gets "Delivered " back.
opts = c._field_options({"values": [{"name": "Pending", "order": 1}, {"name": "Delivered ", "order": 2}]})
assert opts == ["Pending", "Delivered"], opts
assert c.exact_option("Delivered") == "Delivered " and c.exact_option("Pending") == "Pending"
sent = []
_orig = c.BooksWriter._call
c.BooksWriter._call = lambda self, m, p, params=None, body=None: sent.append(body) or {"salesorder": {}}
c.BooksWriter(note=lambda *a: None).set_salesorder_field("9", "cf_dispatch_status", "Delivered",
                                                         so={"customer_id": "1", "line_items": []})
c.BooksWriter._call = _orig
assert sent[0]["custom_fields"][0]["value"] == "Delivered ", sent
assert c.custom_field_value({"custom_fields": [{"api_name": "cf_x", "value": "Delivered "}]}, "cf_x") == "Delivered"
print("OK trailing-space option sent back exactly as Books stores it")
