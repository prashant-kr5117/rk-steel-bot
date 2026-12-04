"""RK Steel item matching v3: local item index + glossary.

The whole Zoho Books item master (~7,300 items) is kept in memory and refreshed from Books every few hours,
so matching is instant and does not depend on Books' text search. Customer words and Books' own spelling
mistakes are mapped to one standard word through data/glossary.json before comparing.

Pure Python, no network here: the bot passes a fetch function that returns Books items.
"""
import difflib
import hashlib
import json
import logging
import os
import re
import threading
import time
from collections import defaultdict, deque

LOG = logging.getLogger("rksteel")
HERE = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------- glossary
def _load_glossary():
    try:
        with open(os.path.join(HERE, "data", "glossary.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        LOG.exception("glossary.json could not be read; matching without it")
        return {}


G = _load_glossary()
PHRASES = sorted(((k.lower(), v.lower()) for k, v in (G.get("phrases") or {}).items()), key=lambda kv: -len(kv[0]))
WORDS = {k.lower(): v.lower() for k, v in (G.get("words") or {}).items()}
MATERIALS = set(G.get("materials") or [])
BRANDS = set(G.get("brands") or [])
TYPES = set(G.get("types") or [])
PREFER = G.get("prefer") or []
EXCLUDE_IDS = {str(x) for x in G.get("exclude_item_ids") or []}
RELATED = defaultdict(set)
for group in G.get("related") or []:
    for w in group:
        RELATED[w] |= set(group) - {w}

STOP = {"of", "the", "and", "for", "with", "make", "type", "sitc", "supply", "installation", "no", "nos", "pcs",
        "pc", "piece", "pieces", "qty", "chahiye", "chaiye", "ka", "ki", "ke", "wala", "wali", "hai", "de", "do",
        "dena", "please", "pls", "sir", "ji", "x", "mm", "inch", "in", "art", "cat", "item", "size", "brand"}

# Nominal size, inch -> mm (owner's table)
INCH_MM = {"1/4": 8, "3/8": 10, "1/2": 15, "3/4": 20, "1": 25, "1-1/4": 32, "1.25": 32, "1-1/2": 40, "1.5": 40,
           "2": 50, "2-1/2": 65, "2.5": 65, "3": 80, "4": 100, "5": 125, "6": 150, "8": 200, "10": 250, "12": 300}
_INCH = re.compile(r"(\d+\s*[- ]\s*\d/\d|\d/\d|\d+(?:\.\d+)?)\s*(?:\"|inch(?:es)?\b|in\b)")
_MM = re.compile(r"(\d+(?:\.\d+)?)\s*(?:mm|nb)(?=[^a-z]|x|$)")
_PAIR_MM = re.compile(r"(\d+(?:\.\d+)?)\s*x\s*(\d+(?:\.\d+)?)\s*mm")            # 150x100mm -> both
_MM_PAIR = re.compile(r"(\d+(?:\.\d+)?)\s*mm\s*x\s*(\d+(?:\.\d+)?)(?!\s*(?:mm|\"|in|\d))")  # 50mmx150 -> both
_DN = re.compile(r"\b(?:dn|nb)\s*(\d+)\b")


def _prep(text):
    s = str(text or "").lower().replace("”", '"').replace("“", '"').replace("''", '"').replace("″", '"')
    s = re.sub(r"\b([1-9])(1/2|1/4|3/4)(?=\s*(?:\"|inch|in\b))", r"\1-\2", s)   # 11/2" -> 1-1/2"
    s = re.sub(r"\bpn\s*-?\s*(\d+)", r"pn\1", s)                               # PN-16 -> pn16
    return s


def _mm(v):
    f = float(v)
    return str(int(f)) if f.is_integer() else str(f)


_PAIR_BARE = re.compile(r"(?<![\d./-])(\d+(?:\.\d+)?)\s*x\s*(\d+(?:\.\d+)?)(?!\s*(?:mm|\"|in\b|inch|[\d./]))")
_PAIR_INCH = re.compile(r"(\d+\s*-\s*\d/\d|\d/\d|\d+(?:\.\d+)?)\s*\"?\s*x\s*(?=\d[\d./ -]*\s*(?:\"|inch|in\b))")


def dims(text, request=False):
    """Sizes as groups of acceptable mm values, in the order written: '2" x 1/2"' -> [{50}, {15}].
    request=True: a pair written without a unit ('4x3', '150x100') may be inch (small numbers) or mm."""
    s = _prep(text)
    found, seen = [], set()

    def add(pos, vals):
        vals = frozenset(v for v in vals if v)
        if vals and vals not in seen:
            seen.add(vals)
            found.append((pos, vals))
    for m in _INCH.finditer(s):
        k = re.sub(r"\s*[- ]\s*", "-", m.group(1).strip())
        if k in INCH_MM:
            add(m.start(), {str(INCH_MM[k])})
    for m in _PAIR_INCH.finditer(s):                       # 4x3 inch / 4"x3" -> the first number is inches too
        k = re.sub(r"\s*-\s*", "-", m.group(1).strip())
        if k in INCH_MM:
            add(m.start(), {str(INCH_MM[k])})
    for rx in (_PAIR_MM, _MM_PAIR):
        for m in rx.finditer(s):
            add(m.start(1), {_mm(m.group(1))})
            add(m.start(2), {_mm(m.group(2))})
    for m in list(_MM.finditer(s)) + list(_DN.finditer(s)):
        add(m.start(1), {_mm(m.group(1))})
    for m in _PAIR_BARE.finditer(s):
        for g in (1, 2):
            v = m.group(g)
            alt = {_mm(v)}
            if request and v in INCH_MM and float(v) <= 12:
                alt.add(str(INCH_MM[v]))
            elif not request and float(v) <= 12 and v in INCH_MM and float(m.group(3 - g)) <= 12:
                alt = {str(INCH_MM[v])}           # '4X3' in an item name: inches
            add(m.start(g), alt)
    found.sort(key=lambda x: x[0])
    return [v for _, v in found]


def bare_size(text):
    """A size given as a bare number ('25', '2'): could be mm or inch -> one group with both readings."""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?|\d+\s*-\s*\d/\d|\d/\d)\s*", _prep(text))
    if not m:
        return []
    k = re.sub(r"\s*-\s*", "-", m.group(1))
    alt = {_mm(k)} if re.fullmatch(r"\d+(?:\.\d+)?", k) else set()
    if k in INCH_MM:
        alt.add(str(INCH_MM[k]))
    return [frozenset(alt)] if alt else []


def _stem(w):
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us")) else w


def canon_words(text):
    """Standard words of a text (glossary applied, sizes removed). Codes (art/cat numbers, pn16) separate."""
    s = _prep(text)
    s = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", s)
    s = re.sub(r"([a-z]{4,})(\d)", r"\1 \2", s)                               # THARMOCOL25MM
    s = re.sub(r"[^a-z0-9&.]+", " ", s)
    s = " " + re.sub(r"\s+", " ", s).strip() + " "
    for k, v in PHRASES:
        if (" " + k + " ") in s:
            s = s.replace(" " + k + " ", " " + v + " ")
    words, codes = [], set()
    for t in s.split():
        if re.search(r"\d", t):
            if re.fullmatch(r"\d{3,5}[a-z]?|pn\d+|[a-z]{1,3}\d{2,5}[a-z]?", t) and not re.search(r"mm|x", t):
                codes.add(t)
            continue
        t = WORDS.get(t, t)
        for part in t.split():
            part = _stem(WORDS.get(part, part))
            if len(part) > 1 and part not in STOP:
                words.append(part)
    return words, codes


# ---------------------------------------------------------------- index
class ItemIndex:
    REFRESH_SECONDS = float(os.getenv("ITEM_INDEX_REFRESH_HOURS", "6")) * 3600

    def __init__(self):
        self.items, self.post, self.vocab, self.loaded_at = [], defaultdict(set), [], 0.0
        self.by_id, self.exact = {}, {}
        self.error, self._lock, self._loading = "", threading.Lock(), False

    @property
    def ready(self):
        return bool(self.items)

    def status(self):
        return {"items": len(self.items), "loaded_at": self.loaded_at, "loading": self._loading,
                "error": self.error[:200]}

    def build(self, raw_items):
        items, post = [], defaultdict(set)
        for it in raw_items:
            iid = str(it.get("item_id") or "")
            if not iid or iid in EXCLUDE_IDS or str(it.get("status", "active")).lower() != "active":
                continue
            name = str(it.get("name") or "")
            words, codes = canon_words(name + " " + str(it.get("sku") or ""))
            ws = set(words)
            rec = {"item_id": iid, "name": name, "rate": it.get("rate") or 0, "unit": it.get("unit") or "",
                   "sku": it.get("sku") or "", "status": "active",
                   "_w": ws, "_codes": codes, "_sizes": {v for g in dims(name) for v in g},
                   "_first": (dims(name) or [frozenset()])[0],
                   "_mat": ws & MATERIALS, "_brand": ws & BRANDS, "_type": ws & TYPES, "_n": len(items)}
            n = len(items)
            items.append(rec)
            for w in ws:
                post[w].add(n)
        self.items, self.post = items, post
        self.exact = {}
        for r in items:
            k = exact_key(r["name"])
            self.exact[k] = None if k in self.exact else r      # two items with the same name: not exact
        self.vocab = sorted(post)
        self.by_id = {r["item_id"]: r for r in items}
        self.loaded_at = time.time()
        return len(items)

    def ensure(self, fetch, wait=False):
        """Load (or refresh when old) in a background thread. fetch() -> list of Books items."""
        if self.items and time.time() - self.loaded_at < self.REFRESH_SECONDS:
            return
        with self._lock:
            if self._loading:
                return
            self._loading = True

        def run():
            t0 = time.time()
            try:
                n = self.build(fetch())
                self.error = ""
                LOG.info("Item index loaded: %d active items in %d ms", n, int((time.time() - t0) * 1000))
            except Exception as exc:
                self.error = f"{type(exc).__name__}: {exc}"
                LOG.exception("Item index load failed")
            finally:
                self._loading = False
        if wait:
            run()
        else:
            threading.Thread(target=run, daemon=True).start()

    # -- matching --------------------------------------------------------------------------------
    def _correct(self, w):
        """Spelling fix against words that really occur in item names (only for unknown words)."""
        if w in self.post or len(w) < 4:
            return w
        hit = difflib.get_close_matches(w, [v for v in self.vocab if v[:1] == w[:1]], n=1, cutoff=0.86)
        return hit[0] if hit else w

    def request(self, line):
        """Read a requested line into comparable parts."""
        text = " ".join(str(line.get(k) or "") for k in ("product", "grade", "brand", "material"))
        if not text.strip():
            text = str(line.get("source_text") or "")
        words, codes = canon_words(text)
        words = [self._correct(w) for w in words]
        ws = set(words)
        size_text = str(line.get("size") or "")
        groups = dims(size_text, request=True) or bare_size(size_text)
        if not groups and not size_text.strip():
            groups = dims(line.get("source_text"), request=True)
        return {"words": ws, "codes": codes | canon_words(line.get("source_text"))[1],
                "mat": ws & MATERIALS, "brand": ws & BRANDS, "type": ws & TYPES,
                "core": ws - MATERIALS - BRANDS, "sizes": groups,
                "length": {v for g in dims(line.get("length")) for v in g}}

    def score(self, req, it, alias_ids=()):
        core = req["core"] or req["words"]
        iw = it["_w"]
        near = set().union(*(RELATED[w] for w in core)) if core else set()
        if req["type"]:
            if not (req["type"] & iw):
                if not ({r for t in req["type"] for r in RELATED[t]} & iw):
                    return None
                type_pen = -0.5
            else:
                type_pen = 0.0
        else:
            type_pen = 0.0
        hit = core & iw
        half = {w for w in core - hit if RELATED[w] & iw}
        if not hit and not half:
            return None
        s = 2.0 * (len(hit) + 0.5 * len(half)) / max(len(core), 1) + type_pen
        if req["sizes"]:
            if not it["_sizes"]:
                s -= 1.0
            else:
                for g in req["sizes"]:
                    if not (g & it["_sizes"]):
                        return None
                s += 1.5
                if req["sizes"][0] & it["_first"]:
                    s += 0.3                      # the main (nominal) size comes first in the name
        if req["length"] and it["_sizes"]:
            s += 0.5 if req["length"] & it["_sizes"] else -0.5
        if req["mat"]:
            if req["mat"] & it["_mat"]:
                s += 1.0
            elif it["_mat"]:
                return None                       # GI asked, PVC item: never the same product
            else:
                s -= 0.5
        if req["brand"]:
            if req["brand"] & it["_brand"]:
                s += 1.0
            elif it["_brand"]:
                s -= 1.5
            else:
                s -= 0.3
        if req["codes"] & it["_codes"]:
            s += 1.0
        for rule in PREFER:
            if set(rule.get("when") or []) <= req["words"] and not req["codes"]:
                p = str(rule.get("prefer") or "").lower()
                if p and (p in iw or any(c.startswith(p) for c in it["_codes"])):
                    s += 0.4
        extra = len(iw - req["words"] - near - it["_mat"] - it["_brand"])
        s -= min(0.08 * extra, 0.6)
        if it["item_id"] in alias_ids:
            s += 2.0
        return round(s, 2)

    def rank(self, line, alias_ids=(), limit=8):
        """[(score, item)] best first, only items that can be this line."""
        if not self.items:
            return []
        for text in (line.get("source_text"), " ".join(str(line.get(k) or "") for k in ("product", "size"))):
            key = exact_key(text)
            hit = self.exact.get(key) if len(key) >= 4 else None
            if hit is not None:            # the customer wrote the exact Books item name: no guessing needed
                return [(10.0, hit)]
        req = self.request(line)
        keys = (req["core"] or req["words"]) | {r for w in req["core"] for r in RELATED[w]}
        cand = set()
        for w in keys:
            cand |= self.post.get(w, set())
        for iid in alias_ids:
            r = self.by_id.get(str(iid))
            if r is not None:
                cand.add(r["_n"])
        out = []
        for n in cand:
            it = self.items[n]
            sc = self.score(req, it, alias_ids)
            if sc is not None:
                out.append((sc, it))
        out.sort(key=lambda x: (-x[0], len(x[1]["name"])))
        return out[:limit]


def exact_key(text):
    """Item name reduced to letters/digits, for exact-name matches ('ZOLOTO BUTTER FLY VALVE 50MM (ART NO-1078)')."""
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def public(item):
    """Item without the index's private fields (safe to store / pass on)."""
    return {k: v for k, v in item.items() if not k.startswith("_")}


def alias_key(text):
    words, codes = canon_words(text)
    sizes = sorted(v for g in dims(text) for v in g)
    return hashlib.sha256(" ".join(sorted(set(words)) + sorted(codes) + sizes).encode()).hexdigest()[:24]


# Words the bot could not match, for the "not understood" report (kept in memory; see /debug/unmatched).
UNMATCHED = deque(maxlen=300)


def note_unmatched(line, outcome, candidates=()):
    UNMATCHED.append({"at": time.strftime("%Y-%m-%d %H:%M", time.gmtime(time.time() + 19800)),
                      "asked": str(line.get("source_text") or line.get("product") or "")[:120],
                      "read_as": " ".join(str(line.get(k) or "") for k in ("product", "size", "brand")).strip()[:120],
                      "outcome": outcome, "offered": [str(c.get("name", ""))[:60] for c in candidates][:3]})


INDEX = ItemIndex()
