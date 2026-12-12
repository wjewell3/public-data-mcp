"""Free MCP server: open U.S. federal contract opportunities (SAM.gov) and weekly hiring statistics from employers' own
career sites. Hosted at https://jewellmine.com/mcp (Streamable HTTP, no sign-in, read-only). Python 3.9+, standard library only.

The data comes from two public files that are rebuilt automatically:
  SAM_OPEN_URL   the SAM.gov notices still open for responses (rebuilt daily from SAM.gov's public bulk file)
  JOBS_STATS     the weekly open-jobs statistics published at https://jewellmine.com/data (file path or URL)
Results are capped (25 notices per call); the full data, descriptions, contacts and alerts are in the paid Apify listings linked
from each answer.

Run locally:  SAM_OPEN_URL=... JOBS_STATS=... python3 server.py 8000   then point an MCP client at http://127.0.0.1:8000/mcp
On Vercel the same file is the function (class `handler`)."""
import datetime as dt, gzip, json, os, re, time, urllib.request
from http.server import BaseHTTPRequestHandler

NAME, VERSION = "public-data", "1.0.0"
PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_NOTICES = 25
SAM_LISTING = "https://apify.com/mockingbird_siren/sam-gov-opportunities"
HIRING_LISTING = "https://apify.com/mockingbird_siren/companies-hiring-signals"
JOBS_LISTING = "https://apify.com/mockingbird_siren/company-jobs-greenhouse-lever-ashby"
FREE_CLI = "https://github.com/wjewell3/sam-gov-opportunities"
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
    today = dt.date.today()
    hits = [n for n in notices() if _match(n, a, today)]
    order = a.get("sort_by") or "newest"
    hits.sort(key=(lambda n: n["responseDeadline"]) if order == "closing_soonest" else (lambda n: n["postedDate"]),
              reverse=order != "closing_soonest")
    k = max(1, min(int(a.get("limit") or 10), MAX_NOTICES))
    shown = hits[:k]
    text = (f"{len(hits)} open federal contract opportunities match (showing {len(shown)}, "
            f"{'soonest deadline' if order == 'closing_soonest' else 'newest'} first).\n" + "\n".join(_line(n) for n in shown)
            + f"\n\nThis free search shows up to {MAX_NOTICES} open notices without descriptions or contacts. Full descriptions, "
              f"contracting officer contacts, award and closed notices, and daily alerts for new matches: {SAM_LISTING} "
              f"(paid per result). Free script for the whole daily SAM.gov file: {FREE_CLI}")
    keep = ("noticeId", "title", "solicitationNumber", "type", "department", "subTier", "office", "postedDate", "responseDeadline",
            "naicsCode", "setAside", "placeOfPerformanceCity", "placeOfPerformanceState", "officeState", "url")
    return text, {"total": len(hits), "returned": len(shown), "notices": [{k2: n[k2] for k2 in keep} for n in shown],
                  "fullData": SAM_LISTING}


def count_federal_opportunities(a):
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
            f"To list the notices, use search_federal_opportunities with the same filters. Full data and alerts: {SAM_LISTING}")
    return text, out


# ---------------------------------------------------------------- hiring statistics

def _cats():
    return sorted(jobs_stats()["categories"])


def who_is_hiring(a):
    js = jobs_stats()
    cat = (a.get("category") or "").strip()
    match = next((c for c in js["categories"] if c.lower() == cat.lower()), None)
    if not match:
        return f"Unknown category '{cat}'. Use one of: {', '.join(_cats())}.", {"error": "unknown category", "categories": _cats()}
    v = js["categories"][match]
    emp = "\n".join(f"- {x['company']}: {x['open']:,} open, {x['new30']:,} posted in 30 days" for x in v["companies"][:20])
    rising = "\n".join(f"- {x['company']}: {x['new30']:,} posted in 30 days ({x['open']:,} open)" for x in v["risingCompanies"][:10])
    states = "; ".join(f"{s}: {k:,}" for s, k in v["states"][:10])
    levels = "; ".join(f"{l}: {k:,}" for l, k in v["seniority"])
    text = (f"{match} jobs on employers' own career sites, week of {js['asOf']}: {v['open']:,} open, {v['new7']:,} posted in the last "
            f"7 days, {v['new30']:,} in the last 30; {v['remotePct']}% remote. Staffing agencies are left out of the employer lists.\n\n"
            f"Employers with the most open {match} jobs:\n{emp}\n\nHiring fastest (posted in the last 30 days):\n{rising}\n\n"
            f"Top U.S. states: {states}\nBy level (titles that name one): {levels}\n\n"
            f"These are weekly category totals. For any job title, location or level, with every matching employer (open roles, new "
            f"roles, locations, salary ranges): {HIRING_LISTING}. For the job postings themselves: {JOBS_LISTING}. "
            f"Page: https://jewellmine.com/data")
    return text, {"category": match, "asOf": js["asOf"], **{k: v[k] for k in ("open", "new7", "new30", "remotePct", "companies",
                                                                               "risingCompanies", "states", "seniority")}}


def job_market_overview(a):
    js = jobs_stats()
    cats = sorted(js["categories"].items(), key=lambda kv: -kv[1]["open"])
    rows = "\n".join(f"- {c}: {v['open']:,} open, {v['new7']:,} posted in 7 days, {v['remotePct']}% remote" for c, v in cats)
    top = "\n".join(f"- {x['company']}: {x['new30']:,} posted in 30 days ({x['open']:,} open)" for x in js["topCompaniesNew30"][:15])
    text = (f"Open jobs on employers' own career sites ({js['systems']} hiring systems), week of {js['asOf']}: {js['open']:,} open at "
            f"{js['companies']:,} employers; {js['new7']:,} posted in the last 7 days and {js['new30']:,} in the last 30; "
            f"{js['remotePct']}% remote; {js['agencyPct']}% from staffing agencies. US {js['countries']['us']:,}, UK "
            f"{js['countries']['uk']:,}, Canada {js['countries']['ca']:,}.\n\nBy category (a job can be in more than one):\n{rows}\n\n"
            f"Employers that posted the most in the last 30 days:\n{top}\n\nUse who_is_hiring for one category's employers and states. "
            f"Searchable job postings: {JOBS_LISTING}. Page: https://jewellmine.com/data/open-jobs-index")
    return text, {"asOf": js["asOf"], "open": js["open"], "companies": js["companies"], "new7": js["new7"], "new30": js["new30"],
                  "remotePct": js["remotePct"], "categories": {c: {k: v[k] for k in ("open", "new7", "new30", "remotePct")} for c, v in cats},
                  "topCompaniesNew30": js["topCompaniesNew30"][:15]}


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
        {"name": "who_is_hiring", "title": "Who is hiring in a job category",
         "description": ("This week's employers with the most open jobs in one job category (from employers' own career sites, staffing "
                         "agencies left out), the employers posting fastest, the top U.S. states and the mix of levels."),
         "inputSchema": {"type": "object", "properties": {"category": dict({"type": "string", "description": "Job category, e.g. Healthcare, Software, Data & Analytics."}, **cat_enum)},
                         "required": ["category"]},
         "annotations": ro("Who is hiring in a job category")},
        {"name": "job_market_overview", "title": "Job market overview",
         "description": ("This week's totals for jobs on employers' own career sites: open and newly posted jobs, remote share, jobs "
                         "by category, and the employers that posted the most in the last 30 days."),
         "inputSchema": {"type": "object", "properties": {}}, "annotations": ro("Job market overview")},
    ]


CALLS = {"search_federal_opportunities": search_federal_opportunities, "count_federal_opportunities": count_federal_opportunities,
         "who_is_hiring": who_is_hiring, "job_market_overview": job_market_overview}
INSTRUCTIONS = ("Free, read-only public data: open U.S. federal contract opportunities from SAM.gov (daily) and hiring statistics from "
                "employers' own career sites (weekly). Answers are capped; each one names the paid listing that returns the full data.")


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
                   "serverInfo": {"name": NAME, "title": "Federal bids and hiring data", "version": VERSION}, "instructions": INSTRUCTIONS})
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
        except Exception as e:                                       # a tool error the model can read, not a protocol error
            return ok({"content": [{"type": "text", "text": f"Error: {type(e).__name__}: {e}"}], "isError": True})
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
