"""
cad.py - 3D solids + STEP/DXF/JSON export (CadQuery / OpenCascade).

The fin is built as ONE planar face (outer frame wire + every cell as an inner
wire) extruded along the chord.  No 3D booleans are needed for the fin itself,
so it is fast and always produces a valid solid.  Only the fluid domain uses
booleans (box minus fin).

Outputs per design:
  <name>_fin.step         solid fin
  <name>_fluid.step       box minus fin, full model (beta runs)
  <name>_fluid_half.step  same, cut at the y = 0 mid-span plane (alpha runs only)
  <name>_planform.dxf     2D section in the y-z plane (metres), for Onshape comparison
  <name>.json             parameters + solved lattice + dimensionless groups

Units: the model is built in metres.  The STEP header declares `step_unit`
(metres by default, so every output agrees); see `write_step`.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import cadquery as cq
from OCP.IFSelect import IFSelect_ReturnStatus
from OCP.Interface import Interface_Static
from OCP.STEPControl import (
    STEPControl_AsIs, STEPControl_Controller, STEPControl_Writer,
)

from .lattice import FinSpec, Layout, solve
from .units import DEFAULT_STEP_UNIT, MODEL_UNIT, occ_unit


def write_step(shape, path, unit: str = DEFAULT_STEP_UNIT):
    """Write `shape` to a STEP file whose header declares `unit`.

    This has to be set, not left alone.  OpenCascade does not read the model
    unit off the geometry: it takes it from the `xstep.cascade.unit` setting,
    which starts at millimetres.  Our solids are built in metres, so the
    default wrote the number 4.0 for a 4 m span under a header saying
    millimetres, and every CAD package and mesher then imported a 4 mm speck.

    Setting both halves makes the header and the numbers agree: OpenCascade is
    told the model is in metres, and scales the coordinates on the way out
    whenever the file unit differs.
    """
    occ = occ_unit(unit)                       # validate before any CAD work
    STEPControl_Controller.Init_s()            # the statics below do not exist until this runs
    for key, val in (("xstep.cascade.unit", occ_unit(MODEL_UNIT)),
                     ("write.step.unit", occ),
                     ("write.surfacecurve.mode", 1),
                     ("write.precision.mode", 0)):
        ok = (Interface_Static.SetCVal_s(key, val) if isinstance(val, str)
              else Interface_Static.SetIVal_s(key, val))
        if not ok:                             # a silent miss here is the original bug
            raise RuntimeError(f"could not set OpenCascade setting {key!r} to {val!r}")
    writer = STEPControl_Writer()
    if writer.Transfer(shape.wrapped, STEPControl_AsIs) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise RuntimeError(f"STEP transfer failed for {path}")
    if writer.Write(str(path)) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise RuntimeError(f"STEP write failed for {path}")
    return path


def _wire(ring, x0):
    return cq.Wire.makePolygon([cq.Vector(x0, y, z) for y, z in ring], close=True)


def fin_solid(lay: Layout) -> cq.Solid:
    c = lay.spec.c
    x0 = -c / 2
    face = cq.Face.makeFromWires(_wire(lay.outer, x0), [_wire(v, x0) for v in lay.voids])
    return cq.Solid.extrudeLinear(face, cq.Vector(c, 0, 0))


def fluid_domain(lay: Layout, fin: cq.Solid):
    sp = lay.spec
    Lr = max(sp.b, lay.h)
    x0, x1 = -sp.c / 2 - sp.up * Lr, sp.c / 2 + sp.down * Lr
    Wy = sp.b + 2 * sp.side * Lr
    Hz = lay.h + 2 * sp.side * Lr
    box = cq.Solid.makeBox(x1 - x0, Wy, Hz, pnt=cq.Vector(x0, -Wy / 2, -Hz / 2))
    full = box.cut(fin)
    half_box = cq.Solid.makeBox(x1 - x0, Wy / 2, Hz, pnt=cq.Vector(x0, 0, -Hz / 2))
    half = half_box.cut(fin)
    return full, half


def write_dxf(lay: Layout, path):
    import ezdxf
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6           # metres
    msp = doc.modelspace()
    doc.layers.add("FRAME_OUTER", color=7)
    doc.layers.add("FRAME_INNER", color=8)
    doc.layers.add("CELLS", color=5)
    msp.add_lwpolyline(lay.outer, close=True, dxfattribs={"layer": "FRAME_OUTER"})
    msp.add_lwpolyline(lay.inner, close=True, dxfattribs={"layer": "FRAME_INNER"})
    for v in lay.voids:
        msp.add_lwpolyline(v, close=True, dxfattribs={"layer": "CELLS"})
    doc.saveas(path)


def summary(lay: Layout) -> dict:
    return {"params": lay.spec.to_dict(),
            "solved": {"J": lay.J, "M": lay.M, "w": lay.w, "py": lay.py, "pz": lay.pz,
                       "h": lay.h, "b_inner": lay.b_i, "h_inner": lay.h_i,
                       "phase_bottom_row": lay.i1, "q_bottom": lay.q_bot, "q_top": lay.q_top},
            "derived": lay.metrics,
            "warnings": lay.warnings}


def export(spec: FinSpec, outdir=".", fin=True, fluid=True, half=True, dxf=True,
           step_unit: str = DEFAULT_STEP_UNIT, progress=lambda msg: None) -> dict:
    t0 = time.time()
    occ_unit(step_unit)                   # fail on a bad unit before the slow build
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    progress("solving lattice")
    lay = solve(spec)
    info = summary(lay)
    info["units"] = {"model": MODEL_UNIT, "step": step_unit.strip().lower(), "dxf": "m"}
    files = []
    progress("building fin solid")
    solid = fin_solid(lay)
    info["fin_valid"] = solid.isValid()
    info["fin_volume_m3"] = solid.Volume()
    info["n_faces"] = len(solid.Faces())
    stem = spec.name or "gridfin"
    if fin:
        p = out / f"{stem}_fin.step"
        write_step(solid, p, step_unit)
        files.append(p.name)
    if fluid or half:
        progress("building fluid domain (boolean)")
        full_d, half_d = fluid_domain(lay, solid)
        info["fluid_valid"] = full_d.isValid() and half_d.isValid()
        if fluid:
            p = out / f"{stem}_fluid.step"
            write_step(full_d, p, step_unit)
            files.append(p.name)
        if half:
            p = out / f"{stem}_fluid_half.step"
            write_step(half_d, p, step_unit)
            files.append(p.name)
    if dxf:
        p = out / f"{stem}_planform.dxf"
        write_dxf(lay, p)
        files.append(p.name)
    info["files"] = files
    info["build_s"] = round(time.time() - t0, 2)
    with open(out / f"{stem}.json", "w") as f:
        json.dump(info, f, indent=2)
    progress(f"done in {info['build_s']} s")
    return info
