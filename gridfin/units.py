"""Length units for export.

Every length inside this package is in metres - `FinSpec`, `Layout`, the
`*_m` metrics and the DXF all agree on that.  A STEP file does not carry that
assumption: it declares its own unit in the header, and the importing CAD
package scales the coordinates by it.  So the unit written there has to be
stated explicitly, which is what these names are for.

Kept in its own module so the GUI can offer the list at start-up without
importing `cad.py`, which pulls in CadQuery / OpenCascade and costs seconds.
"""
from __future__ import annotations

MODEL_UNIT = "m"                 # the unit every number in this package is in

# name shown to the user -> OpenCascade unit name (`write.step.unit`).
# Metres keeps every output in one system; millimetres is what most CAD
# packages expect, and both are written as a plain SI_UNIT in the header.
STEP_UNITS = {"m": "M", "mm": "MM"}
DEFAULT_STEP_UNIT = "m"          # matches the DXF and the JSON, and CFD in metres


def occ_unit(name: str) -> str:
    """'mm' -> 'MM'.  Raises ValueError on anything else, before any CAD work."""
    try:
        return STEP_UNITS[str(name).strip().lower()]
    except KeyError:
        raise ValueError(f"unknown STEP unit {name!r}; "
                         f"use one of {', '.join(STEP_UNITS)}") from None
