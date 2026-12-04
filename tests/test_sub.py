import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.dont_write_bytecode = True; sys.stdout.reconfigure(encoding="utf-8")
os.environ.update(ZOHO_BOOKS_ORG_ID="1", ZOHO_CLIENT_ID="cid", ZOHO_CLIENT_SECRET="cs", ZOHO_BOOKS_REFRESH_TOKEN="ADMIN_RT")
os.environ.pop("ZOHO_BOOKS_SUBMITTER_REFRESH_TOKEN", None)
import rk_catalogue as c
class R:
    def __init__(s, j, code=200): s._j=j; s.status_code=code; s.content=b"x"; s.text=""
    def json(s): return s._j
calls=[]
def post(url, timeout=None, data=None): return R({"access_token":"AT_"+data["refresh_token"], "expires_in":3600})
def request(method, url, params=None, json=None, timeout=None, headers=None):
    calls.append((method, url.split("/v3")[1], headers["Authorization"].split()[-1])); return R({"code":0})
c.requests.post=post; c.requests.request=request
w=c.BooksWriter()
print("no staff token:", w.submit_estimate("E1"), calls); assert not calls
os.environ["ZOHO_BOOKS_SUBMITTER_REFRESH_TOKEN"]="STAFF_RT"
w._call("GET","/estimates/E1")
print("staff token:", w.submit_estimate("E1")); print(calls)
assert calls[0][2]=="AT_ADMIN_RT" and calls[1]==("POST","/estimates/E1/submit","AT_STAFF_RT")
print("ALL OK")
