"""Exact rational symbolic + numerical Euler-Bernoulli 1D beam solver.

Sign Convention (consistent with beamsolver.app):
  - x               : 0 at left end, positive rightward to L
  - Applied loads   : Point(P), UDL(w), UVL(w1, w2) positive DOWNWARD
  - Applied moments : Moment(M) positive CLOCKWISE (+M jump in sagging M(x))
  - Support R_y     : vertical reaction force positive UPWARD
  - Support M_r     : fixed-end reaction moment positive CLOCKWISE in jump eq
                      (so CCW wall reaction at x=0 has M_r < 0, matching M(0+) < 0)
  - Shear V(x)      : left-up / right-down positive (dV/dx = -w(x))
  - Bending M(x)    : sagging positive (dM/dx = +V(x), EI*y'' = +M(x))
  - Slope theta(x)  : y'(x), positive UPWARD-RIGHTWARD (CCW)
  - Deflection y(x) : positive UPWARD (downward deflection is negative)
  - Settlement      : positive DOWNWARD (prescribed displacement y = -settlement)
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import math
from typing import Any

import numpy as np
import sympy as sp

from .models import BeamSolveRequest, LoadItem, SupportItem
from .sections import SectionProperties, compute_section_properties, compute_stresses
from .stability import StabilityReport, analyze_stability
from .units import UnitSystem, get_unit_system


def to_rational(val: float, max_denom: int = 10_000_000) -> sp.Rational:
    """Convert a Python float cleanly to an exact SymPy Rational, snapping repeating decimals like 1/3."""
    if abs(val) < 1e-14:
        return sp.Integer(0)
    try:
        exact = Fraction(str(val))
        if exact.denominator <= 10_000:
            return sp.Rational(exact.numerator, exact.denominator)
    except Exception:
        pass
    snapped = Fraction(val).limit_denominator(100_000)
    if abs(float(snapped) - val) <= 1e-9 * max(1.0, abs(val)):
        return sp.Rational(snapped.numerator, snapped.denominator)
    frac = Fraction(val).limit_denominator(max_denom)
    return sp.Rational(frac.numerator, frac.denominator)


@dataclass
class SegmentPoly:
    """Exact rational polynomial segment on [a, b] in local coordinate t = x - a."""

    index: int
    a: sp.Rational
    b: sp.Rational
    ei: sp.Rational
    ei_mult: sp.Rational  # Relative to EI_base
    w0: sp.Rational       # Load at t=0 (downward +)
    slope_w: sp.Rational  # dw/dx (downward +)
    V_left: sp.Expr
    M_left: sp.Expr
    theta_left: sp.Expr
    delta_left: sp.Expr

    @property
    def h(self) -> sp.Rational:
        return self.b - self.a

    def w_expr(self, x_sym: sp.Symbol) -> sp.Expr:
        t = x_sym - self.a
        return sp.expand(self.w0 + self.slope_w * t)

    def V_expr(self, x_sym: sp.Symbol) -> sp.Expr:
        t = x_sym - self.a
        return sp.expand(self.V_left - self.w0 * t - sp.Rational(1, 2) * self.slope_w * t**2)

    def M_expr(self, x_sym: sp.Symbol) -> sp.Expr:
        t = x_sym - self.a
        return sp.expand(
            self.M_left
            + self.V_left * t
            - sp.Rational(1, 2) * self.w0 * t**2
            - sp.Rational(1, 6) * self.slope_w * t**3
        )

    def theta_expr(self, x_sym: sp.Symbol) -> sp.Expr:
        t = x_sym - self.a
        return sp.expand(
            self.theta_left
            + (
                self.M_left * t
                + sp.Rational(1, 2) * self.V_left * t**2
                - sp.Rational(1, 6) * self.w0 * t**3
                - sp.Rational(1, 24) * self.slope_w * t**4
            )
            / self.ei
        )

    def delta_expr(self, x_sym: sp.Symbol) -> sp.Expr:
        t = x_sym - self.a
        return sp.expand(
            self.delta_left
            + self.theta_left * t
            + (
                sp.Rational(1, 2) * self.M_left * t**2
                + sp.Rational(1, 6) * self.V_left * t**3
                - sp.Rational(1, 24) * self.w0 * t**4
                - sp.Rational(1, 120) * self.slope_w * t**5
            )
            / self.ei
        )

    def eval_point(self, x_val: float) -> tuple[float, float, float, float]:
        """Fast numeric evaluation at x_val in [a, b]."""
        t = float(x_val) - float(self.a)
        ei = float(self.ei)
        v_l = float(self.V_left)
        m_l = float(self.M_left)
        th_l = float(self.theta_left)
        de_l = float(self.delta_left)
        w0 = float(self.w0)
        sw = float(self.slope_w)
        V = v_l - w0 * t - 0.5 * sw * (t ** 2)
        M = m_l + v_l * t - 0.5 * w0 * (t ** 2) - (1.0 / 6.0) * sw * (t ** 3)
        th = th_l + (m_l * t + 0.5 * v_l * (t ** 2) - (1.0 / 6.0) * w0 * (t ** 3) - (1.0 / 24.0) * sw * (t ** 4)) / ei
        de = de_l + th_l * t + (0.5 * m_l * (t ** 2) + (1.0 / 6.0) * v_l * (t ** 3) - (1.0 / 24.0) * w0 * (t ** 4) - (1.0 / 120.0) * sw * (t ** 5)) / ei
        return V, M, th, de


@dataclass
class SolvedBeam:
    request: BeamSolveRequest
    units: UnitSystem
    stability: StabilityReport
    section: SectionProperties | None
    ei_base: sp.Rational
    ei_display: str
    is_zoned: bool
    nodes: list[sp.Rational]
    segments: list[SegmentPoly]
    support_results: list[dict[str, Any]]
    extremes: dict[str, dict[str, float]]
    chart_data: dict[str, Any]
    stress_result: dict[str, Any]
    has_hinge: bool
    has_spring: bool
    has_settlement: bool
    hinge_slopes: dict[float, tuple[float, float]]
    equilibrium_residual: tuple[float, float]


def resolve_rigidity(
    req: BeamSolveRequest, units: UnitSystem
) -> tuple[sp.Rational, list[tuple[sp.Rational, sp.Rational, sp.Rational, sp.Rational]], SectionProperties | None, str]:
    """Resolve EI_base, zoned segments [(a, b, EI, mult)], optional SectionProperties, and summary string."""
    L_rat = to_rational(req.length)
    rig = req.rigidity

    if rig.mode == "constant":
        ei_val = to_rational(rig.constant_ei)
        return ei_val, [(sp.Integer(0), L_rat, ei_val, sp.Integer(1))], None, f"{float(ei_val):,.2f} {units.ei}"

    if rig.mode == "separate":
        sec = compute_section_properties(rig.shape, rig.shape_params)
        e_rat = to_rational(rig.E)
        i_rat = to_rational(sec.I)
        fac = to_rational(units.ei_from_e_i_factor, max_denom=1_000_000_000)
        ei_val = e_rat * i_rat * fac
        return ei_val, [(sp.Integer(0), L_rat, ei_val, sp.Integer(1))], sec, f"{float(ei_val):,.2f} {units.ei}"

    # Non-prismatic (Zoned EI)
    zones = sorted(rig.zones, key=lambda z: z.start)
    if rig.zoned_type == "multiplier":
        ei_base = sp.Integer(1)
        zone_list = [
            (to_rational(z.start), to_rational(z.end), to_rational(z.value), to_rational(z.value))
            for z in zones
        ]
        return ei_base, zone_list, None, "Zoned (Relative EI)"
    else:
        e_rat = to_rational(rig.E)
        fac = to_rational(units.ei_from_e_i_factor, max_denom=1_000_000_000)
        eis = [e_rat * to_rational(z.value) * fac for z in zones]
        ei_base = min(eis)
        zone_list = [
            (to_rational(z.start), to_rational(z.end), ei_z, ei_z / ei_base)
            for z, ei_z in zip(zones, eis)
        ]
        return ei_base, zone_list, None, "Zoned (Exact Inertia)"


def _distributed_load_on_interval(
    loads: list[LoadItem], a: sp.Rational, b: sp.Rational
) -> tuple[sp.Rational, sp.Rational]:
    """Sum linear distributed load w(t) = w0 + slope_w * (x - a) on [a, b]."""
    w0 = sp.Integer(0)
    slope_w = sp.Integer(0)
    mid = (a + b) / 2
    for ld in loads:
        if ld.type == "udl":
            ls = to_rational(ld.start)
            le = to_rational(ld.end or ld.start)
            if ls <= mid <= le:
                w0 += to_rational(ld.mag)
        elif ld.type == "uvl":
            ls = to_rational(ld.start)
            le = to_rational(ld.end or ld.start)
            if ls <= mid <= le:
                w1 = to_rational(ld.mag)
                w2 = to_rational(ld.end_mag if ld.end_mag is not None else ld.mag)
                s = (w2 - w1) / (le - ls)
                w0 += w1 + s * (a - ls)
                slope_w += s
    return w0, slope_w


def _find_roots_cubic_or_bisect(func, a: float, b: float, n_sub: int = 80) -> list[float]:
    """Find all interior sign-change roots of func on (a, b)."""
    if b - a <= 1e-12:
        return []
    eps = min(1e-9 * (b - a), 1e-10)
    xs = np.linspace(a + eps, b - eps, n_sub)
    vals = [float(func(x)) for x in xs]
    roots: list[float] = []
    for i in range(len(xs) - 1):
        f1, f2 = vals[i], vals[i + 1]
        if abs(f1) < 1e-13:
            roots.append(float(xs[i]))
        elif f1 * f2 < 0.0:
            lo, hi = float(xs[i]), float(xs[i + 1])
            flo = f1
            for _ in range(55):
                mid = 0.5 * (lo + hi)
                fm = float(func(mid))
                if abs(fm) < 1e-14 or (hi - lo) < 1e-13:
                    lo = hi = mid
                    break
                if flo * fm <= 0.0:
                    hi = mid
                else:
                    lo, flo = mid, fm
            roots.append(0.5 * (lo + hi))
    return roots


def solve_beam(req: BeamSolveRequest) -> SolvedBeam:
    """Validate and solve any 1D Euler-Bernoulli beam via exact rational segment equations."""
    units = get_unit_system(req.unit_system)
    stability = analyze_stability(req)
    if not stability.is_valid or not stability.is_stable:
        raise ValueError(f"{stability.title}: {stability.detail}")

    ei_base, zones, section, ei_display = resolve_rigidity(req, units)
    L_rat = to_rational(req.length)

    # Collect all breakpoints as exact Rationals
    bp_set: set[sp.Rational] = {sp.Integer(0), L_rat}
    sorted_supports = sorted(req.supports, key=lambda s: s.x)
    sup_by_node: dict[sp.Rational, tuple[int, SupportItem]] = {}
    for idx, sup in enumerate(sorted_supports):
        xr = to_rational(sup.x)
        bp_set.add(xr)
        sup_by_node[xr] = (idx, sup)

    for ld in req.loads:
        bp_set.add(to_rational(ld.start))
        if ld.end is not None and ld.type in ("udl", "uvl"):
            bp_set.add(to_rational(ld.end))

    for za, zb, _, _ in zones:
        bp_set.add(za)
        bp_set.add(zb)

    nodes = sorted(bp_set)
    n_seg = len(nodes) - 1

    # Symbolic unknowns: delta_0, theta_0, plus support reactions & hinge slope jumps
    delta_0 = sp.Symbol("_delta0")
    theta_0 = sp.Symbol("_theta0")
    unknown_syms: list[sp.Symbol] = [delta_0, theta_0]
    unknown_meta: list[dict[str, Any]] = []

    sup_force_sym: dict[int, sp.Symbol] = {}
    sup_moment_sym: dict[int, sp.Symbol] = {}
    hinge_jump_sym: dict[int, sp.Symbol] = {}

    for idx, sup in enumerate(sorted_supports):
        if sup.type in ("pin", "roller", "spring"):
            sym = sp.Symbol(f"_R{idx}")
            unknown_syms.append(sym)
            sup_force_sym[idx] = sym
            unknown_meta.append({"kind": "force", "sup_idx": idx, "support": sup, "sym": sym})
        elif sup.type == "fixed":
            sym_r = sp.Symbol(f"_R{idx}")
            sym_m = sp.Symbol(f"_M{idx}")
            unknown_syms.extend([sym_r, sym_m])
            sup_force_sym[idx] = sym_r
            sup_moment_sym[idx] = sym_m
            unknown_meta.append({"kind": "force", "sup_idx": idx, "support": sup, "sym": sym_r})
            unknown_meta.append({"kind": "moment", "sup_idx": idx, "support": sup, "sym": sym_m})
        elif sup.type == "hinge":
            sym_dth = sp.Symbol(f"_dth{idx}")
            unknown_syms.append(sym_dth)
            hinge_jump_sym[idx] = sym_dth

    # Pre-group point loads & applied moments at exact nodes
    point_at_node: dict[sp.Rational, sp.Rational] = {}
    moment_at_node: dict[sp.Rational, list[LoadItem]] = {}
    for ld in req.loads:
        xr = to_rational(ld.start)
        if ld.type == "point":
            point_at_node[xr] = point_at_node.get(xr, sp.Integer(0)) + to_rational(ld.mag)
        elif ld.type == "moment":
            moment_at_node.setdefault(xr, []).append(ld)

    # Propagate symbolic states across all nodes & segments
    V_cur: sp.Expr = sp.Integer(0)
    M_cur: sp.Expr = sp.Integer(0)
    theta_cur: sp.Expr = theta_0
    delta_cur: sp.Expr = delta_0

    equations: list[sp.Expr] = []
    seg_records: list[dict[str, Any]] = []
    node_states_sym: dict[sp.Rational, dict[str, sp.Expr]] = {}

    for k, xk in enumerate(nodes):
        V_before = V_cur
        M_before = M_cur
        theta_before = theta_cur
        delta_before = delta_cur

        # External loads at node xk
        P_k = point_at_node.get(xk, sp.Integer(0))
        moments_k = moment_at_node.get(xk, [])
        M_app_total = sum((to_rational(m.mag) for m in moments_k), sp.Integer(0))

        # Support jumps and boundary conditions at node xk
        R_k: sp.Expr = sp.Integer(0)
        Mr_k: sp.Expr = sp.Integer(0)
        dth_k: sp.Expr = sp.Integer(0)

        if xk in sup_by_node:
            s_idx, sup = sup_by_node[xk]
            settle = to_rational(sup.settlement) if req.enable_settlement else sp.Integer(0)

            if sup.type in ("pin", "roller"):
                R_k = sup_force_sym[s_idx]
                equations.append(delta_before + settle)  # delta = -settlement
            elif sup.type == "spring":
                R_k = sup_force_sym[s_idx]
                k_rat = to_rational(sup.k or 1.0)
                # R = k * (-settle - delta) => delta + R/k + settle = 0
                equations.append(delta_before + R_k / k_rat + settle)
            elif sup.type == "fixed":
                R_k = sup_force_sym[s_idx]
                Mr_k = sup_moment_sym[s_idx]
                equations.append(delta_before + settle)
                equations.append(theta_before)
            elif sup.type == "hinge":
                dth_k = hinge_jump_sym[s_idx]
                # Determine which side of the hinge has zero internal moment
                has_left_moment = any(m.apply_to == "left" for m in moments_k)
                has_right_moment = any(m.apply_to in ("right", "auto") for m in moments_k)
                if has_left_moment and not has_right_moment:
                    # Applied moment sits on left face => M(x+) = 0
                    equations.append(M_before + M_app_total)
                else:
                    # Standard or apply_to == right => M(x-) = 0
                    equations.append(M_before)

        V_after = V_before + R_k - P_k
        M_after = M_before + Mr_k + M_app_total
        theta_after = theta_before + dth_k
        delta_after = delta_before

        node_states_sym[xk] = {
            "V_left": V_before,
            "V_right": V_after,
            "M_left": M_before,
            "M_right": M_after,
            "theta_left": theta_before,
            "theta_right": theta_after,
            "delta": delta_after,
        }

        if k < n_seg:
            a = nodes[k]
            b = nodes[k + 1]
            h = b - a
            mid = (a + b) / 2
            ei_seg = ei_base
            ei_mult = sp.Integer(1)
            for za, zb, zei, zmult in zones:
                if za <= mid <= zb:
                    ei_seg = zei
                    ei_mult = zmult
                    break

            w0, sw = _distributed_load_on_interval(req.loads, a, b)

            seg_records.append(
                {
                    "index": k,
                    "a": a,
                    "b": b,
                    "ei": ei_seg,
                    "ei_mult": ei_mult,
                    "w0": w0,
                    "slope_w": sw,
                    "V_left": V_after,
                    "M_left": M_after,
                    "theta_left": theta_after,
                    "delta_left": delta_after,
                }
            )

            # Advance to end of segment b
            V_cur = V_after - w0 * h - sp.Rational(1, 2) * sw * h**2
            M_cur = M_after + V_after * h - sp.Rational(1, 2) * w0 * h**2 - sp.Rational(1, 6) * sw * h**3
            theta_cur = theta_after + (
                M_after * h
                + sp.Rational(1, 2) * V_after * h**2
                - sp.Rational(1, 6) * w0 * h**3
                - sp.Rational(1, 24) * sw * h**4
            ) / ei_seg
            delta_cur = delta_after + theta_after * h + (
                sp.Rational(1, 2) * M_after * h**2
                + sp.Rational(1, 6) * V_after * h**3
                - sp.Rational(1, 24) * w0 * h**4
                - sp.Rational(1, 120) * sw * h**5
            ) / ei_seg
        else:
            # Right boundary (x = L+): equilibrium requires V(L+) = 0 and M(L+) = 0
            equations.append(V_after)
            equations.append(M_after)

    # Assemble linear system A * u = b in exact SymPy Rational arithmetic
    A_mat, b_vec = sp.linear_eq_to_matrix(equations, unknown_syms)
    if A_mat.rows != A_mat.cols:
        raise ValueError(f"System matrix mismatch ({A_mat.rows}x{A_mat.cols}): check support layout.")
    if A_mat.det() == 0:
        raise ValueError("Kinematic Instability: beam stiffness/equilibrium system is singular.")

    sol_vec = A_mat.LUsolve(b_vec)
    subs_map = {sym: sp.nsimplify(val, rational=True) if not isinstance(val, sp.Rational) else val for sym, val in zip(unknown_syms, sol_vec)}

    # Build solved segments
    segments: list[SegmentPoly] = []
    for rec in seg_records:
        segments.append(
            SegmentPoly(
                index=rec["index"],
                a=rec["a"],
                b=rec["b"],
                ei=rec["ei"],
                ei_mult=rec["ei_mult"],
                w0=rec["w0"],
                slope_w=rec["slope_w"],
                V_left=sp.simplify(rec["V_left"].subs(subs_map)),
                M_left=sp.simplify(rec["M_left"].subs(subs_map)),
                theta_left=sp.simplify(rec["theta_left"].subs(subs_map)),
                delta_left=sp.simplify(rec["delta_left"].subs(subs_map)),
            )
        )

    # Build support / node table results
    support_results: list[dict[str, Any]] = []
    hinge_slopes: dict[float, tuple[float, float]] = {}

    for idx, sup in enumerate(sorted_supports):
        xr = to_rational(sup.x)
        st = node_states_sym[xr]
        v_l = float(st["V_left"].subs(subs_map))
        v_r = float(st["V_right"].subs(subs_map))
        m_l = float(st["M_left"].subs(subs_map))
        m_r = float(st["M_right"].subs(subs_map))
        th_l = float(st["theta_left"].subs(subs_map))
        th_r = float(st["theta_right"].subs(subs_map))
        de = float(st["delta"].subs(subs_map))

        ry_sym = sup_force_sym.get(idx)
        mr_sym = sup_moment_sym.get(idx)
        ry_rat = subs_map[ry_sym] if ry_sym is not None else sp.Integer(0)
        mr_rat = subs_map[mr_sym] if mr_sym is not None else sp.Integer(0)

        if sup.type == "hinge":
            hinge_slopes[float(xr)] = (th_l, th_r)

        # Internal V_int / M_int display: use right face for x=0, left face for x=L, or active face
        v_int = v_r if idx == 0 and float(xr) == 0.0 else (v_l if float(xr) == req.length else v_r)
        m_int = m_r if abs(m_r) >= abs(m_l) else m_l

        support_results.append(
            {
                "index": idx,
                "label": chr(65 + idx),
                "type": sup.type,
                "x": float(xr),
                "x_rat": str(xr),
                "k": sup.k,
                "settlement": sup.settlement if req.enable_settlement else 0.0,
                "R_y": float(ry_rat),
                "R_y_rat": str(ry_rat),
                "R_y_latex": sp.latex(ry_rat),
                "M_r": float(mr_rat),
                "M_r_rat": str(mr_rat),
                "M_r_latex": sp.latex(mr_rat),
                "V_left": v_l,
                "V_right": v_r,
                "V_int": v_int,
                "M_left": m_l,
                "M_right": m_r,
                "M_int": m_int,
                "theta_left": th_l,
                "theta_right": th_r,
                "delta": de,
            }
        )

    # Check global equilibrium residuals
    total_ry = sum(sr["R_y"] for sr in support_results)
    total_loads_down = 0.0
    total_cw_m0 = 0.0
    for ld in req.loads:
        if ld.type == "point":
            total_loads_down += ld.mag
            total_cw_m0 += ld.mag * ld.start
        elif ld.type == "udl":
            span = (ld.end or ld.start) - ld.start
            f = ld.mag * span
            total_loads_down += f
            total_cw_m0 += f * (ld.start + span / 2.0)
        elif ld.type == "uvl":
            span = (ld.end or ld.start) - ld.start
            w1 = ld.mag
            w2 = ld.end_mag if ld.end_mag is not None else ld.mag
            f_rect = w1 * span
            f_tri = 0.5 * (w2 - w1) * span
            total_loads_down += f_rect + f_tri
            total_cw_m0 += f_rect * (ld.start + span / 2.0) + f_tri * (ld.start + (2.0 / 3.0) * span)
        elif ld.type == "moment":
            total_cw_m0 += ld.mag

    sum_fy_res = total_ry - total_loads_down
    sum_m0_res = sum(sr["M_r"] - sr["R_y"] * sr["x"] for sr in support_results) + total_cw_m0

    # Sample high-resolution plotting grid + exact critical extrema
    chart_x: list[float] = []
    chart_V: list[float] = []
    chart_M: list[float] = []
    chart_theta: list[float] = []
    chart_delta: list[float] = []

    v_cands: list[tuple[float, float]] = []
    m_cands: list[tuple[float, float]] = []
    th_cands: list[tuple[float, float]] = []
    de_cands: list[tuple[float, float]] = []
    v_zero_crossings: list[float] = []
    m_zero_crossings: list[float] = []

    pts_per_seg = max(60, min(140, int(360 / max(1, n_seg))))
    for seg in segments:
        fa, fb = float(seg.a), float(seg.b)
        xs_seg = np.linspace(fa, fb, pts_per_seg)
        for i, xv in enumerate(xs_seg):
            v, m, th, de = seg.eval_point(float(xv))
            chart_x.append(float(xv))
            chart_V.append(v)
            chart_M.append(m)
            chart_theta.append(th)
            chart_delta.append(de)
            v_cands.append((float(xv), v))
            m_cands.append((float(xv), m))
            th_cands.append((float(xv), th))
            de_cands.append((float(xv), de))

        # Exact critical interior roots: V=0 (max/min M), M=0 (inflection), theta=0 (max/min delta)
        v_roots = _find_roots_cubic_or_bisect(lambda x_: seg.eval_point(x_)[0], fa, fb)
        for xr in v_roots:
            v, m, th, de = seg.eval_point(xr)
            v_zero_crossings.append(xr)
            m_cands.append((xr, m))
            de_cands.append((xr, de))

        m_roots = _find_roots_cubic_or_bisect(lambda x_: seg.eval_point(x_)[1], fa, fb)
        m_zero_crossings.extend(m_roots)

        th_roots = _find_roots_cubic_or_bisect(lambda x_: seg.eval_point(x_)[2], fa, fb)
        for xr in th_roots:
            v, m, th, de = seg.eval_point(xr)
            de_cands.append((xr, de))

    def _pick_extremes(cands: list[tuple[float, float]]) -> dict[str, float]:
        max_x, max_v = max(cands, key=lambda p: p[1])
        min_x, min_v = min(cands, key=lambda p: p[1])
        abs_x, abs_v = max(cands, key=lambda p: abs(p[1]))
        return {
            "max_pos": max_v if max_v > 1e-12 else 0.0,
            "max_pos_x": max_x if max_v > 1e-12 else 0.0,
            "max_neg": min_v if min_v < -1e-12 else 0.0,
            "max_neg_x": min_x if min_v < -1e-12 else 0.0,
            "abs_max": abs(abs_v),
            "abs_max_signed": abs_v,
            "abs_max_x": abs_x,
        }

    extremes = {
        "shear": _pick_extremes(v_cands),
        "moment": _pick_extremes(m_cands),
        "slope": _pick_extremes(th_cands),
        "deflection": _pick_extremes(de_cands),
    }

    stress_result = compute_stresses(
        max_abs_moment=extremes["moment"]["abs_max"],
        max_abs_shear=extremes["shear"]["abs_max"],
        section=section,
        units=units,
    )

    has_hinge = any(s.type == "hinge" for s in sorted_supports)
    has_spring = any(s.type == "spring" for s in sorted_supports)
    has_settlement = req.enable_settlement and any(abs(s.settlement) > 1e-12 for s in sorted_supports)

    return SolvedBeam(
        request=req,
        units=units,
        stability=stability,
        section=section,
        ei_base=ei_base,
        ei_display=ei_display,
        is_zoned=(req.rigidity.mode == "zoned"),
        nodes=nodes,
        segments=segments,
        support_results=support_results,
        extremes=extremes,
        chart_data={
            "x": chart_x,
            "V": chart_V,
            "M": chart_M,
            "theta": chart_theta,
            "delta": chart_delta,
            "v_zero_crossings": sorted({round(x, 6) for x in v_zero_crossings}),
            "m_zero_crossings": sorted({round(x, 6) for x in m_zero_crossings}),
        },
        stress_result=stress_result,
        has_hinge=has_hinge,
        has_spring=has_spring,
        has_settlement=has_settlement,
        hinge_slopes=hinge_slopes,
        equilibrium_residual=(sum_fy_res, sum_m0_res),
    )


def evaluate_at_x(solved: SolvedBeam, x_val: float) -> dict[str, Any]:
    """Evaluate exact V, M, theta, delta (including left/right limit if at discontinuity) at x_val."""
    L = solved.request.length
    x_clamped = max(0.0, min(L, float(x_val)))

    left_seg = None
    right_seg = None
    for seg in solved.segments:
        fa, fb = float(seg.a), float(seg.b)
        if fa - 1e-12 <= x_clamped <= fb + 1e-12:
            if abs(x_clamped - fb) <= 1e-10:
                left_seg = seg
            elif abs(x_clamped - fa) <= 1e-10:
                right_seg = seg
            else:
                left_seg = right_seg = seg

    target_seg = right_seg or left_seg or solved.segments[-1]
    V_r, M_r, th_r, de_r = target_seg.eval_point(x_clamped)
    if left_seg is not None and right_seg is not None and left_seg is not right_seg:
        V_l, M_l, th_l, _ = left_seg.eval_point(x_clamped)
    else:
        V_l, M_l, th_l = V_r, M_r, th_r

    small_mult = solved.units.small_per_length
    return {
        "x": x_clamped,
        "V": V_r,
        "V_left": V_l,
        "V_right": V_r,
        "M": M_r,
        "M_left": M_l,
        "M_right": M_r,
        "theta_rad": th_r,
        "theta_deg": math.degrees(th_r),
        "theta_left_rad": th_l,
        "theta_right_rad": th_r,
        "delta": de_r,
        "delta_small": de_r * small_mult,
        "has_jump": abs(V_r - V_l) > 1e-7 or abs(M_r - M_l) > 1e-7 or abs(th_r - th_l) > 1e-9,
    }
