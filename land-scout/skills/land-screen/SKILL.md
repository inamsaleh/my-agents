---
name: land-screen
description: Screen a US parcel before buying or building. Runs land_scout.py on an address or lat/lon to check flood zone, wetlands, soils and septic suitability, slope, Superfund and EPA facilities, and demographics, then explains the results and the next due-diligence steps.
license: MIT
compatibility: Requires Python 3.8+ and internet access
metadata:
  author: Inams
  version: "1.0.0"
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
- `--output-dir <folder>`: where to save `land-<name>-<date>.md` and `.json`
- `--format md` or `--format json`
- `--print`: also print the Markdown report

It takes about 5–20 seconds. Each check has a `status` of `red`, `yellow`, `green` or `unknown`. `unknown` means that data source failed or has no data. Say so, and don't treat it as a pass.

If something fails, run `python land_scout.py doctor` to see which government service is down. They're occasionally offline, so try again later.

## Step 3: Explain the results

Read the Markdown report, or the JSON for the details. Then tell the user:

1. **The verdict** in one sentence.
2. **Each red item**: what it means, why it matters (cost, delay or no building at all), and the professional check that settles it.
3. **Each yellow item**, briefly.
4. **Where the report files are.**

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

## Step 4: Fill the gaps (zoning, title, utilities)

The `manual_checks` list in the report has a search link for each item the national data can't cover. If the user wants it, look up the important ones for their county with web search or fetch:

1. **Zoning:** find the county GIS or zoning map and the zoning district for the parcel. Then find what that district allows in the zoning ordinance (often on Municode): permitted uses, minimum lot size, setbacks, height.
2. **Water and sewer:** whether the parcel is in a public service area.
3. **Health department:** the septic and perc test process and fees.

Cite each source. If a county map needs a browser (many GIS viewers are JavaScript apps), say so and give the user the link instead of guessing.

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
- `output_dir`: folder for reports (`null` means the current folder)
- `formats`: `["md", "json"]`
- `census_api_key`: free key from api.census.gov/data/key_signup.html, used by the demographics check (or set the `CENSUS_API_KEY` env variable)
- `acs_year`: Census survey year
- `checks`: turn single checks on or off, e.g. `{"demographics": false}`
- `wetlands_radius_m`, `superfund_radius_km`, `epa_facilities_radius_miles`: search distances
- `slope_sample_m`, `slope_warn_percent`, `slope_bad_percent`: slope settings
- `timeout_seconds`, `retries`: network settings
