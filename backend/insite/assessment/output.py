"""Run outputs: GeoJSON findings, a run record, and an HTML map preview (design §9)."""

from __future__ import annotations

import html
import json
import math
from pathlib import Path
from typing import Any

from shapely import Geometry, union_all
from shapely.affinity import translate
from shapely.geometry import Point, Polygon, mapping, shape

from insite.core.sitecheck.geo import COMPASS_16, Arc, SiteFrame, miles_label
from insite.core.sitecheck.model import Assessment, Finding

KIND_LABEL = {
    "homes": "Homes",
    "workplaces": "Businesses",
    "school": "School",
    "child_care": "Child care",
    "hospital": "Hospital",
    "care_home": "Care home",
    "park": "Park",
    "possibly_on_site": "Possibly part of the site",
}


def wedge(arc: Arc, radius_m: float, steps: int = 24) -> Polygon:
    """A pie slice from the pin covering `arc` (bearings, not wind-from)."""
    if arc.is_full:
        return Point(0, 0).buffer(radius_m, quad_segs=16)
    pts = [(0.0, 0.0)]
    for i in range(steps + 1):
        a = math.radians(arc.start_deg + arc.width_deg * i / steps)
        pts.append((radius_m * math.sin(a), radius_m * math.cos(a)))
    return Polygon(pts)


def sector_area(arc: Arc, radius_m: float, site: Geometry | None = None) -> Geometry:
    """The ground the wind crosses on its way to a finding: a wedge from the pin, or, with a
    boundary (local metres), the wedge swept along the site's outline."""
    if site is None:
        return wedge(arc, radius_m)
    hull = site.convex_hull
    if arc.is_full:
        return hull.buffer(radius_m, quad_segs=16)
    w = wedge(arc, radius_m)
    corners = list(hull.exterior.coords) if hasattr(hull, "exterior") else list(hull.coords)
    swept = union_all([translate(w, x, y) for x, y, *_ in corners])
    # Both shapes are convex below 180°, so the hull is exactly their Minkowski sum.
    return swept.convex_hull if arc.width_deg <= 180.0 else swept


def _finding_props(f: Finding) -> dict[str, Any]:
    return {
        "id": f.id,
        "kind": f.kind,
        "kind_label": KIND_LABEL[f.kind],
        "name": f.name,
        "status": f.status,
        "building_count": f.building_count,
        "home_count": f.home_count,
        "distance_m": round(f.distance_m, 1),
        "distance_label": miles_label(f.distance_m),
        "bearing_deg": round(f.bearing_deg, 1),
        "compass": f.compass,
        "sector_min_deg": round(0.0 if f.sector.is_full else f.sector.start_deg, 1),
        "sector_max_deg": round(360.0 if f.sector.is_full else f.sector.end_deg, 1),
        "exposure_share": None if f.exposure_share is None else round(f.exposure_share, 4),
        "dust_share": None if f.dust_share is None else round(f.dust_share, 4),
        "source": f.source,
        "user_added": f.user_added,
    }


def to_geojson(
    result: Assessment, lat: float, lon: float, site_name: str, boundary: Geometry | None = None
) -> dict[str, Any]:
    frame = SiteFrame(lat, lon)
    site = frame.to_local(boundary) if boundary is not None else None
    feats: list[dict[str, Any]] = [
        {"type": "Feature", "geometry": mapping(Point(lon, lat)), "properties": {"layer": "site", "name": site_name}}
    ]
    if boundary is not None:
        feats.append({"type": "Feature", "geometry": mapping(boundary), "properties": {"layer": "boundary"}})
    for f in result.findings:
        feats.append(
            {
                "type": "Feature",
                "geometry": mapping(frame.to_wgs84(f.outline)),
                "properties": {"layer": "finding", **_finding_props(f)},
            }
        )
        if f.kind != "possibly_on_site":
            toward = f.sector.turned(180.0)
            if site is None:
                far = max(math.hypot(x, y) for x, y in f.outline.exterior.coords)
            else:
                far = max(site.distance(Point(x, y)) for x, y in f.outline.exterior.coords)
            radius = max(300.0, far + 100.0)
            feats.append(
                {
                    "type": "Feature",
                    "geometry": mapping(frame.to_wgs84(sector_area(toward, radius, site))),
                    "properties": {"layer": "sector", "finding_id": f.id},
                }
            )
    for e in result.exit_roads:
        feats.append(
            {
                "type": "Feature",
                "geometry": mapping(frame.to_wgs84(e.line)),
                "properties": {
                    "layer": "exit_road",
                    "name": e.name,
                    "class": e.road_class,
                    "distance_m": round(e.distance_m, 1),
                },
            }
        )
    return {"type": "FeatureCollection", "features": feats}


def run_record(
    result: Assessment, lat: float, lon: float, site_name: str, boundary: Geometry | None = None
) -> dict[str, Any]:
    rose = result.wind_rose
    return {
        "site": {"name": site_name, "lat": lat, "lon": lon},
        "boundary": None if boundary is None else mapping(boundary),
        "distances_from": "boundary" if boundary is not None else "pin",
        "status": result.status,
        "summary": result.summary,
        "warnings": result.warnings,
        "params": result.params,
        "data_versions": result.data_versions,
        "stats": result.stats,
        "wind_rose": None
        if rose is None
        else {
            "source": rose.source,
            "hours": rose.hours,
            "calm_hours": rose.calm_hours,
            "bands_mph": list(rose.bands_mph),
            "sectors": list(COMPASS_16),
            "counts": rose.counts,
            "start": rose.start.isoformat() if rose.start else None,
            "end": rose.end.isoformat() if rose.end else None,
        },
        "findings": [_finding_props(f) for f in result.findings],
        "exit_roads": [
            {"id": e.id, "name": e.name, "class": e.road_class, "distance_m": round(e.distance_m, 1)}
            for e in result.exit_roads
        ],
    }


def rose_svg(result: Assessment, size: int = 180) -> str:
    rose = result.wind_rose
    if rose is None or rose.hours == 0:
        return "<p class='muted'>No wind history in this run.</p>"
    c = size / 2
    rmax = c - 18
    totals = [sum(row) for row in rose.counts]
    peak = max(totals) or 1
    colors = ["#CFE3E8", "#7FB3C1", "#0B5D73", "#08384A"]
    parts = [
        f"<svg viewBox='0 0 {size} {size}' width='{size}' height='{size}' role='img' "
        f"aria-label='Wind rose: share of hours the wind blows from each direction'>",
        f"<circle cx='{c}' cy='{c}' r='{rmax}' fill='none' stroke='#D6DBE1'/>",
        f"<circle cx='{c}' cy='{c}' r='{rmax / 2}' fill='none' stroke='#E8EBEF'/>",
    ]
    for s, row in enumerate(rose.counts):
        a0, a1 = math.radians(s * 22.5 - 10), math.radians(s * 22.5 + 10)
        inner = 0.0
        for b, n in enumerate(row):
            outer = inner + rmax * n / peak
            if n:
                p = [
                    (c + r * math.sin(a), c - r * math.cos(a))
                    for r, a in ((inner, a0), (outer, a0), (outer, a1), (inner, a1))
                ]
                d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in p) + "Z"
                parts.append(f"<path d='{d}' fill='{colors[min(b, 3)]}'/>")
            inner = outer
    for label, ang in (("N", 0), ("E", 90), ("S", 180), ("W", 270)):
        x = c + (rmax + 10) * math.sin(math.radians(ang))
        y = c - (rmax + 10) * math.cos(math.radians(ang)) + 4
        parts.append(f"<text x='{x:.1f}' y='{y:.1f}' text-anchor='middle' font-size='11' fill='#56616F'>{label}</text>")
    parts.append("</svg>")
    bands = rose.bands_mph
    legend = " ".join(
        f"<span><i style='background:{colors[i]}'></i>{lab}</span>"
        for i, lab in enumerate(
            [
                f"&lt;{bands[0]:.0f}",
                f"{bands[0]:.0f}–{bands[1]:.0f}",
                f"{bands[1]:.0f}–{bands[2]:.0f}",
                f"≥{bands[2]:.0f} mph",
            ]
        )
    )
    return (
        "".join(parts)
        + f"<div class='rose-legend'>{legend}</div>"
        + f"<p class='muted'>{html.escape(rose.source)} · {rose.hours:,} hours, {rose.calm_hours:,} calm</p>"
    )


MAP_TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Site check · __TITLE__</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<style>
 body{margin:0;font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;color:#0F1720;display:grid;
      grid-template-columns:380px 1fr;height:100vh}
 aside{overflow:auto;padding:20px;border-right:1px solid #D6DBE1;background:#F5F4EF}
 #map{height:100vh} h1{font-size:20px;margin:0 0 4px} .muted{color:#56616F;font-size:12px;margin:4px 0}
 .summary{background:#fff;border:1px solid #D6DBE1;border-radius:10px;padding:12px;margin:12px 0}
 .warn{background:#FFF4CC;border:1px solid #FFC61A;border-radius:8px;padding:8px 10px;margin:8px 0;font-size:13px}
 ul{list-style:none;padding:0;margin:0} li{background:#fff;border:1px solid #D6DBE1;border-radius:10px;padding:10px 12px;
   margin:8px 0;cursor:pointer} li:hover,li.on{border-color:#0B5D73;box-shadow:0 0 0 2px #CFE3E8}
 .k{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:#0B5D73}
 .k.receptor{color:#A35200} .k.near{color:#56616F} b{font-size:15px} .row{display:flex;gap:10px;flex-wrap:wrap;
   font-size:12px;color:#56616F;margin-top:2px} .tag{font-size:11px;border:1px dashed #56616F;border-radius:6px;padding:0 6px}
 .rose-legend{display:flex;gap:8px;flex-wrap:wrap;font-size:11px;color:#56616F} .rose-legend i{display:inline-block;
   width:10px;height:10px;border-radius:2px;margin-right:3px;vertical-align:-1px}
 h2{font-size:13px;text-transform:uppercase;letter-spacing:.05em;color:#56616F;margin:18px 0 6px}
</style></head><body>
<aside>
 <h1>__TITLE__</h1><p class="muted">Site check · __STATUS__ · __VERSIONS__</p>
 <div class="summary">__SUMMARY__</div>__WARNINGS__
 <h2>Findings</h2><ul id="list"></ul>
 <h2>Wind rose</h2>__ROSE__
 <p class="muted">Click a finding to see the wind directions that carry dust toward it.</p>
</aside>
<div id="map"></div>
<script>
const data = __GEOJSON__;
const RECEPTORS = new Set(["school","child_care","hospital","care_home","park"]);
const site = data.features.find(f => f.properties.layer === 'site');
const map = L.map('map').setView([site.geometry.coordinates[1], site.geometry.coordinates[0]], 14);
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,
  attribution:'&copy; OpenStreetMap contributors · Overture Maps · FEMA USA Structures'}).addTo(map);
const style = f => {
  const k = f.properties.kind;
  if (k === 'possibly_on_site') return {color:'#56616F',weight:1.5,dashArray:'4 3',fillOpacity:.15};
  if (RECEPTORS.has(k)) return {color:'#A35200',weight:2,fillColor:'#F6C48A',fillOpacity:.55};
  if (k === 'workplaces') return {color:'#56616F',weight:1.5,fillColor:'#AEB6BF',fillOpacity:.45};
  return {color:'#0B5D73',weight:2,fillColor:'#7FB3C1',fillOpacity:.45};
};
const sectors = {}; let shown = null;
data.features.filter(f => f.properties.layer === 'sector').forEach(f => {
  sectors[f.properties.finding_id] = L.geoJSON(f,{style:{color:'#E0A800',weight:1,fillColor:'#FFC61A',fillOpacity:.25}});
});
const pct = v => v === null ? '—' : (100*v).toFixed(1) + '%';
const findings = data.features.filter(f => f.properties.layer === 'finding');
const layer = L.geoJSON(findings,{style, onEachFeature:(f,l) => {
  const p = f.properties;
  l.bindPopup(`<b>${p.name}</b><br>${p.kind_label} · ${p.distance_label} ${p.compass}<br>` +
    (p.home_count ? `${p.home_count} homes · ` : '') + `wind toward it ≥ 8 mph: ${pct(p.exposure_share)}`);
  l.on('click',() => select(p.id));
}}).addTo(map);
data.features.filter(f => f.properties.layer === 'exit_road').forEach(f =>
  L.geoJSON(f,{style:{color:'#0F1720',weight:3,opacity:.6,dashArray:'6 4'}}).bindTooltip(
    'Exit road: ' + (f.properties.name || f.properties.class)).addTo(map));
const pin = L.circleMarker([site.geometry.coordinates[1], site.geometry.coordinates[0]],
  {radius:8,color:'#0F1720',weight:3,fillColor:'#FFC61A',fillOpacity:1}).bindTooltip(site.properties.name).addTo(map);
const bnd = data.features.find(f => f.properties.layer === 'boundary');
if (bnd) L.geoJSON(bnd,{style:{color:'#0F1720',weight:2.5,fillColor:'#FFC61A',fillOpacity:.12}}).bindTooltip('Site boundary').addTo(map);
else L.circle(pin.getLatLng(),{radius:2000,color:'#0F1720',weight:1,dashArray:'3 5',fill:false}).addTo(map);
map.fitBounds(layer.getBounds().extend(pin.getLatLng()).pad(0.15));
function select(id){
  if (shown) map.removeLayer(shown);
  shown = sectors[id] ? sectors[id].addTo(map) : null;
  document.querySelectorAll('#list li').forEach(li => li.classList.toggle('on', li.dataset.id === id));
}
const list = document.getElementById('list');
findings.forEach(f => {
  const p = f.properties, li = document.createElement('li');
  li.dataset.id = p.id;
  const cls = RECEPTORS.has(p.kind) ? 'k receptor' : (p.kind === 'possibly_on_site' ? 'k near' : 'k');
  li.innerHTML = `<div class="${cls}">${p.kind_label}</div><b>${p.name}</b>` +
    `<div class="row"><span>${p.distance_label} ${p.compass}</span>` +
    (p.home_count ? `<span>${p.home_count} homes</span>` : (p.building_count ? `<span>${p.building_count} buildings</span>` : '')) +
    (p.kind !== 'possibly_on_site' ? `<span>wind toward it: ${pct(p.exposure_share)}</span>` : '') +
    `<span class="tag">${p.status}</span></div>`;
  li.onclick = () => { select(p.id); layer.eachLayer(l => { if (l.feature.properties.id === p.id) map.fitBounds(
    l.getBounds().extend(pin.getLatLng()).pad(0.3)); }); };
  list.appendChild(li);
});
</script></body></html>
"""


def map_html(result: Assessment, lat: float, lon: float, site_name: str, boundary: Geometry | None = None) -> str:
    gj = to_geojson(result, lat, lon, site_name, boundary)
    versions = " · ".join(f"{k}: {v}" for k, v in result.data_versions.items())
    warnings = "".join(f"<div class='warn'>{html.escape(w)}</div>" for w in result.warnings)
    return (
        MAP_TEMPLATE.replace("__TITLE__", html.escape(site_name))
        .replace("__STATUS__", html.escape(result.status))
        .replace("__VERSIONS__", html.escape(versions))
        .replace("__SUMMARY__", html.escape(result.summary))
        .replace("__WARNINGS__", warnings)
        .replace("__ROSE__", rose_svg(result))
        .replace("__GEOJSON__", json.dumps(gj).replace("</", "<\\/"))
    )


def read_boundary(path: Path) -> Geometry:
    """A boundary from GeoJSON (geometry, feature or collection): the union of its polygons."""
    gj = json.loads(path.read_text(encoding="utf-8"))
    feats = gj.get("features") or [gj]
    geoms = [shape(f.get("geometry", f)) for f in feats]
    return union_all([g for g in geoms if g.geom_type in ("Polygon", "MultiPolygon")])


def write_boundary_suggestion(s: Any, lat: float, lon: float, site_name: str, out_dir: Path) -> dict[str, Path]:
    """boundary.geojson (the suggestion) and boundary_candidates.geojson (same-owner parcels to consider)."""
    out_dir.mkdir(parents=True, exist_ok=True)

    def feat(p: Any, role: str, **extra: Any) -> dict[str, Any]:
        props = {"role": role, "parcel_id": p.id, "address": p.address, "owner": p.owner, "use": p.use_desc}
        return {"type": "Feature", "geometry": mapping(p.geometry), "properties": {**props, **extra}}

    paths = {"boundary": out_dir / "boundary.geojson", "candidates": out_dir / "boundary_candidates.geojson"}
    paths["boundary"].write_text(
        json.dumps({"type": "FeatureCollection", "features": [feat(p, "suggested") for p in s.parcels]}),
        encoding="utf-8",
    )
    cands = [feat(c.parcel, "candidate", touches=c.touches, distance_m=round(c.distance_m)) for c in s.candidates]
    paths["candidates"].write_text(json.dumps({"type": "FeatureCollection", "features": cands}), encoding="utf-8")
    return paths


def write_outputs(
    result: Assessment, lat: float, lon: float, site_name: str, out_dir: Path, boundary: Geometry | None = None
) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "findings": out_dir / "findings.geojson",
        "run": out_dir / "run.json",
        "summary": out_dir / "summary.txt",
        "map": out_dir / "map.html",
    }
    paths["findings"].write_text(
        json.dumps(to_geojson(result, lat, lon, site_name, boundary), indent=1), encoding="utf-8"
    )
    paths["run"].write_text(
        json.dumps(run_record(result, lat, lon, site_name, boundary), indent=2, default=str), encoding="utf-8"
    )
    paths["summary"].write_text(result.summary + "\n", encoding="utf-8")
    paths["map"].write_text(map_html(result, lat, lon, site_name, boundary), encoding="utf-8")
    return paths
