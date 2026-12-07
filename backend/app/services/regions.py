"""Region resolution for notices.

Region is filled from, in order:
  1. the notice's own text (LLM region, organization, post, verified excerpt) matched against the lists below
  2. the source URL (zonal railway sites, RRB sites, state-government domains)
  3. "All India" for notices that say so, or that come from a nationwide recruiter (see CENTRAL_ORGS)
  4. the whole page, but only if it names exactly ONE region AND no other notice on the page has a region of its
     own (otherwise one notice's region would be stamped on its neighbours)
Otherwise it stays None (alerts print "Not mentioned"): nothing is guessed beyond these rules.

To extend: add entries to RAILWAY_ZONES / RRB_CITIES / STATES / CENTRAL_ORGS / EXCLUDE_PHRASES.
Railway lists last verified Oct 2026: 18 zones (incl. Metro Railway Kolkata and South Coast Railway) and 21 RRBs.
"""
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

MAX_REGIONS = 4   # more distinct regions than this in one notice = a list of everything, not a location

# (label, full names, abbreviations)
RAILWAY_ZONES: list[tuple[str, list[str], list[str]]] = [
    ("Central Railway (CR)", ["Central Railway"], []),
    ("East Central Railway (ECR)", ["East Central Railway"], ["ECR"]),
    ("East Coast Railway (ECoR)", ["East Coast Railway"], ["ECoR", "ECOR"]),
    ("Eastern Railway (ER)", ["Eastern Railway"], []),
    ("North Central Railway (NCR)", ["North Central Railway"], ["NCR"]),
    ("North Eastern Railway (NER)", ["North Eastern Railway"], ["NER"]),
    ("North Western Railway (NWR)", ["North Western Railway"], ["NWR"]),
    ("Northeast Frontier Railway (NFR)",
     ["Northeast Frontier Railway", "North East Frontier Railway"], ["NFR"]),
    ("Northern Railway (NR)", ["Northern Railway"], []),
    ("South Central Railway (SCR)", ["South Central Railway"], ["SCR"]),
    ("South Coast Railway (SCoR)", ["South Coast Railway"], ["SCoR", "SCOR"]),
    ("South East Central Railway (SECR)", ["South East Central Railway"], ["SECR"]),
    ("South Eastern Railway (SER)", ["South Eastern Railway"], ["SER"]),
    ("South Western Railway (SWR)", ["South Western Railway"], ["SWR"]),
    ("Southern Railway (SR)", ["Southern Railway"], []),
    ("West Central Railway (WCR)", ["West Central Railway"], ["WCR"]),
    ("Western Railway (WR)", ["Western Railway"], []),
    ("Metro Railway Kolkata",
     ["Metro Railway Kolkata", "Metro Railway, Kolkata", "Kolkata Metro Railway", "Kolkata Metro"], []),
    ("Konkan Railway (KRCL)", ["Konkan Railway"], ["KRCL"]),
]
# Two-letter zone abbreviations are too ambiguous for free text; they are used only on indianrailways.gov.in hosts.
_ZONE_HOST_CODES = {"cr": 0, "ecr": 1, "ecor": 2, "er": 3, "ncr": 4, "ner": 5, "nwr": 6, "nfr": 7, "nr": 8,
                    "scr": 9, "scor": 10, "secr": 11, "ser": 12, "swr": 13, "sr": 14, "wcr": 15, "wr": 16}

# (label city, aliases)
RRB_CITIES: list[tuple[str, list[str]]] = [
    ("Ahmedabad", ["Ahmedabad", "Ahemadabad"]),
    ("Ajmer", ["Ajmer"]),
    ("Prayagraj", ["Prayagraj", "Allahabad"]),
    ("Bengaluru", ["Bengaluru", "Bangalore", "Bangaluru", "Banglore"]),
    ("Bhopal", ["Bhopal"]),
    ("Bhubaneswar", ["Bhubaneswar", "Bhubaneshwar"]),
    ("Bilaspur", ["Bilaspur"]),
    ("Chandigarh", ["Chandigarh"]),
    ("Chennai", ["Chennai"]),
    ("Gorakhpur", ["Gorakhpur"]),
    ("Guwahati", ["Guwahati"]),
    ("Jammu-Srinagar", ["Jammu-Srinagar", "Jammu and Srinagar", "Jammu Srinagar", "Jammu", "Srinagar"]),
    ("Kolkata", ["Kolkata"]),
    ("Malda", ["Malda"]),
    ("Mumbai", ["Mumbai"]),
    ("Muzaffarpur", ["Muzaffarpur"]),
    ("Patna", ["Patna"]),
    ("Ranchi", ["Ranchi"]),
    ("Secunderabad", ["Secunderabad"]),
    ("Siliguri", ["Siliguri"]),
    ("Thiruvananthapuram", ["Thiruvananthapuram", "Trivandrum"]),
]
# Short hostnames used by some RRB sites (rrbald.gov.in, rrbbnc.gov.in, rrbcdg.gov.in)
_RRB_HOST_ALIASES = {"ald": "Prayagraj", "bnc": "Bengaluru", "cdg": "Chandigarh"}

# (label, names, codes, raw regex or None)
STATES: list[tuple[str, list[str], list[str], str | None]] = [
    ("Andhra Pradesh", ["Andhra Pradesh"], [], None),
    ("Arunachal Pradesh", ["Arunachal Pradesh"], [], None),
    ("Assam", ["Assam"], [], None),
    ("Bihar", ["Bihar"], [], None),
    ("Chhattisgarh", ["Chhattisgarh", "Chattisgarh"], [], None),
    ("Goa", ["Goa"], [], None),
    ("Gujarat", ["Gujarat"], [], None),
    ("Haryana", ["Haryana"], [], None),
    ("Himachal Pradesh", ["Himachal Pradesh"], [], None),
    ("Jharkhand", ["Jharkhand"], [], None),
    ("Karnataka", ["Karnataka"], [], None),
    ("Kerala", ["Kerala"], [], None),
    ("Madhya Pradesh", ["Madhya Pradesh"], [], None),
    ("Maharashtra", ["Maharashtra"], [], None),
    ("Manipur", ["Manipur"], [], None),
    ("Meghalaya", ["Meghalaya"], [], None),
    ("Mizoram", ["Mizoram"], [], None),
    ("Nagaland", ["Nagaland"], [], None),
    ("Odisha", ["Odisha", "Orissa"], [], None),
    ("Punjab", ["Punjab"], [], None),
    ("Rajasthan", ["Rajasthan"], [], None),
    ("Sikkim", ["Sikkim"], [], None),
    ("Tamil Nadu", ["Tamil Nadu", "Tamilnadu"], [], None),
    ("Telangana", ["Telangana"], [], None),
    ("Tripura", ["Tripura"], [], None),
    ("Uttar Pradesh", ["Uttar Pradesh"], [], None),
    ("Uttarakhand", ["Uttarakhand", "Uttaranchal"], [], None),
    ("West Bengal", ["West Bengal"], [], None),
    # Union territories
    ("Andaman and Nicobar Islands", ["Andaman and Nicobar"], [], None),
    ("Chandigarh", ["Chandigarh"], [], None),
    ("Dadra and Nagar Haveli and Daman and Diu",
     ["Dadra and Nagar Haveli", "Daman and Diu"], [], None),
    # "New Delhi" is usually just an address, so only a bare "Delhi" counts.
    ("Delhi", [], [], r"(?<!new )\bdelhi\b"),
    ("Jammu and Kashmir", ["Jammu and Kashmir"], ["J&K"], None),
    ("Ladakh", ["Ladakh"], [], None),
    ("Lakshadweep", ["Lakshadweep"], [], None),
    ("Puducherry", ["Puducherry", "Pondicherry"], [], None),
]
_STATE_HOST_CODES = {"up": "Uttar Pradesh", "mp": "Madhya Pradesh", "hp": "Himachal Pradesh", "tn": "Tamil Nadu",
                     "wb": "West Bengal", "ap": "Andhra Pradesh", "uk": "Uttarakhand"}

# Organisation names that contain a state name but recruit nationally.
EXCLUDE_PHRASES = ["Punjab National Bank", "Bank of Maharashtra", "Punjab and Sind Bank", "Andhra Bank",
                   "Assam Rifles"]

# Nationwide recruiters: notices with no other region are "All India".
CENTRAL_ORGS = [r"railway\s+recruitment\s+boards?", r"staff\s+selection\s+commission",
                r"union\s+public\s+service\s+commission", r"institute\s+of\s+banking\s+personnel\s+selection",
                r"\bibps\b"]
ALL_INDIA = "All India"
_ALL_INDIA_RX = re.compile(r"\b(?:all[\s\-]*india|pan[\s\-]*india|nationwide)\b", re.I)
_CENTRAL_RX = re.compile("|".join(CENTRAL_ORGS), re.I)
_RAILWAY_RX = re.compile(r"railway|\bRRB\b|\bRRC\b", re.I)


# ------------------------------------------------------------------ compilation

def _name_rx(name: str) -> str:
    out = []
    for t in (x for x in re.split(r"[\s\-]+", name.strip()) if x):
        tl = t.lower()
        if tl in ("and", "&"):
            out.append(r"(?:and|&amp;|&)")
        elif tl == "railway":
            out.append(r"railways?")
        else:
            out.append(re.escape(t))
    return r"\b" + r"[\s\-]+".join(out) + r"\b"


def _alt(names: list[str]) -> str:
    return "(?:" + "|".join(_name_rx(n) for n in names) + ")"


@dataclass(frozen=True)
class _Entry:
    label: str
    kind: str                       # zone | rrb | state
    rx: re.Pattern | None
    code_rx: re.Pattern | None = None   # case-sensitive abbreviations


def _build() -> list[_Entry]:
    entries: list[_Entry] = []
    for label, names, codes in RAILWAY_ZONES:
        code_rx = re.compile(r"(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])" % "|".join(map(re.escape, codes))) if codes else None
        entries.append(_Entry(label, "zone", re.compile(_alt(names), re.I), code_rx))
    for city, aliases in RRB_CITIES:
        rx = (r"(?:\bRRB|\bRailway[\s\-]+Recruitment[\s\-]+Boards?)(?:\s*[,\-:/]\s*|\s+)(?:of\s+)?" + _alt(aliases))
        entries.append(_Entry(f"RRB {city}", "rrb", re.compile(rx, re.I)))
    for label, names, codes, raw in STATES:
        rx = re.compile(raw if raw else _alt(names), re.I)
        code_rx = re.compile(r"(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])" % "|".join(map(re.escape, codes))) if codes else None
        entries.append(_Entry(label, "state", rx, code_rx))
    return entries


_ENTRIES = _build()
_EXCLUDE_RX = re.compile("|".join(_name_rx(p) for p in EXCLUDE_PHRASES), re.I)
_ZONE_LABELS = [z[0] for z in RAILWAY_ZONES]
_RRB_HOST = {re.sub(r"[^a-z]", "", a.lower()): f"RRB {city}" for city, al in RRB_CITIES for a in al}
_RRB_HOST.update({k: f"RRB {v}" for k, v in _RRB_HOST_ALIASES.items()})
_STATE_SLUGS = {re.sub(r"[^a-z]", "", n.lower()): label for label, names, _, raw in STATES for n in (names or [label])}
_STATE_SLUGS["delhi"] = "Delhi"
_STATE_SLUGS.pop("andamanandnicobar", None)
_STATE_SLUGS["andaman"] = "Andaman and Nicobar Islands"


# ------------------------------------------------------------------ matching

def _collapse(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def is_railway_context(*texts: str | None) -> bool:
    return any(t and _RAILWAY_RX.search(t) for t in texts)


def find_regions(text: str | None, *, railway: bool) -> list[str]:
    """Distinct canonical regions named in `text`, in order of appearance. Abbreviations (SCR, NCR...) count
    only when `railway` is true, so a generic "NCR" elsewhere is not read as North Central Railway."""
    if not text:
        return []
    t = _collapse(text)
    masked = _EXCLUDE_RX.sub(lambda m: " " * len(m.group()), t)
    spans: list[tuple[int, int, str]] = []
    for e in _ENTRIES:
        src = masked if e.kind == "state" else t
        if e.rx:
            spans += [(m.start(), m.end(), e.label) for m in e.rx.finditer(src)]
        if e.code_rx and (railway or e.kind == "state"):
            spans += [(m.start(), m.end(), e.label) for m in e.code_rx.finditer(src)]
    # "South Eastern Railway" must not also count as "Eastern Railway"; "RRB Chandigarh" not as "Chandigarh"
    keep = [a for a in spans
            if not any(b is not a and b[0] <= a[0] and a[1] <= b[1] and (b[1] - b[0]) > (a[1] - a[0])
                       for b in spans)]
    out: list[str] = []
    for _, _, label in sorted(keep):
        if label not in out:
            out.append(label)
    return out


def region_from_url(*urls: str | None) -> str | None:
    """Zonal railway sites (scr.indianrailways.gov.in), RRB sites (rrbsecunderabad.gov.in), state domains."""
    for u in urls:
        host = (urlsplit(u).hostname or "").lower() if u else ""
        if not host:
            continue
        labels = host.split(".")
        if host.endswith("indianrailways.gov.in"):
            for lab in labels:
                if lab in _ZONE_HOST_CODES:
                    return _ZONE_LABELS[_ZONE_HOST_CODES[lab]]
        for lab in labels:
            if lab.startswith("rrb") and lab[3:] in _RRB_HOST:
                return _RRB_HOST[lab[3:]]
        if host.endswith(".in"):
            gov = host.endswith((".gov.in", ".nic.in"))
            for lab in labels[:-1]:
                if gov and lab in _STATE_HOST_CODES:
                    return _STATE_HOST_CODES[lab]
                if lab in _STATE_SLUGS:
                    return _STATE_SLUGS[lab]
                if lab.endswith("psc") and lab[:-3] in _STATE_SLUGS:
                    return _STATE_SLUGS[lab[:-3]]
    return None


def resolve_region_ex(llm_region: str | None, organization: str | None, designation: str | None,
                      excerpt: str | None, *, urls: tuple[str | None, ...] = (), title: str | None = None,
                      page_regions: list[str] | None = None) -> tuple[str | None, str | None]:
    """(region, how it was found): text | llm | url | all_india | page | None"""
    railway = is_railway_context(llm_region, organization, designation, excerpt, title, *urls)
    local = " | ".join(x for x in (llm_region, organization, designation, excerpt) if x)

    hits = find_regions(local, railway=railway)
    if 1 <= len(hits) <= MAX_REGIONS:
        return ", ".join(hits), "text"
    if llm_region and llm_region.strip() and not hits:
        return llm_region.strip(), "llm"               # a place we have no list for (district, city...)
    from_url = region_from_url(*urls)
    if from_url:
        return from_url, "url"
    if _ALL_INDIA_RX.search(local) or (organization and _CENTRAL_RX.search(organization)):
        return ALL_INDIA, "all_india"
    if page_regions and len(page_regions) == 1:
        return page_regions[0], "page"
    return None, None


def resolve_region(*args, **kwargs) -> str | None:
    return resolve_region_ex(*args, **kwargs)[0]
