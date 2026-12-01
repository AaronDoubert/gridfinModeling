import json
import re

import pytest

cq = pytest.importorskip("cadquery")

from gridfin.lattice import FinSpec, solve
from gridfin.cad import export, fin_solid
from gridfin.units import STEP_UNITS


@pytest.mark.parametrize("kw", [{}, {"corner": "square", "n_span": 7}, {"theta": 40, "n_span": 13}])
def test_fin_solid_valid_and_matches_2d(kw):
    lay = solve(FinSpec(**kw))
    s = fin_solid(lay)
    assert s.isValid()
    assert s.Volume() == pytest.approx(lay.metrics["metal_area_m2"] * lay.spec.c, rel=1e-6)


def test_export_writes_everything(tmp_path):
    info = export(FinSpec(name="t", n_span=6), tmp_path)
    assert info["fin_valid"] and info["fluid_valid"]
    for f in ("t_fin.step", "t_fluid.step", "t_fluid_half.step", "t_planform.dxf", "t.json"):
        assert (tmp_path / f).stat().st_size > 0
    assert json.loads((tmp_path / "t.json").read_text())["solved"]["J"] == 6


# --------------------------------------------------------------------- units
# The model is built in metres, but a STEP file carries its own unit in the
# header and the importing CAD package scales by it.  These read the file back
# the way an importer does - declared unit x coordinate - so a header that
# disagrees with the numbers (a 4 m fin arriving as 4 mm) fails here.

SI_PREFIX = {"$": 1.0, ".MILLI.": 1e-3}


def step_unit_in_metres(path):
    """Metres per file coordinate, from the STEP LENGTH_UNIT entity."""
    text = path.read_text()
    m = re.search(r"LENGTH_UNIT\(\)[^;]*SI_UNIT\(\s*([^,]+?)\s*,\s*\.METRE\.\s*\)", text)
    assert m, "no SI metre LENGTH_UNIT in the STEP header"
    return SI_PREFIX[m.group(1)]


def step_size_in_metres(path):
    """(dx, dy, dz) of the shape in real metres, as an importer would read it."""
    text = path.read_text().replace("\n", "")
    pts = re.findall(r"CARTESIAN_POINT\(\s*'[^']*'\s*,\s*\(([^)]*)\)\)", text)
    xyz = [[float(v) for v in p.split(",")] for p in pts if p.count(",") == 2]
    assert xyz, "no points in the STEP file"
    scale = step_unit_in_metres(path)
    return tuple((max(c) - min(c)) * scale for c in zip(*xyz))


@pytest.mark.parametrize("unit", list(STEP_UNITS))
def test_step_is_written_at_its_true_size(tmp_path, unit):
    spec = FinSpec(name="u", n_span=6)
    lay = solve(spec)
    export(spec, tmp_path, fluid=False, half=False, dxf=False, step_unit=unit)
    dx, dy, dz = step_size_in_metres(tmp_path / "u_fin.step")
    assert dx == pytest.approx(spec.c, rel=1e-9)      # chord along x
    assert dy == pytest.approx(spec.b, rel=1e-9)      # span along y
    assert dz == pytest.approx(lay.h, rel=1e-9)       # snapped height along z


def test_step_header_declares_the_unit_asked_for(tmp_path):
    for unit, metres in (("m", 1.0), ("mm", 1e-3)):
        export(FinSpec(name="u", n_span=6), tmp_path,
               fluid=False, half=False, dxf=False, step_unit=unit)
        assert step_unit_in_metres(tmp_path / "u_fin.step") == pytest.approx(metres)


def test_fluid_domain_step_uses_the_same_unit(tmp_path):
    spec = FinSpec(name="u", n_span=6)
    lay = solve(spec)
    export(spec, tmp_path, dxf=False, step_unit="mm")
    width = spec.b + 2 * spec.side * max(spec.b, lay.h)
    for f in ("u_fluid.step", "u_fluid_half.step"):
        assert step_unit_in_metres(tmp_path / f) == pytest.approx(1e-3)
    assert step_size_in_metres(tmp_path / "u_fluid.step")[1] == pytest.approx(width, rel=1e-9)


def test_export_records_the_units_it_used(tmp_path):
    info = export(FinSpec(name="u", n_span=6), tmp_path,
                  fluid=False, half=False, step_unit="mm")
    assert info["units"] == {"model": "m", "step": "mm", "dxf": "m"}
    assert json.loads((tmp_path / "u.json").read_text())["units"]["step"] == "mm"


def test_a_bad_unit_is_refused_before_anything_is_written(tmp_path):
    with pytest.raises(ValueError, match="unknown STEP unit"):
        export(FinSpec(name="u", n_span=6), tmp_path, step_unit="furlong")
    assert list(tmp_path.iterdir()) == []
