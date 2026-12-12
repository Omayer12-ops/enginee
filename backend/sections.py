"""Cross-section geometric properties and flexural/shear stress calculations."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Literal

from .units import UnitSystem

ShapeType = Literal["rectangle", "circle", "hollow_pipe", "ibeam", "custom"]


@dataclass(frozen=True)
class SectionProperties:
    """Geometric properties in the active unit system's small_length (mm or in)."""

    shape: ShapeType
    area: float
    I: float          # Moment of inertia about neutral axis (mm^4 or in^4)
    c: float          # Distance from neutral axis to extreme fiber (mm or in)
    Q: float          # First moment of area at neutral axis (mm^3 or in^3)
    b_na: float       # Width at the neutral axis (mm or in)
    description: str


def compute_section_properties(shape: ShapeType, params: dict[str, float]) -> SectionProperties:
    """Compute I, c, Q, b_na, and area for supported structural cross-sections."""
    if shape == "rectangle":
        b = float(params.get("width", 0.0))
        h = float(params.get("height", 0.0))
        if b <= 0 or h <= 0:
            raise ValueError("Rectangle width and height must both be positive.")
        area = b * h
        inertia = (b * (h ** 3)) / 12.0
        c = h / 2.0
        q_na = (b * (h ** 2)) / 8.0
        return SectionProperties(
            shape="rectangle",
            area=area,
            I=inertia,
            c=c,
            Q=q_na,
            b_na=b,
            description=f"Rectangle ({b:g} × {h:g})",
        )

    if shape == "circle":
        d = float(params.get("diameter", 0.0))
        if d <= 0:
            raise ValueError("Solid circle diameter must be positive.")
        r = d / 2.0
        area = math.pi * (r ** 2)
        inertia = (math.pi * (d ** 4)) / 64.0
        # Semicircle centroid from center = 4r/(3*pi), area = pi*r^2/2 => Q = (2/3)*r^3
        q_na = (2.0 / 3.0) * (r ** 3)
        return SectionProperties(
            shape="circle",
            area=area,
            I=inertia,
            c=r,
            Q=q_na,
            b_na=d,
            description=f"Solid Circle (D = {d:g})",
        )

    if shape == "hollow_pipe":
        do = float(params.get("outer_diameter", 0.0))
        di = float(params.get("inner_diameter", 0.0))
        if do <= 0 or di < 0 or di >= do:
            raise ValueError("Hollow pipe requires 0 ≤ Inner Diameter < Outer Diameter.")
        ro = do / 2.0
        ri = di / 2.0
        area = math.pi * (ro ** 2 - ri ** 2)
        inertia = (math.pi * (do ** 4 - di ** 4)) / 64.0
        q_na = (2.0 / 3.0) * (ro ** 3 - ri ** 3)
        b_na = do - di
        return SectionProperties(
            shape="hollow_pipe",
            area=area,
            I=inertia,
            c=ro,
            Q=q_na,
            b_na=b_na,
            description=f"Hollow Pipe (Do = {do:g}, Di = {di:g})",
        )

    if shape == "ibeam":
        bf = float(params.get("flange_width", 0.0))
        h = float(params.get("total_height", 0.0))
        tf = float(params.get("flange_thickness", 0.0))
        tw = float(params.get("web_thickness", 0.0))
        if bf <= 0 or h <= 0 or tf <= 0 or tw <= 0:
            raise ValueError("All I-Beam dimensions must be positive.")
        if 2.0 * tf >= h:
            raise ValueError("I-Beam requires 2 × flange thickness < total height.")
        if tw > bf:
            raise ValueError("I-Beam requires web thickness ≤ flange width.")
        hw = h - 2.0 * tf
        area = 2.0 * bf * tf + hw * tw
        inertia = (bf * (h ** 3) - (bf - tw) * (hw ** 3)) / 12.0
        c = h / 2.0
        # Q at neutral axis = flange contribution + half-web contribution
        q_flange = (bf * tf) * (h / 2.0 - tf / 2.0)
        q_web = (tw * (hw / 2.0)) * (hw / 4.0)
        q_na = q_flange + q_web
        return SectionProperties(
            shape="ibeam",
            area=area,
            I=inertia,
            c=c,
            Q=q_na,
            b_na=tw,
            description=f"I-Beam ({bf:g} × {h:g}, tf={tf:g}, tw={tw:g})",
        )

    if shape == "custom":
        inertia = float(params.get("I", 0.0))
        c = float(params.get("c", 0.0))
        q_na = float(params.get("Q", 0.0))
        b_na = float(params.get("b", 0.0))
        if inertia <= 0:
            raise ValueError("Custom Moment of Inertia I must be positive.")
        if c < 0 or q_na < 0 or b_na < 0:
            raise ValueError("Custom section parameters c, Q, and b cannot be negative.")
        return SectionProperties(
            shape="custom",
            area=0.0,
            I=inertia,
            c=c,
            Q=q_na,
            b_na=b_na,
            description=f"Custom Section (I = {inertia:g})",
        )

    raise ValueError(f"Unsupported cross-section shape: {shape!r}")


def compute_stresses(
    max_abs_moment: float,
    max_abs_shear: float,
    section: SectionProperties | None,
    units: UnitSystem,
) -> dict[str, object]:
    """Compute maximum flexural stress (sigma = M*c/I) and shear stress (tau = V*Q/(I*b))."""
    if section is None:
        return {
            "available": False,
            "reason": "Select a cross-section (Separate E & I) to compute bending and shear stresses.",
        }

    sigma_max = None
    if section.c > 0 and section.I > 0:
        sigma_max = (max_abs_moment * section.c / section.I) * units.bending_stress_factor

    tau_max = None
    if section.Q > 0 and section.b_na > 0 and section.I > 0:
        tau_max = (max_abs_shear * section.Q / (section.I * section.b_na)) * units.shear_stress_factor

    tau_avg_web = None
    if section.area > 0:
        # Average shear stress V/A for quick reference (for I-beam/rect comparison)
        tau_avg_web = (max_abs_shear / section.area) * units.shear_stress_factor

    section_modulus = (section.I / section.c) if section.c > 0 else None

    return {
        "available": True,
        "shape": section.shape,
        "description": section.description,
        "I": section.I,
        "c": section.c,
        "Q": section.Q,
        "b_na": section.b_na,
        "area": section.area,
        "section_modulus_S": section_modulus,
        "max_abs_moment": max_abs_moment,
        "max_abs_shear": max_abs_shear,
        "sigma_max": sigma_max,
        "tau_max": tau_max,
        "tau_avg": tau_avg_web,
        "stress_unit": units.stress,
        "small_unit": units.small_length,
        "inertia_unit": units.inertia,
        "first_moment_unit": units.first_moment,
        "moment_unit": units.moment,
        "force_unit": units.force,
    }
