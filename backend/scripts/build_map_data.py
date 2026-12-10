"""Download Chennai's main roads and water from OpenStreetMap, once.

Writes two files the app reads at start-up, so the demo itself needs no internet:
  data/roads.json      routable graph (nodes + directed edges with geometry)
  data/basemap.json    GeoJSON drawn by the frontend as the map background

Run:  python backend/scripts/build_map_data.py
      add --no-rivers to skip the river lines if the server is slow
"""

import json
import sys
from pathlib import Path

import osmnx as ox
from shapely.geometry import LineString, MultiLineString, box, mapping
from shapely.ops import linemerge, polygonize, unary_union

WEST, SOUTH, EAST, NORTH = 80.13, 12.90, 80.33, 13.16
DATA = Path(__file__).resolve().parents[1] / "data"

ROAD_FILTER = (
    '["highway"~"^(motorway|trunk|primary|secondary|tertiary)(_link)?$"]'
    '["access"!~"private|no"]'
)
# Typical relief-truck speeds in city traffic, km/h. Deliberately below OSM limits.
SPEED = {"motorway": 50, "trunk": 40, "primary": 32, "secondary": 27, "tertiary": 22}


def first(value):
    return value[0] if isinstance(value, list) else value


def rounded(coords):
    return [[round(x, 6), round(y, 6)] for x, y in coords]


def build_roads():
    graph = ox.graph_from_bbox(
        (WEST, SOUTH, EAST, NORTH), custom_filter=ROAD_FILTER, simplify=True
    )
    # Keep one strongly connected piece: every node can then reach every other.
    graph = ox.truncate.largest_component(graph, strongly=True)

    index = {n: i for i, n in enumerate(graph.nodes)}
    nodes = [[round(d["x"], 6), round(d["y"], 6)] for _, d in graph.nodes(data=True)]
    edges = []
    for u, v, d in graph.edges(data=True):
        kind = first(d["highway"]).replace("_link", "")
        if "geometry" in d:
            coords = rounded(d["geometry"].coords)
        else:
            coords = [nodes[index[u]], nodes[index[v]]]
        edges.append(
            {
                "u": index[u],
                "v": index[v],
                "kind": kind,
                "name": first(d.get("name")) or "",
                "speed": SPEED[kind],
                "coords": coords,
            }
        )
    return {"bounds": [WEST, SOUTH, EAST, NORTH], "nodes": nodes, "edges": edges}


def sea_polygon(area):
    """Close the coastline against the map edge; the sea is the piece to the east."""
    coast = ox.features_from_bbox((WEST, SOUTH, EAST, NORTH), {"natural": "coastline"})
    lines = []
    for geom in coast.geometry:
        if isinstance(geom, (LineString, MultiLineString)):
            lines.append(geom.intersection(area))
    merged = unary_union([linemerge(unary_union(lines)), area.boundary])
    pieces = list(polygonize(merged))
    return max(pieces, key=lambda p: p.representative_point().x if p.area > 1e-4 else -999)


def build_basemap(roads, rivers):
    area = box(WEST, SOUTH, EAST, NORTH)
    features = []

    def add(layer, geom, **props):
        if not geom.is_empty:
            features.append(
                {
                    "type": "Feature",
                    "properties": {"layer": layer, **props},
                    "geometry": json.loads(
                        json.dumps(mapping(geom)),
                        parse_float=lambda s: round(float(s), 5),
                    ),
                }
            )

    add("sea", sea_polygon(area).simplify(0.00005))

    if rivers:
        found = ox.features_from_bbox((WEST, SOUTH, EAST, NORTH), {"waterway": "river"})
        for geom in found.geometry:
            if geom.geom_type in ("LineString", "MultiLineString"):
                add("river", geom.intersection(area).simplify(0.00005))

    # Two-way roads are stored once per direction; draw each only once.
    seen = set()
    for e in roads["edges"]:
        ends = tuple(sorted((tuple(e["coords"][0]), tuple(e["coords"][-1]))))
        key = (ends, len(e["coords"]))
        if key in seen:
            continue
        seen.add(key)
        add("road", LineString(e["coords"]).simplify(0.00003), kind=e["kind"])

    return {"type": "FeatureCollection", "features": features}


def main():
    DATA.mkdir(exist_ok=True)
    # Public community server: we send three small queries and cache the answers,
    # so re-running this script does not download anything again.
    ox.settings.overpass_url = "https://maps.mail.ru/osm/tools/overpass/api"
    ox.settings.cache_folder = str(DATA.parent / ".osm_cache")
    ox.settings.use_cache = True
    ox.settings.log_console = True
    roads = build_roads()
    print(f"roads: {len(roads['nodes'])} nodes, {len(roads['edges'])} edges")
    (DATA / "roads.json").write_text(json.dumps(roads, separators=(",", ":")), "utf-8")

    basemap = build_basemap(roads, rivers="--no-rivers" not in sys.argv)
    counts = {}
    for f in basemap["features"]:
        counts[f["properties"]["layer"]] = counts.get(f["properties"]["layer"], 0) + 1
    print("basemap:", counts)
    (DATA / "basemap.json").write_text(json.dumps(basemap, separators=(",", ":")), "utf-8")
    for name in ("roads.json", "basemap.json"):
        print(name, round((DATA / name).stat().st_size / 1e6, 2), "MB")


if __name__ == "__main__":
    main()
