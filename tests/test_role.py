import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.dont_write_bytecode = True
os.environ["SALES_ROSTER_JSON"] = '[{"name":"Real","phone":"+919800000001","role":"sales","salesperson_name":"Ravi"}]'
sys.stdout.reconfigure(encoding="utf-8")
os.environ["ROLE_SWITCH_NUMBERS"] = "9811111111"
import rk_steel_salesiq_bot as b
n=[0]
def say(phone, text, conv="c1"):
    n[0]+=1
    p={"handler":"message","visitor":{"channel":"whatsapp","channel_id":phone,"id":conv},"message":{"text":text},"request":{"id":""}}
    p["message"]["id"]="m%d"%n[0]
    return b._process(p, None)["replies"][0]
T="+919811111111"; O="+919822222222"; R="+919800000001"
r=say(T,"hi"); assert "1. Order status" in r, r            # tester not in roster = customer
r=say(T,"role"); print(r); assert "CUSTOMER" in r
r=say(T,"ROLE ADMIN"); print(r); assert "ADMIN" in r and "Upload price list" in r
r=say(T,"menu"); assert "Upload price list" in r, r
r=say(T,"role sales"); print(r); assert "SALESPERSON" in r and "No Zoho salesperson" in r and "Stock check" in r
r=say(T,"role sales Ravi Kumar"); assert "No Zoho" not in r
assert b.roster_entry(T)["salesperson_name"]=="Ravi Kumar"
r=say(T,"role dispatch"); assert "Order list" in r, r
r=say(T,"role customer"); assert "1. Order status" in r, r
r=say(T,"role admin", conv="c9"); r=say(T,"hi", conv="c10"); assert "Upload price list" in r, r   # survives new chat
r=say(T,"ROLE RESET"); print(r); assert "1. Order status" in r
# other numbers cannot switch
r=say(O,"role admin", conv="o1"); assert "ADMIN" not in r and "Test mode" not in r; print("other:", r[:80])
r=say(R,"role admin", conv="r1"); assert "Test mode" not in r; print("real sales:", r[:80])
assert b.sender_role(R)=="salesperson" and b.sender_role(O)=="customer"
print("ALL OK")
