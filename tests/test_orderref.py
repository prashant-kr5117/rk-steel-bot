"""Order status finds Books estimates numbered QT-000018 however the customer types the number, and a menu
button tapped while the bot waits for a number opens that option instead of counting as a wrong number."""
import os, sys
D = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, D)
sys.dont_write_bytecode = True; sys.stdout.reconfigure(encoding="utf-8")
os.environ.update(ZOHO_BOOKS_ORG_ID="1", ZOHO_CLIENT_ID="c", ZOHO_CLIENT_SECRET="c" * 20, ZOHO_BOOKS_REFRESH_TOKEN="r",
                  SALES_ROSTER_JSON='[{"name":"S","phone":"+919800000001","role":"sales"}]')
import rk_catalogue as c
import rk_steel_salesiq_bot as b

PHONE = "+919811111111"
ESTIMATES = [{"estimate_id": "1", "estimate_number": "QT-000018", "customer_id": "77", "customer_name": "Sharma Steel",
              "status": "draft", "date": "2026-12-07", "total": 1180},
             {"estimate_id": "2", "estimate_number": "QT-000180", "customer_id": "77", "customer_name": "Sharma Steel",
              "status": "draft", "date": "2026-12-07", "total": 50}]
SALESORDERS = [{"salesorder_id": "9", "salesorder_number": "SO-00018", "customer_id": "77", "customer_name": "Sharma Steel",
                "status": "open", "date": "2026-12-07", "total": 10, "line_items": []}]
calls = []


def fake(self, method, path, params=None, body=None):
    calls.append((path, dict(params or {})))
    params = params or {}
    if path.startswith("/contacts/"):
        return {"contact": {"mobile": "9811111111"}}
    plural, key = ("estimates", "estimate_number") if path == "/estimates" else ("salesorders", "salesorder_number")
    rows = ESTIMATES if plural == "estimates" else SALESORDERS
    if key in params:
        return {plural: [r for r in rows if r[key] == params[key]]}
    if key + "_contains" in params:
        return {plural: [r for r in rows if params[key + "_contains"] in r[key]]}
    return {plural: []}


c.BooksWriter._call = fake
b.BooksWriter._call = fake


def p(text):
    return {"handler": "message", "visitor": {"channel": "whatsapp", "channel_id": PHONE, "id": "c1"},
            "message": {"text": text}}


def say(state, text):
    return " ".join(b.process(p(text), state)["replies"])


# 1. Every way of typing the estimate number finds QT-000018 (and never QT-000180).
for typed in ["QT-000018", "qt 18", "QT-18", "EST-00018", "est 18"]:
    st = b.new_state("c1", "customer", PHONE)
    st["awaiting"] = "order_ref"
    r = say(st, typed)
    assert "Estimate QT-000018" in r and "couldn't find" not in r, (typed, r)
    print(f"OK {typed!r} -> QT-000018")

# A bare number is a Sales Order first.
st = b.new_state("c1", "customer", PHONE); st["awaiting"] = "order_ref"
r = say(st, "18")
assert "SO-00018" in r and "Estimate" not in r, r
print("OK '18' -> SO-00018")

# A number that doesn't exist is still refused.
st = b.new_state("c1", "customer", PHONE); st["awaiting"] = "order_ref"
r = say(st, "QT-000999")
assert "couldn't find QT-000999" in r and "QT-000045" in r, r
print("OK unknown number refused, example shows the QT format")

# 2. Tapping "Place new order" while the bot waits for a number opens the new-order option.
st = b.new_state("c1", "customer", PHONE)
say(st, "hi")
r = say(st, "Order status"); assert "number" in r and st["awaiting"] == "order_ref", r
r = say(st, "Place new order")
assert "requirement" in r and st.get("awaiting") != "order_ref" and st.get("order_ref_asks", 0) == 0, r
print("OK 'Place new order' tapped mid-question opens new order:", r[:60])

st = b.new_state("c1", "customer", PHONE); st["awaiting"] = "order_ref"
r = say(st, "Something else")
assert "question" in r, r
print("OK 'Something else' tapped mid-question opens that option")

# Salesperson: their own menu button works the same way.
SP = "+919800000001"
sp = b.new_state("c3", b.sender_role(SP), SP); sp["awaiting"] = "order_ref"
r = " ".join(b.process({"handler": "message", "visitor": {"channel": "whatsapp", "channel_id": SP, "id": "c3"},
                        "message": {"text": "New requirement"}}, sp)["replies"])
assert "requirement" in r and "couldn't find" not in r, r
print("OK salesperson 'New requirement' tapped mid-question opens it")

assert b.is_menu_label("place new order", "customer") and not b.is_menu_label("QT-18", "customer")
assert c._number_value("QT-000018") == 18 and c._number_value("abc") is None
print("ALL OK")
