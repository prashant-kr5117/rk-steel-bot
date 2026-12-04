"""RK Steel - "Order ready for dispatch" WhatsApp notice via the WhatsApp Cloud API (Meta). Opt-in.

Trigger: a Zoho Books workflow rule (Sales Order -> status Confirmed) calls POST /zoho/salesorder?key=<secret>.
Send:    an APPROVED WhatsApp template from a SECOND business number registered on the Cloud API
         (the SalesIQ number cannot send automated outbound messages).

Settings (app-config.json -> env_variables):
  DISPATCH_WEBHOOK_SECRET   long random string; must match the ?key= in the Zoho Books webhook URL
  WA_PHONE_NUMBER_ID        Cloud API "Phone number ID" of the sending number (Meta app -> WhatsApp -> API setup)
  WA_ACCESS_TOKEN           permanent System User access token with whatsapp_business_messaging
  WA_GRAPH_VERSION          Graph API version shown in your Meta app, e.g. v23.0  [VERIFY current version]
  WA_DISPATCH_TEMPLATE      approved template name, default "order_ready_for_dispatch"
  WA_TEMPLATE_LANG          template language code, default "en"
  DISPATCH_WHATSAPP_NUMBERS comma-separated recipients, e.g. 9773608013
  ORDER_LINK_TEMPLATE       default https://books.zoho.in/app/{org_id}#/salesorders/{salesorder_id}
  DISPATCH_REQUIRE_RELEASED "true" = only when the webhook's release_status is "Released" (payment gate)

Template to submit in Meta (category Utility, language English), body with 3 variables:
  Order {{1}} for {{2}} is ready for dispatch. Details: {{3}}
"""
import os
import re

import requests


def wa_settings():
    return {"phone_number_id": os.getenv("WA_PHONE_NUMBER_ID", "").strip(),
            "token": os.getenv("WA_ACCESS_TOKEN", "").strip(),
            "version": os.getenv("WA_GRAPH_VERSION", "v23.0").strip() or "v23.0",
            "template": os.getenv("WA_DISPATCH_TEMPLATE", "order_ready_for_dispatch").strip(),
            "lang": os.getenv("WA_TEMPLATE_LANG", "en").strip() or "en",
            "recipients": [r for r in (re.sub(r"\D", "", x) for x in os.getenv("DISPATCH_WHATSAPP_NUMBERS", "").split(","))
                           if r],
            "secret": os.getenv("DISPATCH_WEBHOOK_SECRET", "").strip(),
            "link": os.getenv("ORDER_LINK_TEMPLATE",
                              "https://books.zoho.in/app/{org_id}#/salesorders/{salesorder_id}").strip(),
            "require_released": os.getenv("DISPATCH_REQUIRE_RELEASED", "false").strip().lower() == "true"}


def wa_configured():
    s = wa_settings()
    return all(s[k] for k in ("phone_number_id", "token", "template", "secret")) and bool(s["recipients"])


def to_e164_digits(number, default_cc="91"):
    d = re.sub(r"\D", "", number or "")
    if len(d) == 10:
        d = default_cc + d
    return d


def delivered_settings():
    """'Sales Order delivered' notice: one fixed staff number, own approved template.
    Template (Utility, English), 3 variables:  Order {{1}} for {{2}} has been delivered. Details: {{3}}"""
    return {"status": os.getenv("DELIVERED_STATUS", "Delivered").strip() or "Delivered",
            "recipients": [r for r in (re.sub(r"\D", "", x) for x in os.getenv("DELIVERED_WHATSAPP_NUMBERS", "").split(","))
                           if r],
            "template": os.getenv("WA_DELIVERED_TEMPLATE", "order_delivered").strip() or "order_delivered"}


def send_template(to_digits, params, note=None, template=None):
    """Send an approved template to one number. Returns (ok, message_id or error text). Never logs the token."""
    s = dict(wa_settings())
    if template:
        s["template"] = template
    url = f"https://graph.facebook.com/{s['version']}/{s['phone_number_id']}/messages"
    body = {"messaging_product": "whatsapp", "to": to_digits, "type": "template",
            "template": {"name": s["template"], "language": {"code": s["lang"]},
                         "components": [{"type": "body",
                                         "parameters": [{"type": "text", "text": str(p)[:1000]} for p in params]}]}}
    try:
        r = requests.post(url, json=body, timeout=10, headers={"Authorization": "Bearer " + s["token"]})
        data = r.json() if r.content else {}
    except Exception as exc:
        if note:
            note("wa-send", None, type(exc).__name__)
        return False, type(exc).__name__
    if r.status_code == 200 and data.get("messages"):
        msg_id = str(data["messages"][0].get("id", ""))
        if note:
            note("wa-send", 200, f"ok to ***{to_digits[-4:]} id {msg_id[-12:]}")
        return True, msg_id
    err = (data.get("error") or {}).get("message") or f"HTTP {r.status_code}"
    if note:
        note("wa-send", r.status_code, f"to ***{to_digits[-4:]}: {err}"[:200])
    return False, str(err)[:200]


def read_payload(request):
    """Zoho Books webhooks can post JSON or form fields; accept both (and query parameters)."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    if isinstance(data.get("salesorder"), dict):         # Books "Default Payload": {"salesorder": {...}}
        data = {k: v for k, v in data["salesorder"].items() if not isinstance(v, (dict, list))}
    for src in (request.form, request.args):
        for k in src:
            data.setdefault(k, src.get(k))
    norm = {str(k).strip().lower(): (v if isinstance(v, str) else str(v)) for k, v in data.items() if k != "key"}
    return {"salesorder_id": norm.get("salesorder_id", "").strip(),
            "salesorder_number": norm.get("salesorder_number", "").strip(),
            "status": norm.get("status", "").strip().lower(),
            "customer_name": norm.get("customer_name", "").strip(),
            "release_status": norm.get("release_status", "").strip(),
            "zcrm_potential_id": (norm.get("zcrm_potential_id", "") or norm.get("deal_id", "")).strip(),
            "reference_number": norm.get("reference_number", "").strip()}
