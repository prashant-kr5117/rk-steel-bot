"""RK Steel - Sales Order portal (mobile web pages opened from WhatsApp links).

Who sees what (role comes from the signed link, which the bot only issues to a verified WhatsApp number):
  admin      all Sales Orders, open, PDF, change dispatch status
  dispatch   all Sales Orders, open, PDF, change dispatch status, search
  sales      only Sales Orders whose Books salesperson is them, open, PDF
  pdf links  one Sales Order PDF (sent to customers in the chat)

Links are signed with PORTAL_SECRET (HMAC) and expire (PORTAL_LINK_HOURS, default 12). Nothing is kept
on the server, so links keep working across restarts and instances.

Dispatch status lives in a Sales Order custom dropdown field (DISPATCH_STATUS_FIELD, default
cf_dispatch_status). The status buttons are that field's options, read live from Zoho Books (cached 10 min), so
adding or renaming an option in Books (Settings > Sales Orders > Field Customization) shows up here by itself.
DISPATCH_STATUSES is only the fallback when Books' field settings can't be read.
"""
import base64
import hashlib
import hmac
import html
import json
import logging
import os
import re
import secrets
import time
import urllib.parse

from flask import make_response, redirect

from rk_catalogue import BooksError, BooksWriter, books_configured, custom_field_value, exact_option, inr

LOG = logging.getLogger("rksteel")
_EPHEMERAL_SECRET = secrets.token_hex(32)


# Set by the bot: called after a dispatch status change made on the order page -> fn(so_id, so, old, new).
ON_STATUS_CHANGE = None


def portal_settings():
    statuses = [s.strip() for s in os.getenv("DISPATCH_STATUSES",
                                             "Pending,Ready for Dispatch,Packed,Dispatched,Delivered").split(",") if s.strip()]
    return {"secret": os.getenv("PORTAL_SECRET", "").strip(),
            "hours": max(1, min(24 * 7, int(os.getenv("PORTAL_LINK_HOURS", "12") or 12))),
            "pdf_hours": max(1, min(24 * 30, int(os.getenv("PDF_LINK_HOURS", "72") or 72))),
            "field": os.getenv("DISPATCH_STATUS_FIELD", "cf_dispatch_status").strip(),
            # Dispatch status buttons are switched off for now (only "Confirm order" is offered); set 1 to bring them back.
            "dispatch_buttons": os.getenv("PORTAL_DISPATCH_BUTTONS", "0").strip().lower() in ("1", "true", "yes", "on"),
            "statuses": statuses,
            "base": os.getenv("PUBLIC_BASE_URL", "").rstrip("/")}


_STATUS_CACHE = {"at": 0.0, "list": [], "source": "", "attempts": []}
STATUS_CACHE_SECONDS = 600


def dispatch_statuses(refresh=False, so_id=None):
    """(statuses, source). The Books dropdown's options when readable, else DISPATCH_STATUSES.
    so_id (an order being viewed) lets Books' edit page for that order be used as a source too."""
    now = time.time()
    c = _STATUS_CACHE
    if not refresh and c["list"] and now - c["at"] < (STATUS_CACHE_SECONDS if c["source"] == "books" else 60):
        return list(c["list"]), c["source"]
    s = portal_settings()
    opts, attempts = [], []
    if books_configured():
        w = BooksWriter(note=_note)
        try:
            opts = w.dropdown_options("salesorder", s["field"], record_id=so_id)
        except Exception:                       # never break the page over this
            LOG.exception("Reading the dispatch status options from Books failed")
        attempts = list(getattr(w, "option_attempts", []))
    if opts:
        c.update(at=now, list=opts, source="books", attempts=attempts)
    else:
        c.update(at=now, list=list(s["statuses"]), source="DISPATCH_STATUSES setting", attempts=attempts)
        LOG.warning("Dispatch status options not readable from Books field %s; using DISPATCH_STATUSES. Tried: %s",
                    s["field"], " | ".join(attempts))
    return list(c["list"]), c["source"]


def blank_label(statuses):
    """How an order with no dispatch status yet is shown."""
    return next((st for st in statuses if st.lower() == "pending"), "Not set")


def portal_configured():
    return bool(portal_settings()["base"]) and books_configured()


# ---------------------------------------------------------------- signed links
def _secret():
    """Link signing key. PORTAL_SECRET when set (24+ chars). Otherwise a key derived from the Zoho client
    secret + Books refresh token, which are the same on every instance and after restarts (a random key
    would make every link "expire" whenever Catalyst restarts or runs a second instance)."""
    s = portal_settings()["secret"]
    if len(s) >= 24:
        return s.encode()
    base = os.getenv("ZOHO_CLIENT_SECRET", "") + "|" + os.getenv("ZOHO_BOOKS_REFRESH_TOKEN", "")
    if len(base) > 20:
        return hashlib.sha256(("rk-portal-links|" + base).encode()).hexdigest().encode()
    return _EPHEMERAL_SECRET.encode()


def secret_source():
    if len(portal_settings()["secret"]) >= 24:
        return "PORTAL_SECRET"
    if len(os.getenv("ZOHO_CLIENT_SECRET", "") + "|" + os.getenv("ZOHO_BOOKS_REFRESH_TOKEN", "")) > 20:
        return "derived"
    return "temporary"


def sign(claims, hours):
    body = dict(claims, exp=int(time.time() + hours * 3600))
    b = base64.urlsafe_b64encode(json.dumps(body, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = hmac.new(_secret(), b.encode(), hashlib.sha256).hexdigest()[:32]
    return b + "." + sig


def verify(token):
    """Claims dict, or None when the token is forged, damaged or expired."""
    try:
        b, sig = token.split(".", 1)
        good = hmac.new(_secret(), b.encode(), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(sig, good):
            LOG.warning("Portal link rejected: signature mismatch (key source %s)", secret_source())
            return None
        claims = json.loads(base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)))
        if claims.get("exp", 0) > time.time():
            return claims
        LOG.info("Portal link rejected: expired %d min ago", int((time.time() - claims.get("exp", 0)) / 60))
        return None
    except Exception:
        LOG.warning("Portal link rejected: damaged token")
        return None


def portal_link(role, phone, name="", salesperson=""):
    """Order list link for an internal user ('' when the portal is not set up)."""
    s = portal_settings()
    if not s["base"]:
        return ""
    return f"{s['base']}/p/{sign({'k': 'portal', 'r': role, 'ph': phone[-4:], 'n': name[:40], 'sp': salesperson[:80]}, s['hours'])}"


def pdf_link(salesorder_id, number=""):
    """Link that opens one Sales Order PDF (for customers)."""
    s = portal_settings()
    if not s["base"] or not salesorder_id:
        return ""
    return f"{s['base']}/pdf/{sign({'k': 'pdf', 'so': str(salesorder_id), 'no': number[:30]}, s['pdf_hours'])}"


# ---------------------------------------------------------------- pages
CSS = """:root{--bg:#f3f5f8;--card:#fff;--ink:#14181f;--mute:#667085;--line:#e6e9ef;--brand:#0f5bd8;--ok:#127a3c;--warn:#a15c00}
*{box-sizing:border-box}body{margin:0;font-family:Inter,system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--ink)}
header{position:sticky;top:0;z-index:5;background:#0b1f44;color:#fff;padding:14px 16px;display:flex;align-items:center;gap:10px}
header b{font-size:17px}header .who{margin-left:auto;font-size:12px;opacity:.8;text-align:right}
main{max-width:900px;margin:0 auto;padding:14px}
form.search{display:flex;gap:8px;margin-bottom:10px}form.search input{flex:1;padding:12px 14px;border:1px solid var(--line);border-radius:10px;font-size:15px}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;padding:11px 16px;border-radius:10px;border:0;background:var(--brand);
color:#fff;font-weight:600;font-size:15px;text-decoration:none;cursor:pointer}.btn.ghost{background:#fff;color:var(--brand);border:1px solid var(--line)}
.btn.block{display:flex;width:100%;margin-top:10px}
.chips{display:flex;gap:6px;overflow-x:auto;padding-bottom:6px;margin-bottom:6px}
.chip{white-space:nowrap;padding:6px 12px;border-radius:999px;background:#fff;border:1px solid var(--line);color:var(--ink);font-size:13px;text-decoration:none}
.chip.on{background:var(--brand);border-color:var(--brand);color:#fff}
.card{display:block;background:var(--card);border-radius:14px;padding:14px;margin-bottom:10px;box-shadow:0 1px 2px rgba(16,24,40,.06);
color:inherit;text-decoration:none;border:1px solid transparent}a.card:hover{border-color:#c9d6f5}
.row{display:flex;justify-content:space-between;gap:10px;align-items:flex-start}.no{font-weight:700;font-size:16px}
.cust{color:var(--mute);font-size:14px;margin-top:2px}.amt{font-weight:700;white-space:nowrap}.meta{color:var(--mute);font-size:12px;margin-top:8px}
.tag{display:inline-block;padding:3px 9px;border-radius:999px;font-size:12px;font-weight:600;background:#eef2f7;color:#344054;margin:6px 6px 0 0}
.t-open,.t-ready-for-dispatch{background:#e8f0ff;color:#1849a9}.t-packed{background:#fff4e5;color:var(--warn)}
.t-dispatched{background:#e9f7ef;color:var(--ok)}.t-delivered,.t-closed{background:#d1fadf;color:#05603a}.t-void,.t-cancelled{background:#fee4e2;color:#b42318}
.t-pending,.t-draft{background:#f2f4f7;color:#475467}
table{width:100%;border-collapse:collapse;font-size:14px}td,th{padding:9px 6px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{color:var(--mute);font-weight:600;font-size:12px}td.r,th.r{text-align:right}
select{width:100%;padding:12px;border-radius:10px;border:1px solid var(--line);font-size:15px;background:#fff}
.note{color:var(--mute);font-size:13px}.ok{background:#d1fadf;color:#05603a;padding:10px 12px;border-radius:10px;margin-bottom:10px;font-weight:600}
.sgrid{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:8px}
.sbtn{padding:13px 10px;border-radius:10px;border:1px solid var(--line);background:#fff;color:var(--brand);font-weight:600;font-size:15px;cursor:pointer}
.sbtn.on{border-color:transparent;cursor:default}.sbtn:disabled:not(.on){opacity:.5}
.err{background:#fee4e2;color:#b42318;padding:10px 12px;border-radius:10px;margin-bottom:10px}
.pager{display:flex;justify-content:space-between;margin-top:6px}h2{font-size:15px;margin:2px 0 10px}
.kv{display:grid;grid-template-columns:auto 1fr;gap:4px 12px;font-size:14px}.kv span:nth-child(odd){color:var(--mute)}"""

ROLE_LABEL = {"admin": "Admin", "dispatch": "Dispatch", "salesperson": "Sales"}


def _e(x):
    return html.escape(str(x if x is not None else ""))


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s or "").lower()).strip("-") or "none"


def _page(title, claims, body, status=200):
    who = ""
    if claims:
        who = f"<div class=who>{_e(ROLE_LABEL.get(claims.get('r'), ''))}<br>{_e(claims.get('n') or '')}</div>"
    doc = ("<!doctype html><html lang=en><head><meta charset=utf-8>"
           "<meta name=viewport content='width=device-width,initial-scale=1'><meta name=robots content=noindex>"
           f"<title>{_e(title)}</title><style>{CSS}</style></head><body>"
           f"<header><b>RK Steel · {_e(title)}</b>{who}</header><main>{body}</main></body></html>")
    r = make_response(doc, status)
    r.headers["Cache-Control"] = "no-store"
    r.headers["Referrer-Policy"] = "no-referrer"
    return r


def _expired():
    return _page("Link expired", None, "<div class=card><h2>This link has expired</h2>"
                 "<p class=note>Send <b>orders</b> to the RK Steel WhatsApp bot to get a fresh link.</p></div>", 403)


def _can_edit(claims):
    return claims.get("r") in ("admin", "dispatch")


def _mine(claims, so):
    """Sales see only their own orders (Books salesperson name = roster salesperson name)."""
    if claims.get("r") != "salesperson":
        return True
    sp = (claims.get("sp") or "").strip().lower()
    return bool(sp) and str(so.get("salesperson_name", "")).strip().lower() == sp


def _note(stage, status, detail=""):
    LOG.info("portal %s %s %s", stage, status, str(detail)[:120])


def list_page(token, claims, args):
    s = portal_settings()
    w = BooksWriter(note=_note)
    q = (args.get("q") or "").strip()[:60]
    want = (args.get("st") or "").strip()
    page = max(1, min(50, int(args.get("page") or 1) if str(args.get("page") or "1").isdigit() else 1))
    hidden_other, hidden_status = 0, 0
    try:
        if claims.get("r") == "salesperson":
            orders, more = w.list_salesorders(q, page, 200)
            mine = [o for o in orders if _mine(claims, o)]
            hidden_other, orders = len(orders) - len(mine), mine
        else:
            orders, more = w.list_salesorders(q, page, 50)
    except BooksError as exc:
        return _page("Sales Orders", claims, f"<div class=err>{_e(exc.user_message)}</div>", 502)
    statuses, _ = dispatch_statuses()
    blank = blank_label(statuses)
    if want:
        kept = [o for o in orders if (custom_field_value(o, s["field"]) or blank).lower() == want.lower()]
        hidden_status, orders = len(orders) - len(kept), kept
    base = f"/p/{token}"
    chips = [f"<a class='chip{' on' if not want else ''}' href='{base}?q={urllib.parse.quote(q)}'>All</a>"]
    for st in statuses:
        chips.append(f"<a class='chip{' on' if want == st else ''}' href='{base}?q={urllib.parse.quote(q)}&st={urllib.parse.quote(st)}'>{_e(st)}</a>")
    cards = []
    for o in orders:
        ds = custom_field_value(o, s["field"]) or blank
        try:
            amt = inr(float(o.get("total") or 0))
        except (TypeError, ValueError):
            amt = ""
        cards.append(
            f"<a class=card href='{base}/so/{_e(o.get('salesorder_id'))}'><div class=row><div>"
            f"<div class=no>{_e(o.get('salesorder_number'))}</div><div class=cust>{_e(o.get('customer_name'))}</div></div>"
            f"<div class=amt>{_e(amt)}</div></div>"
            f"<span class='tag t-{_slug(o.get('status'))}'>{_e(str(o.get('status', '')).replace('_', ' ').title())}</span>"
            f"<span class='tag t-{_slug(ds)}'>🚚 {_e(ds)}</span>"
            f"<div class=meta>{_e(o.get('date'))}"
            + (f" · {_e(o.get('salesperson_name'))}" if o.get("salesperson_name") and claims.get("r") != "salesperson" else "")
            + (f" · Ref {_e(o.get('reference_number'))}" if o.get("reference_number") else "") + "</div></a>")
    why = ""
    if q and hidden_status:
        why += (f"<p class=note>{hidden_status} matching order(s) have a different dispatch status. "
                f"<a href='{base}?q={urllib.parse.quote(q)}'>Show all statuses</a></p>")
    if q and hidden_other:
        why += (f"<p class=note>{hidden_other} matching order(s) belong to another salesperson, "
                "so they aren't shown here.</p>")
    empty = "<div class=card><p class=note>No sales orders found" + (f" for “{_e(q)}”" if q else "") + ".</p>" + why + (
        "<p class=note>Your orders are matched by the salesperson name in Zoho Books. If this looks wrong, "
        "ask the Admin to check your name in the sales roster.</p>" if claims.get("r") == "salesperson" else "") + "</div>"
    pager = "<div class=pager>" + (f"<a class='btn ghost' href='{base}?q={urllib.parse.quote(q)}&st={urllib.parse.quote(want)}&page={page - 1}'>← Newer</a>" if page > 1 else "<span></span>") + \
            (f"<a class='btn ghost' href='{base}?q={urllib.parse.quote(q)}&st={urllib.parse.quote(want)}&page={page + 1}'>Older →</a>" if more else "") + "</div>"
    body = (f"<form class=search method=get action='{base}'><input name=q value='{_e(q)}' placeholder='Search SO number, customer, reference…'>"
            + (f"<input type=hidden name=st value='{_e(want)}'>" if want else "") + "<button class=btn>Search</button></form>"
            f"<div class=chips>{''.join(chips)}</div>" + ("".join(cards) or empty) + pager)
    return _page("Sales Orders", claims, body)


def detail_page(token, claims, so_id, msg="", err=""):
    s = portal_settings()
    w = BooksWriter(note=_note)
    try:
        so = w.salesorder(so_id)
    except BooksError as exc:
        return _page("Sales Order", claims, f"<div class=err>{_e(exc.user_message)}</div>", 502)
    if not so or not _mine(claims, so):
        return _page("Sales Order", claims, "<div class=err>Sales order not found.</div>", 404)
    statuses, _ = dispatch_statuses(so_id=so_id)
    ds = custom_field_value(so, s["field"]) or blank_label(statuses)
    rows = "".join(
        f"<tr><td>{_e(li.get('name') or li.get('description'))}"
        + (f"<div class=note>{_e(li.get('description'))}</div>" if li.get('description') and li.get('name') else "")
        + f"</td><td class=r>{_e(li.get('quantity'))} {_e(li.get('unit') or '')}</td>"
        f"<td class=r>{_e(inr(float(li.get('item_total') or 0)))}</td></tr>"
        for li in so.get("line_items") or [])
    base = f"/p/{token}"
    edit = ""
    if _can_edit(claims):
        if str(so.get("status", "")).lower() == "draft":
            edit += (f"<div class=card><h2>Order</h2><p class=note>Confirm this Sales Order in Zoho Books.</p>"
                     f"<form method=post action='{base}/so/{_e(so_id)}/confirm' class=sgrid "
                     f"onsubmit=\"setTimeout(()=>this.querySelectorAll('button').forEach(b=>b.disabled=true),0)\">"
                     f"<button class=sbtn>✓ Confirm order</button></form></div>")
        elif str(so.get("status", "")).lower() not in ("void", "pending_approval"):
            edit += ("<div class=card><h2>Order</h2><button class='sbtn on' type=button disabled>✓ Confirmed</button>"
                     "</div>")
    if _can_edit(claims) and s["dispatch_buttons"]:
        # One button per Books option: tapping it saves that status straight away. The current one is shown, not tappable.
        buttons = "".join(
            f"<button class='sbtn on t-{_slug(st)}' type=button disabled>✓ {_e(st)}</button>" if st.lower() == ds.lower()
            else f"<button class=sbtn name=status value='{_e(st)}'>{_e(st)}</button>" for st in statuses)
        edit += (f"<div class=card><h2>Dispatch status</h2><p class=note>Tap a status to update it in Zoho Books.</p>"
                f"<form method=post action='{base}/so/{_e(so_id)}/status' class=sgrid "
                f"onsubmit=\"setTimeout(()=>this.querySelectorAll('button').forEach(b=>b.disabled=true),0)\">{buttons}</form></div>")
    body = ((f"<div class=ok>{_e(msg)}</div>" if msg else "") + (f"<div class=err>{_e(err)}</div>" if err else "") +
            f"<a class='btn ghost' href='{base}'>← All orders</a><div style='height:10px'></div>"
            f"<div class=card><div class=row><div><div class=no>{_e(so.get('salesorder_number'))}</div>"
            f"<div class=cust>{_e(so.get('customer_name'))}</div></div><div class=amt>{_e(inr(float(so.get('total') or 0)))}</div></div>"
            f"<span class='tag t-{_slug(so.get('status'))}'>{_e(str(so.get('status', '')).replace('_', ' ').title())}</span>"
            f"<span class='tag t-{_slug(ds)}'>🚚 {_e(ds)}</span><div style='height:10px'></div><div class=kv>"
            f"<span>Date</span><span>{_e(so.get('date'))}</span>"
            f"<span>Reference</span><span>{_e(so.get('reference_number') or '-')}</span>"
            f"<span>Salesperson</span><span>{_e(so.get('salesperson_name') or '-')}</span>"
            f"<span>Shipment date</span><span>{_e(so.get('shipment_date') or '-')}</span>"
            f"<span>Invoiced</span><span>{_e(str(so.get('invoiced_status') or '-').replace('_', ' ').title())}</span>"
            f"<span>Paid</span><span>{_e(str(so.get('paid_status') or '-').replace('_', ' ').title())}</span></div></div>"
            + edit +
            f"<div class=card><h2>Items</h2><table><tr><th>Item</th><th class=r>Qty</th><th class=r>Amount</th></tr>{rows}</table>"
            f"<p class=note style='text-align:right'>Total {_e(inr(float(so.get('total') or 0)))}</p></div>"
            f"<a class='btn block' href='{base}/so/{_e(so_id)}/pdf'>⬇ Download PDF</a>")
    return _page(str(so.get("salesorder_number") or "Sales Order"), claims, body)


def confirm_order(token, claims, so_id):
    """Draft Sales Order -> Confirmed in Books, with a history note of who did it."""
    if not _can_edit(claims):
        return _page("Sales Order", claims, "<div class=err>You can view this order but not change it.</div>", 403)
    w = BooksWriter(note=_note)
    try:
        so = w.salesorder(so_id)
        if not so or not _mine(claims, so):
            return _page("Sales Order", claims, "<div class=err>Sales order not found.</div>", 404)
        if str(so.get("status", "")).lower() != "draft":
            return redirect(f"/p/{token}/so/{so_id}", 303)          # already confirmed (e.g. double tap)
        w.confirm_salesorder(so_id)
    except BooksError as exc:
        LOG.error("Confirm Sales Order failed: %s", exc.detail[:200])
        return detail_page(token, claims, so_id, err="Could not confirm: " + exc.user_message)
    w.comment_salesorder(so_id, f"Confirmed by {claims.get('n') or claims.get('r')} …{claims.get('ph', '')} "
                                "via WhatsApp order list")
    LOG.info("Sales Order %s confirmed by %s", so.get("salesorder_number"), claims.get("r"))
    return redirect(f"/p/{token}/so/{so_id}?done=confirmed", 303)


def update_status(token, claims, so_id, form):
    s = portal_settings()
    if not _can_edit(claims) or not s["dispatch_buttons"]:
        return _page("Sales Order", claims, "<div class=err>You can view this order but not change it.</div>", 403)
    new = (form.get("status") or "").strip()
    statuses, _ = dispatch_statuses()
    if new not in statuses:
        statuses, _ = dispatch_statuses(refresh=True, so_id=so_id)   # an option may have just been added in Books
    if new not in statuses:
        return detail_page(token, claims, so_id, err=f"“{new}” is not an option of the Dispatch Status field in "
                                                     "Zoho Books any more. Pick one of the listed statuses.")
    w = BooksWriter(note=_note)
    try:
        so = w.salesorder(so_id)
        old = custom_field_value(so, s["field"]) or blank_label(statuses)
        w.set_salesorder_field(so_id, s["field"], new, so=so)
    except BooksError as exc:
        LOG.error("Dispatch status update failed: %s (sent %r; Books options as read: %r)", exc.detail[:200],
                  exact_option(new), [exact_option(st) for st in statuses])
        return detail_page(token, claims, so_id, err="Could not update: " + exc.user_message)
    w.comment_salesorder(so_id, f"Dispatch status: {old} → {new} (by {claims.get('n') or claims.get('r')} "
                                f"…{claims.get('ph', '')}, via WhatsApp order list)")
    LOG.info("Dispatch status %s: %s -> %s by %s", so.get("salesorder_number"), old, new, claims.get("r"))
    if ON_STATUS_CHANGE and new != old:
        try:
            ON_STATUS_CHANGE(so_id, so, old, new)
        except Exception:
            LOG.exception("Status-change notice failed")      # never blocks the status update itself
    return redirect(f"/p/{token}/so/{so_id}?done={urllib.parse.quote(new)}", 303)


def pdf_response(so_id, number=""):
    data = BooksWriter(note=_note).salesorder_pdf(so_id)
    if not data:
        return make_response("The PDF is not available right now. Please try again in a minute.", 502)
    r = make_response(data, 200)
    r.headers["Content-Type"] = "application/pdf"
    fname = re.sub(r"[^A-Za-z0-9_-]", "_", number or "sales-order")
    r.headers["Content-Disposition"] = f'inline; filename="{fname}.pdf"'
    r.headers["Cache-Control"] = "private, no-store"
    return r


def handle(request, path):
    """Routes /p/<token>[/so/<id>[/pdf|/status]] and /pdf/<token>. path is the request path."""
    if not books_configured():
        return make_response("Order list is not connected to Zoho Books yet.", 503)
    if "/pdf/" in path:
        claims = verify(path.rsplit("/pdf/", 1)[1].strip("/"))
        if not claims or claims.get("k") != "pdf":
            return _expired()
        return pdf_response(claims["so"], claims.get("no", ""))
    rest = path.rsplit("/p/", 1)[1].strip("/")
    token, _, sub = rest.partition("/")
    claims = verify(token)
    if not claims or claims.get("k") != "portal":
        return _expired()
    parts = [p for p in sub.split("/") if p]
    if not parts:
        return list_page(token, claims, request.args)
    if parts[0] == "so" and len(parts) >= 2 and re.fullmatch(r"\d{1,30}", parts[1]):
        so_id = parts[1]
        if len(parts) == 2 and request.method == "GET":
            done = request.args.get("done", "")
            msg = "Sales Order confirmed in Zoho Books." if done == "confirmed" else \
                f"Dispatch status updated to {done}." if done else ""
            return detail_page(token, claims, so_id, msg=msg)
        if len(parts) == 3 and parts[2] == "confirm" and request.method == "POST":
            return confirm_order(token, claims, so_id)
        if len(parts) == 3 and parts[2] == "pdf":
            try:
                so = BooksWriter(note=_note).salesorder(so_id)
            except BooksError:
                so = {}
            if not so or not _mine(claims, so):
                return make_response("Not found", 404)
            return pdf_response(so_id, so.get("salesorder_number", ""))
        if len(parts) == 3 and parts[2] == "status" and request.method == "POST":
            return update_status(token, claims, so_id, request.form)
    return make_response("Not found", 404)
