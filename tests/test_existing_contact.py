import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.dont_write_bytecode = True; sys.stdout.reconfigure(encoding="utf-8")
os.environ.update(ZOHO_BOOKS_ORG_ID="1", ZOHO_CLIENT_ID="c", ZOHO_CLIENT_SECRET="c", ZOHO_BOOKS_REFRESH_TOKEN="r")
import rk_catalogue as c

c.BOOKS_TOKEN.get = lambda s, note=None: "tok"
class R:
    def __init__(s, code, body): s.status_code, s._b = code, body; s.text = json.dumps(body)
    def json(s): return s._b
EXISTING = {}
calls = []
def fake(method, url, params=None, json=None, **kw):
    calls.append((method, url.rsplit("/", 1)[1], dict(params or {})))
    if method == "GET" and (params or {}).get("filter_by") == "Status.All":
        return R(200, {"code": 0, "contacts": [EXISTING] if EXISTING else []})
    if method == "GET":                                   # normal search: inactive contacts / vendors not returned
        return R(200, {"code": 0, "contacts": []})
    return R(400, {"code": 3062, "message": 'The customer "Ankit vector" already exists. Please specify a different name.'})
c.requests.request = fake
w = c.BooksWriter()

EXISTING.update(contact_id="900", contact_name="Ankit Vector", contact_type="customer", status="active")
print("active customer missed by search ->", w.find_or_create_customer("Ankit vector", "+917827243099"))
assert w.find_or_create_customer("Ankit vector") == ("900", False)

for kind, status, words in (("customer", "inactive", "is inactive"), ("vendor", "active", "as a vendor")):
    EXISTING.update(contact_type=kind, status=status)
    try:
        w.find_or_create_customer("Ankit vector"); raise SystemExit("should have stopped")
    except c.BooksError as e:
        print(kind, status, "->", e.user_message); assert words in e.user_message

EXISTING.clear()
try:
    w.find_or_create_customer("Ankit vector"); raise SystemExit("should have stopped")
except c.BooksError as e:
    print("not found ->", e.user_message); assert "could not be matched" in e.user_message

# two contacts named "Prashant": the one with this phone (or email) is used; none of them -> stop
TWO = [{"contact_id": "1", "contact_name": "Prashant", "mobile": "+91 98100 00000"},
       {"contact_id": "2", "contact_name": "prashant", "mobile": "+91 78272 43099", "email": "p@x.com"}]
c.requests.request = lambda m, u, **kw: R(200, {"code": 0, "contacts": TWO})
assert w.find_or_create_customer("Prashant", "+917827243099") == ("2", False)
assert w.find_or_create_customer("Prashant", "", email="P@x.com") == ("2", False)
assert w.find_or_create_customer("Prashant", "+919999999999") == ("1", False)        # exact name "Prashant"
try:
    w.find_or_create_customer("PRASHANT", "+919999999999"); raise SystemExit("should have stopped")
except c.BooksError as e:
    assert "2 customers" in e.user_message
print("two customers named Prashant -> picked by phone / email / exact name, else stop")

# any other Books error is passed on unchanged
c.requests.request = lambda m, u, **kw: R(200, {"code": 0, "contacts": []}) if m == "GET" else R(400, {"code": 1001, "message": "Invalid"})
try:
    w.find_or_create_customer("New Firm"); raise SystemExit("should have stopped")
except c.BooksError as e:
    assert "Invalid" in e.user_message; print("other error ->", e.user_message)
print("ALL OK")
