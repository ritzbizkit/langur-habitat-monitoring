"""Build coarse site summaries from the scored hotspot audit for all year pairs.

The display value is the HIGHEST hotspot priority in a site for a selected pair.
It is not a regional risk probability or classifier accuracy. No hotspot IDs,
coordinates, individual records, or exact boundaries leave the local audit CSV.
"""

import csv
import json
from contextlib import ExitStack
from itertools import combinations
from pathlib import Path

import numpy as np
import rasterio
from rasterio.mask import mask
from rasterio.warp import transform_geom

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "pipeline" / "policy-bank" / "outputs"
TARGET = ROOT / "web" / "public" / "dev"
NAMES = {
    "cuc-phuong": "Cuc Phuong",
    "hoa-lu-trang-an": "Hoa Lu / Trang An",
    "huong-son-lac-thuy": "Huong Son - Lac Thuy",
    "kim-bang": "Kim Bang",
    "pu-luong-karst": "Pu Luong Karst",
    "tam-diep-forest-nb": "Tam Diep",
    "van-long-dong-tam": "Van Long NR - Dong Tam",
}
UI_IDS = {"pu-luong-karst": "pu-luong", "tam-diep-forest-nb": "tam-diep"}
DIMS = ("D_T", "D_V", "D_E", "D_G")
PROTECTION = {"inside": "inside a protected area",
              "buffer": "within 1 km of a protected-area boundary",
              "outside": "outside any protected area"}


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _distance_band(metres):
    """Coarse band for the distance to the nearest langur record, so the
    public summary never carries an exact distance to an individual record."""
    if metres is None:
        return None
    for limit, words in ((250, "within 250 m"), (750, "within 750 m"),
                         (2000, "within 2 km")):
        if metres <= limit:
            return words
    return "more than 2 km"


def dimension_reasons(top, patch_count, early, late):
    """One plain-English reason per dimension, built from the raw measurements
    behind the site's highest-priority patch. Each line states what was measured
    and what pushes that dimension's read up or down."""
    area, rate = _num(top.get("t_area_ha")), _num(top.get("t_rate_ha_yr"))
    plural = "es" if patch_count != 1 else ""
    threat = (f"{patch_count} suspected quarry patch{plural} appeared here between "
              f"{early} and {late}. The highest-priority one covers {area:,.1f} ha")
    threat += f", spreading at about {rate:,.1f} ha a year." if rate else "."
    threat += " Larger and faster clearing reads higher, reaching the top of the scale at 20 ha cleared or 5 ha a year."

    remaining = _num(top.get("v_remaining_ha"))
    value = (f"About {remaining:,.0f} ha of karst forest remains at this site"
             if remaining is not None else "Remaining karst forest at this site is unmeasured")
    band = _distance_band(_num(top.get("v_langur_dist_m")))
    value += f", and the nearest langur record lies {band} of the patch." if band else "."
    occupancy = top.get("v_occupancy", "")
    if occupancy == "confirmed":
        value += " Langurs have been recorded here recently, which lifts the read."
    elif occupancy == "historical_unsurveyed":
        value += (" Langurs lived here historically and nobody has surveyed the site "
                  "recently, so it keeps a minimum value until a survey settles it.")
    elif occupancy == "no_record":
        value += " The records hold no langur sightings for this site, which lowers the read."

    adjacent, edge = _num(top.get("e_adjacent_ha")), _num(top.get("e_edge_frac"))
    exposure = (f"{adjacent:,.1f} ha of standing forest lies within 250 m of the patch"
                if adjacent is not None else "Forest next to the patch is unmeasured")
    exposure += (f", and the patch runs along {edge:.1%} of the site's boundary."
                 if edge else ".")
    exposure += " The more forest next to active clearing, the more stands to go next."

    where = PROTECTION.get(top.get("g_protected", ""), "in an area of unknown protection status")
    governance = f"The patch lies {where}"
    designation = top.get("g_designation", "")
    if top.get("g_protected") == "inside" and designation not in ("", "none"):
        governance += f" ({designation})"
    governance += "."
    governance += {
        "inside": " A protected area gives managers legal grounds and staff to act, "
                  "which lifts the read.",
        "buffer": " The nearby reserve gives managers some grounds to act, so the read "
                  "sits in the middle.",
        "outside": " With no protected area in force, acting on it is harder, "
                   "which lowers the read.",
    }.get(top.get("g_protected", ""), "")
    if top.get("g_unlicensed", "") == "":
        governance += " Quarry licence status is not yet in the data."
    return {"threat": threat, "value": value, "exposure": exposure, "governance": governance}


def classifier_confidence(geometry: dict, rasters) -> tuple[float | None, int]:
    """Mean assigned-class confidence for non-karst pixels in a study region.

    Conf is from the current year's source raster, separate from priority.
    Values just above 100 from raster interpolation are capped at 100.
    """
    total = 0.0
    count = 0
    for ds in rasters:
        projected = transform_geom("EPSG:4326", ds.crs.to_string(), geometry)
        try:
            pixels, _ = mask(ds, [projected], crop=True, indexes=[1, 2], filled=False)
        except ValueError:
            continue  # polygon does not meet this tile
        classes, scores = pixels[0], pixels[1]
        valid = (~np.ma.getmaskarray(classes) & ~np.ma.getmaskarray(scores)
                 & (classes.data != 2) & np.isfinite(scores.data)
                 & (scores.data >= 0) & (scores.data <= 105))
        values = scores.data[valid]
        if values.size:
            total += float(np.clip(values, 0, 100).sum())
            count += values.size
    return (round(total / count, 1), count) if count else (None, 0)


def main() -> int:
    target_count = 0
    missing = []
    study_areas = json.loads((TARGET / "study_areas.geojson").read_text(encoding="utf-8"))
    region_geometry = {
        feature["properties"]["name"].replace("–", "-").replace("—", "-"): feature["geometry"]
        for feature in study_areas["features"]
    }
    for site_name in NAMES.values():
        if site_name not in region_geometry:
            raise ValueError(f"Missing study-area boundary for {site_name}")
    confidence_by_year = {}
    TARGET.mkdir(parents=True, exist_ok=True)
    for early, late in combinations(range(2017, 2026), 2):
        path = SOURCE / f"{early}-{late}" / "hotspots-scored.csv"
        if not path.is_file():
            missing.append(f"{early}-{late}")
            continue
        with path.open(newline="", encoding="utf-8") as file:
            rows = list(csv.DictReader(file))
        inputs_path = path.with_name("hotspots-scoring-input.csv")
        if not inputs_path.is_file():
            raise FileNotFoundError(f"Missing scorer input beside {path}")
        with inputs_path.open(newline="", encoding="utf-8") as file:
            inputs_by_id = {row["hotspot_id"]: row for row in csv.DictReader(file)}
        if late not in confidence_by_year:
            raster_paths = sorted((ROOT / "data" / "allbands").glob(
                f"langur_v2_{late}_allbands*.tif"))
            if not raster_paths:
                raise FileNotFoundError(f"No current-year confidence raster for {late}")
            with ExitStack() as stack:
                rasters = [stack.enter_context(rasterio.open(p)) for p in raster_paths]
                confidence_by_year[late] = {
                    site_id: classifier_confidence(region_geometry[name], rasters)
                    for site_id, name in NAMES.items()
                }
        sites = []
        for site_id in sorted(set(row["site_id"] for row in rows)):
            if site_id not in NAMES:
                raise ValueError(f"Unknown site identifier: {site_id}")
            site_rows = [row for row in rows if row["site_id"] == site_id]
            scored = [row for row in site_rows if row["priority"] and all(row[d] for d in DIMS)]
            if not scored:
                continue
            top = max(scored, key=lambda row: float(row["priority"]))
            score = float(top["priority"])
            if not 0 <= score <= 100 or any(not 0 <= float(top[d]) <= 1 for d in DIMS):
                raise ValueError(f"Out-of-range priority read for {early}-{late}, {site_id}")
            top_input = inputs_by_id.get(top["hotspot_id"])
            if top_input is None:
                raise ValueError(f"{early}-{late}: scored patch missing from scorer input")
            conf, conf_pixels = confidence_by_year[late][site_id]
            sites.append({
                "id": UI_IDS.get(site_id, site_id),
                "name": NAMES[site_id],
                "priority": score,
                "tier": top["tier"],
                "patch_count": len(site_rows),
                "scored_count": len(scored),
                "classifier_confidence": conf,
                "confidence_pixels": conf_pixels,
                "confidence_scope": "whole_region",
                "confidence_year": late,
                "confidence_excluded_class": 2,
                "dimensions": {"threat": float(top["D_T"]), "value": float(top["D_V"]),
                               "exposure": float(top["D_E"]), "governance": float(top["D_G"])},
                "reasons": dimension_reasons(top_input, len(site_rows), early, late),
            })
        if not sites:
            raise ValueError(f"No scored sites for {early}-{late}")
        result = {
            "baseline": early,
            "current": late,
            "metric": "highest_scored_hotspot_priority_by_site",
            "source_script": "build_hotspots.py -> score_priority.py -> build_site_summaries.py",
            "config_hash": rows[0]["scoring_config_hash"],
            "validation": "screening; independent field validation pending",
            "limitations": "Highest suspected-change patch score in each site, not overall site risk or probability. Weights are provisional. Sites without scored patches are omitted; absence does not mean low risk. Classifier transitions, private record context, and policy conditions require partner review.",
            "sites": sorted(sites, key=lambda site: -site["priority"]),
        }
        (TARGET / f"risk-summary-{early}-{late}.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        target_count += 1
    print(f"Risk proxy summaries: {target_count}/36; missing: {', '.join(missing) or 'none'}")
    return bool(missing)


if __name__ == "__main__":
    raise SystemExit(main())
