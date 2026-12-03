#!/usr/bin/env python3
"""Name each IfcSpace of a drawn .dom after its room, for the drawings' labels.

ifcpatch's GenerateGeneralArrangementDrawings labels every space with
``{{Name}}``, and homemaker-addon's rooms2ifc names spaces ``<usage>-space/<n>``,
so a sheet would read "living-space/76" where it means "Kitchen". This renames
each space after the room it holds -- the programme's ``name:``, "Circulation"
or "Stair" -- keeping the old name in ``LongName``.

A space is matched to its room by POSITION: its volume centroid lies inside
exactly one room polygon of the rooms document on its storey. The ``<n>`` in
the space name is not an index into the rooms list. An ``E`` cell that is not
part of an intact stair shaft (``plan_svg.shaft_cells``) is circulation, as the
scorer reads it. A space matching no room (the roof void) gets an empty name.

The room labels are also set to the stylesheet's ``small`` class (1.8 mm on
paper) instead of the recipe's ``header`` (5 mm, a metre at 1:200).

    HOMEMAKER_ORTHOGONAL_DIVISION=1 python experiments/label_ifc_spaces.py \\
        X-ga.ifc X.dom.rooms.json X.dom examples/<programme> [-o out.ifc]

Run it on the ifcpatch output, before Blender renders the drawings.
"""
import argparse
import json
import sys
from pathlib import Path

import ifcopenshell
import ifcopenshell.util.element as ue
from ifcpatch.recipes.GenerateGeneralArrangementDrawings import GeometryUtils
from shapely.geometry import Point, Polygon

sys.path.insert(0, str(Path(__file__).resolve().parent))
from plan_svg import shaft_cells  # noqa: E402

from homemaker_layout import dom  # noqa: E402
from homemaker_layout.programme import load_programme_dir  # noqa: E402

GENERIC = {"C": "Circulation", "E": "Stair", "O": "Outside", "S": "Sahn"}


def room_names(ifc, rooms, shafts, reqs):
    """``{space: name}`` for every space, '' where no single room matches."""
    spaces = ifc.by_type("IfcSpace")
    centroids = GeometryUtils.get_centroids(ifc, spaces)
    polys = [(r, Polygon(r["vertices"])) for r in rooms]
    out = {}
    for s in spaces:
        c = centroids.get(s.id())
        hits = [] if c is None else [
            r for r, p in polys
            if r["elevation"] <= c[2] < r["elevation"] + r["height"] and p.contains(Point(c[0], c[1]))]
        if len(hits) != 1:
            out[s] = ""
            continue
        code = hits[0]["code"]
        if code == "E" and hits[0]["dom_id"] not in shafts:
            code = "C"
        out[s] = reqs[code].name if code in reqs else GENERIC.get(code, code)
    return out


def small_labels(ifc):
    n = 0
    for a in ifc.by_type("IfcAnnotation"):
        if a.ObjectType != "TEXT":
            continue
        ps = ue.get_pset(a, "EPset_Annotation")
        if not ps or ps.get("Classes") != "header":
            continue
        for prop in ifc.by_id(ps["id"]).HasProperties:
            if prop.Name == "Classes":
                prop.NominalValue.wrappedValue = "small"
                n += 1
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ifc")
    ap.add_argument("rooms_json")
    ap.add_argument("dom")
    ap.add_argument("programme", help="programme directory")
    ap.add_argument("-o", "--out", help="output .ifc (default: overwrite the input)")
    a = ap.parse_args(argv)

    ifc = ifcopenshell.open(a.ifc)
    rooms = json.loads(Path(a.rooms_json).read_text())["rooms"]
    root = dom.load(a.dom, native=True)
    dom.link(root)
    names = room_names(ifc, rooms, shaft_cells(root), load_programme_dir(a.programme))
    for s, name in names.items():
        s.LongName, s.Name = s.Name, name
    unmatched = sorted(s.LongName for s, name in names.items() if not name)
    labels = small_labels(ifc)
    ifc.write(a.out or a.ifc)
    print(f"{len(names) - len(unmatched)} of {len(names)} spaces named; {labels} labels set small"
          + (f"; unnamed: {', '.join(unmatched)}" if unmatched else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
