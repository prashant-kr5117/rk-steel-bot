"""Order-status problems are answered by the bot itself; the chat only goes to a person when the customer asks."""
import os, sys
D = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, D)
sys.dont_write_bytecode = True; sys.stdout.reconfigure(encoding="utf-8")
os.environ.update(ZOHO_BOOKS_ORG_ID="1", ZOHO_CLIENT_ID="c", ZOHO_CLIENT_SECRET="c" * 20, ZOHO_BOOKS_REFRESH_TOKEN="r")
import logging; logging.disable(logging.CRITICAL)
import rk_catalogue as c
import rk_steel_salesiq_bot as b

PHONE = "+919811111111"
EST = {"estimate_id": "1", "estimate_number": "QT-000033", "customer_id": "77", "status": "draft", "total": 5}
fail = [False]


def fake(self, method, path, params=None, body=None):
    if fail[0]:
        raise c.BooksError("Zoho Books is not responding", "x")
    if path.startswith("/contacts/"):
        return {"contact": {"mobile": "9000000000"}}          # someone else's number
    if path == "/estimates":
        return {"estimates": [EST] if "000033" in str(params) or "33" in str(params) else []}
    return {"salesorders": []}


c.BooksWriter._call = b.BooksWriter._call = fake


def say(st, text):
    r = b.process({"handler": "message", "visitor": {"channel": "whatsapp", "channel_id": PHONE, "id": "c1"},
                   "message": {"text": text}}, st)
    return " ".join(r["replies"]), r.get("action")


st = b.new_state("c1", "customer", PHONE); st["awaiting"] = "order_ref"
r, act = say(st, "QT-000033")
assert act != "forward" and "couldn't find QT-000033 for your WhatsApp number" in r and st["awaiting"] == "order_ref", (act, r)
print("OK someone else's order: bot answers, no hand-over, can try again")

fail[0] = True
r, act = say(st, "QT-000033")
assert act != "forward" and "couldn't check" in r, (act, r)
fail[0] = False
print("OK Books lookup failure: bot answers, no hand-over")

st = b.new_state("c1", "customer", PHONE); st["awaiting"] = "order_ref"
for _ in range(3):
    r, act = say(st, "where is it")
assert act != "forward" and "MENU" in r, (act, r)
print("OK no number after 3 tries: bot answers, no hand-over")

st = b.new_state("c1", "customer", PHONE); st["awaiting"] = "order_ref"
r, act = say(st, "call me")
assert act == "forward", (act, r)
print("OK 'call me' mid-question still reaches a person")
print("ALL OK")
