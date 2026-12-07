"""RK Steel - catalogue and pricing adapter (Zoho Books item master), READ-ONLY. v2 draft.

What it does
  * Looks up each requirement line in the Zoho Books item master and proposes ONE item only when
    the match is unambiguous; otherwise the line stays "pending clarification".
  * Uses the item's Rate field as the price (RK Steel decision) and the item's unit. It never
    converts units: if the requested unit differs from the item unit the line stays pending.
  * Builds a DRAFT estimate text for the initiating salesperson. Nothing is written to Zoho.

What it does NOT do (go-live items, see 06_GoLive_Config_Register_and_Acceptance_v2.md)
  * GST/tax, freight, discounts, price floors, quote validity: applied when the estimate is
    created in Zoho Books after salesperson review (estimate creation is not implemented here).
  * Stock/availability checks.
  * Learned or fuzzy "equivalent item" matching: a proposed match is shown with the Zoho item
    name so the salesperson can reject it.

Zoho endpoint used (public Zoho Books API v3, India DC by default) - VERIFY with RK Steel's org:
  GET {ZOHO_BOOKS_API_BASE}/items?organization_id=...&search_text=...
  OAuth scope needed: ZohoBooks.settings.READ (items).  [VERIFY scope name against the token]
"""
import logging
import os
import re
import threading
import time

import requests

import rk_items

LOG = logging.getLogger("rksteel")

# ---------------------------------------------------------------- settings
def books_settings():
    return {"base": os.getenv("ZOHO_BOOKS_API_BASE", "https://www.zohoapis.in/books/v3").rstrip("/"),
            "org_id": os.getenv("ZOHO_BOOKS_ORG_ID", "").strip(),
            "accounts": os.getenv("ZOHO_ACCOUNTS_URL", "https://accounts.zoho.in").rstrip("/"),
            "client_id": os.getenv("ZOHO_CLIENT_ID", "").strip(),
            "client_secret": os.getenv("ZOHO_CLIENT_SECRET", "").strip(),
            "refresh_token": os.getenv("ZOHO_BOOKS_REFRESH_TOKEN", "").strip()}

def submitter_settings():
    """Token of the STAFF user who submits estimates for approval (not the super admin). The staff user creates
    their own Self Client in the Zoho API Console while logged in as themselves; its refresh token goes here."""
    s = books_settings()
    s.update(client_id=os.getenv("ZOHO_BOOKS_SUBMITTER_CLIENT_ID", "").strip() or s["client_id"],
             client_secret=os.getenv("ZOHO_BOOKS_SUBMITTER_CLIENT_SECRET", "").strip() or s["client_secret"],
             refresh_token=os.getenv("ZOHO_BOOKS_SUBMITTER_REFRESH_TOKEN", "").strip())
    return s


def submitter_configured():
    return bool(submitter_settings()["refresh_token"]) and books_configured()


def books_configured():
    s = books_settings()
    return all(s[k] for k in ("org_id", "client_id", "client_secret", "refresh_token"))


class TokenCache:
    """Access token from a refresh token, cached until shortly before expiry. Never logged."""
    def __init__(self):
        self.value, self.expires, self.lock = "", 0.0, threading.Lock()

    def get(self, s, log=None):
        with self.lock:
            if self.value and time.time() < self.expires - 120:
                return self.value
            try:
                r = requests.post(s["accounts"] + "/oauth/v2/token", timeout=8,
                                  data={"grant_type": "refresh_token", "refresh_token": s["refresh_token"],
                                        "client_id": s["client_id"], "client_secret": s["client_secret"]})
                data = r.json() if r.content else {}
            except Exception as exc:
                if log:
                    log("token", None, type(exc).__name__)
                return ""
            if not data.get("access_token"):
                if log:
                    log("token", r.status_code, data.get("error", "no access_token"))
                return ""
            self.value = data["access_token"]
            self.expires = time.time() + float(data.get("expires_in", 3600))
            return self.value

BOOKS_TOKEN = TokenCache()
SUBMITTER_TOKEN = TokenCache()


# ---------------------------------------------------------------- matching (pure functions, testable)
_STOP = {"of", "the", "and", "for", "with", "make", "type", "sitc", "supply", "installation", "no", "nos", "pcs"}

def _norm_text(s):
    s = str(s or "").lower().replace("”", '"').replace("“", '"').replace("''", '"')
    s = re.sub(r"(\d)\s*(?:\"|inch|inches|in\b)", r"\1in", s)      # 4" / 4 inch -> 4in
    s = re.sub(r"(\d)\s*mm\b", r"\1mm", s)
    return re.sub(r"[^a-z0-9.]+", " ", s).strip()

def _tokens(s):
    return [t for t in _norm_text(s).split() if t and t not in _STOP]

def build_query(line):
    """Search text for the item master: product words only. Zoho's search_text matches the text inside
    item names, so adding the size ("4in") made it miss items named '4"' or '4 inch'. Size and brand are
    checked afterwards in choose_item."""
    return " ".join(_tokens(line.get("product"))[:3])[:60]

def fallback_query(line):
    """Second, broader search: the most specific single product word (e.g. 'pipe', 'valve')."""
    words = [w for w in _tokens(line.get("product")) if len(w) > 2 and not w.isdigit()]
    return words[-1] if words else ""

def choose_item(line, items):
    """Returns (status, item_or_None, candidates). status: proposed | ambiguous | not_found.
    A match is proposed only when exactly one active item contains the line's size, brand
    and at least one product word. No guessing between several candidates."""
    active = [i for i in items if str(i.get("status", "active")).lower() == "active"]
    must = _tokens(line.get("size")) + _tokens(line.get("brand"))[:1]
    product = _tokens(line.get("product"))
    hits = []
    for it in active:
        name = " " + _norm_text(it.get("name", "")) + " " + _norm_text(it.get("sku", "")) + " "
        if all((" " + m + " ") in name or m in name.split() for m in must) and \
                (not product or any(p in name.split() for p in product)):
            hits.append(it)
    if len(hits) == 1:
        return "proposed", hits[0], hits
    if len(hits) > 1:
        return "ambiguous", None, hits[:3]
    return "not_found", None, []


# ---------------------------------------------------------------- item matching v2 (scored, size-aware)
# Nominal size equivalents (owner's table): inch -> mm. Names in Books may use either form.
_INCH_MM = {"1/4": 8, "3/8": 10, "1/2": 15, "3/4": 20, "1": 25, "1-1/4": 32, "1.25": 32, "1-1/2": 40, "1.5": 40,
            "2": 50, "2-1/2": 65, "2.5": 65, "3": 80, "4": 100, "5": 125, "6": 150, "8": 200, "10": 250, "12": 300}
_INCH = re.compile(r"(\d+\s*[- ]\s*\d/\d|\d/\d|\d+(?:\.\d+)?)\s*(?:\"|”|“|''|inch(?:es)?\b|in\b)", re.I)
_MM = re.compile(r"(\d+(?:\.\d+)?)\s*(?:mm|nb|dn)\b", re.I)
_DN = re.compile(r"\b(?:dn|nb)\s*(\d+)\b", re.I)


def size_keys(text):
    """Every size in the text as a set of mm numbers: '1"', '1 inch', '25mm', '25 NB', 'DN25' -> {'25'}."""
    t = str(text or "")
    out = set()
    for m in _INCH.finditer(t):
        k = re.sub(r"\s*[- ]\s*", "-", m.group(1).strip())
        mm = _INCH_MM.get(k)
        if mm:
            out.add(str(mm))
    for m in list(_MM.finditer(t)) + list(_DN.finditer(t)):
        v = m.group(1)
        out.add(str(int(float(v))) if float(v).is_integer() else v)
    return out


def _stem(w):
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def _words(text):
    return {_stem(w) for w in _tokens(text) if not re.fullmatch(r"[\d.]+(?:mm|in)?", w)}


def score_item(line, item):
    """(score, detail) for one Books item against one requested line; score None = cannot be this item."""
    name = " ".join(str(item.get(k) or "") for k in ("name", "sku", "description"))
    item_words, item_sizes = _words(name), size_keys(name)
    product = _words(line.get("product")) or _words(line.get("source_text"))
    if not product:
        return None, "no product words"
    hit = {w for w in product if w in item_words}
    overlap = len(hit) / len(product)
    if not hit:
        return None, "no product word in name"
    want_sizes = size_keys(" ".join(str(line.get(k) or "") for k in ("size",))) or \
        size_keys(line.get("source_text"))
    score = 2.0 * overlap
    if want_sizes:
        if item_sizes and not (want_sizes & item_sizes):
            return None, "different size"
        score += 1.5 if (want_sizes & item_sizes) else -1.0
    length = size_keys(line.get("length"))
    if length and item_sizes:
        score += 0.5 if (length & item_sizes) else -0.5
    for field, w in (("brand", 1.0), ("grade", 0.5)):
        words = _words(line.get(field))
        if words:
            score += w if (words & item_words) else -w / 2
    return round(score, 2), f"{len(hit)}/{len(product)} words" + (", size ok" if want_sizes & item_sizes else "")


def rank_items(line, items):
    """Active items that could be this line, best first: [(score, item)]."""
    seen, ranked = set(), []
    for it in items:
        if str(it.get("status", "active")).lower() != "active" or it.get("item_id") in seen or \
                str(it.get("item_id")) in rk_items.EXCLUDE_IDS:
            continue
        seen.add(it.get("item_id"))
        s, _ = score_item(line, it)
        if s is not None:
            ranked.append((s, it))
    ranked.sort(key=lambda x: -x[0])
    return ranked


def search_queries(line):
    """Several searches so one odd word in the request doesn't hide the item: product words together,
    then each significant word alone (longest first), then the brand, then the customer's own words."""
    prod = [w for w in _tokens(line.get("product")) if len(w) > 2 and not w[0].isdigit()]
    own = [w for w in _tokens(line.get("source_text")) if len(w) > 2 and not w[0].isdigit()]
    qs = [" ".join(prod[:3])] + sorted(prod, key=len, reverse=True)[:3] + _tokens(line.get("brand"))[:1] + \
        sorted(set(own) - set(prod), key=len, reverse=True)[:2]
    out = []
    for q in qs:
        if q and q not in out:
            out.append(q[:60])
    return out[:6]


def _strong(ranked):
    best, second = ranked[0][0], (ranked[1][0] if len(ranked) > 1 else None)
    return best >= 2.5 and (second is None or best - second >= 0.75)


def _merge_ranked(*lists):
    best = {}
    for ranked in lists:
        for sc, it in ranked:
            k = str(it.get("item_id"))
            if k not in best or sc > best[k][0]:
                best[k] = (sc, it)
    return sorted(best.values(), key=lambda x: (-x[0], len(str(x[1].get("name", "")))))


def reader_line(line, r):
    """The item reader's answer as a line the index can score."""
    words = " ".join([str(r.get("type") or "")] + [str(k) for k in (r.get("keywords") or [])][:4] +
                     [str(r.get("code") or "")])
    return {"product": words.strip() or line.get("product"), "material": r.get("material") or "",
            "size": r.get("size") or line.get("size") or "", "length": r.get("length") or line.get("length") or "",
            "grade": r.get("class") or line.get("grade") or "", "brand": r.get("brand") or line.get("brand") or "",
            "source_text": line.get("source_text") or ""}


def match_item_indexed(line, catalogue, index):
    """Matching v3 on the local item index: glossary + sizes + material/brand rules; then the AI item reader
    (details only) for unclear lines; then the AI picker, which may only choose a listed real item."""
    aliases = getattr(catalogue, "aliases", None)
    alias_ids = aliases(line) if aliases else ()
    ranked = index.rank(line, alias_ids)
    reader = getattr(catalogue, "reader", None)
    if (not ranked or not _strong(ranked)) and reader:
        try:
            r = reader(line)
        except Exception:
            r = None
        if isinstance(r, dict) and (r.get("type") or r.get("keywords")):
            line["_read"] = {k: r.get(k) for k in ("type", "material", "size", "length", "class", "brand", "code",
                                                  "missing") if r.get(k)}
            ranked = _merge_ranked(ranked, index.rank(reader_line(line, r), alias_ids))
    if not ranked:
        rk_items.note_unmatched(line, "not found")
        return "not_found", None, []
    cands = [rk_items.public(i) for sc, i in ranked[:3] if sc >= ranked[0][0] - 1.0]   # only close options
    if _strong(ranked):
        return "proposed", rk_items.public(ranked[0][1]), cands
    top = [rk_items.public(i) for s, i in ranked[:8] if s >= 1.0]
    picker = getattr(catalogue, "picker", None)
    if top and picker and len(top) > 1 and ranked[0][0] - ranked[1][0] >= 0.3:
        # Only a near-winner goes to the AI; a real tie (e.g. nipple lengths) is asked to the customer.
        chosen = picker(line, top)
        hit = next((i for i in top if str(i.get("item_id")) == str(chosen or "")), None)
        if hit:
            return "proposed", hit, cands
    rk_items.note_unmatched(line, "options offered" if ranked[0][0] >= 1.0 else "weak options", cands)
    if ranked[0][0] >= 1.0:
        return "ambiguous", None, cands
    return "not_found", None, cands


def match_item(line, catalogue):
    """(status, item, candidates). status: proposed | ambiguous | not_found.
    Code scores every candidate the item master returns. A clear winner is proposed. Close calls go to the
    catalogue's picker (the AI), which may only choose one of the real Books items listed, or none."""
    index = getattr(catalogue, "index", None)
    if index is not None and index.ready:
        return match_item_indexed(line, catalogue, index)
    items = []
    for q in search_queries(line):
        items += catalogue.search(q)
        if len(items) >= 120:
            break
    ranked = rank_items(line, items)
    if not ranked:
        return "not_found", None, []
    best, second = ranked[0][0], (ranked[1][0] if len(ranked) > 1 else None)
    strong = best >= 2.5 and (second is None or best - second >= 0.75)
    if strong:
        return "proposed", ranked[0][1], [i for _, i in ranked[:3]]
    top = [i for s, i in ranked[:8] if s >= 1.0]
    picker = getattr(catalogue, "picker", None)
    if top and picker:
        chosen = picker(line, top)
        hit = next((i for i in top if str(i.get("item_id")) == str(chosen or "")), None)
        if hit:
            return "proposed", hit, top[:3]
    if best >= 1.0:
        return "ambiguous", None, [i for _, i in ranked[:3]]
    return "not_found", None, [i for _, i in ranked[:3]]


def price_line(line, item, norm_unit):
    """Price for a proposed item, or a pending reason. No unit conversion."""
    try:
        rate = float(item.get("rate") or 0)
    except (TypeError, ValueError):
        rate = 0.0
    if rate <= 0:
        return None, "no Rate on the Zoho item"
    item_unit = norm_unit(item.get("unit", ""))
    if not item_unit:
        return None, "Zoho item has no unit (cannot check the quantity unit)"
    if item_unit != line.get("unit") and {item_unit, line.get("unit")} != {"pcs", "nos"}:   # pcs = nos (count)
        return None, f"unit differs: asked {line.get('unit')}, item is per {item_unit} (no conversion applied)"
    qty = float(line["quantity"])
    return {"rate": rate, "amount": round(rate * qty, 2), "item_id": str(item.get("item_id", "")),
            "item_name": str(item.get("name", ""))[:120], "unit": item_unit}, None


# ---------------------------------------------------------------- Zoho Books lookup
class BooksCatalogue:
    def __init__(self, note=None, picker=None, index=None, reader=None, aliases=None):
        self.note = note or (lambda stage, status, detail="": None)
        self.picker = picker            # picker(line, [items]) -> item_id or None (AI tie-breaker)
        self.index = index              # rk_items.ItemIndex (whole item master in memory) or None
        self.reader = reader            # reader(line) -> {type, material, size, ...} (AI, details only)
        self.aliases = aliases          # aliases(line) -> item_ids learned from earlier choices
        self._cache = {}

    def search(self, query):
        query = (query or "").strip()
        if not query:
            return []
        if query.lower() not in self._cache:
            self._cache[query.lower()] = self._search(query)
        return self._cache[query.lower()]

    def _search(self, query):
        s = books_settings()
        token = BOOKS_TOKEN.get(s, self.note)
        if not token:
            raise RuntimeError("no Zoho Books access token")
        r = requests.get(s["base"] + "/items", timeout=8,
                         headers={"Authorization": "Zoho-oauthtoken " + token},
                         params={"organization_id": s["org_id"], "search_text": query, "per_page": 25})
        if r.status_code != 200:
            self.note("books-items", r.status_code, f"search '{query}': " + r.text[:200])
            raise RuntimeError(f"Zoho Books items search HTTP {r.status_code}")
        items = r.json().get("items", []) or []
        # Item names only (no prices) so matching can be checked on the diagnostics page.
        self.note("books-items", r.status_code, f"search '{query}': {len(items)} found: " +
                  "; ".join(str(i.get("name", ""))[:50] for i in items[:4]))
        return items


# ---------------------------------------------------------------- draft estimate
def inr(x):
    """Indian digit grouping: 1234567.5 -> 12,34,567.50"""
    neg, x = x < 0, abs(x)
    whole, frac = f"{x:.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    while len(head) > 2:
        tail = head[-2:] + "," + tail
        head = head[:-2]
    s = (head + "," + tail) if head else tail
    return ("-" if neg else "") + "₹" + s + "." + frac

def line_is_clear(l, allowed_units):
    try:
        q = float(l.get("quantity") or 0)
    except ValueError:
        q = 0
    return bool(l.get("product")) and q > 0 and l.get("unit") in allowed_units and l.get("confidence") == "high"

# Pending reasons a salesperson can resolve by giving a rate (price unknown, item is fine).
RATE_CODES = {"no_catalogue", "lookup_failed", "not_found", "no_rate", "unit"}

def _line_text(l, item_name=""):
    return " ".join(str(l.get(k) or "") for k in ("brand", "product", "size", "grade", "source_text",
                                                  "zoho_item_name")).lower() + " " + str(item_name or "").lower()


def brand_discount_for(state, n, l, item_name=""):
    """Discount % from a chat command ("zoloto pe 50%", "baki pe 52%"), or None.
    The most specific matching key wins (all its words in the line); "*rest"/"*all" cover the other lines.
    Lines marked net ("line 3 net") never get one."""
    rules = state.get("brand_discounts") or {}
    if not rules or str(n) in {str(x) for x in state.get("net_lines", [])}:
        return None
    text = _line_text(l, item_name)
    best = None
    for key, pct in rules.items():
        if key.startswith("*"):
            continue
        words = key.split()
        if words and all(re.search(r"\b" + re.escape(w) + r"\b", text) for w in words):
            if best is None or len(words) > best[0]:
                best = (len(words), float(pct))
    if best:
        return best[1]
    for key in ("*rest", "*all"):
        if key in rules:
            return float(rules[key])
    return None


def build_draft(state, line_label, norm_unit, allowed_units, catalogue=None, only_lines=None, ask_rates=False):
    """Returns dict(text, priced, pending, subtotal, rates_needed). catalogue=None means the item master
    is not connected. state["manual_rates"] {"line no": rate} holds rates given by the salesperson for
    lines the item master could not price; they never override a Zoho Rate and are never saved to Zoho."""
    lines = state.get("lines", [])
    manual = {str(k): float(v) for k, v in (state.get("manual_rates") or {}).items()}
    numbers = [n for n in (only_lines or range(1, len(lines) + 1)) if 1 <= n <= len(lines)]
    priced, pending = [], []          # priced: (n, line, price); pending: (n, line, why, code)
    options = {}                      # line no -> up to 3 real Books items to offer (unclear lines)
    asks = {}                         # line no -> the one detail that would settle it (from the item reader)
    identified = {}                   # line no -> Books item found for it (also when not priceable yet)

    def manual_price(n, l):
        rate = manual[str(n)]
        known = identified.get(n) or {}
        return {"rate": rate, "amount": round(rate * float(l["quantity"]), 2), "item_id": known.get("item_id", ""),
                "item_name": known.get("item_name", ""), "unit": l.get("unit"), "source": "salesperson"}

    for n in numbers:
        l = lines[n - 1]
        if not line_is_clear(l, allowed_units):
            missing = [f for f in ("product", "quantity", "unit") if not l.get(f)]
            pending.append((n, l, "needs clarification" + (f" (missing {', '.join(missing)})" if missing else ""), "unclear"))
            continue
        why, code, item_price = None, None, None
        if l.get("zoho_item_id"):
            # The salesperson (form) or the customer (numbered options) picked this exact Zoho item.
            identified[n] = {"item_id": str(l["zoho_item_id"]), "item_name": str(l.get("zoho_item_name", ""))[:120],
                             "rate": float(l.get("zoho_rate") or 0), "unit": norm_unit(l.get("zoho_unit", "")) or ""}
            zr = float(l.get("zoho_rate") or 0)
            if zr > 0:
                item_price = {"rate": zr, "item_id": l["zoho_item_id"], "item_name": l.get("zoho_item_name", ""),
                              "unit": l.get("unit"), "source": "zoho"}
            else:
                why, code = "the picked Zoho item has no Rate", "no_rate"
        elif catalogue is None:
            why, code = "pricing not available (Zoho item master not connected)", "no_catalogue"
        else:
            try:
                status, item, cands = match_item(l, catalogue)
            except Exception:
                status, item, cands = None, None, []
                why, code = "item lookup failed", "lookup_failed"
            if item is not None:
                # Identified in the item master: keep the link even if the price or unit still needs a look,
                # so the estimate line is the real Books item, never free text.
                identified[n] = {"item_id": str(item.get("item_id", "")), "item_name": str(item.get("name", ""))[:120],
                                 "rate": float(item.get("rate") or 0), "unit": norm_unit(item.get("unit", "")) or ""}
            if status == "ambiguous" and cands and not l.get("item_none"):
                options[n] = [{"item_id": str(c.get("item_id", "")), "name": str(c.get("name", ""))[:100],
                               "rate": float(c.get("rate") or 0), "unit": str(c.get("unit") or "")} for c in cands[:3]]
                missing = str((l.get("_read") or {}).get("missing") or "")
                if missing in ("size", "material", "brand", "length", "class"):
                    asks[n] = missing
            if status is not None:
                if status == "ambiguous":
                    why, code = "several Zoho items match: " + "; ".join(c.get("name", "")[:40] for c in cands), "ambiguous"
                elif status == "not_found":
                    why, code = "no matching Zoho item", "not_found"
                else:
                    item_price, why = price_line(l, item, norm_unit)
                    if why:
                        code = "no_rate" if "no Rate" in why else "unit"
                    else:
                        item_price["source"] = "zoho"
        form = (state.get("form_prices") or {}).get(str(n)) or {}
        if form.get("rate"):
            # Salesperson edited the rate/discount in the estimate form: use it, and keep the Zoho
            # rate (if any) so the draft shows the change for approval.
            p = {"rate": float(form["rate"]),
                 "item_id": (item_price.get("item_id", "") if item_price else "") or l.get("zoho_item_id", ""),
                 "item_name": (item_price.get("item_name", "") if item_price else "") or l.get("zoho_item_name", ""),
                 "unit": l.get("unit"),
                 "source": "zoho" if (item_price and abs(float(form["rate"]) - item_price["rate"]) < 0.001) else "salesperson",
                 "zoho_rate": item_price["rate"] if item_price else None}
            priced.append((n, l, p))
        elif item_price:
            priced.append((n, l, item_price))
        elif code in RATE_CODES and str(n) in manual:
            priced.append((n, l, manual_price(n, l)))
        else:
            pending.append((n, l, why, code))
            continue
        price = priced[-1][2]
        disc = float(form.get("discount_pct") or 0)
        if not form.get("discount_pct") and price.get("source") == "zoho":
            # List price from Zoho + a brand discount given in chat. Rates typed by the salesperson are
            # net rates, so no brand discount on top of them.
            brand_disc = brand_discount_for(state, n, l, price.get("item_name", ""))
            if brand_disc is not None:
                disc = brand_disc
        disc = min(max(disc, 0.0), 100.0)
        price["discount_pct"] = disc
        price["amount"] = round(price["rate"] * float(l["quantity"]) * (1 - disc / 100), 2)

    subtotal = round(sum(p["amount"] for _, _, p in priced), 2)
    rates_needed = [n for n, _, _, code in pending if code in RATE_CODES]
    cust = state.get("customer_name") or "(customer name not given)"
    if state.get("customer_phone"):
        cust += " · " + state["customer_phone"]
    ref = str(state.get("enquiry_id", ""))[-6:].upper()
    out = [f"DRAFT ESTIMATE {ref} – for your review only (not sent to the customer; not an order)",
           "Customer: " + cust]
    zest = state.get("zoho_estimate") or {}
    if zest.get("estimate_number"):
        out.append(f"Zoho estimate: {zest['estimate_number']} (draft in Zoho Books, not sent to the customer)")
    if state.get("commercial_notes"):
        out.append("Your notes: " + state["commercial_notes"])
    out.append("")
    manual_mark, changed_mark = False, False
    for n, l, p in priced:
        mark = ""
        if p["source"] != "zoho":
            mark, manual_mark = " †", True
        disc = ""
        if p.get("discount_pct"):
            disc = f" less {p['discount_pct']:g}%"
        out.append(f"{n}. {line_label(l)} × {inr(p['rate'])}{disc} = {inr(p['amount'])}{mark}")
        if p["source"] == "zoho":
            out.append(f"   ↳ Zoho item: {p['item_name']} (check match)")
        if p.get("zoho_rate") is not None and abs(p["zoho_rate"] - p["rate"]) > 0.001:
            out.append(f"   ↳ changed from Zoho rate {inr(p['zoho_rate'])}")
            changed_mark = True
    if priced:
        out.append(f"Subtotal: {inr(subtotal)} (before GST/freight)")
    if manual_mark:
        out.append("† rate given by you" + (" as rate owner; not saved to Zoho items (needs Zoho write access)"
                                             if state.get("is_rate_owner") else "; this estimate only"))
    if changed_mark:
        out.append("Rates changed from Zoho or discounts may need approval [policy to be configured].")
    if pending:
        out.append("\nPending:")
        for n, l, why, _ in pending:
            out.append(f"{n}. {line_label(l)} – {why}")
            if identified.get(n):
                out.append(f"   ↳ Zoho item: {identified[n]['item_name']}")
    if ask_rates and rates_needed:
        listed = ", ".join(map(str, rates_needed))
        example = ", ".join(f"{n}=…" for n in rates_needed[:2])
        out.append(f"\nRates needed for line{'s' if len(rates_needed) > 1 else ''} {listed}: reply e.g. 'all 100' or "
                   f"{example}" + (" (or just the rate)." if len(rates_needed) == 1 else "."))
    out.append("\nSend a line number to change a line.")
    return {"text": "\n".join(out), "priced": [(n, p) for n, _, p in priced],
            "pending": [(n, why) for n, _, why, _ in pending], "subtotal": subtotal, "rates_needed": rates_needed,
            "identified": identified, "options": options, "asks": asks}


# ---------------------------------------------------------------- Zoho Books WRITE: customer + estimate (opt-in)
# Switched on only with ZOHO_BOOKS_WRITE_ENABLED=true and a Books token that has these scopes
# [VERIFY scope names when generating the token]:
#   ZohoBooks.contacts.READ, ZohoBooks.contacts.CREATE,
#   ZohoBooks.estimates.READ, ZohoBooks.estimates.CREATE, ZohoBooks.estimates.UPDATE, ZohoBooks.settings.READ
# Endpoints: Zoho Books API v3 /contacts and /estimates [VERIFY field names on the first live run].
# The estimate is created in DRAFT status; it is never emailed or sent by this code.

def books_write_enabled():
    return os.getenv("ZOHO_BOOKS_WRITE_ENABLED", "false").strip().lower() == "true" and books_configured()


class BooksError(Exception):
    """A Zoho Books call failed or needs a person's decision; .user_message is safe to show."""
    def __init__(self, user_message, detail=""):
        super().__init__(user_message)
        self.user_message, self.detail = user_message, detail


def _books_time(value):
    """Books time '2026-12-07T13:55:14+0530' -> unix time (0 if unreadable)."""
    from datetime import datetime
    try:
        return datetime.strptime(str(value), "%Y-%m-%dT%H:%M:%S%z").timestamp()
    except ValueError:
        return 0


def _opt_key(value):
    """Dropdown option compared without case and extra spaces ('Pending ' == 'pending')."""
    return " ".join(str(value or "").split()).lower()


def same_option(a, b):
    return _opt_key(a) == _opt_key(b)


_DROPDOWNS = {}            # (entity, api_name) -> (loaded_at, [option names exactly as in Books])
_DROPDOWN_TTL = 600


class BooksWriter:
    def __init__(self, note=None, as_submitter=False):
        self.note = note or (lambda stage, status, detail="": None)
        self.as_submitter = as_submitter        # act as the staff submitter user (own token)

    def _call(self, method, path, params=None, body=None):
        s = submitter_settings() if self.as_submitter else books_settings()
        token = (SUBMITTER_TOKEN if self.as_submitter else BOOKS_TOKEN).get(s, self.note)
        if not token:
            raise BooksError("Zoho Books is not reachable (token problem). Nothing was created.", "no token")
        q = dict(params or {}, organization_id=s["org_id"])
        r = requests.request(method, s["base"] + path, params=q, json=body, timeout=10,
                             headers={"Authorization": "Zoho-oauthtoken " + token})
        try:
            data = r.json()
        except ValueError:
            data = {}
        ok = r.status_code in (200, 201) and data.get("code", 0) == 0
        self.note("books-" + method.lower() + path.split("?")[0].replace("/", "-"), r.status_code,
                  "ok" if ok else str(data.get("message", r.text[:200]))[:200])
        if not ok:
            raise BooksError("Zoho Books refused the request: " + str(data.get("message", f"HTTP {r.status_code}"))[:160],
                             r.text[:300])
        return data

    def dropdown_value(self, entity, api_name, value):
        """The Books dropdown option that matches value ignoring case and spaces, e.g. 'Pending' ->
        'Pending ' when the option was saved with a trailing space. value unchanged when the field is not a
        dropdown, has no such option, or the field list cannot be read (Books then gives its own error)."""
        if not isinstance(value, str) or not value.strip():
            return value
        key = (entity, api_name)
        cached = _DROPDOWNS.get(key)
        if not cached or time.time() - cached[0] > _DROPDOWN_TTL:
            try:
                data = self._call("GET", "/settings/fields", {"entity": entity, "filter_custom_fields": "true"})
            except BooksError:
                return value
            for f in data.get("fields", []) or []:
                if f.get("data_type") == "dropdown":
                    _DROPDOWNS[(entity, f.get("api_name"))] = (time.time(), [str(v.get("name", "")) for v in
                                                                            f.get("values") or [] if v.get("is_active", True)])
            cached = _DROPDOWNS.setdefault(key, (time.time(), []))
        return next((o for o in cached[1] if same_option(o, value)), value)

    def _dropdown_fields(self, entity, fields):
        return [dict(f, value=self.dropdown_value(entity, f["api_name"], f.get("value"))) if f.get("api_name") else f
                for f in fields or []]

    # -- customer -------------------------------------------------------------------------------
    def find_or_create_customer(self, name, phone="", contact_name="", email="", gstin="", mobile=""):
        """Exactly one match -> its id. None -> create. Several -> the one with this GST no., phone or email;
        if that does not decide it, a NEW customer "Name (phone)" (real customers can share a name, so the
        order is never put on a guessed one). Any other reason the name cannot be used (inactive, a vendor,
        unclear) -> also "Name (phone)", so the quote is still created; the team can merge it later.
        name = firm (company) name, or the person's name when there is no firm.
        mobile = the requester's WhatsApp number, stored so order status can be shared with that number."""
        phone_d = re.sub(r"\D", "", phone or "")[-10:]
        try:
            return self._find_or_create(name, phone, contact_name, email, gstin, mobile)
        except BooksError as exc:
            if exc.detail or not phone_d:          # a Books/API failure (detail = Books' answer), or no phone
                raise
            LOG.warning("Customer '%s' not usable (%s); using '%s (%s)'", name, exc.user_message[:120], name, phone_d)
            gstin_n = (gstin or "").strip().upper()
            return self._customer_with_phone(name, phone_d, lambda display: self._create_contact(
                display, name, phone, contact_name, email, gstin_n, mobile, phone_d))

    def _find_or_create(self, name, phone="", contact_name="", email="", gstin="", mobile=""):
        name_n, phone_d = name.strip().lower(), re.sub(r"\D", "", phone or "")[-10:]
        email_n, gstin_n = (email or "").strip().lower(), (gstin or "").strip().upper()
        data = self._call("GET", "/contacts", {"contact_type": "customer", "search_text": name.strip()[:60]})
        hits = []
        for c in data.get("contacts", []) or []:
            same_gst = bool(gstin_n) and str(c.get("gst_no", "")).strip().upper() == gstin_n
            same_name = str(c.get("contact_name", "")).strip().lower() == name_n or \
                str(c.get("company_name", "")).strip().lower() == name_n
            same_email = bool(email_n) and str(c.get("email", "")).strip().lower() == email_n
            c_phone = re.sub(r"\D", "", str(c.get("phone", "")) + " " + str(c.get("mobile", "")))
            same_phone = bool(phone_d) and phone_d in c_phone
            if same_gst or same_name or same_email or same_phone:
                hits.append(c)
        gst_hits = [c for c in hits if gstin_n and str(c.get("gst_no", "")).strip().upper() == gstin_n]
        if len(gst_hits) == 1:                      # GSTIN identifies the firm exactly
            return str(gst_hits[0]["contact_id"]), False
        if len(hits) == 1:
            return str(hits[0]["contact_id"]), False
        new = lambda display: self._create_contact(display, name, phone, contact_name, email, gstin_n, mobile, phone_d)
        if len(hits) > 1:
            one = self._pick_one(hits, phone_d, email_n)
            if one:
                return str(one[0]["contact_id"]), False
            return self._customer_with_phone(name, phone_d, new)
        try:
            return new(name.strip()[:100]), True
        except BooksError as exc:
            if '"code":3062' not in exc.detail.replace(" ", ""):
                raise
            # The name is taken by a contact the search above does not return (inactive, a vendor, or several).
            found = self._existing_contact(name, phone_d, email_n)
            if found:
                return found, False
            return self._customer_with_phone(name, phone_d, new)

    def _customer_with_phone(self, name, phone_d, new):
        """Several customers have this name and none has this phone/email: use or create "Name (phone)"."""
        if not phone_d:
            raise BooksError(f"Several customers in Zoho are named '{name}'. Please check the customer in Zoho "
                             "(or add the GST number/phone) - nothing was created, to avoid duplicates.")
        display = f"{name.strip()[:85]} ({phone_d})"
        try:
            return new(display), True
        except BooksError as exc:
            if '"code":3062' not in exc.detail.replace(" ", ""):
                raise
            found = self._existing_contact(display, phone_d, "")       # made for an earlier order
            if not found:
                raise BooksError(f"Several customers in Zoho are named '{display}'. Please check the customer "
                                 "in Zoho - nothing was created.")
            return found, False

    def _create_contact(self, display, name, phone, contact_name, email, gstin_n, mobile, phone_d):
        body = {"contact_name": display, "company_name": name.strip()[:100], "contact_type": "customer"}
        person = {"is_primary_contact": True}
        parts = (contact_name or name).strip().split()
        person["first_name"] = " ".join(parts[:-1])[:50] if len(parts) > 1 else (parts[0] if parts else name)[:50]
        if len(parts) > 1:
            person["last_name"] = parts[-1][:50]
        if phone:
            person["phone"] = phone
        if mobile and re.sub(r"\D", "", mobile)[-10:] != phone_d:
            person["mobile"] = mobile
        elif phone:
            person["mobile"] = phone
        if email:
            person["email"] = email
        body["contact_persons"] = [person]
        if gstin_n:
            body["gst_treatment"] = "business_gst"          # [VERIFY] Books India GST fields
            body["gst_no"] = gstin_n
        created = self._call("POST", "/contacts", body=body)
        return str(created["contact"]["contact_id"])

    @staticmethod
    def _pick_one(hits, phone_d="", email_n=""):
        """From several contacts with the same name: the one with this phone, else this email. Never by the
        name alone (real customers can share a name). [] when it is still not clear."""
        def _phone(c):
            return re.sub(r"\D", "", str(c.get("phone", "")) + " " + str(c.get("mobile", "")))
        for narrow in ([c for c in hits if phone_d and phone_d in _phone(c)],
                       [c for c in hits if email_n and str(c.get("email", "")).strip().lower() == email_n]):
            if len(narrow) == 1:
                return narrow
        return []

    def _existing_contact(self, name, phone_d="", email_n=""):
        """The contact Books says already has this name: its id when it is an active customer; "" when several
        have the name and phone/email do not pick one; otherwise stop with a message the team can act on
        (never reactivate or convert a contact automatically)."""
        name_n = name.strip().lower()
        data = self._call("GET", "/contacts", {"contact_name": name.strip()[:100], "filter_by": "Status.All"})
        same = [c for c in data.get("contacts", []) or [] if str(c.get("contact_name", "")).strip().lower() == name_n]
        if len(same) > 1:
            same = self._pick_one(same, phone_d, email_n)
            if not same:
                return ""
        if len(same) != 1:
            raise BooksError(f"A contact named '{name}' already exists in Zoho Books but could not be matched. "
                             "Please check it in Zoho - nothing was created.")
        c = same[0]
        kind, status = str(c.get("contact_type", "")).lower(), str(c.get("status", "active")).lower()
        if kind not in ("customer", "") and kind != "both":
            raise BooksError(f"'{name}' exists in Zoho Books as a {kind}, not a customer. Please make it a customer "
                             "or use another name - nothing was created.")
        if status != "active":
            raise BooksError(f"The customer '{name}' exists in Zoho Books but is {status}. Please mark it active "
                             "in Zoho - nothing was created.")
        return str(c["contact_id"])

    def get_salesorder(self, salesorder_id):
        """Sales Order header (number, customer, reference, linked CRM deal). Empty dict if unreadable."""
        try:
            return self._call("GET", f"/salesorders/{salesorder_id}").get("salesorder", {}) or {}
        except BooksError:
            return {}

    def link_crm_deal(self, estimate_id, deal_id):
        """Associate the CRM Deal with the estimate (works when Books-CRM integration is on). Never fatal."""
        try:
            self._call("PUT", f"/estimates/{estimate_id}", body={"zcrm_potential_id": deal_id})
            return True
        except BooksError:
            return False

    # -- estimate -------------------------------------------------------------------------------
    def save_estimate(self, customer_id, reference, line_items, notes="", existing_id="", extra=None):
        """Create the estimate, or update the one already made for this enquiry (no duplicates).
        extra: more estimate fields, e.g. salesperson_name or custom_fields."""
        body = {"customer_id": customer_id, "reference_number": reference, "line_items": line_items,
                "discount_type": "item_level", "is_discount_before_tax": True}
        if notes:
            body["notes"] = notes[:1000]
        body.update(extra or {})
        if body.get("custom_fields"):
            body["custom_fields"] = self._dropdown_fields("estimate", body["custom_fields"])
        if not existing_id:
            found = self._call("GET", "/estimates", {"reference_number": reference})
            same = [e for e in found.get("estimates", []) or [] if str(e.get("reference_number")) == reference]
            existing_id = str(same[0]["estimate_id"]) if same else ""
        if existing_id:
            data = self._call("PUT", f"/estimates/{existing_id}", body=body)
            created = False
        else:
            data = self._call("POST", "/estimates", body=body)
            created = True
        est = data.get("estimate", {}) or {}
        return {"estimate_id": str(est.get("estimate_id", existing_id)), "estimate_number": str(est.get("estimate_number", "")),
                "status": str(est.get("status", "draft")), "total": est.get("total"), "created": created}

    def submit_estimate(self, estimate_id):
        """Send the estimate for approval (Books: Settings > Preferences > Estimates > approval must be on).
        Submitted ONLY by the staff submitter user (ZOHO_BOOKS_SUBMITTER_REFRESH_TOKEN), never by the super
        admin's token: without the staff token the estimate stays a draft for the team to submit.
        Returns (ok, message). Never fatal: the estimate already exists."""
        if not submitter_configured():
            return False, "staff submitter token not set (ZOHO_BOOKS_SUBMITTER_REFRESH_TOKEN); estimate left as draft"
        try:
            BooksWriter(note=self.note, as_submitter=True)._call("POST", f"/estimates/{estimate_id}/submit")
            return True, "sent for approval"
        except BooksError as exc:
            return False, "staff user could not submit: " + exc.user_message

    # -- lookups for status / portal --------------------------------------------------------------
    def find_estimate(self, number):
        """Estimate header by its number (e.g. EST-00045), or {}."""
        rows = self._call("GET", "/estimates", {"estimate_number": number}).get("estimates", []) or []
        rows = [r for r in rows if str(r.get("estimate_number", "")).upper() == number.upper()]
        return rows[0] if rows else {}

    def find_salesorder(self, number):
        rows = self._call("GET", "/salesorders", {"salesorder_number": number}).get("salesorders", []) or []
        rows = [r for r in rows if str(r.get("salesorder_number", "")).upper() == number.upper()]
        return rows[0] if rows else {}

    def salesorder_for_estimate(self, est):
        """The Sales Order converted from this estimate. Books copies the estimate's reference number (or
        puts the estimate number) into the order's reference, so both are checked. {} if none yet."""
        keys = {str(est.get(k, "")).strip().upper() for k in ("reference_number", "estimate_number")} - {""}
        if not keys:
            return {}
        for q in sorted(keys):
            rows = self._call("GET", "/salesorders", {"search_text": q}).get("salesorders", []) or []
            for r in rows:
                if str(r.get("reference_number", "")).strip().upper() in keys or \
                        str(r.get("estimate_number", "")).strip().upper() in keys:
                    return r
        return {}

    def list_salesorders(self, search="", page=1, per_page=50):
        """(orders, has_more). Newest first."""
        q = {"page": page, "per_page": per_page, "sort_column": "created_time", "sort_order": "D"}
        search = (search or "").strip()[:60]
        if not search:
            data = self._call("GET", "/salesorders", q)
            return data.get("salesorders", []) or [], bool((data.get("page_context") or {}).get("has_more_page"))
        # Books' search_text needs the number as written ("SO-00123"); "123", "SO123", "so 123" find nothing.
        # So an order number is searched by its digits, and a text search falls back to "contains" filters.
        m = re.fullmatch(r"(?:s\.?\s*o\.?|sales\s*order)?\s*[-/#:]?\s*0*(\d{1,8})", search, re.I)
        if m:
            digits = m.group(1)
            tries = [{"salesorder_number_contains": digits.zfill(5) if len(digits) < 5 else digits},
                     {"reference_number_contains": digits}]
        else:
            tries = [{"search_text": search}, {"customer_name_contains": search},
                     {"reference_number_contains": search}, {"salesorder_number_contains": search}]
        seen, out, more = set(), [], False
        for extra in tries:
            try:
                data = self._call("GET", "/salesorders", dict(q, **extra))
            except BooksError:
                continue                       # a filter this Books org does not accept: try the next one
            for r in data.get("salesorders", []) or []:
                if r.get("salesorder_id") not in seen:
                    seen.add(r.get("salesorder_id"))
                    out.append(r)
            more = more or bool((data.get("page_context") or {}).get("has_more_page"))
            if out:
                break
        return out, more

    def salesorder(self, salesorder_id):
        return self._call("GET", f"/salesorders/{salesorder_id}").get("salesorder", {}) or {}

    def salesorder_pdf(self, salesorder_id):
        """PDF bytes of the Sales Order, or None."""
        s = books_settings()
        token = BOOKS_TOKEN.get(s, self.note)
        if not token:
            return None
        r = requests.get(f"{s['base']}/salesorders/{salesorder_id}", timeout=20,
                         params={"organization_id": s["org_id"], "accept": "pdf"},
                         headers={"Authorization": "Zoho-oauthtoken " + token})
        self.note("books-so-pdf", r.status_code, "ok" if r.ok else r.text[:200])
        if r.status_code == 200 and r.content[:4] == b"%PDF":
            return r.content
        return None

    def get_estimate(self, estimate_id):
        """Full estimate (status, number, customer_id, salesperson_name), or {} if unreadable."""
        try:
            return self._call("GET", f"/estimates/{estimate_id}").get("estimate", {}) or {}
        except BooksError:
            return {}

    def get_contact(self, contact_id):
        """Customer record with its contact persons, or {} if unreadable."""
        try:
            return self._call("GET", f"/contacts/{contact_id}").get("contact", {}) or {}
        except BooksError:
            return {}

    def estimate_pdf(self, estimate_id):
        """PDF bytes of the estimate, or None."""
        s = books_settings()
        token = BOOKS_TOKEN.get(s, self.note)
        if not token:
            return None
        r = requests.get(f"{s['base']}/estimates/{estimate_id}", timeout=20,
                         params={"organization_id": s["org_id"], "accept": "pdf"},
                         headers={"Authorization": "Zoho-oauthtoken " + token})
        self.note("books-est-pdf", r.status_code, "ok" if r.ok else r.text[:200])
        if r.status_code == 200 and r.content[:4] == b"%PDF":
            return r.content
        return None

    def set_salesorder_field(self, salesorder_id, api_name, value, so=None):
        """Update one custom field on a Sales Order.
        1) PUT /salesorders/{id} with customer_id (required by Books) + custom_fields by api_name
        2) the same with the field's customfield_id (older orgs)
        3) the /customfields endpoint (some orgs answer it with "Invalid URL Passed")
        Line items are not sent, so Books leaves them unchanged; the result is checked anyway.
        If all fail, Books' most useful message is raised (not "Invalid URL Passed")."""
        so = so or self.salesorder(salesorder_id)
        value = self.dropdown_value("salesorder", api_name, value)
        before = len(so.get("line_items") or [])
        cf_id = next((str(c.get("customfield_id")) for c in so.get("custom_fields") or []
                      if c.get("api_name") == api_name and c.get("customfield_id")), "")
        tries = [("PUT", f"/salesorders/{salesorder_id}",
                  {"customer_id": so.get("customer_id"), "custom_fields": [{"api_name": api_name, "value": value}]})]
        if cf_id:
            tries.append(("PUT", f"/salesorders/{salesorder_id}",
                          {"customer_id": so.get("customer_id"), "custom_fields": [{"customfield_id": cf_id, "value": value}]}))
        tries.append(("PUT", f"/salesorders/{salesorder_id}/customfields", [{"api_name": api_name, "value": value}]))
        errors = []
        for method, path, body in tries:
            try:
                data = self._call(method, path, body=body)
            except BooksError as exc:
                errors.append(exc)
                continue
            after = (data.get("salesorder") or {}).get("line_items")
            if after is not None and len(after) != before:
                LOG.error("Sales Order %s line count changed %d -> %d after a field update", salesorder_id, before, len(after))
            return
        useful = [e for e in errors if "invalid url" not in e.user_message.lower()]
        raise (useful or errors)[0]

    def recent_estimates(self, status, since_ts, max_pages=3):
        """Estimates with this status last changed at or after since_ts (unix time), newest first."""
        out = []
        for page in range(1, max_pages + 1):
            data = self._call("GET", "/estimates", {"status": status, "sort_column": "last_modified_time",
                                                    "sort_order": "D", "per_page": 50, "page": page})
            rows = data.get("estimates", []) or []
            for e in rows:
                if _books_time(e.get("last_modified_time")) < since_ts:
                    return out
                out.append(e)
            if not (data.get("page_context") or {}).get("has_more_page"):
                break
        return out

    def estimate_comments(self, estimate_id):
        """Comment texts on the estimate, or None if Books could not be read."""
        try:
            data = self._call("GET", f"/estimates/{estimate_id}/comments")
        except BooksError:
            return None
        return [str(c.get("description", "")) for c in data.get("comments", []) or []]

    def comment_estimate(self, estimate_id, text):
        """Internal comment on the estimate (seen by staff in Books, not printed). Never fatal."""
        try:
            self._call("POST", f"/estimates/{estimate_id}/comments", body={"description": text[:2000]})
        except BooksError:
            pass

    def comment_salesorder(self, salesorder_id, text):
        """History note on the order (who changed what). Never fatal."""
        try:
            self._call("POST", f"/salesorders/{salesorder_id}/comments", body={"description": text[:500]})
        except BooksError:
            pass

    # -- items (price list) -----------------------------------------------------------------------
    def all_items(self, max_pages=25):
        """Every item in the item master (200 per page)."""
        items = []
        for page in range(1, max_pages + 1):
            data = self._call("GET", "/items", {"page": page, "per_page": 200})
            items += data.get("items", []) or []
            if not (data.get("page_context") or {}).get("has_more_page"):
                break
        return items

    def update_item(self, item_id, fields):
        return self._call("PUT", f"/items/{item_id}", body=fields).get("item", {}) or {}

    def create_item(self, fields):
        return self._call("POST", "/items", body=dict(fields, item_type=fields.get("item_type", "sales"))).get("item", {}) or {}


def custom_field_value(record, api_name):
    """A custom field's value from a Books record (list rows carry cf_* keys, full records a custom_fields list)."""
    if not api_name:
        return ""
    for f in record.get("custom_fields") or []:
        if f.get("api_name") == api_name or f.get("placeholder") == api_name:
            return str(f.get("value") or f.get("value_formatted") or "")
    return str(record.get(api_name) or record.get(api_name + "_unformatted") or "")


def books_line_items(priced, lines, line_label, pending=None, identified=None):
    """Draft lines -> Zoho Books line_items. A line whose Books item is known is ALWAYS sent with its item_id
    (a real item line, never free text). Only lines with no Books item go as text lines.
    pending: [(line_no, why)] for the Admin to settle while approving (customer enquiries only; salesperson
    estimates must be fully priced). identified: {line_no: item} from build_draft."""
    identified = identified or {}
    items = []
    for n, why in pending or []:
        l = lines[n - 1]
        desc = line_label(l).rsplit(" – ", 1)[0]
        own = str(l.get("source_text") or "").strip()
        try:
            qty = float(l.get("quantity") or 1)
        except (TypeError, ValueError):
            qty = 1.0
        known = identified.get(n)
        if known and known.get("item_id"):
            items.append({"item_id": known["item_id"], "quantity": qty or 1.0,
                          "rate": known.get("rate") or 0,
                          "description": (f"Requested: {own or desc} ({l.get('quantity')} {l.get('unit')}) – "
                                          f"CHECK: {why}")[:500], "_line_no": n})
            continue
        items.append({"name": ("NOT IN ITEM MASTER – " + (own or desc))[:100],
                      "description": (f"Requested: {own or desc}. Read as: {desc}. Not matched to a Zoho item "
                                      f"({why}). Pick the item and rate before approving.")[:500],
                      "quantity": qty or 1.0, "rate": 0, "unit": l.get("unit") or "nos", "_line_no": n})
    for n, p in priced:
        l = lines[n - 1]
        desc = line_label(l).rsplit(" – ", 1)[0]          # label without the "– qty unit" tail
        li = {"quantity": float(l["quantity"]), "rate": p["rate"], "description": desc[:500]}
        item_id = p.get("item_id") or (identified.get(n) or {}).get("item_id")
        if item_id:
            li["item_id"] = item_id
        else:
            li["name"] = desc[:100]
        if l.get("unit"):
            li["unit"] = l["unit"]
        if p.get("discount_pct"):
            li["discount"] = f"{p['discount_pct']:g}%"
        li["_line_no"] = n
        items.append(li)
    items.sort(key=lambda x: x["_line_no"])
    for li in items:
        li.pop("_line_no", None)
    return items
