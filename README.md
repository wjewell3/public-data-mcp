# Federal bids, grants and hiring data: a free MCP server

[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-wjewell3-public-data-mcp-076b2729/badge.svg)](https://www.tensorblock.co/mcp/servers/github-wjewell3-public-data-mcp-076b2729)

A free, read-only [MCP](https://modelcontextprotocol.io) server that lets Claude, Cursor or any MCP client answer questions about:

- **Open U.S. federal contract opportunities** from SAM.gov: solicitations, RFQs, sources sought and presolicitations still accepting responses, refreshed daily.
- **Open U.S. federal grants** from Grants.gov, open now or forecast, refreshed daily, filterable by who can apply (nonprofits, small businesses, individuals, tribes, local governments and more).
- **Fish stocking**: when a lake or stream was last stocked with trout or other hatchery fish, and what is scheduled, in 19 states and four Canadian provinces.
- **Tide times**: predicted high and low tides for 3,000+ NOAA tide stations in US coastal states and territories.
- **River levels**: live level and flood category for NOAA river gauges, with flood stages and record crests.
- **Buoys**: live water temperature and waves at NOAA buoys and coastal stations, with monthly averages.
- **Frost dates and hardiness zones** for any US ZIP code: last spring and first fall frost from the nearest NOAA weather station (1991-2020 normals) and the 2023 USDA plant hardiness zone.
- **Remote jobs** from employers' own career pages, read several times a day and checked for location limits, office days and field work, so you see who can apply. US by default, or any country. Same data as [jewellmine.com/remote-jobs](https://jewellmine.com/remote-jobs).
- **Who is hiring**, counted weekly from about 1.6 million jobs on employers' own career sites (Workday, Greenhouse, Lever, Ashby and 9 more hiring systems).

No sign-in and no API key. Endpoint (Streamable HTTP):

```
https://jewellmine.com/mcp
```

## Connect

- **Claude:** open Customize > Connectors > Add custom connector, and paste `https://jewellmine.com/mcp`.
- **Claude Code:** `claude mcp add --transport http public-data https://jewellmine.com/mcp`
- **Cursor, VS Code and other clients:** add to your MCP settings:

```json
{"mcpServers": {"public-data": {"url": "https://jewellmine.com/mcp"}}}
```

Then ask in plain words:

- "Find open federal janitorial bids (NAICS 561720) in Virginia, Maryland and DC."
- "How many open federal construction opportunities are set aside for service-disabled veteran-owned businesses, by state?"
- "What federal environment grants can a nonprofit apply for right now?"
- "Which employers are hiring the most nurses right now, and in which states?"
- "Is Anduril hiring, and for what kinds of roles?"
- "Give me this week's job market overview."

## Tools

| Tool | What it returns |
|---|---|
| `search_federal_opportunities` | Up to 25 open SAM.gov notices matching title keywords (`roof*` = starts with), NAICS codes or prefixes, place-of-performance state (code or name), set-aside, notice type, posted date and deadline: title, agency, NAICS, set-aside, place, posted date, response deadline and SAM.gov link. |
| `count_federal_opportunities` | How many open notices match, by notice type, state, industry, set-aside and agency, and how many close within 7 days. |
| `search_federal_grants` | Up to 25 open or forecast Grants.gov grants matching who can apply, funding category, agency, title or summary keywords, due date and award size: number, agency, award range, due date and a page with full eligibility and funding. |
| `search_remote_jobs` | Remote jobs by words, country or US state you live in, type of work, pay, date and experience: title, company, where you can live, stated pay and a link to the employer's page. 20 a page. |
| `who_is_hiring` | For one of 33 job categories: this week's open and new jobs, the employers with the most open jobs, the employers posting fastest, top U.S. states and levels. Staffing agencies are left out. |
| `employer_hiring` | For one company (about 1,800 employers with 75+ open jobs on their own careers sites): this week's open and new jobs, remote share, jobs by field and US state, recent titles, published pay and the careers-site link. |
| `fish_stocking` | For one of 19 states (CA, CT, GA, ID, KY, MD, MA, MI, MT, NH, NY, ND, OR, PA, TX, UT, VA, WA, WI) or Ontario, Manitoba, Alberta and Nova Scotia, Canada and optionally a lake/stream name or county: recent hatchery stocking dates, species and counts where published, scheduled stockings where the state posts them, and a page per water. From the state wildlife agencies' own records, rebuilt daily. |
| `tide_times` | For a US coastal state or territory and part of a place name: predicted high and low tide times and heights (feet above MLLW, station local time) for the next 1 to 7 days at matching NOAA tide stations, with a link to a 30-day tide table. From NOAA CO-OPS predictions, rebuilt daily. Set `fishing_times` for solunar major and minor periods, sunrise, sunset and moon phase. |
| `river_level` | For a US state and part of a river or place name: the live level, flow and flood category of matching NOAA river gauges, the NWS forecast peak where one is issued, each gauge's flood stages and record crest, and a page describing what floods at each level. From the National Water Prediction Service. |
| `buoy_conditions` | For a US state and part of a buoy name, nearby town or station id: the latest water temperature, wave height, wind and air temperature, live from NOAA's National Data Buoy Center, with this month's two-year average water temperature and a page of monthly averages. |
| `frost_dates` | For a 5-digit US ZIP code: typical last spring and first fall frost dates, the 1-in-10 late and early dates, the 2023 USDA hardiness zone, the nearest NOAA station and a link to a 26-vegetable planting calendar. |
| `job_market_overview` | This week's totals: open and new jobs, remote share, jobs by category, and the employers that posted the most in the last 30 days. |

All tools are read-only.

## Where the data comes from

- **Federal opportunities:** SAM.gov's public Contract Opportunities bulk file, downloaded once a day. "Open" means the response deadline is today or later.
- **Federal grants:** Grants.gov's public search and opportunity API, once a day. "Open" means posted and not past its due date; forecasts are shown for about a month after their expected posting date.
- **Fish stocking:** each state wildlife agency's public stocking report, schedule or map layer, checked daily (see [jewellmine.com/fishing](https://jewellmine.com/fishing) for the source of each state).
- **Frost dates and zones:** NOAA's 1991-2020 U.S. Climate Normals (freeze probabilities by station) and the 2023 USDA Plant Hardiness Zone Map by ZIP code (USDA-ARS and the PRISM Group at Oregon State University), matched to each ZIP code's Census centroid.
- **Hiring:** the public job feeds behind employers' career pages, indexed twice a day; the statistics are recomputed weekly and published at [jewellmine.com/data](https://jewellmine.com/data). Only counts and employer names are served, never the postings' text.

## Limits, and the full data

This server is a free, capped slice: 25 notices per search, without descriptions or contacts, and hiring numbers by category only. The full data is in two paid listings on Apify (I built both):

- [SAM.gov Contract Opportunities](https://apify.com/mockingbird_siren/sam-gov-opportunities): every notice with full descriptions, contracting officer contacts, award notices and daily alerts for new matches.
- [Companies Hiring](https://apify.com/mockingbird_siren/companies-hiring-signals) and the [Job Postings API](https://apify.com/mockingbird_siren/company-jobs-greenhouse-lever-ashby): any job title, location or level, one row per employer or per job.

If you want the whole SAM.gov file yourself, for free, see [sam-gov-opportunities](https://github.com/wjewell3/sam-gov-opportunities).

## Privacy

The server receives only the tool name and the search values your assistant sends, and stores nothing: no database, no cookies, no analytics. Requests pass through Vercel, which keeps its standard short-lived request logs. Full policy: [jewellmine.com/privacy](https://jewellmine.com/privacy#mcp). Questions and issues: open an issue in this repository.

## Run it yourself

`server.py` is the whole server: Python 3.9+, standard library only.

```
SAM_OPEN_URL=<open notices file> JOBS_STATS=<jobs.json> python3 server.py 8000
```

then point your client at `http://127.0.0.1:8000/mcp`. The hosted version runs the same file as a Vercel function.

## License

MIT. The data is public: SAM.gov notices are U.S. government data, and the hiring numbers are counts of employers' public postings.

## More public data APIs

See the [JewellMine public data API guide](https://github.com/wjewell3/official-data-apis) for SEC funding notices, UK company records, and NYC permit searches. The guide shows Apify prices and links to each listing as it becomes public.
