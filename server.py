"""Free MCP server: open U.S. federal contract opportunities (SAM.gov) and weekly hiring statistics from employers' own
career sites. Hosted at https://jewellmine.com/mcp (Streamable HTTP, no sign-in, read-only). Python 3.9+, standard library only.

The data comes from two public files that are rebuilt automatically:
  SAM_OPEN_URL   the SAM.gov notices still open for responses (rebuilt daily from SAM.gov's public bulk file)
  JOBS_STATS     the weekly open-jobs statistics published at https://jewellmine.com/data (file path or URL)
Results are capped: 25 notices per call, without descriptions or contacts (each notice links to its SAM.gov page).

Run locally:  SAM_OPEN_URL=... JOBS_STATS=... python3 server.py 8000   then point an MCP client at http://127.0.0.1:8000/mcp
On Vercel the same file is the function (class `handler`)."""
import datetime as dt, gzip, json, math, os, re, time, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler

NAME, VERSION = "public-data", "1.9.0"
PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_NOTICES = 25
UA = "public-data-mcp/1.0 (+https://jewellmine.com/data)"
_CACHE = {}


def _load(name, src, ttl):
    """A data file, cached in memory for ttl seconds (a warm function serves many calls from one download)."""
    hit = _CACHE.get(name)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    if src.startswith("http"):
        raw = urllib.request.urlopen(urllib.request.Request(src, headers={"User-Agent": UA}), timeout=25).read()
    else:
        raw = open(src, "rb").read()
    data = json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
    _CACHE[name] = (time.time(), data)
    return data


def notices():
    return _load("sam", os.environ["SAM_OPEN_URL"], 3600)


def jobs_stats():
    here = os.path.dirname(os.path.abspath(__file__))
    return _load("jobs", os.environ.get("JOBS_STATS") or os.path.join(here, "..", "data", "stats", "jobs.json"), 6 * 3600)


# ---------------------------------------------------------------- federal contract opportunities

NAICS2 = {"11": "Agriculture, forestry, fishing and hunting", "21": "Mining, quarrying, and oil and gas extraction", "22": "Utilities",
          "23": "Construction", "31": "Manufacturing", "32": "Manufacturing", "33": "Manufacturing", "42": "Wholesale trade",
          "44": "Retail trade", "45": "Retail trade", "48": "Transportation and warehousing", "49": "Transportation and warehousing",
          "51": "Information", "52": "Finance and insurance", "53": "Real estate and rental and leasing",
          "54": "Professional, scientific, and technical services", "55": "Management of companies and enterprises",
          "56": "Administrative, support, and waste management services", "61": "Educational services",
          "62": "Health care and social assistance", "71": "Arts, entertainment, and recreation", "72": "Accommodation and food services",
          "81": "Other services", "92": "Public administration"}

FILTERS = {
    "keywords": {"type": "array", "items": {"type": "string"},
                 "description": "Words or phrases to find in the notice title (any of them, whole words, case-insensitive), e.g. [\"janitorial\", \"custodial\"]. End a word with * for 'starts with', e.g. roof*."},
    "naics_codes": {"type": "array", "items": {"type": "string"},
                    "description": "NAICS codes or prefixes, e.g. [\"561720\"] for janitorial services or [\"5415\"] for all computer systems design codes."},
    "states": {"type": "array", "items": {"type": "string"},
               "description": "Two-letter U.S. state codes for the place of performance, e.g. [\"VA\", \"MD\", \"DC\"]."},
    "include_office_state": {"type": "boolean", "default": False,
                             "description": "Many notices leave the place of performance blank. Set true to match those by the contracting office's state instead."},
    "set_asides": {"type": "array", "items": {"type": "string"},
                   "description": "Set-aside codes or words, e.g. [\"SBA\"] (total small business), [\"SDVOSBC\"], [\"8A\"], [\"HZC\"], [\"WOSB\"], or [\"none\"] for no set-aside."},
    "notice_types": {"type": "array", "items": {"type": "string"},
                     "description": "Notice types, e.g. [\"Solicitation\", \"Combined Synopsis/Solicitation\", \"Sources Sought\", \"Presolicitation\"]."},
    "posted_within_days": {"type": "integer", "minimum": 1, "description": "Only notices posted in the last N days."},
    "closes_within_days": {"type": "integer", "minimum": 0, "description": "Only notices whose response deadline is within the next N days."},
}


US = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI "
         "SC SD TN TX UT VT VA WA WV WI WY PR GU VI AS MP".split())


STATE_NAMES = dict(zip(                                             # full names an assistant may send instead of codes
    [w.replace("_", " ") for w in (
        "alabama alaska arizona arkansas california colorado connecticut delaware district_of_columbia florida georgia hawaii idaho "
        "illinois indiana iowa kansas kentucky louisiana maine maryland massachusetts michigan minnesota mississippi missouri montana "
        "nebraska nevada new_hampshire new_jersey new_mexico new_york north_carolina north_dakota ohio oklahoma oregon pennsylvania "
        "rhode_island south_carolina south_dakota tennessee texas utah vermont virginia washington west_virginia wisconsin wyoming "
        "puerto_rico guam").split()],
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT "
    "VT VA WA WV WI WY PR GU".split()))


def _check(a, allowed):
    """Reject bad input with a message the assistant can act on (instead of silently matching nothing)."""
    extra = sorted(set(a) - set(allowed))
    if extra:
        raise ValueError(f"Unknown argument(s): {', '.join(extra)}. Allowed: {', '.join(sorted(allowed))}.")
    for k in ("keywords", "naics_codes", "states", "set_asides", "notice_types"):
        v = a.get(k)
        if isinstance(v, str):
            a[k] = v = [x.strip() for x in v.split(",") if x.strip()]
        if v is not None and not (isinstance(v, list) and all(isinstance(x, str) for x in v)):
            raise ValueError(f"{k} must be a list of strings, e.g. [\"VA\", \"MD\"].")
    if a.get("states"):
        a["states"] = [STATE_NAMES.get(x.strip().lower(), x.strip().upper()) for x in a["states"]]
    bad = [x for x in a.get("states") or [] if x not in US]
    if bad:
        raise ValueError(f"Not a two-letter U.S. state or territory code: {', '.join(bad)}. Example: [\"VA\", \"TX\"].")
    bad = [x for x in a.get("naics_codes") or [] if not x.strip().isdigit() or not 2 <= len(x.strip()) <= 6]
    if bad:
        raise ValueError(f"NAICS codes are 2 to 6 digits (a prefix such as 5415 matches every code under it): {', '.join(bad)}.")
    for k, lo in (("posted_within_days", 1), ("closes_within_days", 0), ("limit", 1)):
        v = a.get(k)
        if v is None or v == "":
            continue
        try:
            iv = int(v)
        except (TypeError, ValueError):
            raise ValueError(f"{k} must be a whole number, got {v!r}.")
        if iv < lo:
            raise ValueError(f"{k} must be at least {lo}.")
        a[k] = iv
    if a.get("sort_by") not in (None, "", "newest", "closing_soonest"):
        raise ValueError("sort_by must be 'newest' or 'closing_soonest'.")
    return a


def _match(n, a, today):
    title = n["title"].lower()
    kws = [k.strip().lower() for k in a.get("keywords") or [] if k.strip()]
    pat = lambda k: r"(?<![a-z0-9])" + re.escape(k.rstrip("*")) + ("" if k.endswith("*") else r"(?![a-z0-9])")   # roof* = starts with
    if kws and not any(re.search(pat(k), title) for k in kws):
        return False
    naics = [c.strip() for c in a.get("naics_codes") or [] if c.strip()]
    if naics and not any(n["naicsCode"].startswith(c) for c in naics):
        return False
    states = {s.strip().upper() for s in a.get("states") or [] if s.strip()}
    if states:
        st = n["placeOfPerformanceState"] or (n["officeState"] if a.get("include_office_state") else "")
        if st.upper() not in states:
            return False
    asides = [s.strip().lower() for s in a.get("set_asides") or [] if s.strip()]
    if asides:
        code, text = n["setAsideCode"].lower(), n["setAside"].lower()
        none = not code or text.startswith("no set")
        if not any((s == "none" and none) or (not none and (s == code or s in text)) for s in asides):
            return False
    types = [t.strip().lower() for t in a.get("notice_types") or [] if t.strip()]
    if types and not any(t in n["type"].lower() for t in types):
        return False
    if a.get("posted_within_days"):
        if n["postedDate"][:10] < (today - dt.timedelta(days=int(a["posted_within_days"]))).isoformat():
            return False
    if a.get("closes_within_days") is not None and str(a.get("closes_within_days")) != "":
        if n["responseDeadline"][:10] > (today + dt.timedelta(days=int(a["closes_within_days"]))).isoformat():
            return False
    return n["responseDeadline"][:10] >= today.isoformat()


def _line(n):
    where = ", ".join(x for x in (n["placeOfPerformanceCity"], n["placeOfPerformanceState"]) if x) or f"office in {n['officeState'] or '?'}"
    return (f"- {n['title']} | {n['type']} | {(n['subTier'] or n['department']).title()} | NAICS {n['naicsCode'] or '-'} | "
            f"{'no set-aside' if not n['setAside'] or n['setAside'].lower().startswith('no set') else n['setAside']} | {where} | posted {n['postedDate'][:10]} | respond by {n['responseDeadline'][:10]} | {n['url']}")


def search_federal_opportunities(a):
    _check(a, list(FILTERS) + ["sort_by", "limit"])
    today = dt.date.today()
    hits = [n for n in notices() if _match(n, a, today)]
    order = a.get("sort_by") or "newest"
    hits.sort(key=(lambda n: n["responseDeadline"]) if order == "closing_soonest" else (lambda n: n["postedDate"]),
              reverse=order != "closing_soonest")
    k = max(1, min(int(a.get("limit") or 10), MAX_NOTICES))
    shown = hits[:k]
    text = (f"{len(hits)} open federal contract opportunities match (showing {len(shown)}, "
            f"{'soonest deadline' if order == 'closing_soonest' else 'newest'} first).\n" + "\n".join(_line(n) for n in shown)
            + f"\n\nResults are capped at {MAX_NOTICES} and leave out descriptions and contacts; those are on each notice's SAM.gov "
              f"page. Source: SAM.gov Contract Opportunities, refreshed daily.")
    keep = ("noticeId", "title", "solicitationNumber", "type", "department", "subTier", "office", "postedDate", "responseDeadline",
            "naicsCode", "setAside", "placeOfPerformanceCity", "placeOfPerformanceState", "officeState", "url")
    return text, {"total": len(hits), "returned": len(shown), "notices": [{k2: n[k2] for k2 in keep} for n in shown]}


def count_federal_opportunities(a):
    _check(a, FILTERS)
    today = dt.date.today()
    hits = [n for n in notices() if _match(n, a, today)]
    def top(key, m=10):
        c = {}
        for n in hits:
            v = key(n)
            if v:
                c[v] = c.get(v, 0) + 1
        return sorted(c.items(), key=lambda x: -x[1])[:m]
    out = {"total": len(hits),
           "byType": top(lambda n: n["type"]),
           "byPlaceOfPerformanceState": top(lambda n: n["placeOfPerformanceState"], 15),
           "withoutPlaceOfPerformance": sum(1 for n in hits if not n["placeOfPerformanceState"]),
           "byIndustry": top(lambda n: NAICS2.get(n["naicsCode"][:2], "Not given")),
           "bySetAside": top(lambda n: "No set-aside" if not n["setAside"] or n["setAside"].lower().startswith("no set") else n["setAside"]),
           "byAgency": top(lambda n: (n["subTier"] or n["department"]).title()),
           "closingWithin7Days": sum(1 for n in hits if n["responseDeadline"][:10] <= (today + dt.timedelta(days=7)).isoformat())}
    fmt = lambda pairs: "; ".join(f"{k}: {v:,}" for k, v in pairs) or "-"
    text = (f"{out['total']:,} open federal contract opportunities match. {out['closingWithin7Days']:,} close within 7 days.\n"
            f"By type: {fmt(out['byType'])}\nBy place of performance: {fmt(out['byPlaceOfPerformanceState'])} "
            f"({out['withoutPlaceOfPerformance']:,} name no place)\nBy industry: {fmt(out['byIndustry'])}\n"
            f"By set-aside: {fmt(out['bySetAside'])}\nBy agency: {fmt(out['byAgency'])}\n\n"
            f"search_federal_opportunities lists the matching notices with the same filters.")
    return text, out


# ---------------------------------------------------------------- federal grants (Grants.gov)

APPLICANTS = {"nonprofits": {"12", "13"}, "small_businesses": {"23"}, "for_profit": {"22", "23"}, "individuals": {"21"},
              "tribes": {"07", "11"}, "local_governments": {"01", "02", "04"}, "states": {"00"}, "school_districts": {"05"},
              "universities": {"06", "20"}, "housing_authorities": {"08"}}
GRANT_FILTERS = {
    "keywords": {"type": "array", "items": {"type": "string"},
                 "description": "Words to find in the grant title or summary (any of them, whole words, case-insensitive), e.g. [\"broadband\"]. End a word with * for 'starts with'."},
    "applicant_type": {"type": "string", "enum": sorted(APPLICANTS),
                       "description": "Only grants this kind of applicant can apply for. Grants open to any type of entity count for every kind."},
    "category": {"type": "string", "description": "Grants.gov funding category, e.g. Health, Education, Environment, Science and Technology and other Research and Development."},
    "agency": {"type": "string", "description": "Part of the agency name, e.g. National Science Foundation, NIH, Department of Energy."},
    "status": {"type": "string", "enum": ["open", "forecast", "both"], "default": "open",
               "description": "open: accepting applications now. forecast: announced but not yet open."},
    "closing_within_days": {"type": "integer", "minimum": 1, "maximum": 365, "description": "Only open grants due within this many days."},
    "min_award": {"type": "number", "description": "Only grants whose largest single award is at least this many dollars."},
}


def grants_data():
    here = os.path.dirname(os.path.abspath(__file__))
    return _load("grants", os.environ.get("GRANTS_DATA") or os.path.join(here, "..", "data", "stats", "grants.json"), 6 * 3600)


def _grant_match(g, a, today):
    st = a.get("status") or "open"
    if st == "open" and g["status"] != "posted" or st == "forecast" and g["status"] != "forecasted":
        return False
    if a.get("applicant_type"):
        if a["applicant_type"] not in APPLICANTS:
            raise ValueError(f"applicant_type must be one of: {', '.join(sorted(APPLICANTS))}.")
        if not (set(g["eligibility"]) & (APPLICANTS[a["applicant_type"]] | {"99"})):
            return False
    if a.get("category") and not any(a["category"].strip().lower() in c.lower() for c in g["categories"]):
        return False
    if a.get("agency"):
        q = a["agency"].strip().lower()
        if q not in g["agency"].lower() and not (q == "nih" and "national institutes of health" in g["agency"].lower()):
            return False
    if a.get("closing_within_days"):
        if g["status"] != "posted" or not g["close"] or g["close"] > (today + dt.timedelta(days=int(a["closing_within_days"]))).isoformat():
            return False
    if a.get("min_award") and not (g.get("ceiling") or 0) >= float(a["min_award"]):
        return False
    if a.get("keywords"):
        text = f"{g['title']} {g.get('summary') or ''}"
        pats = [r"\b" + re.escape(k.strip().rstrip("*")) + ("" if k.strip().endswith("*") else r"\b") for k in a["keywords"] if k.strip()]
        if pats and not any(re.search(p, text, re.I) for p in pats):
            return False
    return True


def _money(x):
    return "" if not x else f"${x / 1e6:,.1f} million" if x >= 1e6 else f"${x:,.0f}"


def search_federal_grants(a):
    _check(a, list(GRANT_FILTERS) + ["limit"])
    d = grants_data()
    today = dt.date.today()
    hits = [g for g in d["grants"] if _grant_match(g, a, today)]
    hits.sort(key=lambda g: (g["status"] != "posted", g["close"] or g.get("estPost") or "9999"))
    k = max(1, min(int(a.get("limit") or 10), MAX_NOTICES))
    def line(g):
        aw = " to ".join(x for x in (_money(g.get("floor")), _money(g.get("ceiling"))) if x) or "award not given"
        when = f"due {g['close']}" if g["status"] == "posted" and g["close"] else f"expected {g.get('estPost') or '?'}" if g["status"] == "forecasted" else "no due date"
        return f"- {g['title']} | {g['number']} | {g['agency']} | {aw} | {when} | {g['page']}"
    text = (f"{len(hits)} federal grants match (showing {min(k, len(hits))}, soonest due first; data as of {d['asOf']}).\n"
            + "\n".join(line(g) for g in hits[:k])
            + "\n\nEach link has the eligibility, funding and the Grants.gov notice. Source: Grants.gov, refreshed daily.")
    keep = ("number", "title", "agency", "status", "open", "close", "estPost", "ceiling", "floor", "estimatedFunding", "expectedAwards",
            "categories", "page", "grantsGov")
    return text, {"total": len(hits), "returned": min(k, len(hits)), "asOf": d["asOf"], "grants": [{x: g.get(x) for x in keep} for g in hits[:k]]}


# ---------------------------------------------------------------- hiring statistics

def _cats():
    return sorted(jobs_stats()["categories"])


def who_is_hiring(a):
    js = jobs_stats()
    cat = (a.get("category") or "").strip()
    match = next((c for c in js["categories"] if c.lower() == cat.lower()), None)
    if not match:
        raise ValueError(f"Unknown category '{cat}'. Use one of: {', '.join(_cats())}.")
    v = js["categories"][match]
    emp = "\n".join(f"- {x['company']}: {x['open']:,} open, {x['new30']:,} posted in 30 days" for x in v["companies"][:20])
    rising = "\n".join(f"- {x['company']}: {x['new30']:,} posted in 30 days ({x['open']:,} open)" for x in v["risingCompanies"][:10])
    states = "; ".join(f"{s}: {k:,}" for s, k in v["states"][:10])
    levels = "; ".join(f"{l}: {k:,}" for l, k in v["seniority"])
    text = (f"{match} jobs on employers' own career sites, week of {js['asOf']}: {v['open']:,} open, {v['new7']:,} posted in the last "
            f"7 days, {v['new30']:,} in the last 30; {v['remotePct']}% remote. Staffing agencies are left out of the employer lists.\n\n"
            f"Employers with the most open {match} jobs:\n{emp}\n\nHiring fastest (posted in the last 30 days):\n{rising}\n\n"
            f"Top U.S. states: {states}\nBy level (titles that name one): {levels}\n\n"
            f"These are weekly totals for the whole category. Source page: https://jewellmine.com/data")
    return text, {"category": match, "asOf": js["asOf"], **{k: v[k] for k in ("open", "new7", "new30", "remotePct", "companies",
                                                                               "risingCompanies", "states", "seniority")}}


REMOTE_API = os.environ.get("REMOTE_JOBS_API", "https://jewellmine.com/remote-jobs/api")
REMOTE_TYPES = ['accounting', 'administrative', 'ai-machine-learning', 'communications', 'consulting', 'customer-service', 'customer-success', 'cybersecurity', 'data', 'design', 'devops-cloud', 'engineering-other', 'executive', 'finance', 'healthcare', 'human-resources', 'insurance', 'it-support', 'legal', 'marketing', 'medical-coding', 'mental-health', 'nonprofit-fundraising', 'nursing', 'operations', 'product-management', 'project-management', 'quality-assurance', 'recruiting', 'research', 'sales', 'software', 'teaching', 'training', 'writing-editing']


def search_remote_jobs(a):
    q = {}
    if a.get("query"):
        q["q"] = str(a["query"])[:80]
    st = str(a.get("state") or "").strip().upper()
    if st:
        if not re.fullmatch(r"[A-Z]{2}", st):
            raise ValueError("state must be a two-letter US state code, for example TN.")
        q["state"] = st
    co = str(a.get("country") or "").strip().upper()
    if co and co not in ("US", "USA"):
        if not re.fullmatch(r"[A-Z]{2}|ALL", co):
            raise ValueError("country must be a two-letter country code, for example DE, or ALL for every country.")
        if st:
            raise ValueError("Give a US state or another country, not both.")
        q["country"] = co
    ty = str(a.get("type") or "").strip().lower()
    if ty:
        if ty not in REMOTE_TYPES:
            raise ValueError(f"Unknown type '{ty}'. Use one of: {', '.join(REMOTE_TYPES)}.")
        q["type"] = ty
    for k, name in (("pay", "min_pay"), ("days", "posted_within_days"), ("exp", "my_years_of_experience"), ("page", "page")):
        v = a.get(name)
        if v not in (None, ""):
            if not isinstance(v, (int, float)) or v < 0:
                raise ValueError(f"{name} must be a positive number.")
            q[k] = int(v)
    url = REMOTE_API + ("?" + urllib.parse.urlencode(q) if q else "")
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20) as r:
        d = json.loads(r.read())
    lines = [f"- {j['title']} at {j['company']}. {j['where']}. {j['pay'] or 'Pay not stated'}. Posted {j['posted']}. {j['link']}" for j in d["jobs"]]
    text = (f"{d['total']:,} remote jobs {'open to people in ' + co if co not in ('', 'US', 'USA', 'ALL') else 'in any country' if co == 'ALL' else 'in the US'} match (employers' own career pages, last checked {d['checked']}). Hybrid jobs, field work, staffing agencies and paid-survey ads are left out.\n\n"
            + ("\n".join(lines) or "No matches. Try fewer words or remove the pay filter: many employers do not state pay.") + f"\n\nSee all, and turn on free alerts: {d['page']}")
    return text, d


def employers_data():
    here = os.path.dirname(os.path.abspath(__file__))
    return _load("employers", os.environ.get("EMPLOYERS_DATA") or os.path.join(here, "..", "data", "stats", "employers.json"), 6 * 3600)


def _norm(x):
    return re.sub(r"[^a-z0-9]+", " ", x.lower()).strip()


def employer_hiring(a):
    _check(a, ["company"])
    q = _norm(a.get("company") or "")
    if len(q) < 2:
        raise ValueError("Give a company name, e.g. Boeing or CVS Health.")
    d = employers_data()
    names = list(d["employers"])
    exact = [n for n in names if _norm(n) == q]
    word = lambda small, big: re.search(r"(^| )" + re.escape(small) + r"( |$)", big) is not None
    hits = exact or sorted((n for n in names if word(q, _norm(n)) or len(_norm(n)) >= 4 and word(_norm(n), q)),
                           key=lambda n: -d["employers"][n]["open"])
    if not hits:
        return (f"No page for '{a['company']}': this covers the {len(names):,} employers with at least 75 open jobs on the careers sites "
                f"the index reads (week of {d['asOf']}). The company may post fewer jobs, use another careers system, or only use job boards.",
                {"found": False, "asOf": d["asOf"]})
    n = hits[0]
    v = d["employers"][n]
    cats = "; ".join(f"{c}: {k:,}" for c, k in v["categories"][:8]) or "-"
    sts = "; ".join(f"{s}: {k:,}" for s, k in v["states"][:10]) or "none in the US"
    pay = v.get("payUSDYear")
    pay_t = f"\nPublished pay (yearly, USD): median ${pay['median']:,.0f}, middle half ${pay['p25']:,.0f} to ${pay['p75']:,.0f}." if pay and pay.get("median") else ""
    others = f"\nOther matches: {', '.join(hits[1:6])}." if len(hits) > 1 else ""
    text = (f"{n}, week of {d['asOf']}: {v['open']:,} open jobs on its careers site, {v['new30']:,} posted in the last 30 days and "
            f"{v['new7']:,} in the last 7; {v['remotePct']}% remote.\nBy field: {cats}\nBy US state: {sts}\n"
            f"Recent titles: {'; '.join(v['recentTitles'][:10]) or '-'}{pay_t}\nApply: {v.get('careersUrl') or 'see the company careers site'}\n"
            f"Page: {v['page']}{others}")
    return text, {"found": True, "asOf": d["asOf"], "company": n, **{k: v.get(k) for k in ("open", "new7", "new30", "remotePct", "categories",
                                                                                            "states", "recentTitles", "payUSDYear", "careersUrl", "page")}}


def job_market_overview(a):
    js = jobs_stats()
    cats = sorted(js["categories"].items(), key=lambda kv: -kv[1]["open"])
    rows = "\n".join(f"- {c}: {v['open']:,} open, {v['new7']:,} posted in 7 days, {v['remotePct']}% remote" for c, v in cats)
    top = "\n".join(f"- {x['company']}: {x['new30']:,} posted in 30 days ({x['open']:,} open)" for x in js["topCompaniesNew30"][:15])
    text = (f"Open jobs on employers' own career sites ({js['systems']} hiring systems), week of {js['asOf']}: {js['open']:,} open at "
            f"{js['companies']:,} employers; {js['new7']:,} posted in the last 7 days and {js['new30']:,} in the last 30; "
            f"{js['remotePct']}% remote; {js['agencyPct']}% from staffing agencies. US {js['countries']['us']:,}, UK "
            f"{js['countries']['uk']:,}, Canada {js['countries']['ca']:,}.\n\nBy category (a job can be in more than one):\n{rows}\n\n"
            f"Employers that posted the most in the last 30 days:\n{top}\n\nwho_is_hiring gives one category's employers and states. "
            f"Source page: https://jewellmine.com/data/open-jobs-index")
    return text, {"asOf": js["asOf"], "open": js["open"], "companies": js["companies"], "new7": js["new7"], "new30": js["new30"],
                  "remotePct": js["remotePct"], "categories": {c: {k: v[k] for k in ("open", "new7", "new30", "remotePct")} for c, v in cats},
                  "topCompaniesNew30": js["topCompaniesNew30"][:15]}


_MD = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def frost_dates(a):
    """Frost dates and hardiness zone for a US ZIP code (nearest NOAA station, 1991-2020 normals; 2023 USDA zone map)."""
    z = str(a.get("zip") or "").strip()
    if not re.fullmatch(r"\d{5}", z):
        raise ValueError("zip must be a 5-digit US ZIP code")
    data = _load("zip" + z[:3], f"https://jewellmine.com/garden/zip/{z[:3]}.json", 86400)
    v = data.get(z)
    if not v:
        return (f"No frost data for ZIP {z}: it may be frost-free (Hawaii, south Florida), outside the 49 states covered, or have no NOAA station within about 40 miles.",
                {"found": False, "zip": z})
    f = lambda md: f"{_MD[int(md[:2]) - 1]} {int(md[3:])}"
    page = f"https://jewellmine.com/garden/planting-calendar?zip={z}"
    text = (f"ZIP {z}: last spring frost around {f(v[0])} (1 year in 10 after {f(v[1])}); first fall frost around {f(v[2])} (1 year in 10 before {f(v[3])}). "
            + (f"USDA hardiness zone {v[7]} (coldest winter nights average {v[8]} F). " if v[7] else "")
            + f"Nearest NOAA station: {v[4]}, about {v[9]} miles away (1991-2020 normals). Planting calendar for 26 vegetables: {page}")
    return text, {"found": True, "zip": z, "lastSpringFrost50": v[0], "lastSpringFrost10": v[1], "firstFallFrost50": v[2], "firstFallFrost10": v[3],
                  "hardinessZone": v[7] or None, "zoneTempRangeF": v[8] or None, "station": v[4], "stationMiles": v[9],
                  "stationPage": f"https://jewellmine.com/garden/{v[5]}/frost/{v[6]}", "plantingCalendar": page}


FISH_STATES = ["Alberta", "California", "Connecticut", "Georgia", "Idaho", "Kentucky", "Manitoba", "Maryland", "Massachusetts", "Michigan", "Montana", "New Hampshire", "New York", "North Dakota",
               "Nova Scotia", "Ontario", "Oregon", "Pennsylvania", "Texas", "Utah", "Virginia", "Washington", "Wisconsin"]
_ABBR = {"AB": "Alberta", "CA": "California", "CT": "Connecticut", "GA": "Georgia", "ID": "Idaho", "KY": "Kentucky", "MB": "Manitoba", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MT": "Montana",
         "NH": "New Hampshire", "NY": "New York", "ND": "North Dakota", "NS": "Nova Scotia", "ON": "Ontario", "OR": "Oregon", "PA": "Pennsylvania", "TX": "Texas", "UT": "Utah", "VA": "Virginia", "WA": "Washington", "WI": "Wisconsin"}


def fish_stocking(a):
    """Hatchery fish stocking by state, water or county, from state wildlife agencies' records (rebuilt daily)."""
    st = str(a.get("state") or "").strip()
    st = _ABBR.get(st.upper(), st.title())
    if st not in FISH_STATES:
        raise ValueError("state must be one of: " + ", ".join(FISH_STATES))
    d = _load("fish" + st, f"https://jewellmine.com/fishing/{st.lower().replace(' ', '-')}/stocking.json", 3600)
    norm = lambda x: re.sub(r"[^a-z0-9 ]", "", (x or "").lower())
    ws = d["waters"]
    water, county = norm(a.get("water")), norm(a.get("county")).replace(" county", "")
    if water:
        ws = [w for w in ws if water in norm(w["name"])]
    if county:
        ws = [w for w in ws if county == norm(w["area"]) or county in norm(w["town"])]
    last = lambda w: w["stocked"][0][0] if w["stocked"] else ""
    ws = sorted(ws, key=last, reverse=True)[:int(a.get("limit") or 15)]
    if not ws:
        return f"No stocked water in {st} matches. Browse {d['page']}", {"state": st, "waters": []}
    def line(w):
        s_ = "; ".join(f"{r[0]} {r[1]}" + (f" ({r[2]:,})" if r[2] else "") for r in w["stocked"][:4]) or "no dated stocking"
        nx = "; ".join(f"{r[0]} {r[1]}" for r in w["scheduled"][:3])
        return f"- {w['name']} ({', '.join(x for x in (w['town'], w['area']) if x)}): {s_}" + (f". Scheduled: {nx}" if nx else "") + f". {w['url']}"
    text = (f"{st} stocking from {d['source']} (as of {d['asOf']}), newest first:\n" + "\n".join(line(w) for w in ws)
            + f"\nAll {st} waters: {d['page']}")
    return text, {"state": st, "asOf": d["asOf"], "source": d["source"], "waters": ws}


TIDE_STATES = {"AL": "Alabama", "AK": "Alaska", "CA": "California", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia",
               "HI": "Hawaii", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MS": "Mississippi", "NH": "New Hampshire", "NJ": "New Jersey",
               "NY": "New York", "NC": "North Carolina", "OR": "Oregon", "PA": "Pennsylvania", "PR": "Puerto Rico", "RI": "Rhode Island", "SC": "South Carolina",
               "TX": "Texas", "VA": "Virginia", "VI": "U.S. Virgin Islands", "WA": "Washington"}


# Sun and moon positions for solunar times: low-precision formulas from SunCalc (BSD-2, Vladimir Agafonkin), as in jewellmine hub/solunar.py
_SRAD = math.pi / 180
_SE = _SRAD * 23.4397
_SJ2000 = dt.datetime(2000, 1, 1, 12, tzinfo=dt.timezone.utc).timestamp()


def _days(ts):
    return (ts - _SJ2000) / 86400.0


def _ra(l, b):
    return math.atan2(math.sin(l) * math.cos(_SE) - math.tan(b) * math.sin(_SE), math.cos(l))


def _dec(l, b):
    return math.asin(math.sin(b) * math.cos(_SE) + math.cos(b) * math.sin(_SE) * math.sin(l))


def _sun(d):
    m = _SRAD * (357.5291 + 0.98560028 * d)
    c = _SRAD * (1.9148 * math.sin(m) + 0.02 * math.sin(2 * m) + 0.0003 * math.sin(3 * m))
    l = m + c + _SRAD * 102.9372 + math.pi
    return _ra(l, 0), _dec(l, 0)


def _moon(d):
    L = _SRAD * (218.316 + 13.176396 * d)
    M = _SRAD * (134.963 + 13.064993 * d)
    F = _SRAD * (93.272 + 13.229350 * d)
    l = L + _SRAD * 6.289 * math.sin(M)
    b = _SRAD * 5.128 * math.sin(F)
    return _ra(l, b), _dec(l, b), 385001 - 20905 * math.cos(M)


def _alt(ra, dec, d, lat, lon):
    H = _SRAD * (280.16 + 360.9856235 * d) + _SRAD * lon - ra
    phi = _SRAD * lat
    return math.asin(math.sin(phi) * math.sin(dec) + math.cos(phi) * math.cos(dec) * math.cos(H))


def _sun_alt(ts, lat, lon):
    d = _days(ts); ra, dec = _sun(d); return _alt(ra, dec, d, lat, lon)


def _moon_alt(ts, lat, lon):
    d = _days(ts); ra, dec, _ = _moon(d); return _alt(ra, dec, d, lat, lon)


def _moon_phase(ts):
    """(phase 0..1 where 0 new, 0.5 full; illuminated fraction 0..1)"""
    d = _days(ts)
    sra, sdec = _sun(d)
    mra, mdec, mdist = _moon(d)
    sdist = 149598000
    phi = math.acos(max(-1, min(1, math.sin(sdec) * math.sin(mdec) + math.cos(sdec) * math.cos(mdec) * math.cos(sra - mra))))
    inc = math.atan2(sdist * math.sin(phi), mdist - sdist * math.cos(phi))
    ang = math.atan2(math.cos(sdec) * math.sin(sra - mra), math.sin(sdec) * math.cos(mdec) - math.cos(sdec) * math.sin(mdec) * math.cos(sra - mra))
    return 0.5 + 0.5 * inc * (-1 if ang < 0 else 1) / math.pi, (1 + math.cos(inc)) / 2


def _phase_name(p, f):
    """Name from phase p (0 new, 0.5 full) and lit fraction f; quarters only within ~6% of half lit."""
    if f < 0.03:
        return "New moon"
    if f > 0.97:
        return "Full moon"
    waxing = p < 0.5
    if abs(f - 0.5) < 0.06:
        return "First quarter" if waxing else "Last quarter"
    return ("Waxing " if waxing else "Waning ") + ("crescent" if f < 0.5 else "gibbous")


def _solunar_day(lat, lon, date, off):
    t0 = dt.datetime(date.year, date.month, date.day, tzinfo=dt.timezone.utc).timestamp() - off * 3600
    step = 300
    sa = [_sun_alt(t0 + i * step, lat, lon) for i in range(289)]
    ma = [_moon_alt(t0 + i * step, lat, lon) for i in range(289)]

    def cross(a, h0):
        up = dn = None
        for i in range(288):
            x, y = a[i] - h0, a[i + 1] - h0
            if x < 0 <= y and up is None:
                up = (i + (-x) / (y - x)) * 5
            elif x >= 0 > y and dn is None:
                dn = (i + x / (x - y)) * 5
        return up, dn

    sr, ss = cross(sa, -0.833 * _SRAD)
    mr, ms = cross(ma, 0.133 * _SRAD)
    hi = max(range(1, 288), key=lambda i: ma[i])
    lo = min(range(1, 288), key=lambda i: ma[i])
    major = sorted(i * 5 for i in (hi, lo) if ma[i - 1] <= ma[i] >= ma[i + 1] or ma[i - 1] >= ma[i] <= ma[i + 1])
    p, f = _moon_phase(t0 + 43200)
    return {"sunrise": sr, "sunset": ss, "moonrise": mr, "moonset": ms, "major": major, "minor": sorted(x for x in (mr, ms) if x is not None),
            "phase": _phase_name(p, f), "illum": f, "p": p}



def tide_times(a):
    """High and low tide predictions (NOAA CO-OPS) for stations matching a place name in a coastal state, next 1 to 7 days."""
    st = str(a.get("state") or "").strip()
    st = TIDE_STATES.get(st.upper(), next((v for v in TIDE_STATES.values() if v.lower() == st.lower()), ""))
    if not st:
        raise ValueError("state must be a US coastal state or territory: " + ", ".join(sorted(TIDE_STATES.values())))
    d = _load("tide" + st, f"https://jewellmine.com/tides/{re.sub(r'[^a-z0-9]+', '-', st.lower()).strip('-')}/tides.json", 3600)
    norm = lambda x: re.sub(r"[^a-z0-9 ]", " ", (x or "").lower()).split()
    q = norm(a.get("place"))
    ss = d["stations"]
    if q:
        ss = [s for s in ss if all(any(w.startswith(t) for w in norm(s["name"])) for t in q)]
    days = max(1, min(7, int(a.get("days") or 2)))
    ss = ss[:int(a.get("limit") or 5)]
    if not ss:
        return f"No {st} tide station matches '{a.get('place')}'. Browse {d['page']}", {"state": st, "stations": []}
    def t12(s):
        h = int(s[11:13]); return f"{(h % 12) or 12}:{s[14:16]} {'AM' if h < 12 else 'PM'}"
    out, data = [], []
    for s in ss:
        dates = sorted({x[0][:10] for x in s["hl"]})[:days]
        lines = []
        for dd in dates:
            ev = [x for x in s["hl"] if x[0][:10] == dd]
            lines.append(f"  {dd}: " + ", ".join(f"{'high' if x[2] == 'H' else 'low'} {t12(x[0])} ({0.0 if abs(x[1]) < 0.05 else x[1]:.1f} ft)" for x in ev))
        sol = ""
        if a.get("fishing_times") and "tz" in s:
            def _hm(m):
                m = int(round(m)) % 1440; return f"{((m // 60) % 12) or 12}:{m % 60:02d} {'AM' if m < 720 else 'PM'}"
            sl = []
            for dd in dates:
                dd_ = dt.date.fromisoformat(dd)
                m2 = dt.date(dd_.year, 3, 8); m2 += dt.timedelta(days=(6 - m2.weekday()) % 7)
                n1 = dt.date(dd_.year, 11, 1); n1 += dt.timedelta(days=(6 - n1.weekday()) % 7)
                r = _solunar_day(s["lat"], s["lng"], dd_, s["tz"] + (1 if s.get("dst") and m2 <= dd_ < n1 else 0))
                sl.append(f"  {dd} solunar: major " + (", ".join(f"{_hm(m - 60)}-{_hm(m + 60)}" for m in r["major"]) or "none") + "; minor "
                          + (", ".join(f"{_hm(m - 30)}-{_hm(m + 30)}" for m in r["minor"]) or "none")
                          + (f"; sunrise {_hm(r['sunrise'])}" if r["sunrise"] is not None else "") + (f", sunset {_hm(r['sunset'])}" if r["sunset"] is not None else "")
                          + f"; {r['phase'].lower()} ({r['illum'] * 100:.0f}% lit)")
            sol = "\n" + "\n".join(sl)
        out.append(f"- {s['name']} (NOAA {s['id']}):\n" + "\n".join(lines) + sol + f"\n  30-day table: {s['url']}")
        data.append({"name": s["name"], "id": s["id"], "url": s["url"], "tides": [x for x in s["hl"] if x[0][:10] in dates]})
    text = f"{st} tide predictions ({d['units']}; from {d['source']}, as of {d['asOf']}):\n" + "\n".join(out) + "\nPredictions only: wind and storms change real water levels. Not for navigation."
    return text, {"state": st, "asOf": d["asOf"], "stations": data}


US_STATES = {"AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
             "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
             "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska",
             "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio",
             "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "PR": "Puerto Rico", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee",
             "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming"}


def river_level(a):
    """Live river level, flow and flood category for NOAA river gauges matching a name in a state, with flood stages and record crest."""
    st = str(a.get("state") or "").strip()
    st = US_STATES.get(st.upper(), next((v for v in US_STATES.values() if v.lower() == st.lower()), ""))
    if not st:
        raise ValueError("state must be a US state name or two-letter code")
    d = _load("river" + st, f"https://jewellmine.com/rivers/{re.sub(r'[^a-z0-9]+', '-', st.lower()).strip('-')}/gauges.json", 3600)
    norm = lambda x: re.sub(r"[^a-z0-9 ]", " ", (x or "").lower()).split()
    q = norm(a.get("river")) + norm(a.get("place"))
    gs = [g for g in d["gauges"] if all(any(w.startswith(t) for w in norm(g["name"] + " " + g["county"])) for t in q)] if q else d["gauges"]
    gs = gs[:int(a.get("limit") or 3)]
    if not gs:
        return f"No {st} river gauge matches. Browse {d['page']}", {"state": st, "gauges": []}
    cats = [("major", "major flooding"), ("moderate", "moderate flooding"), ("minor", "minor flooding"), ("action", "near flood stage (action stage)")]
    out, data = [], []
    for g in gs:
        cur = None
        try:
            j = json.loads(urllib.request.urlopen(urllib.request.Request(f"https://api.water.noaa.gov/nwps/v1/gauges/{g['lid']}/stageflow", headers={"User-Agent": UA}), timeout=12).read())
            ob = [p for p in (j.get("observed") or {}).get("data", []) if p.get("primary", -999) > -900]
            fc = [p for p in (j.get("forecast") or {}).get("data", []) if p.get("primary", -999) > -900]
            if ob:
                cur = {"stage": ob[-1]["primary"], "time": ob[-1]["validTime"].replace("T", " ")[:16], "flow": ob[-1].get("secondary"), "flowUnits": (j.get("observed") or {}).get("secondaryUnits", "")}
                fc = [p for p in fc if p["validTime"] > ob[-1]["validTime"]]
                if fc:
                    mx = max(fc, key=lambda p: p["primary"])
                    cur["forecastPeak"] = {"stage": mx["primary"], "time": mx["validTime"].replace("T", " ")[:16]}
        except Exception:
            pass
        cat = lambda v: next((lbl for k, lbl in cats if k in g["stages"] and v >= g["stages"][k]), "below flood stage")
        line = f"- {g['name']}" + (f" ({g['county']} County)" if g["county"] else "") + ": "
        if cur:
            fl = cur.get("flow")
            line += f"{cur['stage']:.2f} ft at {cur['time']} UTC, {cat(cur['stage'])}" + (f", flow {fl * 1000:,.0f} cfs" if fl and fl > 0 and cur['flowUnits'] == 'kcfs' else "")
            if cur.get("forecastPeak"):
                line += f"; NWS forecast peak {cur['forecastPeak']['stage']:.1f} ft at {cur['forecastPeak']['time']} UTC ({cat(cur['forecastPeak']['stage'])})"
        else:
            line += "no live reading right now"
        if "minor" in g["stages"]:
            line += f". Flood stage {g['stages']['minor']} ft"
        if g.get("record"):
            line += f"; record crest {g['record'][0]} ft on {g['record'][1]}"
        out.append(line + f". {g['url']}")
        data.append(dict(g, current=cur))
    text = f"{st} river levels (NOAA National Water Prediction Service, live):\n" + "\n".join(out) + "\nFor warnings follow the National Weather Service and local officials."
    return text, {"state": st, "gauges": data}


def buoy_conditions(a):
    """Latest NOAA buoy reading (live from NDBC) with the month's 2-year averages, for buoys matching a name in a state."""
    st = str(a.get("state") or "").strip()
    st = US_STATES.get(st.upper(), next((v for v in list(US_STATES.values()) + ["U.S. Virgin Islands", "Offshore and international"] if v.lower() == st.lower()), ""))
    if not st:
        raise ValueError("state must be a US state name or code, or 'Offshore and international'")
    d = _load("buoy" + st, f"https://jewellmine.com/buoys/{re.sub(r'[^a-z0-9]+', '-', st.lower()).strip('-')}/buoys.json", 3600)
    norm = lambda x: re.sub(r"[^a-z0-9 ]", " ", (x or "").lower()).split()
    q = norm(a.get("place"))
    bs = [b for b in d["buoys"] if all(any(w.startswith(t) for w in norm(b["name"] + " " + b["id"] + " " + b["near"])) for t in q)] if q else d["buoys"]
    bs = bs[:int(a.get("limit") or 3)]
    if not bs:
        return f"No {st} buoy matches. Browse {d['page']}", {"state": st, "buoys": []}
    mon = time.strftime("%m")
    out, data = [], []
    for b in bs:
        cur = {}
        try:
            lines = urllib.request.urlopen(urllib.request.Request(f"https://www.ndbc.noaa.gov/data/realtime2/{b['id']}.txt", headers={"User-Agent": UA}), timeout=10).read().decode().splitlines()
            head = lines[0].lstrip("#").split()
            row = dict(zip(head, lines[2].split()))
            cur["time"] = f"{row['YY']}-{row['MM']}-{row['DD']} {row['hh']}:{row['mm']} UTC"
            for k, key, conv in (("waterF", "WTMP", lambda c: round(c * 9 / 5 + 32)), ("waveFt", "WVHT", lambda m: round(m * 3.28084, 1)),
                                 ("windMph", "WSPD", lambda v: round(v * 2.23694)), ("airF", "ATMP", lambda c: round(c * 9 / 5 + 32))):
                if row.get(key, "MM") != "MM":
                    cur[k] = conv(float(row[key]))
        except Exception:
            pass
        avg = b["months"].get(mon, {})
        parts = [f"water {cur['waterF']}F" if "waterF" in cur else "", f"waves {cur['waveFt']} ft" if "waveFt" in cur else "",
                 f"wind {cur['windMph']} mph" if "windMph" in cur else "", f"air {cur['airF']}F" if "airF" in cur else ""]
        line = f"- Buoy {b['id']} {b['name']} (near {b['near']}): " + (", ".join(p for p in parts if p) + f" at {cur['time']}" if cur.get("time") else "no live reading right now")
        if "wtmp" in avg:
            line += f"; this month's average water {round(avg['wtmp'] * 9 / 5 + 32)}F"
        out.append(line + f". {b['url']}")
        data.append({"id": b["id"], "name": b["name"], "url": b["url"], "latest": cur, "monthAverage": avg})
    return f"{st} buoys (NOAA National Data Buoy Center):\n" + "\n".join(out) + "\nNot for navigation.", {"state": st, "buoys": data}


def tools():
    ro = lambda title: {"title": title, "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
    search_props = dict(FILTERS, sort_by={"type": "string", "enum": ["newest", "closing_soonest"], "default": "newest",
                                           "description": "newest posted first, or soonest response deadline first."},
                        limit={"type": "integer", "minimum": 1, "maximum": MAX_NOTICES, "default": 10,
                               "description": f"How many notices to return (at most {MAX_NOTICES})."})
    try:
        cat_enum = {"enum": _cats()}
    except Exception:
        cat_enum = {}
    return [
        {"name": "search_federal_opportunities", "title": "Search open federal contract opportunities",
         "description": ("Open U.S. federal contract opportunities from SAM.gov (solicitations, RFQs, sources sought, presolicitations) "
                         "that are still accepting responses, refreshed daily. Filter by title keywords, NAICS code, place-of-performance "
                         f"state, set-aside, notice type, posted date and deadline. Returns up to {MAX_NOTICES} notices with title, agency, "
                         "NAICS, set-aside, place, posted date, response deadline and SAM.gov link."),
         "inputSchema": {"type": "object", "properties": search_props}, "annotations": ro("Search open federal contract opportunities")},
        {"name": "count_federal_opportunities", "title": "Count open federal contract opportunities",
         "description": ("How many open SAM.gov contract opportunities match the filters, broken down by notice type, state, industry, "
                         "set-aside and agency, plus how many close within 7 days. Use it to size a market before listing notices."),
         "inputSchema": {"type": "object", "properties": FILTERS}, "annotations": ro("Count open federal contract opportunities")},
        {"name": "search_federal_grants", "title": "Search open federal grants",
         "description": ("Open and forecast U.S. federal grants from Grants.gov, refreshed daily. Filter by who can apply (nonprofits, small "
                         "businesses, individuals, tribes, local governments and more), funding category, agency, keywords, due date and award "
                         f"size. Returns up to {MAX_NOTICES} grants with number, agency, award range, due date and a page with eligibility and funding."),
         "inputSchema": {"type": "object", "properties": dict(GRANT_FILTERS, limit={"type": "integer", "minimum": 1, "maximum": MAX_NOTICES, "default": 10})},
         "annotations": ro("Search open federal grants")},
        {"name": "who_is_hiring", "title": "Who is hiring in a job category",
         "description": ("This week's employers with the most open jobs in one job category (from employers' own career sites, staffing "
                         "agencies left out), the employers posting fastest, the top U.S. states and the mix of levels."),
         "inputSchema": {"type": "object", "properties": {"category": dict({"type": "string", "description": "Job category, e.g. Healthcare, Software, Data & Analytics."}, **cat_enum)},
                         "required": ["category"]},
         "annotations": ro("Who is hiring in a job category")},
        {"name": "search_remote_jobs", "title": "Search remote jobs",
         "description": ("Remote jobs read straight from employers' own career pages, several times a day. Each posting is checked for location limits, office "
                         "days and field work, so results say who can apply. US jobs unless you give another country. Filter by words, country, US state, type of work, pay, date and experience. "
                         "Returns 20 jobs a page with title, company, where you can live, stated pay, date and a link to the employer's page."),
         "inputSchema": {"type": "object", "properties": {
             "query": {"type": "string", "description": "Job title, skill or company, e.g. communications manager."},
             "state": {"type": "string", "description": "Two-letter state the person lives in, e.g. TN. Leaves out jobs that do not hire there."},
             "country": {"type": "string", "description": "Two-letter code of the country the person lives in, e.g. DE, GB or CA. Leave out for the US; ALL for every country."},
             "type": {"type": "string", "enum": REMOTE_TYPES, "description": "Type of work."},
             "min_pay": {"type": "integer", "minimum": 0, "description": "Lowest acceptable yearly pay in dollars. Leaves out jobs that do not state pay."},
             "posted_within_days": {"type": "integer", "minimum": 1, "description": "Only jobs posted in the last N days."},
             "my_years_of_experience": {"type": "integer", "minimum": 1, "maximum": 20, "description": "Leaves out jobs asking for more years than this."},
             "page": {"type": "integer", "minimum": 1, "default": 1}}},
         "annotations": ro("Search remote jobs")},
        {"name": "employer_hiring", "title": "Is a company hiring",
         "description": ("This week's open jobs at one employer (about 1,800 employers with at least 75 open jobs on their own careers sites): "
                         "open and new jobs, remote share, jobs by field and US state, recent titles, published pay and the careers-site link."),
         "inputSchema": {"type": "object", "properties": {"company": {"type": "string", "description": "Company name, e.g. Boeing, CVS Health, Anduril."}},
                         "required": ["company"]},
         "annotations": ro("Is a company hiring")},
        {"name": "fish_stocking", "title": "When was a lake or stream stocked with fish",
         "description": ("Hatchery trout and fish stocking from state wildlife agencies' own records, rebuilt daily, for " + ", ".join(FISH_STATES) + ". "
                         "Give a state and optionally a water name or county: returns recent stocking dates, species and counts where published, scheduled "
                         "upcoming stockings where the state publishes them, and a page link for each water."),
         "inputSchema": {"type": "object", "properties": {"state": {"type": "string", "description": "State or province (Ontario, Manitoba, Alberta, Nova Scotia) name or two-letter code, e.g. Pennsylvania or PA."},
                                                          "water": {"type": "string", "description": "Part of a lake or stream name, e.g. Spring Creek."},
                                                          "county": {"type": "string", "description": "County (or area) name."},
                                                          "limit": {"type": "integer", "minimum": 1, "maximum": 25, "default": 15}}, "required": ["state"]},
         "annotations": ro("When was a lake or stream stocked with fish")},
        {"name": "river_level", "title": "Live river level and flood stage",
         "description": ("Live water level, flow and flood category for NOAA river gauges in a US state, with each gauge's flood stages, record crest, NWS forecast peak "
                         "where available, and a link to a page describing what floods at each level. Give a state and part of the river or place name."),
         "inputSchema": {"type": "object", "properties": {"state": {"type": "string", "description": "US state name or two-letter code, e.g. Tennessee or TN."},
                                                          "river": {"type": "string", "description": "Part of the river or gauge name, e.g. Russian River or Guerneville."},
                                                          "limit": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3}}, "required": ["state"]},
         "annotations": {"title": "Live river level and flood stage", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True}},
        {"name": "buoy_conditions", "title": "Buoy water temperature and waves now",
         "description": ("The latest reading (live from NOAA's National Data Buoy Center) of water temperature, wave height, wind and air temperature at NOAA buoys "
                         "and coastal stations matching a name in a US state, with this month's two-year average water temperature and a link to monthly averages."),
         "inputSchema": {"type": "object", "properties": {"state": {"type": "string", "description": "US state name or code (or 'Offshore and international'), e.g. Florida or FL."},
                                                          "place": {"type": "string", "description": "Part of the buoy name, nearby town or station id, e.g. Canaveral or 41009."},
                                                          "limit": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3}}, "required": ["state"]},
         "annotations": {"title": "Buoy water temperature and waves now", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True}},
        {"name": "tide_times", "title": "High and low tide times",
         "description": ("Predicted high and low tide times and heights (feet above MLLW, station local time) for NOAA tide stations in US coastal states and territories, "
                         "for the next 1 to 7 days, with a link to a 30-day tide table; optionally solunar fishing times. Give a state and part of the place or station name."),
         "inputSchema": {"type": "object", "properties": {"state": {"type": "string", "description": "Coastal state or territory name or two-letter code, e.g. South Carolina or SC."},
                                                          "place": {"type": "string", "description": "Part of the station or place name, e.g. Folly Beach or Charleston."},
                                                          "days": {"type": "integer", "minimum": 1, "maximum": 7, "default": 2},
                                                          "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
                                                          "fishing_times": {"type": "boolean", "default": False, "description": "Also give solunar fishing periods (major: moon overhead or underfoot; minor: moonrise and moonset), sunrise, sunset and moon phase for each day, station local time."}}, "required": ["state"]},
         "annotations": ro("High and low tide times")},
        {"name": "frost_dates", "title": "Frost dates and hardiness zone by ZIP code",
         "description": ("Last spring and first fall frost dates (typical year and 1-in-10 late/early) and the 2023 USDA plant hardiness zone for a "
                         "US ZIP code, from the nearest NOAA weather station's 1991-2020 climate normals, with a link to a planting calendar for 26 vegetables."),
         "inputSchema": {"type": "object", "properties": {"zip": {"type": "string", "description": "5-digit US ZIP code, e.g. 37404."}}, "required": ["zip"]},
         "annotations": ro("Frost dates and hardiness zone by ZIP code")},
        {"name": "job_market_overview", "title": "Job market overview",
         "description": ("This week's totals for jobs on employers' own career sites: open and newly posted jobs, remote share, jobs "
                         "by category, and the employers that posted the most in the last 30 days."),
         "inputSchema": {"type": "object", "properties": {}}, "annotations": ro("Job market overview")},
    ]


CALLS = {"search_federal_grants": search_federal_grants, "search_federal_opportunities": search_federal_opportunities, "count_federal_opportunities": count_federal_opportunities,
         "who_is_hiring": who_is_hiring, "search_remote_jobs": search_remote_jobs, "employer_hiring": employer_hiring, "job_market_overview": job_market_overview, "frost_dates": frost_dates, "fish_stocking": fish_stocking, "tide_times": tide_times, "river_level": river_level, "buoy_conditions": buoy_conditions}
INSTRUCTIONS = ("Free, read-only public data: open U.S. federal contract opportunities from SAM.gov (daily), open federal grants from Grants.gov (daily), remote jobs (several times a day) and hiring statistics from "
                "employers' own career sites (weekly), frost dates and hardiness zones by US ZIP code, and fish stocking by state and lake. Notice searches return at most 25 notices; hiring numbers are weekly totals by job category.")


def rpc(msg):
    """One JSON-RPC message -> response dict, or None for a notification."""
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:
        return None
    ok = lambda result: {"jsonrpc": "2.0", "id": mid, "result": result}
    err = lambda code, text: {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": text}}
    if method == "initialize":
        want = params.get("protocolVersion")
        return ok({"protocolVersion": want if want in PROTOCOLS else PROTOCOLS[0], "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": NAME, "title": "Federal bids, grants and hiring data", "version": VERSION}, "instructions": INSTRUCTIONS})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": tools()})
    if method == "tools/call":
        fn = CALLS.get(params.get("name"))
        if not fn:
            return err(-32602, f"unknown tool {params.get('name')}")
        try:
            text, data = fn(params.get("arguments") or {})
            return ok({"content": [{"type": "text", "text": text}], "structuredContent": data, "isError": False})
        except ValueError as e:                                      # bad input: say what to change
            return ok({"content": [{"type": "text", "text": f"Invalid input: {e}"}], "isError": True})
        except Exception as e:                                       # a tool error the model can read, not a protocol error
            return ok({"content": [{"type": "text", "text": f"The data source could not be read just now ({type(e).__name__}). "
                                                            f"Try again in a minute."}], "isError": True})
    return err(-32601, f"method not found: {method}")


class handler(BaseHTTPRequestHandler):
    def _send(self, code, body=b"", ctype="application/json", extra=None):
        self.send_response(code)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Accept, Mcp-Session-Id, Mcp-Protocol-Version")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        if body:
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_OPTIONS(self):
        self._send(204)

    def do_DELETE(self):                                             # stateless: there is no session to end
        self._send(405, extra={"Allow": "POST, OPTIONS"})

    def do_GET(self):
        info = {"name": "Federal bids and hiring data (MCP server)", "transport": "streamable-http", "endpoint": "https://jewellmine.com/mcp",
                "usage": "POST JSON-RPC to this URL from an MCP client; no sign-in.", "tools": list(CALLS), "docs": "https://github.com/wjewell3/public-data-mcp"}
        self._send(405, json.dumps(info, indent=1).encode(), extra={"Allow": "POST, OPTIONS"})

    def do_POST(self):
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
        except ValueError:
            return self._send(400, json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}).encode())
        msgs = body if isinstance(body, list) else [body]
        out = [r for r in (rpc(m) for m in msgs if isinstance(m, dict)) if r]
        if not out:
            return self._send(202)
        self._send(200, json.dumps(out if isinstance(body, list) else out[0], ensure_ascii=False).encode())

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    import sys
    from http.server import ThreadingHTTPServer
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8000), handler).serve_forever()
