# land-scout

A Kiro power that checks a piece of US land for problems before you buy it or build on it.

Give it an address, or a map pin for raw land. It pulls free government data and writes a report that marks each item red, yellow or green:

| Check | Source |
|---|---|
| Flood zone and map panel | FEMA National Flood Hazard Layer |
| Wetlands on and near the point | USFWS National Wetlands Inventory |
| Soils: septic suitability, foundation ratings, water table, bedrock | USDA NRCS Soil Data Access |
| Elevation and slope | USGS 3DEP Elevation Point Query Service |
| Superfund sites nearby | EPA National Priorities List |
| EPA-regulated facilities nearby | EPA ECHO |
| Population, income, home values | Census ACS (needs a free API key) |

Zoning, title, utilities, protected species and historic sites have no single national source. For those, the report gives a link to the county or agency for each one. In Kiro, the agent looks up these and every other public record it can find for the parcel, from official sources, after every report.

## Install

From the repo root:

```powershell
.\install.ps1 -Power land-scout      # Windows
```

```bash
./install.sh land-scout              # macOS / Linux
```

Then start it:

```bash
kiro-cli chat --agent land-scout
```

## Use

- "Check 123 Main St, Leesburg, VA. I want to build a house with a septic system."
- "Screen 38.8344, -77.3044 for a small retail building."
- "This parcel is 10 acres. Check these four corners and the spot by the road."

For raw land with no address, right-click the spot in Google Maps and copy the coordinates (latitude, longitude).

You can also run the script on its own:

```bash
python land-scout/skills/land-screen/scripts/land_scout.py report "38.8344, -77.3044"
python land-scout/skills/land-screen/scripts/land_scout.py doctor
```

## Configure

Settings are in `~/.kiro/land-scout/config.json`. The installer creates it. See [config.example.json](config.example.json) for every key.

```json
{
  "output_dir": "~/Documents/land-reports",
  "census_api_key": "your-free-key",
  "wetlands_radius_m": 300,
  "slope_warn_percent": 12,
  "checks": { "epa_facilities": false }
}
```

Get a Census key at https://api.census.gov/data/key_signup.html. Or set the `CENSUS_API_KEY` environment variable instead of putting the key in the file.

## Limits

- Each report covers one point. For a big parcel, run it on several points.
- National maps are approximate. Small wetlands, recent flood map changes and local soil conditions can be missed.
- This is screening only. It does not replace a survey, title search, perc test, wetland delineation, Phase I Environmental Site Assessment or a zoning verification letter.
