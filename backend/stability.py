"""Pre-solve geometry, load, rigidity, and kinematic stability validation."""

from __future__ import annotations

from dataclasses import dataclass
import math

from .models import BeamSolveRequest


@dataclass
class StabilityReport:
    is_valid: bool
    is_stable: bool
    dsi: int | None  # Degree of static indeterminacy (None if unstable)
    title: str | None = None
    detail: str | None = None
    actionable_fix: str | None = None
    errors: list[str] | None = None


def analyze_stability(req: BeamSolveRequest) -> StabilityReport:
    """Validate geometry, loads, zoned EI, and kinematic stability."""
    L = req.length
    errors: list[str] = []

    if not math.isfinite(L) or L <= 0:
        return StabilityReport(
            is_valid=False,
            is_stable=False,
            dsi=None,
            title="Invalid Beam Length",
            detail="Beam span L must be a positive finite number.",
            actionable_fix="Enter a beam length greater than 0.",
            errors=["Beam length L must be positive."],
        )

    # Validate supports
    sorted_sups = sorted(req.supports, key=lambda s: s.x)
    for idx, s in enumerate(req.supports):
        if not math.isfinite(s.x) or s.x < -1e-9 or s.x > L + 1e-9:
            errors.append(f"Support #{idx + 1} ({s.type}): Location x={s.x:g} must lie within [0, {L:g}].")
        if s.type == "spring":
            if s.k is None or not math.isfinite(s.k) or s.k <= 0:
                errors.append(f"Support #{idx + 1} (Spring): Positive stiffness k is required.")
        if req.enable_settlement and s.type == "hinge" and abs(s.settlement) > 1e-12:
            errors.append(f"Support #{idx + 1} (Internal Hinge): Settlement cannot be applied to an internal hinge.")

    for i in range(len(sorted_sups) - 1):
        if math.isclose(sorted_sups[i].x, sorted_sups[i + 1].x, abs_tol=1e-9):
            errors.append(f"Duplicate supports at x={sorted_sups[i].x:g} make the system singular.")

    # Validate loads
    for idx, ld in enumerate(req.loads):
        if not math.isfinite(ld.mag):
            errors.append(f"Load #{idx + 1} ({ld.type}): Magnitude is required.")
        if not math.isfinite(ld.start) or ld.start < -1e-9 or ld.start > L + 1e-9:
            errors.append(f"Load #{idx + 1} ({ld.type}): Start position must be within [0, {L:g}].")
        if ld.type in ("udl", "uvl"):
            if ld.end is None or not math.isfinite(ld.end):
                errors.append(f"Load #{idx + 1} ({ld.type.upper()}): End position is required.")
            elif ld.end <= ld.start + 1e-9 or ld.end > L + 1e-9:
                errors.append(f"Load #{idx + 1} ({ld.type.upper()}): End position must satisfy Start < End ≤ {L:g}.")
        if ld.type == "uvl" and (ld.end_mag is None or not math.isfinite(ld.end_mag)):
            errors.append(f"Load #{idx + 1} (UVL): End magnitude is required.")

    # Validate rigidity zones if zoned
    if req.rigidity.mode == "zoned":
        zones = sorted(req.rigidity.zones, key=lambda z: z.start)
        if not zones:
            errors.append("Zoned EI requires at least one zone spanning 0 to L.")
        else:
            cursor = 0.0
            for zi, z in enumerate(zones):
                if z.value <= 0 or not math.isfinite(z.value):
                    errors.append(f"Zone #{zi + 1}: Stiffness value must be positive.")
                if z.end <= z.start + 1e-9:
                    errors.append(f"Zone #{zi + 1}: End must be greater than Start.")
                if not math.isclose(z.start, cursor, abs_tol=1e-6):
                    errors.append(f"Zoned EI intervals must be contiguous from 0 to {L:g} (gap/overlap near {cursor:g}).")
                cursor = z.end
            if not math.isclose(cursor, L, abs_tol=1e-6):
                errors.append(f"Zoned EI intervals must end at L = {L:g} (currently ends at {cursor:g}).")
        if req.rigidity.zoned_type == "exact_inertia" and req.rigidity.E <= 0:
            errors.append("Base Elastic Modulus E must be positive.")
    elif req.rigidity.mode == "constant":
        if req.rigidity.constant_ei <= 0:
            errors.append("Constant EI must be positive.")
    else:
        if req.rigidity.E <= 0:
            errors.append("Elastic Modulus E must be positive.")

    if errors:
        return StabilityReport(
            is_valid=False,
            is_stable=False,
            dsi=None,
            title="Input Validation Error",
            detail=errors[0],
            actionable_fix="Correct the highlighted input values before solving.",
            errors=errors,
        )

    # Kinematic stability analysis
    restraints = 0
    restraint_positions: list[float] = []
    has_fixed = False
    hinges: list[float] = []

    for s in sorted_sups:
        if s.type in ("pin", "roller", "spring"):
            restraints += 1
            restraint_positions.append(s.x)
        elif s.type == "fixed":
            restraints += 2
            restraint_positions.append(s.x)
            has_fixed = True
        elif s.type == "hinge":
            hinges.append(s.x)

    c = len(hinges)
    if restraints == 0:
        return StabilityReport(
            is_valid=True,
            is_stable=False,
            dsi=None,
            title="Kinematic Instability: Unsupported Beam",
            detail="The beam has no vertical or rotational supports (0 reaction components).",
            actionable_fix="Add at least two vertical supports (e.g., Pin and Roller) or one Fixed support.",
        )

    # Single-point pivot: all vertical restraints at one location and no Fixed support
    unique_restraint_x = {round(x, 8) for x in restraint_positions}
    if len(unique_restraint_x) == 1 and not has_fixed:
        return StabilityReport(
            is_valid=True,
            is_stable=False,
            dsi=None,
            title="Kinematic Instability: Single-Point Pivot Mechanism",
            detail=(
                f"All support reaction(s) act at x = {restraint_positions[0]:g} with no rotational restraint "
                "(no Fixed support), allowing free rigid-body rotation."
            ),
            actionable_fix="Add a second support at a different location or change this support to Fixed.",
        )

    # Internal hinge at an end of the beam acts as a free rotation / invalid release
    for hx in hinges:
        if math.isclose(hx, 0.0, abs_tol=1e-9) or math.isclose(hx, L, abs_tol=1e-9):
            return StabilityReport(
                is_valid=True,
                is_stable=False,
                dsi=None,
                title="Invalid Internal Hinge Location",
                detail=f"An internal hinge cannot be placed directly at the beam end (x = {hx:g}).",
                actionable_fix="Move the internal hinge strictly inside (0, L) or remove it.",
            )

    if restraints - c < 2:
        return StabilityReport(
            is_valid=True,
            is_stable=False,
            dsi=None,
            title="Kinematic Instability: Excessive Internal Hinges (Kinematic Mechanism)",
            detail=(
                f"The structure has {restraints} reaction component(s) and {c} internal hinge(s), "
                f"yielding r - c = {restraints - c} < 2. Each hinge releases bending moment (M = 0), "
                "creating more degrees of freedom than available restraints."
            ),
            actionable_fix=(
                f"Remove {2 - (restraints - c)} internal hinge(s) or add {2 - (restraints - c)} "
                "additional support reaction(s) to stabilize the mechanism."
            ),
        )

    # Check isolated hinged sub-spans for local rigid-body mechanisms:
    # A sub-segment bounded by hinges (or one free end + one hinge) needs enough restraints.
    boundaries = [0.0] + hinges + [L]
    for i in range(len(boundaries) - 1):
        a, b = boundaries[i], boundaries[i + 1]
        left_hinged = i > 0
        right_hinged = i < len(boundaries) - 2
        seg_sups = [s for s in sorted_sups if s.type != "hinge" and a - 1e-9 <= s.x <= b + 1e-9]
        seg_r = sum(2 if s.type == "fixed" else 1 for s in seg_sups)
        # An interior hinge-to-hinge segment needs at least 1 support (wait: actually
        # a free-to-hinge end segment like [hinge, L] needs at least 1 support;
        # a double-hinged interior segment with 0 supports can rotate/collapse if not clamped).
        if left_hinged and right_hinged and seg_r == 0:
            return StabilityReport(
                is_valid=True,
                is_stable=False,
                dsi=None,
                title="Kinematic Instability: Unsupported Hinged Span",
                detail=f"The interior segment ({a:g}, {b:g}) between two internal hinges has no supports.",
                actionable_fix=f"Add a support inside ({a:g}, {b:g}) or remove one of the bounding internal hinges.",
            )
        if (left_hinged ^ right_hinged) and seg_r == 0:
            return StabilityReport(
                is_valid=True,
                is_stable=False,
                dsi=None,
                title="Kinematic Instability: Unsupported Cantilevered Hinge Segment",
                detail=f"The hinged end segment ({a:g}, {b:g}) has no support and will rotate freely about the hinge.",
                actionable_fix=f"Add a support on ({a:g}, {b:g}) or remove the internal hinge.",
            )

    dsi = restraints - c - 2
    return StabilityReport(
        is_valid=True,
        is_stable=True,
        dsi=dsi,
    )
