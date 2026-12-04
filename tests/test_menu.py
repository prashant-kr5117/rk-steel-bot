import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.dont_write_bytecode = True
os.environ["SALES_ROSTER_JSON"] = '[{"name":"S","phone":"+919800000001","role":"sales"}]'
import rk_steel_salesiq_bot as b
def p(phone, text, conv="c1"):
    return {"handler":"message","visitor":{"channel":"whatsapp","channel_id":phone,"id":conv},"message":{"text":text}}
def run(state, phone, text):
    return b.process(p(phone, text), state)["replies"][0]
cust = b.new_state("c1", b.sender_role("+919811111111"), "+919811111111")
print("ROLE", cust["role"])
m = run(cust, "+919811111111", "hi"); print(m); assert "Stock" not in m
assert b.menu_choice("1")=="status" and b.menu_choice("2")=="new" and b.menu_choice("3")=="other" and b.menu_choice("stock") is None
r = run(cust, "+919811111111", "2"); print("2 ->", r); assert "requirement" in r
cust2 = b.new_state("c2", "customer", "+919811111111"); cust2["awaiting"]="stock_query"
r = run(cust2, "+919811111111", "GI pipe 50mm"); print("old stock_query ->", r[:120]); assert "Stock available" not in r and cust2.get("awaiting")!="stock_query"
sp = b.new_state("c3", b.sender_role("+919800000001"), "+919800000001"); print("ROLE", sp["role"])
m = run(sp, "+919800000001", "hi"); print(m); assert "Stock check" in m
print("ALL OK")
