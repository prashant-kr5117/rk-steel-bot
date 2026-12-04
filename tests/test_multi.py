import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.dont_write_bytecode = True; sys.stdout.reconfigure(encoding="utf-8")
import rk_crm
calls = []
PHONEBOOK = {"9000000001": ["101"], "9000000002": ["102"], "9000000003": ["103"], "9000000004": ["104"], "9000000005": []}
def fake(self, method, path, params=None, body=None):
    calls.append((method, path))
    if path.endswith("/search"):
        return {"data": [{"id": i} for i in PHONEBOOK[params["phone"]]]}
    return {"data": [{"code": "SUCCESS"} for _ in body["data"]]}
rk_crm.CrmWriter._call = fake
w = rk_crm.CrmWriter()
os.environ["DELIVERED_WHATSAPP_NUMBERS"] = "9000000001,9000000002, 9000000003,9000000004,9000000005"
done, errs = w.notify_delivered_contact("SO-00123", "Sharma Steel", "https://x/pdf/1")
print("by phone:", done, "sent;", errs); assert done == 4 and len(errs) == 1 and "…0005" in errs[0]
put = [c for c in calls if c[0] == "PUT"]; assert len(put) == 1; print("one CRM update for all:", put)
calls.clear(); os.environ["CRM_DELIVERED_CONTACT_IDS"] = "101,102,103,104,105"
done, errs = w.notify_delivered_contact("SO-00124", "Gupta", "https://x/pdf/2")
print("by IDs:", done, errs, "| searches:", sum(1 for c in calls if "search" in c[1])); assert done == 5 and not errs
print("ALL OK")
