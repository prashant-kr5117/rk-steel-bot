import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.dont_write_bytecode = True; sys.stdout.reconfigure(encoding="utf-8")
os.environ.update(DISPATCH_WEBHOOK_SECRET="s"*30, ZOHO_BOOKS_ORG_ID="1", ZOHO_CLIENT_ID="c", ZOHO_CLIENT_SECRET="c",
                  ZOHO_BOOKS_REFRESH_TOKEN="r", ZOHO_SALESIQ_REFRESH_TOKEN="r", SALESIQ_SCREEN_NAME="rksteel",
                  SALESIQ_WA_APP_ID="111", SALESIQ_WA_DEPARTMENT_ID="222",
                  SALES_ROSTER_JSON='[{"name":"Ravi","phone":"+919800000001","role":"sales","salesperson_name":"Ravi Kumar"},'
                                    '{"name":"Boss","phone":"+919800000009","role":"admin"}]')
import rk_steel_salesiq_bot as b
from flask import Flask, request
app = Flask(__name__)

EST = {"estimate_id": "55", "estimate_number": "EST-00042", "status": "approved", "customer_id": "c1",
       "customer_name": "Sharma Steel", "salesperson_name": "Ravi Kumar"}
CONTACT = {"contact_name": "Sharma Steel", "contact_persons": [{"is_primary_contact": True, "first_name": "Amit",
                                                                "mobile": "98765 43210"}]}
comments = []
class W:
    def __init__(s, note=None, as_submitter=False): pass
    def get_estimate(s, i): return dict(EST)
    def get_contact(s, i): return dict(CONTACT)
    def estimate_pdf(s, i): return b"%PDF-1.4 test"
    def comment_estimate(s, i, t): comments.append(t); COMMENTS.setdefault(i, []).append(t)
    def estimate_comments(s, i): return list(COMMENTS.get(i, []))
    def recent_estimates(s, status, since): return [dict(e) for e in RECENT if e["status"] == status]
COMMENTS, RECENT = {}, []
b.BooksWriter = W
b.books_configured = lambda: True
b.salesiq_access_token = lambda: "tok"

posts, gets = [], []
class R:
    def __init__(s, code, body): s.status_code, s._b = code, body; s.ok = code < 300; s.text = json.dumps(body); s.content = s.text.encode()
    def json(s): return s._b
def fake_get(url, **kw):
    gets.append(url)
    if url.endswith("/visitorchannels/whatsapp/templates"):
        return R(200, {"data": {"templates": [{"id": "9001", "name": "estimate_approved_pdf", "status": "APPROVED"}]}})
    return R(200, {"data": {"templates": []}})
FAIL_FIRST = {"on": True}
def fake_post(url, **kw):
    posts.append((url, kw))
    if FAIL_FIRST["on"] and len(posts) == 1:
        return R(400, {"error": {"code": 1051, "message": "Invalid JSON"}})
    return R(200, {"data": {"id": "m1"}})
b.requests.get, b.requests.post = fake_get, fake_post

def hook(qs="?key=" + "s"*30, body=None):
    with app.test_request_context("/zoho/estimate/approved" + qs, method="POST", json=body or {"estimate": {"estimate_id": "55"}}):
        r = b.handler(request)
        return r[1], r[0].get_json()

b.MEMORY_SEGMENT._d.clear()
code, out = hook(); print("approved ->", code, out)
assert code == 200 and out["sent"] == 2 and out["to"] == ["customer", "salesperson"] and out["pdf"], out
url, kw = posts[-1]
assert url == "https://salesiq.zoho.in/api/v2/rksteel/proactivemessages", url
assert kw["files"]["file"][0] == "EST-00042.pdf" and kw["files"]["file"][1].startswith(b"%PDF")
def phone_of(k):
    d = k.get("data") or {}
    users = json.loads(d["users"]) if "users" in d else json.loads(d["data"])["users"] if "data" in d else k["json"]["users"]
    return users["people"][0]["phone_number"]
sent_to = [phone_of(k) for _, k in posts[1:]]        # posts[0] was the refused first try for the customer
print("sent to:", sent_to); assert sent_to == ["+919876543210", "+919800000001"], sent_to
fields = posts[-1][1]["data"]
assert fields["template_id"] == "9001" and fields["app_id"] == "111" and fields["channel"] == "whatsapp"
assert json.loads(fields["placeholders"]) == {"estimate_no": "EST-00042", "customer": "Sharma Steel"}
assert "customer and salesperson" in comments[-1], comments
print("template looked up by name:", any(g.endswith("/visitorchannels/whatsapp/templates") for g in gets))

n = len(posts)
code, out = hook(); print("same estimate again ->", code, out); assert out["sent"] == 0 and len(posts) == n

EST.update(estimate_id="56", estimate_number="EST-00043", status="pending_approval")
code, out = hook(body={"estimate": {"estimate_id": "56"}}); print("not approved ->", code, out)
assert out["sent"] == 0 and "not approved" in out["reason"] and len(posts) == n

code, _ = hook(qs="?key=bad"); assert code == 404; print("wrong key -> 404")

# template / channel problem: stop at once, nothing recorded, the next approval can retry
EST.update(status="approved", salesperson_name="")
FAIL_FIRST["on"] = False
b.requests.post = lambda url, **kw: (posts.append((url, kw)) or R(400, {"code": 19610, "message": "This whatsapp template is inactive"}))
code, out = hook(body={"estimate": {"estimate_id": "56"}}); print("inactive template ->", code, out)
assert out["sent"] == 0 and len(posts) == n + 1 and "19610" in out["errors"][0]

# Books did not call the bot: the check finds approved quotes itself, sends once, and never again
b.requests.post = fake_post; FAIL_FIRST["on"] = False
b.MEMORY_SEGMENT._d.clear()
EST.update(estimate_id="60", estimate_number="QT-000041", status="approved", salesperson_name="Ravi Kumar")
RECENT[:] = [dict(EST)]
n = len(posts)
out = b.poll_approved_estimates(); print("check ->", out)
assert out["checked"] == 1 and out["notified"] == ["QT-000041: customer, salesperson"] and len(posts) == n + 2
b.MEMORY_SEGMENT._d.clear()                       # a restart loses the cache: the Books comment still stops a repeat
out = b.poll_approved_estimates(); print("check again after restart ->", out)
assert out["notified"] == [] and len(posts) == n + 2
code, out = hook(body={"estimate": {"estimate_id": "60"}}); print("Books webhook for the same quote ->", out)
assert out["sent"] == 0 and len(posts) == n + 2
with app.test_request_context("/zoho/estimate/poll?key=bad"):
    assert b.handler(request)[1] == 404
with app.test_request_context("/zoho/estimate/poll?key=" + "s"*30):
    r = b.handler(request); print("manual check URL ->", r[1], r[0].get_json()); assert r[1] == 200
os.environ["APPROVED_POLL_MINUTES"] = "0"; assert b.start_approval_poller() is False

# not configured
os.environ["SALESIQ_WA_APP_ID"] = ""
code, out = hook(body={"estimate": {"estimate_id": "57"}}); print("not configured ->", code, out["reason"]); assert code == 503
print("ALL OK")
