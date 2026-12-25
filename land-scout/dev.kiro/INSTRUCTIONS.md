# Land Scout

This power screens a piece of US land for problems before someone buys it or builds on it. It uses a bundled script, `land_scout.py`, that pulls free government data for an address or a map pin and writes a report.

## What it checks automatically

- FEMA flood zone and map panel
- USFWS mapped wetlands on and near the point
- USDA soils: septic suitability, foundation ratings, water table, bedrock
- USGS elevation and slope
- EPA Superfund sites nearby
- EPA-regulated facilities nearby (hazardous waste, toxic releases, violations)
- Census tract demographics (needs a free Census API key)

## What it can't check

Zoning, title, deed restrictions, road access, utility availability, protected species and historic sites don't have one national source. The report lists the county or agency links for each. You can then use web search or fetch to look them up for the user's county.

## Where to start

Use the `land-screen` skill. It explains how to run the script and how to turn the report into advice and next steps.

## Requirements

Python 3.8 or later and an internet connection. Settings live in `~/.kiro/land-scout/config.json`, or in the file named by the `KIRO_LAND_SCOUT_CONFIG` environment variable.
