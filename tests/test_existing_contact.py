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

# the live 13:30 case: search finds nothing, create -> 3062, the lookup returns "Prashant" and "prashant"
PR = [{"contact_id": "1", "contact_name": "prashant", "contact_type": "customer", "status": "active", "mobile": "+91 98100 00000"},
      {"contact_id": "2", "contact_name": "Prashant", "contact_type": "customer", "status": "active", "mobile": "+91 78272 43099"}]
MADE = {}          # contacts created in this fake Books: name -> id
def books(m, u, params=None, json=None, **kw):
    params = params or {}
    if m == "GET" and params.get("filter_by") == "Status.All":
        want = params.get("contact_name", "")
        made = [{"contact_id": i, "contact_name": n, "contact_type": "customer", "status": "active"}
                for n, i in MADE.items() if n == want]
        return R(200, {"code": 0, "contacts": made or [x for x in PR if x["contact_name"].lower() == want.lower()]})
    if m == "GET":
        return R(200, {"code": 0, "contacts": SEARCH})
    name = json["contact_name"]
    if name.lower() in {"prashant"} | {x["contact_name"].lower() for x in PR} or name in MADE:
        return R(400, {"code": 3062, "message": f'The customer "{name}" already exists.'})
    MADE[name] = "N" + str(len(MADE) + 1)
    return R(201, {"code": 0, "contact": {"contact_id": MADE[name]}})
c.requests.request = books
SEARCH = []
assert w.find_or_create_customer("Prashant", "+917827243099") == ("2", False)      # by phone
r = w.find_or_create_customer("prashant", "+919999999999")
print("3062, same name, other phone ->", r, list(MADE)); assert r == ("N1", True) and "prashant (9999999999)" in MADE
assert w.find_or_create_customer("prashant", "+919999999999") == ("N1", False)     # next order: the same new customer
try:
    w.find_or_create_customer("Prashant"); raise SystemExit("should have stopped")
except c.BooksError as e:
    assert "Several customers" in e.user_message                                    # no phone: never guess
print("3062 with two same-name contacts -> by phone, else new 'Name (phone)', reused next time")

# the search returns two contacts named "Prashant": by phone or email, else new "Name (phone)"
SEARCH = [{"contact_id": "1", "contact_name": "Prashant", "mobile": "+91 98100 00000"},
          {"contact_id": "2", "contact_name": "prashant", "mobile": "+91 78272 43099", "email": "p@x.com"}]
assert w.find_or_create_customer("Prashant", "+917827243099") == ("2", False)
assert w.find_or_create_customer("Prashant", "", email="P@x.com") == ("2", False)
r = w.find_or_create_customer("Prashant", "+918888888888"); assert r[1] and "Prashant (8888888888)" in MADE, r
print("two customers named Prashant -> picked by phone / email, else a new customer with the phone")

# safety net: the name belongs to an inactive contact -> with a phone, a new "Name (phone)" gets the quote
PR[:] = [{"contact_id": "7", "contact_name": "Apoorav chaudhary", "contact_type": "customer", "status": "inactive"}]
SEARCH = []
r = w.find_or_create_customer("Apoorav chaudhary", "+917827243099")
print("inactive same-name contact + phone ->", r); assert r[1] and "Apoorav chaudhary (7827243099)" in MADE
try:
    w.find_or_create_customer("Apoorav chaudhary"); raise SystemExit("should have stopped")
except c.BooksError as e:
    assert "inactive" in e.user_message; print("inactive, no phone -> team:", e.user_message)

# any other Books error is passed on unchanged
c.requests.request = lambda m, u, **kw: R(200, {"code": 0, "contacts": []}) if m == "GET" else R(400, {"code": 1001, "message": "Invalid"})
try:
    w.find_or_create_customer("New Firm"); raise SystemExit("should have stopped")
except c.BooksError as e:
    assert "Invalid" in e.user_message; print("other error ->", e.user_message)
print("ALL OK")
