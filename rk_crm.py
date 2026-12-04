"""RK Steel - Zoho CRM writer: Account (firm), Contact (person), Deal; linked to the Books estimate. Opt-in.

Switched on with ZOHO_CRM_ENABLED=true. Uses the combined refresh token (ZOHO_CRM_REFRESH_TOKEN, or the
Books token if not set) with scopes ZohoCRM.modules.accounts/contacts/deals READ+CREATE(+UPDATE for deals).
API: Zoho CRM v6, India DC by default [VERIFY module/field API names against RK Steel's CRM layout].

Rules: match before create (Account by exact name; Contact by email, then phone). One match -> reuse;
several -> stop and ask (no guessing, no duplicates). Re-confirming updates the same Deal.
"""
import datetime
import os
import re

import requests

from rk_catalogue import TokenCache

def crm_settings():
    return {"base": os.getenv("ZOHO_CRM_API_BASE", "https://www.zohoapis.in/crm/v6").rstrip("/"),
            "accounts": os.getenv("ZOHO_ACCOUNTS_URL", "https://accounts.zoho.in").rstrip("/"),
            "client_id": os.getenv("ZOHO_CLIENT_ID", "").strip(),
            "client_secret": os.getenv("ZOHO_CLIENT_SECRET", "").strip(),
            "refresh_token": (os.getenv("ZOHO_CRM_REFRESH_TOKEN", "") or os.getenv("ZOHO_BOOKS_REFRESH_TOKEN", "")).strip(),
            "stage": os.getenv("CRM_DEAL_STAGE", "Estimate Prepared").strip(),
            "close_days": int(os.getenv("CRM_DEAL_CLOSE_DAYS", "30") or 30),
            "gst_field": os.getenv("CRM_ACCOUNT_GST_FIELD", "").strip()}


def dispatch_settings():
    """Sales Order confirmed -> Deal 'Ready for Dispatch' + RK Dispatch contact update (CRM workflow sends WhatsApp)."""
    return {"stage": os.getenv("CRM_DISPATCH_STAGE", "Ready for Dispatch").strip(),
            "deal_so_field": os.getenv("CRM_DEAL_SO_FIELD", "Sales_Order_No").strip(),
            "deal_link_field": os.getenv("CRM_DEAL_LINK_FIELD", "Order_Link").strip(),
            "contact_id": os.getenv("CRM_DISPATCH_CONTACT_ID", "").strip(),
            "contact_phone": os.getenv("DISPATCH_WHATSAPP_NUMBERS", "").split(",")[0].strip(),
            "c_order_field": os.getenv("CRM_DISPATCH_ORDER_FIELD", "Dispatch_Order_No").strip(),
            "c_customer_field": os.getenv("CRM_DISPATCH_CUSTOMER_FIELD", "Dispatch_Customer").strip(),
            "c_link_field": os.getenv("CRM_DISPATCH_LINK_FIELD", "Dispatch_Order_Link").strip()}

def delivered_crm_settings():
    """Sales Order delivered -> fields on the staff contact (CRM workflow sends the WhatsApp template)."""
    ids = os.getenv("CRM_DELIVERED_CONTACT_IDS", "") or os.getenv("CRM_DELIVERED_CONTACT_ID", "")
    return {"contact_ids": [x.strip() for x in ids.split(",") if x.strip()],
            "phones": [x.strip() for x in os.getenv("DELIVERED_WHATSAPP_NUMBERS", "").split(",") if x.strip()],
            "c_order_field": os.getenv("CRM_DELIVERED_ORDER_FIELD", "Delivered_Order_No").strip(),
            "c_customer_field": os.getenv("CRM_DELIVERED_CUSTOMER_FIELD", "Delivered_Customer").strip(),
            "c_link_field": os.getenv("CRM_DELIVERED_LINK_FIELD", "Delivered_Order_Link").strip()}


def crm_enabled():
    s = crm_settings()
    return os.getenv("ZOHO_CRM_ENABLED", "false").strip().lower() == "true" and \
        all(s[k] for k in ("client_id", "client_secret", "refresh_token"))

CRM_TOKEN = TokenCache()


class CrmError(Exception):
    def __init__(self, user_message, detail=""):
        super().__init__(user_message)
        self.user_message, self.detail = user_message, detail


def _crit_value(v):
    """Escape a value for a CRM search criteria expression."""
    return re.sub(r"([(),\\])", r"\\\1", str(v))


class CrmWriter:
    def __init__(self, note=None):
        self.note = note or (lambda stage, status, detail="": None)

    def _call(self, method, path, params=None, body=None):
        s = crm_settings()
        token = CRM_TOKEN.get(s, self.note)
        if not token:
            raise CrmError("Zoho CRM is not reachable (token problem).", "no token")
        r = requests.request(method, s["base"] + path, params=params, json=body, timeout=10,
                             headers={"Authorization": "Zoho-oauthtoken " + token})
        if r.status_code == 204:                         # search with no results
            self.note("crm-" + method.lower() + path.replace("/", "-"), 204, "no match")
            return {"data": []}
        try:
            data = r.json()
        except ValueError:
            data = {}
        ok = r.status_code in (200, 201, 202)
        rows = data.get("data") if isinstance(data.get("data"), list) else []
        if ok and method in ("POST", "PUT") and rows and str(rows[0].get("code", "")).upper() != "SUCCESS":
            ok = False
        msg = (rows[0].get("message") if rows else None) or data.get("message") or f"HTTP {r.status_code}"
        self.note("crm-" + method.lower() + path.split("?")[0].replace("/", "-"), r.status_code, "ok" if ok else str(msg)[:200])
        if not ok:
            raise CrmError("Zoho CRM refused the request: " + str(msg)[:160], r.text[:300])
        return data

    def _search(self, module, **params):
        return self._call("GET", f"/{module}/search", params=params).get("data", []) or []

    @staticmethod
    def _created_id(data):
        return str(data["data"][0]["details"]["id"])

    def find_or_create_account(self, firm, phone="", gstin=""):
        hits = self._search("Accounts", criteria=f"(Account_Name:equals:{_crit_value(firm)})")
        if len(hits) == 1:
            return str(hits[0]["id"]), False
        if len(hits) > 1:
            raise CrmError(f"{len(hits)} CRM accounts are named '{firm}'. Please pick the right one in CRM; no Deal was created.")
        s = crm_settings()
        rec = {"Account_Name": firm[:200]}
        if phone:
            rec["Phone"] = phone
        if gstin:
            if s["gst_field"]:
                rec[s["gst_field"]] = gstin
            else:
                rec["Description"] = f"GSTIN: {gstin}"
        return self._created_id(self._call("POST", "/Accounts", body={"data": [rec]})), True

    def find_or_create_contact(self, contact_name, email="", phone="", account_id=""):
        hits = []
        if email:
            hits = self._search("Contacts", email=email)
        if not hits and phone:
            hits = self._search("Contacts", phone=phone)
        if len(hits) == 1:
            return str(hits[0]["id"]), False
        if len(hits) > 1:
            raise CrmError(f"{len(hits)} CRM contacts share this email/phone. Please check in CRM; no Deal was created.")
        parts = contact_name.strip().split()
        rec = {"Last_Name": (parts[-1] if parts else contact_name)[:80]}
        if len(parts) > 1:
            rec["First_Name"] = " ".join(parts[:-1])[:40]
        if email:
            rec["Email"] = email
        if phone:
            rec["Phone"] = phone
            rec["Mobile"] = phone                       # Mobile is mandatory in RK Steel's Contacts layout
        if account_id:
            rec["Account_Name"] = {"id": account_id}
        return self._created_id(self._call("POST", "/Contacts", body={"data": [rec]})), True

    def upsert_deal(self, deal_id, name, account_id, contact_id, amount, description):
        s = crm_settings()
        rec = {"Deal_Name": name[:120], "Amount": round(float(amount or 0), 2), "Description": description[:2000]}
        if account_id:
            rec["Account_Name"] = {"id": account_id}
        if contact_id:
            rec["Contact_Name"] = {"id": contact_id}
        if deal_id:
            self._call("PUT", f"/Deals/{deal_id}", body={"data": [rec]})
            return deal_id, False
        rec["Stage"] = s["stage"]
        rec["Closing_Date"] = (datetime.date.today() + datetime.timedelta(days=s["close_days"])).isoformat()
        return self._created_id(self._call("POST", "/Deals", body={"data": [rec]})), True

    # -- dispatch -------------------------------------------------------------------------------
    def find_deal(self, deal_id="", deal_name=""):
        """Deal id as given (from Books' zcrm_potential_id), else exactly one Deal with this name."""
        if deal_id:
            return str(deal_id)
        if not deal_name:
            return ""
        hits = self._search("Deals", criteria=f"(Deal_Name:equals:{_crit_value(deal_name)})")
        return str(hits[0]["id"]) if len(hits) == 1 else ""

    def mark_deal_ready(self, deal_id, so_number, link):
        d = dispatch_settings()
        rec = {}
        if d["stage"]:
            rec["Stage"] = d["stage"]
        if d["deal_so_field"]:
            rec[d["deal_so_field"]] = so_number[:100]
        if d["deal_link_field"]:
            rec[d["deal_link_field"]] = link[:250]
        self._call("PUT", f"/Deals/{deal_id}", body={"data": [rec]})

    def dispatch_contact_id(self):
        d = dispatch_settings()
        if d["contact_id"]:
            return d["contact_id"]
        digits = re.sub(r"\D", "", d["contact_phone"])[-10:]
        if not digits:
            raise CrmError("No dispatch number is set (DISPATCH_WHATSAPP_NUMBERS).")
        hits = self._search("Contacts", phone=digits)
        if len(hits) != 1:
            raise CrmError(f"Expected one CRM contact with phone {digits[-4:].rjust(10, '*')}, found {len(hits)}. "
                           "Create the 'RK Dispatch' contact or set CRM_DISPATCH_CONTACT_ID.")
        return str(hits[0]["id"])

    def notify_dispatch_contact(self, so_number, customer, link):
        """Writing these fields fires the CRM workflow that sends the WhatsApp template."""
        d = dispatch_settings()
        cid = self.dispatch_contact_id()
        rec = {d["c_order_field"]: so_number[:100], d["c_customer_field"]: customer[:200], d["c_link_field"]: link[:250]}
        self._call("PUT", f"/Contacts/{cid}", body={"data": [{k: v for k, v in rec.items() if k}]})
        return cid

    def delivered_contact_ids(self):
        """The staff contacts that get the 'order delivered' WhatsApp (one per person; WhatsApp cannot post to
        groups). CRM_DELIVERED_CONTACT_IDS if set, else one contact per number in DELIVERED_WHATSAPP_NUMBERS."""
        d = delivered_crm_settings()
        if d["contact_ids"]:
            return d["contact_ids"], []
        ids, errors = [], []
        for phone in d["phones"]:
            digits = re.sub(r"\D", "", phone)[-10:]
            hits = self._search("Contacts", phone=digits)
            if len(hits) == 1:
                ids.append(str(hits[0]["id"]))
            else:
                errors.append(f"number …{digits[-4:]}: expected one CRM contact, found {len(hits)}")
        return ids, errors

    def notify_delivered_contact(self, so_number, customer, link):
        """'Order delivered' notice: writing these fields on each staff contact fires the CRM workflow that sends
        the WhatsApp template to that person. Returns (contacts updated, errors)."""
        d = delivered_crm_settings()
        ids, errors = self.delivered_contact_ids()
        if not ids and not errors:
            raise CrmError("No number is set for the delivered notice (DELIVERED_WHATSAPP_NUMBERS).")
        rec = {d["c_order_field"]: so_number[:100], d["c_customer_field"]: customer[:200], d["c_link_field"]: link[:250]}
        rec = {k: v for k, v in rec.items() if k}
        # One request for all contacts (CRM accepts up to 100 records per update).
        data = self._call("PUT", "/Contacts", body={"data": [dict(rec, id=i) for i in ids]}) if ids else {"data": []}
        done = 0
        for i, row in zip(ids, data.get("data") or []):
            if str(row.get("code", "")).upper() == "SUCCESS":
                done += 1
            else:
                errors.append(f"contact …{i[-4:]}: {row.get('message', 'not updated')}")
        return done, errors

    def create_callback_task(self, subject, description):
        """A 'call this customer' Task in Zoho CRM (owner = the token's user). A CRM workflow on Tasks can
        send the WhatsApp/e-mail alert to the team."""
        rec = {"Subject": subject[:250], "Description": description[:2000], "Priority": "High",
               "Status": "Not Started", "Due_Date": datetime.date.today().isoformat()}
        return self._created_id(self._call("POST", "/Tasks", body={"data": [rec]}))
