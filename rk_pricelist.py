"""RK Steel - Admin price list upload -> Zoho Books item master.

Flow (Admin only, identified by the verified WhatsApp number):
  1. Admin sends an Excel/CSV price list.
  2. read_price_rows() finds the header row (item name / SKU / rate / unit) and reads the rows.
  3. plan_changes() compares them with the Books item master: which items get a new rate, which are new,
     which rows are unusable. Nothing is written yet; the Admin sees a preview and replies YES.
  4. apply_plan() updates existing items and creates the new ones (RK decision: create unknown items),
     slowly enough to stay under Zoho's API limit, and reports what happened.
Matching: SKU first, then the exact item name (case and spacing ignored). No fuzzy matching, so a typo in a
name creates a new item - the preview lists every new item so the Admin can catch that before YES.
"""
import re
import time

_NAME_H = re.compile(r"^(item(\s*name)?|name|product(\s*name)?|particulars?|material)$", re.I)
_DESC_H = re.compile(r"^((item|sales|product)\s*)?(description|desc\.?|details|specifications?|specs?)$", re.I)
_SKU_H = re.compile(r"^(sku|item\s*code|code|part\s*(no|number)|hsn\s*code)\.?$", re.I)
_RATE_H = re.compile(r"^(rate|price|selling\s*price|sale\s*price|list\s*price|mrp|rate\s*\(.*\)|price\s*\(.*\)|new\s*rate)$", re.I)
_UNIT_H = re.compile(r"^(unit|uom|units?)$", re.I)
MAX_ROWS = 2000
API_PAUSE_SECONDS = 0.7          # Zoho Books allows about 100 calls per minute per organisation


def _norm(s):
    return re.sub(r"\s+", " ", str(s or "").strip().lower())


def _rate(v):
    v = re.sub(r"[₹,\s]|rs\.?|/-", "", str(v or ""), flags=re.I)
    try:
        x = float(v)
    except ValueError:
        return None
    return x if x > 0 else None


def read_price_rows(rows):
    """rows: list of cell lists. Returns (items, problems). items: [{"row", "name", "sku", "rate", "unit"}]."""
    header_at, cols = None, {}
    for i, r in enumerate(rows[:30]):
        found = {}
        for j, cell in enumerate(r):
            c = str(cell or "").strip()
            if "name" not in found and _NAME_H.match(c):
                found["name"] = j
            elif "sku" not in found and _SKU_H.match(c):
                found["sku"] = j
            elif "rate" not in found and _RATE_H.match(c):
                found["rate"] = j
            elif "unit" not in found and _UNIT_H.match(c):
                found["unit"] = j
            elif "desc" not in found and _DESC_H.match(c):
                found["desc"] = j
        if "name" not in found and "desc" in found:
            found["name"] = found.pop("desc")      # a sheet whose only name column is "Description"
        if "rate" in found and ("name" in found or "sku" in found):
            header_at, cols = i, found
            break
    if header_at is None:
        return [], ["No header row found. The first rows need columns like 'Item Name' (or 'SKU') and 'Rate'."]
    items, problems = [], []
    for k, r in enumerate(rows[header_at + 1:header_at + 1 + MAX_ROWS], start=header_at + 2):
        if str(r[0] if r else "").startswith("## Sheet"):
            continue
        get = lambda key: str(r[cols[key]]).strip() if key in cols and cols[key] < len(r) else ""
        name, sku, unit, desc = get("name"), get("sku"), get("unit"), get("desc")
        if not (name or sku):
            continue
        rate = _rate(get("rate"))
        if rate is None:
            problems.append(f"Row {k} ({name or sku}): rate '{get('rate')}' is not a number above 0 - skipped")
            continue
        items.append({"row": k, "name": name[:200], "sku": sku[:100], "rate": round(rate, 2), "unit": unit[:30],
                      "description": desc[:2000]})
    return items, problems


def plan_changes(rows, books_items):
    """Compare price rows with the Books item master. Returns a plan dict (JSON-safe)."""
    by_sku = {_norm(i.get("sku")): i for i in books_items if i.get("sku")}
    by_name = {}
    for i in books_items:
        by_name.setdefault(_norm(i.get("name")), []).append(i)
    plan = {"update": [], "create": [], "same": 0, "problems": []}
    seen = {}
    for r in rows:
        key = _norm(r["sku"]) or _norm(r["name"])
        if key in seen:
            plan["problems"].append(f"Row {r['row']}: '{r['name'] or r['sku']}' repeats row {seen[key]} - the later row is used")
            plan["update"] = [u for u in plan["update"] if u["row"] != seen[key]]
            plan["create"] = [c for c in plan["create"] if c["row"] != seen[key]]
        seen[key] = r["row"]
        match = by_sku.get(_norm(r["sku"])) if r["sku"] else None
        if not match and r["name"]:
            hits = by_name.get(_norm(r["name"]), [])
            if len(hits) > 1:
                plan["problems"].append(f"Row {r['row']}: {len(hits)} Books items are named '{r['name']}' - add the SKU; skipped")
                continue
            match = hits[0] if hits else None
        if match:
            old = float(match.get("rate") or 0)
            fields = {}
            if abs(old - r["rate"]) > 0.001:
                fields["rate"] = r["rate"]
            if r["unit"] and _norm(r["unit"]) != _norm(match.get("unit")):
                fields["unit"] = r["unit"]
            if r.get("description") and _norm(r["description"]) != _norm(match.get("description")):
                fields["description"] = r["description"]       # an empty cell never clears a description
            if fields:
                plan["update"].append({"row": r["row"], "item_id": str(match.get("item_id")), "name": match.get("name", ""),
                                       "old_rate": old, "fields": fields})
            else:
                plan["same"] += 1
        else:
            if not r["name"]:
                plan["problems"].append(f"Row {r['row']}: SKU '{r['sku']}' is not in Books and has no item name; skipped")
                continue
            fields = {"name": r["name"], "rate": r["rate"], "product_type": "goods"}
            if r["unit"]:
                fields["unit"] = r["unit"]
            if r["sku"]:
                fields["sku"] = r["sku"]
            if r.get("description"):
                fields["description"] = r["description"]
            plan["create"].append({"row": r["row"], "name": r["name"], "fields": fields})
    return plan


def preview_text(plan, problems, max_lines=8):
    n_desc = sum(1 for u in plan["update"] if "description" in u["fields"])
    out = [f"Price list read. Changes for Zoho Books:",
           f"• {len(plan['update'])} item(s) get a new rate/unit/description" +
           (f" ({n_desc} with a new description)" if n_desc else ""),
           f"• {len(plan['create'])} NEW item(s) will be created",
           f"• {plan['same']} unchanged"]
    for u in plan["update"][:max_lines]:
        new = u["fields"].get("rate", u["old_rate"])
        what = f"{u['old_rate']:g} → {new:g}" if "rate" in u["fields"] else f"rate {u['old_rate']:g} (same)"
        out.append(f"  ↻ {u['name'][:50]}: {what}" + (f" per {u['fields']['unit']}" if "unit" in u["fields"] else "") +
                   (" + description" if "description" in u["fields"] else ""))
    if len(plan["update"]) > max_lines:
        out.append(f"  … and {len(plan['update']) - max_lines} more updates")
    for c in plan["create"][:max_lines]:
        out.append(f"  ＋ {c['name'][:50]} @ {c['fields']['rate']:g}")
    if len(plan["create"]) > max_lines:
        out.append(f"  … and {len(plan['create']) - max_lines} more new items")
    issues = list(problems) + plan["problems"]
    if issues:
        out.append(f"⚠ {len(issues)} row(s) skipped or need a look:")
        out += ["  - " + p for p in issues[:6]]
    if plan["update"] or plan["create"]:
        out.append("\nCheck the NEW items for spelling (a typo creates a duplicate item).\n"
                   "Reply YES to apply these changes in Zoho Books, or NO to cancel.")
    else:
        out.append("\nNothing to change.")
    return "\n".join(out)


def apply_plan(plan, writer, pause=API_PAUSE_SECONDS):
    """Write the plan to Books. Returns a summary dict."""
    done = {"updated": 0, "created": 0, "failed": []}
    for u in plan["update"]:
        try:
            writer.update_item(u["item_id"], u["fields"])
            done["updated"] += 1
        except Exception as exc:
            done["failed"].append(f"{u['name'][:40]}: {getattr(exc, 'user_message', type(exc).__name__)}")
        time.sleep(pause)
    for c in plan["create"]:
        try:
            writer.create_item(c["fields"])
            done["created"] += 1
        except Exception as exc:
            done["failed"].append(f"{c['name'][:40]} (new): {getattr(exc, 'user_message', type(exc).__name__)}")
        time.sleep(pause)
    return done


def result_text(done):
    out = [f"Price list applied in Zoho Books: {done['updated']} item(s) updated, {done['created']} created."]
    if done["failed"]:
        out.append(f"{len(done['failed'])} failed:")
        out += ["  - " + f for f in done["failed"][:8]]
    return "\n".join(out)
