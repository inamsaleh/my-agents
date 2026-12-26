---
name: land-screen
description: Screen a US parcel before buying or building. Runs land_scout.py on an address or lat/lon to check flood zone, wetlands, soils and septic suitability, slope, Superfund and EPA facilities, and demographics, then explains the results and the next due-diligence steps.
license: MIT
compatibility: Requires Python 3.8+ and internet access
metadata:
  author: Inams
  version: "1.5.0"
---

# Land screening with land_scout.py

When the power is installed, the script is at `~/.kiro/powers/installed/land-scout/skills/land-screen/scripts/land_scout.py` (on Windows, `%USERPROFILE%\.kiro\powers\installed\land-scout\...`). Run it with `python`, or `python3` on macOS and Linux. If the file isn't there, search for `land_scout.py` under `~/.kiro`.

The last thing it prints is one JSON object. Read `ok`, `error`, `files`, `verdict` and `checks` from it.

## Step 1: Get the location

You need one of:
- A street address: `report "123 Main St, Town, VA 22030"`
- A map pin, which is best for raw land with no address. In Google Maps, the user right-clicks the spot and copies the numbers, which come as latitude then longitude: `report "38.8344, -77.3044"`

If the user gives a vague place ("land near Leesburg"), ask for an address or a pin. Don't geocode a guess.

## Step 2: Run the report

```
python land_scout.py report "<address or lat, lon>"
```

Options:
- `--only flood wetlands soils slope superfund epa_facilities demographics`: run only some checks
- `--output-dir <folder>`: the reports root folder (default from config)
- `--name "<site address>"`: the property folder name. Use the parcel's site address once Step 2b has confirmed it.

Reports are filed as `<root>\<State>\<County>\<property>\<YYYY-MM-DD>\` with `report.html`, `report.json`, `report.md` and `followup.json`. The script returns the folder and every file path in `files`. A second run for the same property on the same day replaces that day's files.
- `--format md json html`: which files to write. Always include `json`, because the final HTML is built from it.
- `--print`: also print the Markdown report

It takes about 5–20 seconds. Each check has a `status` of `red`, `yellow`, `green` or `unknown`. `unknown` means that data source failed or has no data. Say so, and don't treat it as a pass.

If something fails, run `python land_scout.py doctor` to see which government service is down. They're occasionally offline, so try again later.

## Step 2b: Confirm the pin is on the right parcel (always)

Address geocoders often put the point on the street or on a neighbor's lot. Before you explain anything, check the point against the county's parcel data:

1. Query the county parcel layer (county GIS or ArcGIS REST service) at the report's latitude and longitude. Read the parcel ID, site address, owner and acreage.
2. Compare the result with what the user gave you:
   - **Address given:** the parcel's site address must match it (same house number and street).
   - **Map pin given:** the parcel at the pin must be the one the user means. If they also named an address or parcel ID, check that it matches.
3. If they don't match, search the parcel layer for the user's address or parcel ID. Pick a point well inside that parcel: the planned building site if the user named one, otherwise an interior point away from the edges (a label point, or the centroid if it falls inside the parcel). Re-run Step 2 with `report "<lat>, <lon>" --name "<parcel site address>"` and use only the new report.
4. If you can't find the county parcel data, say so, give the user the parcel viewer link, and ask them to confirm the spot with a map pin before you rely on the point checks.

5. If the first run was filed under the wrong property name, tell the user that folder's path and that it describes the wrong lot. Delete it only if they agree.

Tell the user which parcel the report describes (parcel ID, site address, acreage). If you moved the point, say so and explain why. Do the Step 4 lookups for the confirmed parcel.

## Step 3: Explain the results

Read the Markdown report, or the JSON for the details. Then tell the user:

1. **The verdict** in one sentence.
2. **Each red item**: what it means, why it matters (cost, delay or no building at all), and the professional check that settles it.
3. **Each yellow item**, briefly.
4. **The follow-up from Step 4:** the items that change cost or feasibility first, each with its source, then a short list of the rest. Tie them to the red items (for example, public sewer confirmed means the septic rating doesn't apply).
5. **Where the report files are.**

Do Step 4 before you write this explanation, so the answer is complete in one turn.

Use this table to say what each finding means in practice:

| Finding | What it means | Who confirms it |
|---|---|---|
| Flood zone A/AE/AO/AH | Flood insurance required with a federally backed mortgage, elevated floor, possible ban on building | Elevation certificate from a surveyor; county floodplain manager |
| Flood zone V/VE | Coastal wave zone; strict construction rules | Same as above |
| Wetland on the point | Building there likely needs an Army Corps 404 permit | Wetland delineation by a consultant |
| Septic "Very limited" | Perc test may fail; you might need an engineered system ($15k–$40k+) or sewer | County health department perc test |
| Foundations "Very limited" | Shrink-swell clay, a high water table, shallow rock or steep ground | Geotechnical engineer |
| Shallow bedrock or water table | Basements, septic and digging cost more | Soil borings |
| Slope over 15% / over 25% | More grading and retaining walls; some counties restrict steep slopes | Topographic survey; civil engineer |
| Superfund nearby | Possible contamination; lenders will want a Phase I | Phase I Environmental Site Assessment |
| EPA facilities with violations | Usually routine; a Phase I reviews them | Phase I ESA |

## Step 4: Look up everything else that's public (always)

The script only covers national datasets. Right after Step 2, look up every item below yourself, without asking the user first. Don't end with an offer to do them. Use web search, web fetch, and public GIS or ArcGIS REST services queried by the report's latitude and longitude. The `manual_checks` list in the report has starting links.

### Source rules

Use the most authoritative source that has the answer, in this order:
1. **The agency that owns the record:** county GIS, assessor, treasurer, clerk of court, planning and zoning, health department, the water or sewer utility, the state DOT, the state environmental, natural heritage or historic preservation office.
2. **The official text of a law or code:** the county's own site, or the code host it links to (Municode, eCode360, American Legal Publishing, General Code).
3. **Federal datasets:** FEMA, USFWS, EPA, USGS, USDA, FCC, PHMSA, Census, NCES.

Don't use real estate listing or aggregator sites (Zillow, Redfin, Realtor.com, Trulia, LandWatch, county-data resellers), AI summaries, forums or blogs as a source. A listing can hint where to look; confirm it at the official source or mark the item unknown. Note the date of any map or record you cite. If two official sources disagree, report both and say which one controls.

### What to look up

**Parcel and title**
1. **Parcel record:** parcel ID, owner of record, acreage, assessed land and building values, year built (county assessor or GIS).
2. **Property tax:** current tax rate, last bill and any delinquency, plus special district or service fees (treasurer or tax office).
3. **Recorded documents:** whether the land records index shows easements, covenants, liens or a recorded plat (clerk or recorder). Many systems need a paid account. If so, say so and link the system. A full title search still needs a title company.
4. **HOA or covenants:** whether the parcel is in a subdivision with an HOA or recorded covenants (plat, subdivision name in the parcel record, state HOA registry where one exists).

**Zoning and planning**
5. **Zoning district:** from the county GIS or zoning map. Then what it allows in the zoning ordinance: permitted and special uses, minimum lot size, setbacks, height, lot coverage. Give the zoning office contact and how to request a zoning verification letter.
6. **Overlay districts:** any that apply: historic, airport, highway corridor, steep slope, resource protection (for example, Chesapeake Bay Resource Protection Areas in Virginia), floodplain overlay.
7. **Future land use:** the comprehensive plan designation, and whether the parcel is in a development area or a rural or limited-growth area.
8. **Nearby applications:** pending rezonings, subdivisions, site plans or major projects within about a mile (county planning application portal), and planned road projects (state DOT and county transportation plan).
9. **Permits and violations:** building permit history and open code enforcement cases for the parcel, where the county publishes them.

**Access and utilities**
10. **Road access:** whether the frontage road is publicly maintained (state DOT or county road inventory) or private. If it's private, flag that a road maintenance agreement and access easement need checking.
11. **Water and sewer:** whether the parcel is inside the public water and sewer service area (utility service map, comprehensive plan boundary). Label the answer **confirmed**, **likely** or **unknown**, and say why. If the soils check is red or yellow for septic, this lookup decides whether that finding matters, so give it extra effort.
12. **Septic process:** if sewer isn't confirmed, find the local perc test and soil evaluation process: who does it (the health department, or a private soil evaluator or engineer where the state allows it), fees, timelines and the application link. If the septic rating is "Very limited", also list the alternative system types the state permits.
13. **Wells:** state well records near the point (depth, yield) and any known groundwater problems, if the parcel would use a well.
14. **Electric and gas:** which utilities serve the area (state utility commission territory maps or the utility's own service map).
15. **Internet:** fixed broadband providers and speeds at the location (FCC National Broadband Map).

**Environment and hazards**
16. **Flood panel:** if the flood check shows more than one panel, an old effective date, or a point near a panel or county boundary, find the current effective FIRM panel number and date (FEMA NFHL service) and give the FEMA Map Service Center link. Also check for pending or preliminary maps.
17. **Protected species:** listed species and critical habitat at the location (USFWS IPaC and the critical habitat mapper), plus the state natural heritage program.
18. **Historic and cultural resources:** National Register listings and the state historic preservation office's inventory near the point.
19. **Conservation easements and protected land:** state or land trust easements, and agricultural or forestal districts (USGS PAD-US, the state conservation easement map, county GIS).
20. **Pipelines and transmission lines:** hazardous liquid and gas transmission pipelines in the county (PHMSA National Pipeline Mapping System public viewer) and high-voltage lines visible on the county GIS or aerial imagery.
21. **Natural hazard ratings:** the census tract's FEMA National Risk Index (now published in FEMA's Resilience Analysis and Planning Tool, RAPT), the EPA radon zone for the county, and wildfire risk (USFS Wildfire Risk to Communities) where relevant.
22. **Airport noise:** whether the point is inside an airport noise or overlay zone (county zoning overlays, FAA or airport noise contour maps).

**Community**
23. **School assignment:** the assigned public schools (the school district's boundary locator). Don't rate schools. Give the state report card link instead.

Skip an item only when it clearly can't apply (for example, wells when public water is confirmed), and say why you skipped it.

### Recording results

Give each item one of these labels: **confirmed** (an official source states it), **likely** (official data points to it but doesn't settle it), **unknown** (no official source found, a lookup failed, or the map only works in a browser) or **not applicable**. Cite a source URL for every confirmed or likely item. For unknown items, say what you tried and give the user the link. Don't guess.

Record the results in the follow-up JSON described below, grouped as above. In the chat answer, summarize: lead with anything that changes cost or feasibility, then list the rest briefly, and point to the HTML report for the full detail.

### Build the final HTML report (always)

The HTML file is the deliverable. Every review ends with it.

1. Write the follow-up research to `followup.json` in the report's folder (the `files.followup` path from Step 2), in this shape:

```json
{
  "researched": "YYYY-MM-DD",
  "parcel": {"parcel_id": "...", "site_address": "...", "owner": "...", "acreage": "...", "land_use": "...",
             "note": "say here if the pin was moved, and why",
             "sources": [{"title": "County parcels layer", "url": "https://...", "accessed": "YYYY-MM-DD"}]},
  "key_findings": [{"text": "...", "sources": [{"title": "...", "url": "https://..."}]}],
  "sections": [
    {"title": "Zoning and planning", "items": [
      {"item": "Zoning district", "status": "confirmed", "finding": "...",
       "sources": [{"title": "...", "url": "https://...", "date": "map or document date, if known"}]},
      {"item": "Height limit", "status": "unknown", "finding": "Not found.", "tried": "what you searched"}
    ]}
  ],
  "next_steps": [{"text": "...", "sources": []}]
}
```

   Use the section titles from the list above. `status` is `confirmed`, `likely`, `unknown` or `not applicable`. The parcel, every key finding, and every confirmed or likely item need at least one source with a title and a full `https://` URL. Unknown items need `tried` or a link. Not-applicable items put the reason in `finding`.
2. Run:

```
python land_scout.py html "<report folder>\report.json"
```

   It picks up `followup.json` from the same folder and overwrites `report.html` there.

3. If it returns `"ok": false`, fix every line in `problems` and run it again. Don't hand the user a report it rejected.
4. Give the user the path of the `.html` file.

The HTML numbers every source, cites it next to each finding, and lists all sources at the end. It also cites the government service behind each national data check.

### Citing sources in chat

Cite sources in the chat answer too. Put a link next to each finding you state, using the same official sources as the report. Don't state a finding in chat that the report can't cite.
## Step 5: Next steps

End with a short list of what the user should do next, in order. Use the phase they're in:
- **Before an offer:** a call with the zoning office, a utility will-serve inquiry, a site walk.
- **In the contract:** a due diligence period with contingencies for survey, perc, title, zoning and (for commercial land) a Phase I.
- **During due diligence:** the professional checks for each red or yellow item above.

## Large parcels

A report describes one point. For a parcel over about 2 acres, offer to screen several points (the planned building site, each corner, the lowest area) by running `report` once per pin, then compare them.

## Settings

```
python land_scout.py config path
python land_scout.py config show
python land_scout.py config init
```

These keys live in `~/.kiro/land-scout/config.json`. Any key you leave out uses the default.
- `output_dir`: reports root folder (`null` means the current folder). Reports go in `<State>\<County>\<property>\<date>\` under it.
- `formats`: `["md", "json", "html"]`
- `census_api_key`: free key from api.census.gov/data/key_signup.html, used by the demographics check (or set the `CENSUS_API_KEY` env variable)
- `acs_year`: Census survey year
- `checks`: turn single checks on or off, e.g. `{"demographics": false}`
- `wetlands_radius_m`, `superfund_radius_km`, `epa_facilities_radius_miles`: search distances
- `slope_sample_m`, `slope_warn_percent`, `slope_bad_percent`: slope settings
- `timeout_seconds`, `retries`: network settings
