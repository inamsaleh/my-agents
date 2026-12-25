#!/usr/bin/env python3
"""land_scout - screening report for a US parcel, from free government data.

Used by the Kiro "land-scout" power. Standard library only.

  python land_scout.py report "123 Main St, Town, ST 12345"
  python land_scout.py report "38.8344, -77.3044"          (lat, lon from a map pin)
  python land_scout.py report --lat 38.8344 --lon -77.3044

The last thing printed to stdout is one JSON object: {"ok": true, ...} or
{"ok": false, "error": "..."}. The full report is written as Markdown (and
optionally JSON) to the output folder.

This is a desktop screening tool. It does not replace a survey, title search,
perc test, wetland delineation, environmental assessment or zoning letter.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import copy
import datetime as dt
import html
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

VERSION = "1.0.0"

DEFAULT_CONFIG: dict = {
    "output_dir": None,            # null = current folder
    "formats": ["md", "json"],     # report files to write
    "timeout_seconds": 30,
    "retries": 2,
    "census_api_key": None,        # optional; or set the CENSUS_API_KEY env variable
    "acs_year": 2023,
    "checks": {
        "flood": True,
        "wetlands": True,
        "soils": True,
        "slope": True,
        "superfund": True,
        "epa_facilities": True,
        "demographics": True,
    },
    "wetlands_radius_m": 150,
    "slope_sample_m": 30,
    "slope_warn_percent": 15,
    "slope_bad_percent": 25,
    "superfund_radius_km": 5,
    "epa_facilities_radius_miles": 1,
}

ENV_CONFIG = "KIRO_LAND_SCOUT_CONFIG"
USER_CONFIG = Path.home() / ".kiro" / "land-scout" / "config.json"
UA = f"land-scout/{VERSION} (Kiro power; +https://github.com/inamsaleh/my-agents)"

GEOCODER = "https://geocoding.geo.census.gov/geocoder/geographies"
FEMA_ZONES = "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28"
FEMA_PANELS = "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/3"
NWI = "https://fwspublicservices.wim.usgs.gov/wetlandsmapservice/rest/services/Wetlands/MapServer/0"
SDA = "https://sdmdataaccess.sc.egov.usda.gov/Tabular/post.rest"
EPQS = "https://epqs.nationalmap.gov/v1/json"
NPL = ("https://services.arcgis.com/cJ9YHowT8TU7DUyn/arcgis/rest/services/"
       "Superfund_National_Priorities_List_(NPL)_Sites_with_Status_Information/FeatureServer/0")
ECHO = "https://echodata.epa.gov/echo/echo_rest_services"
ACS = "https://api.census.gov/data/{year}/acs/acs5"

RED, YELLOW, GREEN, GREY = "red", "yellow", "green", "unknown"
ICON = {RED: "🔴", YELLOW: "🟡", GREEN: "🟢", GREY: "⚪"}


class ScoutError(Exception):
    pass


# ------------------------------------------------------------------ config

def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_config(explicit: str | None) -> tuple[dict, Path, bool]:
    path = Path(explicit or os.environ.get(ENV_CONFIG) or USER_CONFIG).expanduser()
    if path.is_file():
        try:
            return deep_merge(DEFAULT_CONFIG, json.loads(path.read_text(encoding="utf-8"))), path, True
        except json.JSONDecodeError as e:
            raise ScoutError(f"config file {path} is not valid JSON: {e}")
    if explicit:
        raise ScoutError(f"config file not found: {path}")
    return copy.deepcopy(DEFAULT_CONFIG), path, False


# ------------------------------------------------------------------ http

class Http:
    def __init__(self, cfg: dict):
        self.timeout = cfg["timeout_seconds"]
        self.retries = max(0, int(cfg["retries"]))

    def get_json(self, url: str, params: dict | None = None, body: dict | None = None):
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        headers = {"User-Agent": UA, "Accept": "application/json"}
        if data:
            headers["Content-Type"] = "application/json"
        last = None
        for attempt in range(self.retries + 1):
            try:
                req = urllib.request.Request(url, data=data, headers=headers)
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    text = r.read().decode("utf-8", "replace")
                try:
                    return unescape(json.loads(text))
                except json.JSONDecodeError:
                    raise ScoutError(f"non-JSON reply from {urllib.parse.urlsplit(url).netloc}: {text[:120]!r}")
            except urllib.error.HTTPError as e:
                last = f"HTTP {e.code} from {urllib.parse.urlsplit(url).netloc}"
                if e.code < 500:
                    break
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                last = f"{urllib.parse.urlsplit(url).netloc} unreachable ({getattr(e, 'reason', e)})"
            time.sleep(1.5 * (attempt + 1))
        raise ScoutError(last or "request failed")

    def arcgis(self, layer: str, lon: float, lat: float, fields: str = "*", radius_m: float | None = None,
               geometry: bool = False) -> list[dict]:
        q = {"geometry": f"{lon},{lat}", "geometryType": "esriGeometryPoint", "inSR": 4326,
             "spatialRel": "esriSpatialRelIntersects", "outFields": fields,
             "returnGeometry": "true" if geometry else "false", "outSR": 4326, "f": "json"}
        if radius_m:
            q.update({"distance": radius_m, "units": "esriSRUnit_Meter"})
        res = self.get_json(layer + "/query", q)
        if "error" in res:
            raise ScoutError(f"map service error: {res['error'].get('message')}")
        return res.get("features", [])


# ------------------------------------------------------------------ helpers

def unescape(v):
    if isinstance(v, str):
        return html.unescape(v)
    if isinstance(v, list):
        return [unescape(x) for x in v]
    if isinstance(v, dict):
        return {k: unescape(x) for k, x in v.items()}
    return v


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def offset(lat: float, lon: float, north_m: float, east_m: float) -> tuple[float, float]:
    dlat = north_m / 111_320
    dlon = east_m / (111_320 * math.cos(math.radians(lat)))
    return lat + dlat, lon + dlon


def finding(status: str, summary: str, **details) -> dict:
    return {"status": status, "summary": summary, **details}


def failed(err: Exception) -> dict:
    return finding(GREY, f"Could not check: {err}", error=str(err))


LATLON = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*[, ]\s*(-?\d{1,3}(?:\.\d+)?)\s*$")


# ------------------------------------------------------------------ location

def locate(http: Http, query: str | None, lat: float | None, lon: float | None) -> dict:
    if query and lat is None:
        m = LATLON.match(query)
        if m:
            lat, lon = float(m.group(1)), float(m.group(2))
    if lat is not None and lon is not None:
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ScoutError("latitude must be -90..90 and longitude -180..180 (Google Maps order is lat, lon)")
        res = http.get_json(GEOCODER + "/coordinates", {"x": lon, "y": lat, "benchmark": "Public_AR_Current",
                                                         "vintage": "Current_Current", "format": "json"})
        geos = res.get("result", {}).get("geographies", {})
        matched = None
    else:
        if not query:
            raise ScoutError("give an address, a 'lat, lon' pair, or --lat and --lon")
        res = http.get_json(GEOCODER + "/onelineaddress", {"address": query, "benchmark": "Public_AR_Current",
                                                           "vintage": "Current_Current", "format": "json"})
        matches = res.get("result", {}).get("addressMatches", [])
        if not matches:
            raise ScoutError("the Census geocoder could not find that address. Raw land often has no "
                             "address: drop a pin in Google Maps, copy the 'lat, lon' and pass that instead.")
        m0 = matches[0]
        lon, lat = m0["coordinates"]["x"], m0["coordinates"]["y"]
        geos = m0.get("geographies", {})
        matched = m0.get("matchedAddress")
    counties = geos.get("Counties") or []
    if not counties:
        raise ScoutError("that point is not inside a US county (land-scout covers the 50 states, DC and territories)")
    county, state = counties[0], (geos.get("States") or [{}])[0]
    tract = (geos.get("Census Tracts") or [{}])[0]
    sub = (geos.get("County Subdivisions") or [{}])[0]
    place = (geos.get("Incorporated Places") or geos.get("Census Designated Places") or [{}])[0]
    return {
        "input": query, "matched_address": matched, "lat": round(lat, 6), "lon": round(lon, 6),
        "state": state.get("NAME"), "state_abbr": state.get("STUSAB"), "state_fips": county.get("STATE"),
        "county": county.get("NAME"), "county_fips": county.get("STATE", "") + county.get("COUNTY", ""),
        "county_subdivision": sub.get("NAME"), "place": place.get("NAME"),
        "tract": tract.get("TRACT"), "tract_geoid": tract.get("GEOID"),
    }


# ------------------------------------------------------------------ checks

def check_flood(http: Http, cfg: dict, loc: dict) -> dict:
    zones = http.arcgis(FEMA_ZONES, loc["lon"], loc["lat"], "FLD_ZONE,ZONE_SUBTY,SFHA_TF,STATIC_BFE,DFIRM_ID")
    try:
        panels = http.arcgis(FEMA_PANELS, loc["lon"], loc["lat"], "FIRM_PAN,EFF_DATE,PANEL_TYP")
    except ScoutError:
        panels = []
    panel_info = []
    for p in panels:
        a = p["attributes"]
        eff = a.get("EFF_DATE")
        date = dt.datetime.fromtimestamp(eff / 1000, dt.timezone.utc).date().isoformat() if eff else None
        panel_info.append({"panel": a.get("FIRM_PAN"), "effective": date, "type": a.get("PANEL_TYP")})
    if not zones:
        return finding(YELLOW, "No digital FEMA flood map covers this point. Check the paper map at msc.fema.gov "
                               "or ask the county floodplain manager.", panels=panel_info)
    a = zones[0]["attributes"]
    zone, sub = a.get("FLD_ZONE") or "?", a.get("ZONE_SUBTY") or ""
    bfe = a.get("STATIC_BFE")
    bfe = None if bfe in (None, -9999, -9999.0) else bfe
    base = dict(zone=zone, subtype=sub or None, special_flood_hazard_area=a.get("SFHA_TF") == "T",
                base_flood_elevation_ft=bfe, panels=panel_info)
    if zone.startswith("V"):
        return finding(RED, f"Zone {zone}: coastal high-hazard area with wave action. Flood insurance is "
                            "required with a federally backed mortgage, and building is strictly regulated.", **base)
    if zone.startswith("A"):
        return finding(RED, f"Zone {zone}: 1% annual chance (100-year) floodplain. Flood insurance is required "
                            "with a federally backed mortgage, and the lowest floor must be above the base flood "
                            "elevation" + (f" ({bfe} ft)." if bfe else "."), **base)
    if zone == "D":
        return finding(YELLOW, "Zone D: flood risk has not been studied here.", **base)
    if "0.2 PCT" in sub.upper() or "500" in sub:
        return finding(YELLOW, f"Zone {zone} (shaded): 0.2% annual chance (500-year) floodplain. Moderate risk; "
                               "insurance is optional but worth pricing.", **base)
    if "LEVEE" in sub.upper():
        return finding(YELLOW, f"Zone {zone}: protected by a levee. Risk is reduced, not removed.", **base)
    return finding(GREEN, f"Zone {zone}: minimal flood hazard on the FEMA map.", **base)


NWI_SYSTEMS = {"M": "marine", "E": "estuarine", "R": "riverine", "L": "lake", "P": "freshwater (palustrine)"}


def check_wetlands(http: Http, cfg: dict, loc: dict) -> dict:
    r = cfg["wetlands_radius_m"]
    on_point = http.arcgis(NWI, loc["lon"], loc["lat"], "ATTRIBUTE,WETLAND_TYPE,ACRES")
    nearby = http.arcgis(NWI, loc["lon"], loc["lat"], "ATTRIBUTE,WETLAND_TYPE,ACRES", radius_m=r)

    def summarize(feats):
        return [{"type": f["attributes"].get("WETLAND_TYPE"), "code": f["attributes"].get("ATTRIBUTE"),
                 "acres": round(f["attributes"].get("ACRES") or 0, 2)} for f in feats]

    on, near = summarize(on_point), summarize(nearby)
    if on:
        return finding(RED, f"The point is inside a mapped wetland or water feature ({on[0]['type']}). Filling or "
                            "building in it usually needs a US Army Corps of Engineers Section 404 permit. "
                            "Get a wetland delineation.", on_point=on, within_radius=near, radius_m=r)
    if near:
        types = sorted({w["type"] for w in near if w["type"]})
        return finding(YELLOW, f"{len(near)} mapped wetland/water feature(s) within {r} m ({', '.join(types)}). "
                               "Buffers or permits may limit where you can build. The national map is approximate; "
                               "a delineation gives the real boundary.", on_point=[], within_radius=near, radius_m=r)
    return finding(GREEN, f"No mapped wetlands within {r} m. The national map misses small or seasonal wetlands, "
                          "so walk the site for standing water or wet-soil plants.", on_point=[], within_radius=[],
                   radius_m=r)


SOIL_SQL = """SELECT mu.mukey, mu.muname, c.compname, c.comppct_r, c.localphase,
 (SELECT TOP 1 ci.interphrc FROM cointerp ci WHERE ci.cokey=c.cokey AND ci.mrulename='ENG - Septic Tank Absorption Fields' AND ci.ruledepth=0) AS septic,
 (SELECT TOP 1 ci.interphrc FROM cointerp ci WHERE ci.cokey=c.cokey AND ci.mrulename='ENG - Dwellings With Basements' AND ci.ruledepth=0) AS basements,
 (SELECT TOP 1 ci.interphrc FROM cointerp ci WHERE ci.cokey=c.cokey AND ci.mrulename='ENG - Dwellings Without Basements' AND ci.ruledepth=0) AS slab,
 (SELECT TOP 1 ci.interphrc FROM cointerp ci WHERE ci.cokey=c.cokey AND ci.mrulename='ENG - Small Commercial Buildings' AND ci.ruledepth=0) AS commercial,
 (SELECT TOP 1 ci.interphrc FROM cointerp ci WHERE ci.cokey=c.cokey AND ci.mrulename='ENG - Septic Tank Absorption Fields' AND ci.ruledepth=1 ORDER BY ci.interphr DESC) AS septic_reason,
 m.wtdepannmin, m.brockdepmin, m.flodfreqdcd, m.drclassdcd, m.hydgrpdcd, m.slopegraddcp
 FROM mapunit mu JOIN component c ON c.mukey=mu.mukey LEFT JOIN muaggatt m ON m.mukey=mu.mukey
 WHERE mu.mukey IN (SELECT * FROM SDA_Get_Mukey_from_intersection_with_WktWgs84('point({lon} {lat})'))
   AND c.majcompflag='Yes' ORDER BY c.comppct_r DESC"""

RATING_RANK = {"Not limited": 0, "Somewhat limited": 1, "Very limited": 2}


def worst(values):
    rated = [v for v in values if v in RATING_RANK]
    return max(rated, key=RATING_RANK.get) if rated else (values[0] if values else None)


def check_soils(http: Http, cfg: dict, loc: dict) -> dict:
    res = http.get_json(SDA, body={"query": SOIL_SQL.format(lon=loc["lon"], lat=loc["lat"]),
                                   "format": "JSON+COLUMNNAME"})
    table = res.get("Table") or []
    if len(table) < 2:
        return finding(GREY, "No USDA soil survey data at this point.")
    cols, rows = table[0], [dict(zip(table[0], r)) for r in table[1:]]
    top = rows[0]

    def num(v):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None

    data = {
        "map_unit": top["muname"],
        "components": [{"name": r["compname"], "percent": num(r["comppct_r"])} for r in rows],
        "septic_rating": worst([r["septic"] for r in rows]),
        "septic_main_limit": (top.get("septic_reason") or "").replace("Not rated; ", "") or None,
        "basement_rating": worst([r["basements"] for r in rows]),
        "slab_house_rating": worst([r["slab"] for r in rows]),
        "small_commercial_rating": worst([r["commercial"] for r in rows]),
        "water_table_min_cm": num(top["wtdepannmin"]),
        "bedrock_min_cm": num(top["brockdepmin"]),
        "flooding_frequency": top["flodfreqdcd"],
        "drainage": top["drclassdcd"],
        "hydrologic_group": top["hydgrpdcd"],
        "typical_slope_percent": num(top["slopegraddcp"]),
    }
    name = (top["muname"] or "").lower()
    if all(r["septic"] in (None, "Not rated") for r in rows):
        if "urban" in name or "made land" in name or "udorthents" in name:
            return finding(YELLOW, f"Soil is mapped as '{top['muname']}' (disturbed or built-over ground), so "
                                   "USDA gives no ratings. Expect fill; a geotechnical report matters here.", **data)
        if "water" in name:
            return finding(RED, "The point is mapped as open water.", **data)
        return finding(GREY, f"Soil '{top['muname']}' has no engineering ratings.", **data)
    septic, house = data["septic_rating"], worst([data["slab_house_rating"], data["basement_rating"]])
    notes = []
    if data["water_table_min_cm"] is not None and data["water_table_min_cm"] < 100:
        notes.append(f"seasonal water table as shallow as {data['water_table_min_cm']} cm")
    if data["bedrock_min_cm"] is not None and data["bedrock_min_cm"] < 150:
        notes.append(f"bedrock as shallow as {data['bedrock_min_cm']} cm")
    if data["flooding_frequency"] and data["flooding_frequency"] not in ("None", "Very rare"):
        notes.append(f"soil flooding frequency '{data['flooding_frequency']}'")
    tail = (" Watch for: " + "; ".join(notes) + ".") if notes else ""
    msg = (f"{top['muname']}. Septic: {septic}"
           + (f" ({data['septic_main_limit']})" if data["septic_main_limit"] and septic != "Not limited" else "")
           + f". House foundations: {house}. Small commercial buildings: {data['small_commercial_rating']}.{tail}")
    if septic == "Very limited" or house == "Very limited":
        return finding(RED, msg + " 'Very limited' means costly design or a likely failed perc test; get a soil "
                                  "scientist or perc test before buying.", **data)
    if septic == "Somewhat limited" or house == "Somewhat limited" or notes:
        return finding(YELLOW, msg, **data)
    return finding(GREEN, msg, **data)


def check_slope(http: Http, cfg: dict, loc: dict) -> dict:
    d = cfg["slope_sample_m"]
    pts = {"center": (loc["lat"], loc["lon"]),
           "north": offset(loc["lat"], loc["lon"], d, 0), "south": offset(loc["lat"], loc["lon"], -d, 0),
           "east": offset(loc["lat"], loc["lon"], 0, d), "west": offset(loc["lat"], loc["lon"], 0, -d)}

    def elev(p):
        res = http.get_json(EPQS, {"x": p[1], "y": p[0], "units": "Feet", "wkid": 4326, "includeDate": "false"})
        v = res.get("value")
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise ScoutError("USGS returned no elevation")
        if v < -1000:
            raise ScoutError("USGS has no elevation data here")
        return v

    with cf.ThreadPoolExecutor(5) as ex:
        z = dict(zip(pts, ex.map(elev, pts.values())))
    span_ft = 2 * d * 3.28084
    ns = (z["north"] - z["south"]) / span_ft * 100
    ew = (z["east"] - z["west"]) / span_ft * 100
    slope = round(math.hypot(ns, ew), 1)
    rel = round(max(z.values()) - min(z.values()), 1)
    data = {"elevation_ft": round(z["center"], 1), "slope_percent": slope, "relief_ft": rel, "sample_m": d,
            "downhill": ("south" if ns > 0 else "north") if abs(ns) >= abs(ew) else ("west" if ew > 0 else "east")}
    warn, bad = cfg["slope_warn_percent"], cfg["slope_bad_percent"]
    msg = (f"About {slope}% slope across {2 * d} m (drops {rel} ft, downhill to the {data['downhill']}); "
           f"elevation {data['elevation_ft']} ft.")
    if slope >= bad:
        return finding(RED, msg + f" Over {bad}% usually means retaining walls, extra grading cost, and many "
                                  "counties restrict building on steep slopes.", **data)
    if slope >= warn:
        return finding(YELLOW, msg + " Buildable, but expect more grading and possibly a walk-out design.", **data)
    if slope < 1:
        return finding(YELLOW, msg + " Very flat ground can drain poorly; check where water goes.", **data)
    return finding(GREEN, msg, **data)


def check_superfund(http: Http, cfg: dict, loc: dict) -> dict:
    km = cfg["superfund_radius_km"]
    feats = http.arcgis(NPL, loc["lon"], loc["lat"], "Site_Name,Site_EPA_ID,Status,City,Latitude,Longitude",
                        radius_m=km * 1000)
    sites = []
    for f in feats:
        a = f["attributes"]
        if a.get("Latitude") is None:
            continue
        dist = haversine_km(loc["lat"], loc["lon"], a["Latitude"], a["Longitude"])
        sites.append({"name": a["Site_Name"], "epa_id": a["Site_EPA_ID"], "status": a["Status"],
                      "city": a["City"], "distance_km": round(dist, 2), "distance_miles": round(dist / 1.609, 2)})
    sites.sort(key=lambda s: s["distance_km"])
    active = [s for s in sites if "deleted" not in (s["status"] or "").lower()]
    if active and active[0]["distance_km"] <= 1.6:
        s = active[0]
        where = "at or right next to this location" if s["distance_miles"] < 0.1 else f"{s['distance_miles']} mi away"
        return finding(RED, f"Superfund site '{s['name']}' ({s['status']}) is {where}. "
                            "Get a Phase I Environmental Site Assessment.", sites=sites, radius_km=km)
    if sites:
        s = sites[0]
        return finding(YELLOW, f"{len(sites)} Superfund site(s) within {km} km; nearest is '{s['name']}' "
                               f"({s['status']}), {s['distance_miles']} mi away.", sites=sites, radius_km=km)
    return finding(GREEN, f"No Superfund (NPL) sites within {km} km.", sites=[], radius_km=km)


def check_epa_facilities(http: Http, cfg: dict, loc: dict) -> dict:
    mi = cfg["epa_facilities_radius_miles"]
    first = http.get_json(ECHO + ".get_facilities", {"output": "JSON", "p_lat": loc["lat"], "p_long": loc["lon"],
                                                     "p_radius": mi, "responseset": 500})
    r = first.get("Results", {})
    if r.get("Error"):
        raise ScoutError(r["Error"].get("ErrorMessage", "EPA ECHO error"))
    total = int(r.get("QueryRows") or 0)
    facs = []
    if total:
        page = http.get_json(ECHO + ".get_qid", {"output": "JSON", "qid": r["QueryID"], "pageno": 1})
        facs = page.get("Results", {}).get("Facilities", []) or []

    def n(v):
        try:
            return float(str(v).replace("$", "").replace(",", ""))
        except (TypeError, ValueError):
            return 0.0

    hazwaste = [f for f in facs if f.get("RCRAPermitTypes")]
    toxic = [f for f in facs if f.get("TRIIDs")]
    serious = [f for f in facs if f.get("FacSNCFlg") == "Y" or n(f.get("FacFormalActionCount")) > 0]
    notable = sorted(serious + [f for f in toxic if f not in serious],
                     key=lambda f: -n(f.get("FacTotalPenalties")))[:10]
    data = {
        "radius_miles": mi, "regulated_facilities": total, "hazardous_waste_handlers": len(hazwaste),
        "toxic_release_reporters": len(toxic), "with_violations_or_enforcement": len(serious),
        "notable": [{"name": f.get("FacName"), "street": f.get("FacStreet"), "city": f.get("FacCity"),
                     "types": f.get("FacSICDescs") or f.get("FacNAICSCodes"),
                     "significant_noncompliance": f.get("FacSNCFlg") == "Y",
                     "formal_actions": f.get("FacFormalActionCount"), "penalties": f.get("FacTotalPenalties")}
                    for f in notable],
    }
    base = (f"{total} EPA-regulated facilities within {mi} mi ({len(hazwaste)} handle hazardous waste, "
            f"{len(toxic)} report toxic releases, {len(serious)} have violations or enforcement).")
    if toxic or len(serious) >= 3:
        return finding(YELLOW, base + " Most are routine (gas stations, dry cleaners, shops), but a Phase I ESA "
                                      "would review them for spills that could reach this land.", **data)
    return finding(GREEN, base + " Nothing that stands out from a records search.", **data)


ACS_VARS = {"B01003_001E": "population", "B19013_001E": "median_household_income",
            "B25077_001E": "median_home_value", "B25001_001E": "housing_units", "B25003_002E": "owner_occupied",
            "B25003_001E": "occupied_units"}


def check_demographics(http: Http, cfg: dict, loc: dict) -> dict:
    key = cfg.get("census_api_key") or os.environ.get("CENSUS_API_KEY")
    if not key:
        return finding(GREY, "Skipped: needs a free Census API key (api.census.gov/data/key_signup.html). "
                             "Put it in the config as census_api_key or the CENSUS_API_KEY env variable.",
                       skipped=True)
    if not loc.get("tract"):
        raise ScoutError("no census tract for this point")
    st, co = loc["county_fips"][:2], loc["county_fips"][2:]
    res = http.get_json(ACS.format(year=cfg["acs_year"]), {"get": "NAME," + ",".join(ACS_VARS),
                                                           "for": f"tract:{loc['tract']}",
                                                           "in": f"state:{st} county:{co}", "key": key})
    row = dict(zip(res[0], res[1]))
    out = {}
    for code, label in ACS_VARS.items():
        v = int(float(row.get(code) or -1))
        out[label] = v if v >= 0 else None
    own = out.pop("owner_occupied"), out.pop("occupied_units")
    out["owner_occupied_percent"] = round(own[0] / own[1] * 100) if own[0] is not None and own[1] else None
    money = lambda v: f"${v:,}" if v is not None else "n/a"
    return finding(GREEN, f"Census tract {loc['tract']} ({cfg['acs_year']} ACS): population {out['population']:,}, "
                          f"median household income {money(out['median_household_income'])}, median home value "
                          f"{money(out['median_home_value'])}, {out['owner_occupied_percent']}% owner-occupied.",
                   tract_name=row.get("NAME"), year=cfg["acs_year"], **out)


CHECKS = {
    "flood": ("Flood zone (FEMA)", check_flood),
    "wetlands": ("Wetlands (USFWS)", check_wetlands),
    "soils": ("Soils, septic and foundations (USDA)", check_soils),
    "slope": ("Slope and elevation (USGS)", check_slope),
    "superfund": ("Superfund sites (EPA)", check_superfund),
    "epa_facilities": ("Nearby regulated facilities (EPA ECHO)", check_epa_facilities),
    "demographics": ("Area demographics (Census)", check_demographics),
}


# ------------------------------------------------------------------ links / manual checks

def search_link(q: str) -> str:
    return "https://duckduckgo.com/?q=" + urllib.parse.quote_plus(q)


def manual_links(loc: dict) -> list[dict]:
    county = f"{loc['county']}, {loc['state']}"
    addr = loc.get("matched_address") or f"{loc['lat']},{loc['lon']}"
    return [
        {"item": "Parcel ID, owner, acreage, assessed value", "where": "County GIS / assessor",
         "url": search_link(f"{county} GIS parcel viewer")},
        {"item": "Zoning district", "where": "County zoning map", "url": search_link(f"{county} zoning map")},
        {"item": "What the zoning allows (uses, setbacks, height)", "where": "Zoning ordinance",
         "url": search_link(f"{county} zoning ordinance municode")},
        {"item": "Future land use", "where": "Comprehensive plan", "url": search_link(f"{county} comprehensive plan future land use map")},
        {"item": "Deed, easements, covenants", "where": "County recorder / clerk land records",
         "url": search_link(f"{county} land records deed search")},
        {"item": "Official flood map panel", "where": "FEMA Map Service Center",
         "url": "https://msc.fema.gov/portal/search?AddressQuery=" + urllib.parse.quote(addr)},
        {"item": "Full soil report", "where": "USDA Web Soil Survey", "url": "https://websoilsurvey.nrcs.usda.gov/app/"},
        {"item": "Protected species and habitat", "where": "USFWS IPaC", "url": "https://ipac.ecosphere.fws.gov/location/index"},
        {"item": "Historic sites", "where": "National Register + State Historic Preservation Office",
         "url": search_link(f"{loc['state']} state historic preservation office GIS map")},
        {"item": "Internet providers", "where": "FCC National Broadband Map", "url": "https://broadbandmap.fcc.gov/home"},
        {"item": "Water and sewer availability", "where": "Local water/sewer authority",
         "url": search_link(f"{county} water sewer service area map")},
        {"item": "Well records nearby", "where": "State well-log database", "url": search_link(f"{loc['state']} water well records search")},
        {"item": "Perc test / septic permits", "where": "County health department",
         "url": search_link(f"{county} health department septic permit perc test")},
        {"item": "Permit and impact fees", "where": "County fee schedule", "url": search_link(f"{county} building permit fee schedule")},
        {"item": "Pre-application meeting", "where": "County planning department",
         "url": search_link(f"{county} planning department pre-application meeting")},
        {"item": "Aerial and street view", "where": "Google Maps",
         "url": f"https://www.google.com/maps/@?api=1&map_action=map&center={loc['lat']},{loc['lon']}&zoom=18&basemap=satellite"},
    ]


# ------------------------------------------------------------------ report

def build_report(cfg: dict, query: str | None, lat: float | None, lon: float | None, only: list[str] | None) -> dict:
    http = Http(cfg)
    loc = locate(http, query, lat, lon)
    wanted = [k for k in CHECKS if cfg["checks"].get(k, True) and (not only or k in only)]
    results: dict = {}
    with cf.ThreadPoolExecutor(len(wanted) or 1) as ex:
        futs = {ex.submit(CHECKS[k][1], http, cfg, loc): k for k in wanted}
        for fut in cf.as_completed(futs):
            k = futs[fut]
            try:
                results[k] = fut.result()
            except Exception as e:  # one failed source must not sink the report
                results[k] = failed(e)
    ordered = {k: {"title": CHECKS[k][0], **results[k]} for k in wanted}
    counts = {s: sum(1 for r in ordered.values() if r["status"] == s) for s in (RED, YELLOW, GREEN, GREY)}
    if counts[RED]:
        verdict = (f"{counts[RED]} serious issue(s) found. Resolve them before you make an offer, or make the "
                   "offer contingent on them.")
    elif counts[YELLOW]:
        verdict = f"No deal-breakers in the national data; {counts[YELLOW]} item(s) need a closer look."
    else:
        verdict = "No red flags in the national data. Zoning, title, access and utilities still need checking."
    return {
        "tool": f"land-scout {VERSION}",
        "generated": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "location": loc, "verdict": verdict, "counts": counts, "checks": ordered,
        "manual_checks": manual_links(loc),
        "disclaimer": "Screening from national datasets only. Not a survey, title search, perc test, wetland "
                      "delineation, environmental assessment or zoning determination.",
    }


def to_markdown(rep: dict) -> str:
    loc = rep["location"]
    name = loc.get("matched_address") or loc.get("input") or f"{loc['lat']}, {loc['lon']}"
    lines = [
        f"# Land screening: {name}", "",
        f"*{rep['tool']}, {rep['generated']}*", "",
        f"**{rep['verdict']}**", "",
        "## Location", "",
        "| | |", "|---|---|",
        f"| Coordinates | {loc['lat']}, {loc['lon']} ([map](https://www.google.com/maps?q={loc['lat']},{loc['lon']})) |",
        f"| County | {loc['county']}, {loc['state']} (FIPS {loc['county_fips']}) |",
    ]
    if loc.get("place"):
        lines.append(f"| Place | {loc['place']} |")
    if loc.get("county_subdivision"):
        lines.append(f"| Subdivision | {loc['county_subdivision']} |")
    if loc.get("tract"):
        lines.append(f"| Census tract | {loc['tract']} |")
    lines += ["", "## Summary", "", "| | Check | Result |", "|---|---|---|"]
    for r in rep["checks"].values():
        lines.append(f"| {ICON[r['status']]} | {r['title']} | {r['summary'].replace('|', '/')} |")
    lines += ["", "## Details", ""]
    for r in rep["checks"].values():
        lines += [f"### {ICON[r['status']]} {r['title']}", "", r["summary"], ""]
        extra = {k: v for k, v in r.items() if k not in ("status", "summary", "title") and v not in (None, [], {})}
        for k, v in extra.items():
            label = k.replace("_", " ")
            if isinstance(v, list) and v and isinstance(v[0], dict):
                lines.append(f"- **{label}:**")
                for item in v[:10]:
                    lines.append("  - " + ", ".join(f"{ik.replace('_', ' ')}: {iv}" for ik, iv in item.items()
                                                    if iv not in (None, "", [])))
                if len(v) > 10:
                    lines.append(f"  - ...and {len(v) - 10} more")
            else:
                lines.append(f"- **{label}:** {v}")
        lines.append("")
    lines += ["## Still to check (not in national data)", "", "| Item | Where | Link |", "|---|---|---|"]
    for m in rep["manual_checks"]:
        lines.append(f"| {m['item']} | {m['where']} | [open]({m['url']}) |")
    lines += ["", "## Data sources", "",
              "US Census Geocoder and ACS; FEMA National Flood Hazard Layer; USFWS National Wetlands Inventory; "
              "USDA NRCS Soil Data Access; USGS 3DEP Elevation Point Query Service; EPA Superfund NPL sites; "
              "EPA ECHO.", "", f"*{rep['disclaimer']}*", ""]
    return "\n".join(lines)


def slug(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return s[:60] or "parcel"


# ------------------------------------------------------------------ commands

def cmd_report(cfg, args, *_):
    rep = build_report(cfg, args.query, args.lat, args.lon, args.only)
    loc = rep["location"]
    base = slug(loc.get("matched_address") or loc.get("input") or f"{loc['lat']}_{loc['lon']}")
    folder = Path(args.output_dir or cfg.get("output_dir") or ".").expanduser().resolve()
    folder.mkdir(parents=True, exist_ok=True)
    stamp = dt.date.today().isoformat()
    files = {}
    formats = args.format or cfg["formats"]
    if "md" in formats:
        p = folder / f"land-{base}-{stamp}.md"
        p.write_text(to_markdown(rep), encoding="utf-8")
        files["markdown"] = str(p)
    if "json" in formats:
        p = folder / f"land-{base}-{stamp}.json"
        p.write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
        files["json"] = str(p)
    if args.print:
        print(to_markdown(rep))
    return {"ok": True, "files": files, "location": loc, "verdict": rep["verdict"], "counts": rep["counts"],
            "checks": {k: {"status": v["status"], "summary": v["summary"]} for k, v in rep["checks"].items()}}


def cmd_doctor(cfg, args, cfg_path, cfg_exists):
    http = Http({**cfg, "retries": 0, "timeout_seconds": 20})
    lat, lon = 38.8977, -77.0365   # known US point for the connectivity test
    tests = {
        "census_geocoder": lambda: http.get_json(GEOCODER + "/coordinates", {"x": lon, "y": lat, "benchmark": "Public_AR_Current",
                                                                             "vintage": "Current_Current", "format": "json"}),
        "fema_flood": lambda: http.arcgis(FEMA_ZONES, lon, lat, "FLD_ZONE"),
        "usfws_wetlands": lambda: http.arcgis(NWI, lon, lat, "ATTRIBUTE", radius_m=10),
        "usda_soils": lambda: http.get_json(SDA, body={"query": "SELECT TOP 1 areasymbol FROM legend", "format": "JSON"}),
        "usgs_elevation": lambda: http.get_json(EPQS, {"x": lon, "y": lat, "units": "Feet", "wkid": 4326}),
        "epa_superfund": lambda: http.arcgis(NPL, lon, lat, "Site_Name", radius_m=10),
        "epa_echo": lambda: http.get_json(ECHO + ".get_facilities", {"output": "JSON", "p_lat": lat, "p_long": lon,
                                                                     "p_radius": 0.1, "responseset": 1}),
    }
    out = {}
    with cf.ThreadPoolExecutor(len(tests)) as ex:
        futs = {ex.submit(fn): name for name, fn in tests.items()}
        for f in cf.as_completed(futs):
            try:
                f.result()
                out[futs[f]] = "ok"
            except Exception as e:
                out[futs[f]] = f"error: {e}"
    has_key = bool(cfg.get("census_api_key") or os.environ.get("CENSUS_API_KEY"))
    return {"ok": all(v == "ok" for v in out.values()), "version": VERSION, "python": sys.version.split()[0],
            "config_file": str(cfg_path), "config_file_exists": cfg_exists,
            "census_api_key": "set" if has_key else "not set (demographics check will be skipped)",
            "services": dict(sorted(out.items()))}


def cmd_config(cfg, args, cfg_path, cfg_exists):
    if args.action == "path":
        return {"ok": True, "config_file": str(cfg_path), "config_file_exists": cfg_exists}
    if args.action == "show":
        shown = copy.deepcopy(cfg)
        if shown.get("census_api_key"):
            shown["census_api_key"] = "***set***"
        return {"ok": True, "config_file": str(cfg_path), "config_file_exists": cfg_exists, "config": shown}
    if cfg_path.exists() and not args.force:
        return {"ok": True, "config_file": str(cfg_path), "created": False,
                "note": "config already exists; use --force to replace it with defaults"}
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(DEFAULT_CONFIG, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "config_file": str(cfg_path), "created": True}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="land_scout", description="Screening report for a US parcel from free government data.")
    p.add_argument("--config", help=f"config file (default: ${ENV_CONFIG} or {USER_CONFIG})")
    p.add_argument("--version", action="version", version=f"land_scout {VERSION}")
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("report", help="screen an address or coordinates")
    r.add_argument("query", nargs="?", help='street address, or "lat, lon" copied from a map pin')
    r.add_argument("--lat", type=float)
    r.add_argument("--lon", type=float)
    r.add_argument("--only", nargs="+", choices=list(CHECKS), help="run only these checks")
    r.add_argument("--format", nargs="+", choices=["md", "json"], help="report files to write (default from config)")
    r.add_argument("--output-dir", help="where to write the report (default from config, else current folder)")
    r.add_argument("--print", action="store_true", help="also print the Markdown report")
    r.set_defaults(fn=cmd_report)

    d = sub.add_parser("doctor", help="check that every data service is reachable")
    d.set_defaults(fn=cmd_doctor)

    c = sub.add_parser("config", help="show or create the config file")
    c.add_argument("action", choices=["show", "path", "init"])
    c.add_argument("--force", action="store_true")
    c.set_defaults(fn=cmd_config)
    return p


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    if args.command == "report" and (args.lat is None) != (args.lon is None):
        print(json.dumps({"ok": False, "error": "--lat and --lon must be given together"}))
        return 1
    try:
        cfg, path, exists = load_config(args.config)
        res = args.fn(cfg, args, path, exists)
    except ScoutError as e:
        res = {"ok": False, "error": str(e)}
    except KeyboardInterrupt:
        res = {"ok": False, "error": "interrupted"}
    print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
