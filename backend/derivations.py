"""Pedagogical KaTeX derivation generators for Beam Solver.

Generates exact step-by-step solutions for:
  - Piecewise Equation Method (with term-origin metadata)
  - Equilibrium (Newton's Laws, Hinge Substructure, Three-Moment Equation, 1D FEM/DSM)
  - Deflection Methods (Macaulay Double Integration, Virtual Work, Conjugate Beam, Area-Moment)
"""

from __future__ import annotations

import math
from typing import Any

import sympy as sp

from .models import BeamSolveRequest, LoadItem
from .solver import SolvedBeam, evaluate_at_x, solve_beam, to_rational


def _fmt_num(val: float, decimals: int = 3) -> str:
    if abs(val) < 1e-11:
        return "0"
    if abs(val - round(val)) < 1e-9:
        return str(int(round(val)))
    s = f"{val:.{decimals}f}".rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


def _rat_to_latex(expr: sp.Expr, use_fractions: bool = True, decimals: int = 4) -> str:
    simplified = sp.nsimplify(expr, rational=True) if use_fractions else expr
    if use_fractions:
        return sp.latex(simplified)
    # Convert rationals to rounded floats for decimal view
    x_sym = sp.Symbol("x")
    try:
        poly_or_val = simplified.evalf(decimals + 4)
        return sp.latex(sp.nsimplify(poly_or_val, rational=False))
    except Exception:
        return sp.latex(simplified)


def _poly_to_latex(expr: sp.Expr, x_sym: sp.Symbol, use_fractions: bool = True, decimals: int = 4) -> str:
    expanded = sp.expand(expr)
    if expanded == 0:
        return "0"
    if use_fractions:
        return sp.latex(expanded)
    poly = sp.Poly(expanded, x_sym)
    terms = []
    for (deg,), coeff in poly.terms():
        c_val = float(coeff)
        if abs(c_val) < 1e-12:
            continue
        c_str = _fmt_num(abs(c_val), decimals)
        sign = "-" if c_val < 0 else "+"
        if deg == 0:
            body = c_str
        elif deg == 1:
            body = "x" if c_str == "1" else f"{c_str} x"
        else:
            body = f"x^{{{deg}}}" if c_str == "1" else f"{c_str} x^{{{deg}}}"
        terms.append((sign, body))
    if not terms:
        return "0"
    first_sign, first_body = terms[0]
    out = (f"-{first_body}" if first_sign == "-" else first_body)
    for sign, body in terms[1:]:
        out += f" {sign} {body}"
    return out


# ---------------------------------------------------------------------------
# 1. Piecewise Equation Method
# ---------------------------------------------------------------------------

def build_piecewise_equations(solved: SolvedBeam, decimals: int = 4) -> dict[str, Any]:
    x_sym = sp.Symbol("x")
    sections: list[dict[str, Any]] = []

    for seg in solved.segments:
        a_f, b_f = float(seg.a), float(seg.b)
        w_e = seg.w_expr(x_sym)
        v_e = seg.V_expr(x_sym)
        m_e = seg.M_expr(x_sym)
        ei_th_e = sp.expand(seg.theta_expr(x_sym) * seg.ei)
        ei_de_e = sp.expand(seg.delta_expr(x_sym) * seg.ei)

        ratio_note = None
        if solved.is_zoned:
            ratio_note = f"Scaled by stiffness ratio: EI_seg / EI_base = {sp.latex(seg.ei_mult)}"

        # Identify active distributed/point sources up to segment start
        sources = []
        for sr in solved.support_results:
            if sr["x"] <= a_f + 1e-9 and abs(sr["R_y"]) > 1e-9:
                sources.append(f"Support {sr['label']} reaction R = {_fmt_num(sr['R_y'], 2)} {solved.units.force}")
        for ld in solved.request.loads:
            if ld.type in ("point", "moment") and ld.start <= a_f + 1e-9:
                sources.append(f"{ld.type.title()} ({_fmt_num(ld.mag, 2)}) at x = {_fmt_num(ld.start, 2)}")
            elif ld.type in ("udl", "uvl") and ld.start < b_f - 1e-9 and (ld.end or ld.start) > a_f + 1e-9:
                sources.append(f"{ld.type.upper()} active on [{_fmt_num(ld.start, 2)}, {_fmt_num(ld.end or ld.start, 2)}]")

        sections.append(
            {
                "index": seg.index + 1,
                "a": a_f,
                "b": b_f,
                "interval_latex": rf"{sp.latex(seg.a)} \le x < {sp.latex(seg.b)}",
                "ei_mult_latex": sp.latex(seg.ei_mult),
                "ratio_note": ratio_note,
                "sources": sources,
                "w_frac": _poly_to_latex(w_e, x_sym, True, decimals),
                "w_dec": _poly_to_latex(w_e, x_sym, False, decimals),
                "V_frac": _poly_to_latex(v_e, x_sym, True, decimals),
                "V_dec": _poly_to_latex(v_e, x_sym, False, decimals),
                "M_frac": _poly_to_latex(m_e, x_sym, True, decimals),
                "M_dec": _poly_to_latex(m_e, x_sym, False, decimals),
                "EI_theta_frac": _poly_to_latex(ei_th_e, x_sym, True, decimals),
                "EI_theta_dec": _poly_to_latex(ei_th_e, x_sym, False, decimals),
                "EI_delta_frac": _poly_to_latex(ei_de_e, x_sym, True, decimals),
                "EI_delta_dec": _poly_to_latex(ei_de_e, x_sym, False, decimals),
            }
        )

    return {
        "is_zoned": solved.is_zoned,
        "ei_label": r"EI_{\text{seg}}" if solved.is_zoned else "EI",
        "sections": sections,
    }


# ---------------------------------------------------------------------------
# 2. Equilibrium Derivation (Adaptive Method Selector)
# ---------------------------------------------------------------------------

def _load_resultant_terms(loads: list[LoadItem], pivot_x: float) -> tuple[list[dict[str, Any]], float, float]:
    """Return individual force/moment terms for Newton's laws about `pivot_x`."""
    terms = []
    sum_f_down = 0.0
    sum_m_cw = 0.0
    for idx, ld in enumerate(loads):
        if ld.type == "point":
            f = ld.mag
            arm = ld.start - pivot_x
            m = f * arm
            sum_f_down += f
            sum_m_cw += m
            terms.append({
                "label": f"Point Load #{idx+1}",
                "force": f,
                "arm": arm,
                "moment_cw": m,
                "force_tex": _fmt_num(f),
                "moment_tex": rf"({_fmt_num(abs(f))})({_fmt_num(ld.start)} - {_fmt_num(pivot_x)})" if f != 0 else "0",
            })
        elif ld.type == "udl":
            span = (ld.end or ld.start) - ld.start
            f = ld.mag * span
            xc = ld.start + span / 2.0
            arm = xc - pivot_x
            m = f * arm
            sum_f_down += f
            sum_m_cw += m
            terms.append({
                "label": f"UDL #{idx+1}",
                "force": f,
                "arm": arm,
                "moment_cw": m,
                "force_tex": rf"({_fmt_num(abs(ld.mag))})({_fmt_num(span)})",
                "moment_tex": rf"({_fmt_num(abs(ld.mag))})({_fmt_num(span)})({_fmt_num(xc)} - {_fmt_num(pivot_x)})",
            })
        elif ld.type == "uvl":
            span = (ld.end or ld.start) - ld.start
            w1 = ld.mag
            w2 = ld.end_mag if ld.end_mag is not None else ld.mag
            f_rect = w1 * span
            f_tri = 0.5 * (w2 - w1) * span
            xc_rect = ld.start + span / 2.0
            xc_tri = ld.start + (2.0 / 3.0) * span
            m = f_rect * (xc_rect - pivot_x) + f_tri * (xc_tri - pivot_x)
            total_f = f_rect + f_tri
            sum_f_down += total_f
            sum_m_cw += m
            if abs(f_rect) > 1e-11 and abs(f_tri) > 1e-11 and (f_rect * f_tri > 0):
                f_tex = rf"\left({_fmt_num(abs(f_rect))} + {_fmt_num(abs(f_tri))}\right)"
            else:
                f_tex = _fmt_num(abs(total_f))
            terms.append({
                "label": f"UVL #{idx+1}",
                "force": total_f,
                "arm": 0.0,
                "moment_cw": m,
                "force_tex": f_tex,
                "moment_tex": _fmt_num(abs(m)),
            })
        elif ld.type == "moment":
            sum_m_cw += ld.mag
            terms.append({
                "label": f"Moment #{idx+1}",
                "force": 0.0,
                "arm": 0.0,
                "moment_cw": ld.mag,
                "force_tex": "0",
                "moment_tex": _fmt_num(ld.mag),
            })
    return terms, sum_f_down, sum_m_cw


def _free_span_moment_terms(
    loads: list[LoadItem],
    x1: sp.Rational,
    x2: sp.Rational,
    ei_mult: sp.Rational,
) -> tuple[sp.Rational, sp.Rational, str]:
    """Compute exact 6*A*a/(L*I) and 6*A*b/(L*I) for Clapeyron's Three-Moment Equation on [x1, x2]."""
    L_span = x2 - x1
    x_local = sp.Symbol("_xi")
    # Build simply-supported free-span bending moment M0(xi) on [0, L_span]
    # By solving a mini simply-supported span for the loads inside (x1, x2)
    M0 = sp.Integer(0)
    for ld in loads:
        if ld.type == "point":
            xp = to_rational(ld.start)
            if x1 < xp < x2:
                a = xp - x1
                b = x2 - xp
                P = to_rational(ld.mag)
                r_left = P * b / L_span
                M0 += sp.Piecewise(
                    (r_left * x_local, x_local <= a),
                    (r_left * x_local - P * (x_local - a), True),
                )
        elif ld.type == "moment":
            xm = to_rational(ld.start)
            if x1 < xm < x2:
                a = xm - x1
                Mc = to_rational(ld.mag)
                # Clockwise Mc causes upward reaction -Mc/L at left and +Mc jump at a
                r_left = -Mc / L_span
                M0 += sp.Piecewise(
                    (r_left * x_local, x_local < a),
                    (r_left * x_local + Mc, True),
                )
        elif ld.type in ("udl", "uvl"):
            ls = max(x1, to_rational(ld.start))
            le = min(x2, to_rational(ld.end or ld.start))
            if le > ls:
                w1_orig = to_rational(ld.mag)
                w2_orig = to_rational(ld.end_mag if (ld.type == "uvl" and ld.end_mag is not None) else ld.mag)
                orig_len = to_rational(ld.end or ld.start) - to_rational(ld.start)
                if ld.type == "uvl" and orig_len > 0:
                    slope = (w2_orig - w1_orig) / orig_len
                    w_a = w1_orig + slope * (ls - to_rational(ld.start))
                    w_b = w1_orig + slope * (le - to_rational(ld.start))
                else:
                    w_a = w1_orig
                    w_b = w1_orig
                a_loc = ls - x1
                b_loc = le - x1
                seg_l = b_loc - a_loc
                f_rect = w_a * seg_l
                f_tri = sp.Rational(1, 2) * (w_b - w_a) * seg_l
                xc_rect = a_loc + seg_l / 2
                xc_tri = a_loc + sp.Rational(2, 3) * seg_l
                total_f = f_rect + f_tri
                total_m_right = f_rect * (L_span - xc_rect) + f_tri * (L_span - xc_tri)
                r_left = total_m_right / L_span
                s_loc = (w_b - w_a) / seg_l
                t = x_local - a_loc
                m_load_mid = w_a * t**2 / 2 + s_loc * t**3 / 6
                m_load_after = total_f * (x_local - (f_rect * xc_rect + f_tri * xc_tri) / total_f if total_f != 0 else x_local)
                M0 += sp.Piecewise(
                    (r_left * x_local, x_local < a_loc),
                    (r_left * x_local - m_load_mid, x_local <= b_loc),
                    (r_left * x_local - m_load_after, True),
                )

    if M0 == 0:
        return sp.Integer(0), sp.Integer(0), "No span loads"

    term_6Aa = sp.simplify(
        (sp.Integer(6) / (L_span * ei_mult)) * sp.integrate(M0 * (x_local / L_span), (x_local, 0, L_span))
    )
    term_6Ab = sp.simplify(
        (sp.Integer(6) / (L_span * ei_mult)) * sp.integrate(M0 * (1 - x_local / L_span), (x_local, 0, L_span))
    )
    return term_6Aa, term_6Ab, "Analytic span-moment integral"


def _join_signed_terms(terms: list[tuple[float, str]], invert_sign: bool = False) -> str:
    """Join signed LaTeX terms cleanly without double-minus artifacts like '- -30'."""
    parts: list[str] = []
    for val, tex in terms:
        if abs(val) < 1e-12:
            continue
        effective = -val if invert_sign else val
        clean_tex = tex.lstrip("+-").strip() if (tex.startswith("-") or tex.startswith("+")) else tex
        if not parts:
            parts.append(f"-{clean_tex}" if effective < 0 else clean_tex)
        else:
            parts.append(f"- {clean_tex}" if effective < 0 else f"+ {clean_tex}")
    return " ".join(parts) if parts else "0"


def _fmt_exact_approx(rat_latex: str, rat_str: str, val: float, unit: str) -> str:
    if "/" in rat_str:
        return rf"{rat_latex} \approx {_fmt_num(val)}\,{unit}"
    return rf"{rat_latex}\,{unit}"


def build_equilibrium_derivation(solved: SolvedBeam) -> dict[str, Any]:
    u = solved.units
    dsi = solved.stability.dsi or 0
    sups = solved.support_results
    loads = solved.request.loads

    # Case D: Spring or Settlement -> 1D Direct Stiffness Method (FEM)
    if solved.has_spring or solved.has_settlement or (dsi > 0 and solved.has_hinge):
        steps = []
        steps.append({
            "title": "Step 1: 1D Euler-Bernoulli Hermite Element Discretization",
            "lines_latex": [
                rf"\text{{Partitioned into }}{len(solved.segments)}\text{{ elements between supports, springs, hinges, and load discontinuities.}}",
                r"\mathbf{k}_e = \frac{EI_e}{L_e^3} \begin{bmatrix} 12 & 6L_e & -12 & 6L_e \\ 6L_e & 4L_e^2 & -6L_e & 2L_e^2 \\ -12 & -6L_e & 12 & -6L_e \\ 6L_e & 2L_e^2 & -6L_e & 4L_e^2 \end{bmatrix}",
            ],
        })
        bc_lines = []
        for s in sups:
            if s["type"] == "spring":
                bc_lines.append(
                    rf"\text{{Spring at }} x={_fmt_num(s['x'])}\,{u.length}: \quad "
                    rf"K_{{vv}} \leftarrow K_{{vv}} + k_s \;(k_s = {_fmt_num(s['k'])}\,{u.spring_k}), \quad "
                    rf"R = k_s(-\Delta_{{\text{{base}}}} - \delta)"
                )
            elif abs(s["settlement"]) > 1e-12:
                bc_lines.append(
                    rf"\text{{Prescribed settlement at }} x={_fmt_num(s['x'])}\,{u.length}: \quad "
                    rf"\delta({ _fmt_num(s['x']) }) = -{_fmt_num(s['settlement'], 4)}\,{u.length}"
                )
            elif s["type"] == "fixed":
                bc_lines.append(rf"\text{{Fixed at }} x={_fmt_num(s['x'])}\,{u.length}: \quad \delta = 0,\; \theta = 0")
            elif s["type"] in ("pin", "roller"):
                bc_lines.append(rf"\text{{{s['type'].title()} at }} x={_fmt_num(s['x'])}\,{u.length}: \quad \delta = 0")
        steps.append({
            "title": "Step 2: Boundary Conditions, Elastic Springs & Settlements",
            "lines_latex": bc_lines,
        })
        rxn_lines = []
        for s in sups:
            if s["type"] == "hinge":
                continue
            line = rf"R_{{{s['label']}}} (x={_fmt_num(s['x'])}) = {s['R_y_latex']} \approx {_fmt_num(s['R_y'])}\,{u.force}"
            if s["type"] == "fixed":
                line += rf", \quad M_{{{s['label']}}} = {s['M_r_latex']} \approx {_fmt_num(s['M_r'])}\,{u.moment}"
            rxn_lines.append(line)
        steps.append({
            "title": "Step 3: Solved Global Reactions (Exact Rational System)",
            "lines_latex": rxn_lines,
        })
        if solved.has_spring:
            sp_lines = []
            for s in sups:
                if s["type"] == "spring":
                    d_el = -s["R_y"] / (s["k"] or 1.0)
                    sp_lines.append(
                        rf"\text{{Spring }} {s['label']} \text{{ (Hooke's Law): }} \Delta_{{\text{{elastic}}}} = \frac{{-R}}{{k}} = {_fmt_num(d_el, 6)}\,{u.length}, \quad "
                        rf"\delta_{{\text{{total}}}} = {_fmt_num(s['delta'], 6)}\,{u.length}"
                    )
            steps.append({
                "title": "Step 4: Elastic Spring Displacements (Hooke's Law)",
                "lines_latex": sp_lines,
            })
        return {
            "method": "Direct Stiffness Method (1D FEM) — Global Matrix Equilibrium",
            "badge": "Matrix / Robin BC",
            "governing_latex": r"\mathbf{K}\mathbf{u} = \mathbf{F} \quad (\text{2-node cubic Hermite elements})",
            "steps": steps,
        }

    # Case A: Determinate without internal hinges -> Classical Newton's Laws
    if dsi == 0 and not solved.has_hinge:
        steps = []
        if len(sups) == 1 and sups[0]["type"] == "fixed":
            s0 = sups[0]
            terms, sum_f_down, sum_m_cw = _load_resultant_terms(loads, s0["x"])
            f_eq = _join_signed_terms([(t["force"], t["force_tex"]) for t in terms], invert_sign=True)
            m_eq = _join_signed_terms([(t["moment_cw"], t["moment_tex"]) for t in terms])
            steps.append({
                "title": "Step 1: Sum of Vertical Forces (+↑ ∑Fy = 0)",
                "lines_latex": [
                    rf"R_{{{s0['label']}}} {('' if f_eq == '0' else f_eq)} = 0",
                    rf"R_{{{s0['label']}}} = {_fmt_exact_approx(s0['R_y_latex'], s0['R_y_rat'], s0['R_y'], u.force)}",
                ],
            })
            steps.append({
                "title": f"Step 2: Sum of Moments at Fixed Support x = {_fmt_num(s0['x'])} {u.length} (+↻ ∑M = 0)",
                "lines_latex": [
                    rf"M_{{{s0['label']}}} {('' if m_eq == '0' else ('+ ' + m_eq if not m_eq.startswith('-') else m_eq))} = 0",
                    rf"M_{{{s0['label']}}} = {_fmt_exact_approx(s0['M_r_latex'], s0['M_r_rat'], s0['M_r'], u.moment)}"
                    + (rf"\;\;({ _fmt_num(abs(s0['M_r'])) }\,{u.moment}\text{{ CCW}})" if s0["M_r"] < 0 else ""),
                ],
            })
        else:
            sA, sB = sups[0], sups[1]
            terms, sum_f_down, sum_m_cw = _load_resultant_terms(loads, sA["x"])
            m_eq = _join_signed_terms([(t["moment_cw"], t["moment_tex"]) for t in terms])
            arm_b = sB["x"] - sA["x"]
            steps.append({
                "title": f"Step 1: Sum of Moments about Support {sA['label']} (x = {_fmt_num(sA['x'])} {u.length}, +↻ ∑M = 0)",
                "lines_latex": [
                    rf"-R_{{{sB['label']}}} ({_fmt_num(arm_b)}) {('' if m_eq == '0' else ('+ ' + m_eq if not m_eq.startswith('-') else m_eq))} = 0",
                    rf"R_{{{sB['label']}}} = {_fmt_exact_approx(sB['R_y_latex'], sB['R_y_rat'], sB['R_y'], u.force)}",
                ],
            })
            f_eq = _join_signed_terms([(t["force"], t["force_tex"]) for t in terms], invert_sign=True)
            steps.append({
                "title": "Step 2: Sum of Vertical Forces (+↑ ∑Fy = 0)",
                "lines_latex": [
                    rf"R_{{{sA['label']}}} + R_{{{sB['label']}}} {('' if f_eq == '0' else f_eq)} = 0",
                    rf"R_{{{sA['label']}}} = {_fmt_exact_approx(sA['R_y_latex'], sA['R_y_rat'], sA['R_y'], u.force)}",
                ],
            })
        return {
            "method": "Classical Static Equilibrium (Newton's Laws)",
            "badge": "Determinate",
            "governing_latex": r"\sum F_y = 0, \qquad \sum M_z = 0",
            "steps": steps,
        }

    # Case B: Determinate with Internal Hinge(s) -> Substructure Decomposition
    if dsi == 0 and solved.has_hinge:
        hinges = [s for s in sups if s["type"] == "hinge"]
        steps = []
        boundaries = [0.0] + [h["x"] for h in hinges] + [solved.request.length]
        for i in range(len(boundaries) - 1):
            a, b = boundaries[i], boundaries[i + 1]
            seg_sups = [s for s in sups if s["type"] != "hinge" and a - 1e-9 <= s["x"] <= b + 1e-9]
            rxn_strs = [
                rf"R_{{{s['label']}}} = {s['R_y_latex']} \approx {_fmt_num(s['R_y'])}\,{u.force}"
                + (rf",\; M_{{{s['label']}}} = {s['M_r_latex']}" if s["type"] == "fixed" else "")
                for s in seg_sups
            ]
            hinge_conds = []
            for h in hinges:
                if abs(h["x"] - a) < 1e-9 or abs(h["x"] - b) < 1e-9:
                    hinge_conds.append(
                        rf"x = {_fmt_num(h['x'])}: \; M^- = {_fmt_num(h['M_left'])}, \; M^+ = {_fmt_num(h['M_right'])}, \; V_h = {_fmt_num(h['V_right'])}\,{u.force}"
                    )
            steps.append({
                "title": f"Substructure {i + 1}: Segment [{_fmt_num(a)}, {_fmt_num(b)}] {u.length}",
                "lines_latex": hinge_conds + (rxn_strs or [r"\text{Transfer shear directly to adjacent segment}"]),
            })
        return {
            "method": "Substructure Decomposition (Internal Hinge Isolation)",
            "badge": "Hinge Isolation",
            "governing_latex": r"M(x_{\text{hinge}}) = 0 \text{ (releases bending moment, transfers shear } V_h\text{)}",
            "steps": steps,
        }

    # Case C: Indeterminate Continuous Beam -> Clapeyron's Three-Moment Equation (3ME)
    # Collect main nodes (supports at x_0 < x_1 < ... < x_p)
    steps = []
    span_lines = []
    span_data = []
    for i in range(len(sups) - 1):
        s1, s2 = sups[i], sups[i + 1]
        x1, x2 = to_rational(s1["x"]), to_rational(s2["x"])
        L_sp = x2 - x1
        mid = (x1 + x2) / 2
        # Representative ei_mult on span (or split if zoned within span)
        ei_m = sp.Integer(1)
        for seg in solved.segments:
            if seg.a <= mid <= seg.b:
                ei_m = seg.ei_mult
                break
        t6a, t6b, _ = _free_span_moment_terms(loads, x1, x2, ei_m)
        span_data.append((s1, s2, L_sp, ei_m, t6a, t6b))
        span_lines.append(
            rf"\text{{Span }} {i+1} \; ({_fmt_num(s1['x'])} \to {_fmt_num(s2['x'])}\,{u.length}): \quad "
            rf"\frac{{6 A_{i+1} a_{i+1}}}{{L_{i+1} I_{i+1}}} = {sp.latex(t6a)}, \qquad "
            rf"\frac{{6 A_{i+1} b_{i+1}}}{{L_{i+1} I_{i+1}}} = {sp.latex(t6b)}"
        )
    steps.append({
        "title": "Step 1: Span Loading Terms (6Aa / LI and 6Ab / LI)",
        "lines_latex": span_lines,
    })

    # Interior support / fixed-end moments from solved system
    eq_lines = []
    for i in range(len(sups) - 2):
        s1, s2, s3 = sups[i], sups[i + 1], sups[i + 2]
        _, _, L1, I1, t6a_1, _ = span_data[i]
        _, _, L2, I2, _, t6b_2 = span_data[i + 1]
        rhs = -(t6a_1 + t6b_2)
        c1 = L1 / I1
        c2 = 2 * (L1 / I1 + L2 / I2)
        c3 = L2 / I2
        eq_lines.append(
            rf"\text{{At }} {s2['label']} \;(x={_fmt_num(s2['x'])}): \quad "
            rf"{sp.latex(c1)} M_{{{s1['label']}}} + {sp.latex(c2)} M_{{{s2['label']}}} + {sp.latex(c3)} M_{{{s3['label']}}} = {sp.latex(rhs)}"
        )
    if not eq_lines:
        eq_lines.append(r"\text{Propped / Fixed-Fixed boundary uses zero-slope virtual image span } (L_0 = 0).")
    steps.append({
        "title": "Step 2: Theorem of Three Moments System",
        "lines_latex": eq_lines,
    })

    moment_lines = [
        rf"M_{{{s['label']}}} (x={_fmt_num(s['x'])}) = {sp.latex(to_rational(s['M_int']))} \approx {_fmt_num(s['M_int'])}\,{u.moment}"
        for s in sups
    ]
    steps.append({
        "title": "Step 3: Solved Support Bending Moments",
        "lines_latex": moment_lines,
    })

    rxn_lines = [
        rf"R_{{{s['label']}}} (x={_fmt_num(s['x'])}) = {s['R_y_latex']} \approx {_fmt_num(s['R_y'])}\,{u.force}"
        + (rf", \quad M_{{{s['label']}}} = {s['M_r_latex']}" if s["type"] == "fixed" else "")
        for s in sups
    ]
    steps.append({
        "title": "Step 4: Support Reactions (Span Isolation Statics)",
        "lines_latex": rxn_lines,
    })

    gov = (
        r"M_1 \frac{L_1}{I_1} + 2 M_2 \left(\frac{L_1}{I_1} + \frac{L_2}{I_2}\right) + M_3 \frac{L_2}{I_2} + \frac{6 A_1 a_1}{L_1 I_1} + \frac{6 A_2 b_2}{L_2 I_2} = 0"
        if solved.is_zoned
        else r"M_1 L_1 + 2 M_2 (L_1 + L_2) + M_3 L_2 + \frac{6 A_1 a_1}{L_1} + \frac{6 A_2 b_2}{L_2} = 0"
    )
    return {
        "method": (
            "Clapeyron's Three-Moment Equation (3ME) — Generalized for Variable EI"
            if solved.is_zoned
            else "Clapeyron's Three-Moment Equation (3ME) and Span Statics"
        ),
        "badge": f"Indeterminate (DSI = {dsi})",
        "governing_latex": gov,
        "steps": steps,
    }


# ---------------------------------------------------------------------------
# 3. Four Analytical Deflection Methods
# ---------------------------------------------------------------------------

def _macaulay_bracket_latex(x_val: float, a: float, power: int) -> str:
    if power == 0:
        return rf"\langle x - {_fmt_num(a)} \rangle^0"
    if power == 1:
        return rf"\langle x - {_fmt_num(a)} \rangle"
    return rf"\langle x - {_fmt_num(a)} \rangle^{power}"


def build_macaulay_derivation(solved: SolvedBeam, target_x: float) -> dict[str, Any]:
    u = solved.units
    L = solved.request.length
    sups = solved.support_results
    loads = solved.request.loads

    # Build Macaulay terms list (position a, source label, M(x) term, EIy(x) coeff/power)
    # Note: for Macaulay load extension, UDL/UVL ending at b < L adds cancelling load at x = b.
    load_extensions: list[dict[str, Any]] = []
    brackets: list[dict[str, Any]] = []

    def add_bracket(a: float, source: str, m_term_tex: str, th_term_tex: str, y_term_tex: str, coeff: float, power_y: int) -> None:
        diff = target_x - a
        active = diff > 1e-12
        brackets.append({
            "bracket": rf"\langle x - {_fmt_num(a)} \rangle",
            "a": a,
            "source": source,
            "check_val": _fmt_num(diff, 4),
            "status": "Active" if active else "Negative (dropped)",
            "active": active,
            "m_term": m_term_tex,
            "th_term": th_term_tex,
            "y_term": y_term_tex,
            "y_contrib": (coeff * (diff ** power_y)) if active else 0.0,
        })

    for sr in sups:
        if sr["type"] != "hinge" and abs(sr["R_y"]) > 1e-9:
            a = sr["x"]
            r = sr["R_y"]
            add_bracket(
                a,
                f"Support {sr['label']} reaction ({sr['R_y_rat']})",
                rf"{sr['R_y_latex']}\langle x - {_fmt_num(a)} \rangle",
                rf"\frac{{{sr['R_y_latex']}}}{{2}}\langle x - {_fmt_num(a)} \rangle^2",
                rf"\frac{{{sr['R_y_latex']}}}{{6}}\langle x - {_fmt_num(a)} \rangle^3",
                r / 6.0,
                3,
            )
        if sr["type"] == "fixed" and abs(sr["M_r"]) > 1e-9:
            a = sr["x"]
            mr = sr["M_r"]
            add_bracket(
                a,
                f"Fixed Moment {sr['label']} ({sr['M_r_rat']})",
                rf"{sr['M_r_latex']}\langle x - {_fmt_num(a)} \rangle^0",
                rf"{sr['M_r_latex']}\langle x - {_fmt_num(a)} \rangle",
                rf"\frac{{{sr['M_r_latex']}}}{{2}}\langle x - {_fmt_num(a)} \rangle^2",
                mr / 2.0,
                2,
            )
        if sr["type"] == "hinge":
            a = sr["x"]
            dth = sr["theta_right"] - sr["theta_left"]
            ei_dth = dth * float(solved.ei_base)
            add_bracket(
                a,
                f"Internal hinge {sr['label']} slope jump (EI·Δθ)",
                "0",
                rf"{_fmt_num(ei_dth, 3)}\langle x - {_fmt_num(a)} \rangle^0",
                rf"{_fmt_num(ei_dth, 3)}\langle x - {_fmt_num(a)} \rangle",
                ei_dth,
                1,
            )

    for idx, ld in enumerate(loads):
        if ld.type == "point":
            a = ld.start
            p = ld.mag
            add_bracket(
                a,
                f"Point load #{idx+1} ({_fmt_num(p)} {u.force})",
                rf"{_fmt_num(-p)}\langle x - {_fmt_num(a)} \rangle",
                rf"{_fmt_num(-p/2.0)}\langle x - {_fmt_num(a)} \rangle^2",
                rf"{_fmt_num(-p/6.0)}\langle x - {_fmt_num(a)} \rangle^3",
                -p / 6.0,
                3,
            )
        elif ld.type == "moment":
            a = ld.start
            m = ld.mag
            add_bracket(
                a,
                f"Applied moment #{idx+1} ({_fmt_num(m)} {u.moment})",
                rf"{_fmt_num(m)}\langle x - {_fmt_num(a)} \rangle^0",
                rf"{_fmt_num(m)}\langle x - {_fmt_num(a)} \rangle",
                rf"{_fmt_num(m/2.0)}\langle x - {_fmt_num(a)} \rangle^2",
                m / 2.0,
                2,
            )
        elif ld.type == "udl":
            a = ld.start
            b = ld.end or ld.start
            w = ld.mag
            add_bracket(
                a,
                f"UDL #{idx+1} start ({_fmt_num(w)} {u.distributed})",
                rf"{_fmt_num(-w/2.0)}\langle x - {_fmt_num(a)} \rangle^2",
                rf"{_fmt_num(-w/6.0)}\langle x - {_fmt_num(a)} \rangle^3",
                rf"{_fmt_num(-w/24.0)}\langle x - {_fmt_num(a)} \rangle^4",
                -w / 24.0,
                4,
            )
            if b < L - 1e-9:
                load_extensions.append({
                    "load": f"UDL #{idx+1} ({_fmt_num(w)} {u.distributed} on [{_fmt_num(a)}, {_fmt_num(b)}])",
                    "action": f"Extend {_fmt_num(w)} {u.distributed} from {_fmt_num(a)} → {_fmt_num(L)}, then cancel with {_fmt_num(-w)} {u.distributed} starting at x = {_fmt_num(b)}.",
                })
                add_bracket(
                    b,
                    f"UDL #{idx+1} cancelling end at x = {_fmt_num(b)}",
                    rf"{_fmt_num(w/2.0)}\langle x - {_fmt_num(b)} \rangle^2",
                    rf"{_fmt_num(w/6.0)}\langle x - {_fmt_num(b)} \rangle^3",
                    rf"{_fmt_num(w/24.0)}\langle x - {_fmt_num(b)} \rangle^4",
                    w / 24.0,
                    4,
                )
        elif ld.type == "uvl":
            a = ld.start
            b = ld.end or ld.start
            w1 = ld.mag
            w2 = ld.end_mag if ld.end_mag is not None else ld.mag
            s = (w2 - w1) / max(1e-12, b - a)
            if abs(w1) > 1e-12:
                add_bracket(
                    a,
                    f"UVL #{idx+1} uniform part ({_fmt_num(w1)})",
                    rf"{_fmt_num(-w1/2.0)}\langle x - {_fmt_num(a)} \rangle^2",
                    rf"{_fmt_num(-w1/6.0)}\langle x - {_fmt_num(a)} \rangle^3",
                    rf"{_fmt_num(-w1/24.0)}\langle x - {_fmt_num(a)} \rangle^4",
                    -w1 / 24.0,
                    4,
                )
            if abs(s) > 1e-12:
                add_bracket(
                    a,
                    f"UVL #{idx+1} linear ramp (slope {_fmt_num(s)})",
                    rf"{_fmt_num(-s/6.0)}\langle x - {_fmt_num(a)} \rangle^3",
                    rf"{_fmt_num(-s/24.0)}\langle x - {_fmt_num(a)} \rangle^4",
                    rf"{_fmt_num(-s/120.0)}\langle x - {_fmt_num(a)} \rangle^5",
                    -s / 120.0,
                    5,
                )
            if b < L - 1e-9:
                load_extensions.append({
                    "load": f"UVL #{idx+1} ({_fmt_num(w1)} → {_fmt_num(w2)} on [{_fmt_num(a)}, {_fmt_num(b)}])",
                    "action": f"Extend ramp to x = {_fmt_num(L)}, then cancel step ({_fmt_num(-w2)}) and slope ({_fmt_num(-s)}) starting at x = {_fmt_num(b)}.",
                })
                if abs(w2) > 1e-12:
                    add_bracket(
                        b,
                        f"UVL #{idx+1} end step cancel at x = {_fmt_num(b)}",
                        rf"{_fmt_num(w2/2.0)}\langle x - {_fmt_num(b)} \rangle^2",
                        rf"{_fmt_num(w2/6.0)}\langle x - {_fmt_num(b)} \rangle^3",
                        rf"{_fmt_num(w2/24.0)}\langle x - {_fmt_num(b)} \rangle^4",
                        w2 / 24.0,
                        4,
                    )
                if abs(s) > 1e-12:
                    add_bracket(
                        b,
                        f"UVL #{idx+1} end slope cancel at x = {_fmt_num(b)}",
                        rf"{_fmt_num(s/6.0)}\langle x - {_fmt_num(b)} \rangle^3",
                        rf"{_fmt_num(s/24.0)}\langle x - {_fmt_num(b)} \rangle^4",
                        rf"{_fmt_num(s/120.0)}\langle x - {_fmt_num(b)} \rangle^5",
                        s / 120.0,
                        5,
                    )

    if solved.is_zoned:
        for seg in solved.segments[1:]:
            prev = solved.segments[seg.index - 1]
            if seg.ei_mult != prev.ei_mult:
                brackets.append({
                    "bracket": rf"\text{{EI transition at }} x = {_fmt_num(float(seg.a))}",
                    "a": float(seg.a),
                    "source": f"The change in EI ({sp.latex(prev.ei_mult)} → {sp.latex(seg.ei_mult)} EI) at x = {_fmt_num(float(seg.a))}",
                    "check_val": _fmt_num(target_x - float(seg.a), 4),
                    "status": "Active" if target_x > float(seg.a) else "Negative (dropped)",
                    "active": target_x > float(seg.a),
                    "m_term": "0",
                    "th_term": "0",
                    "y_term": "0",
                    "y_contrib": 0.0,
                })

    brackets.sort(key=lambda b: b["a"])

    c1_val = float(solved.segments[0].theta_left * solved.segments[0].ei)
    c2_val = float(solved.segments[0].delta_left * solved.segments[0].ei)

    m_latex = " + ".join(b["m_term"] for b in brackets if b["m_term"] != "0") or "0"
    th_latex = (" + ".join(b["th_term"] for b in brackets if b["th_term"] != "0") or "0") + " + C_1"
    y_latex = (" + ".join(b["y_term"] for b in brackets if b["y_term"] != "0") or "0") + " + C_1 x + C_2"

    bc_lines = []
    for sr in sups:
        if sr["type"] in ("pin", "roller"):
            bc_lines.append(rf"\delta({_fmt_num(sr['x'])}) = {_fmt_num(-sr['settlement'])} \implies EI\,\delta({_fmt_num(sr['x'])}) = {_fmt_num(-sr['settlement'] * float(solved.ei_base))}")
        elif sr["type"] == "fixed":
            bc_lines.append(rf"\delta({_fmt_num(sr['x'])}) = {_fmt_num(-sr['settlement'])}, \quad \theta({_fmt_num(sr['x'])}) = 0")
        elif sr["type"] == "spring":
            bc_lines.append(rf"\delta({_fmt_num(sr['x'])}) + \frac{{R_{{{sr['label']}}}}}{{{_fmt_num(sr['k'])}}} = {_fmt_num(-sr['settlement'])}")

    eval_res = evaluate_at_x(solved, target_x)

    return {
        "supported": True,
        "is_zoned": solved.is_zoned,
        "load_extensions": load_extensions,
        "m_equation_latex": rf"M(x) = {m_latex}",
        "theta_equation_latex": rf"EI\,\theta(x) = {th_latex}",
        "delta_equation_latex": rf"EI\,\delta(x) = {y_latex}",
        "bc_lines": bc_lines,
        "constants": {
            "C1": c1_val,
            "C2": c2_val,
            "C1_latex": rf"C_1 = {_fmt_num(c1_val, 4)}",
            "C2_latex": rf"C_2 = {_fmt_num(c2_val, 4)}",
        },
        "target_x": eval_res["x"],
        "brackets": brackets,
        "eval": eval_res,
    }


def build_virtual_work_derivation(
    solved: SolvedBeam, target_x: float, qty: str = "deflection", in_terms_of_ei: bool = False
) -> dict[str, Any]:
    dsi = solved.stability.dsi or 0
    if dsi > 0 or solved.has_spring:
        return {
            "supported": False,
            "reason": "Virtual Work (unit-load method) is available for statically determinate beams without elastic springs. Switch to Macaulay for this beam.",
        }

    L = solved.request.length
    x_clamped = max(0.0, min(L, float(target_x)))
    u = solved.units

    # Build virtual unit-load beam (1 unit downward force at target_x, or 1 unit CCW moment)
    v_load = LoadItem(
        type="point" if qty == "deflection" else "moment",
        mag=1.0 if qty == "deflection" else -1.0,
        start=x_clamped,
    )
    virt_req = BeamSolveRequest(
        unit_system=solved.request.unit_system,
        length=L,
        rigidity=solved.request.rigidity,
        supports=solved.request.supports,
        enable_settlement=False,
        loads=[v_load],
    )
    virt_solved = solve_beam(virt_req)

    # Integrate M(x)*m(x) / EI(x) across union of breakpoints
    x_sym = sp.Symbol("x")
    all_bps = sorted(set(solved.nodes) | set(virt_solved.nodes))
    intervals: list[dict[str, Any]] = []
    total_integral = sp.Integer(0)

    for i in range(len(all_bps) - 1):
        a, b = all_bps[i], all_bps[i + 1]
        if b - a == 0:
            continue
        mid = (a + b) / 2
        real_seg = next(s for s in solved.segments if s.a <= mid <= s.b)
        virt_seg = next(s for s in virt_solved.segments if s.a <= mid <= s.b)
        M_x = real_seg.M_expr(x_sym)
        m_x = virt_seg.M_expr(x_sym)
        ei_factor = real_seg.ei_mult if (in_terms_of_ei or solved.is_zoned) else real_seg.ei
        integrand = sp.expand(M_x * m_x / ei_factor)
        val_int = sp.simplify(sp.integrate(integrand, (x_sym, a, b)))
        total_integral += val_int
        intervals.append({
            "interval_latex": rf"[{sp.latex(a)},\, {sp.latex(b)}]",
            "M_latex": _poly_to_latex(M_x, x_sym, True),
            "m_latex": _poly_to_latex(m_x, x_sym, True),
            "ei_mult_latex": sp.latex(real_seg.ei_mult),
            "val_latex": sp.latex(val_int),
            "val_num": float(val_int),
        })

    # Note: virtual load downward (+) computes -delta (downward displacement positive)
    # In upward+ convention, delta = -integral (Wait: if P_v = +1 downward and M(x) > 0, m(x) > 0 =>
    # P_v * (-delta) = integral M*m/EI => delta = -integral M*m/EI!)
    # Let's check: evaluate_at_x(solved, x_clamped) gives exact signed result.
    eval_res = evaluate_at_x(solved, x_clamped)
    exact_val = eval_res["delta"] if qty == "deflection" else eval_res["theta_rad"]
    exact_display = eval_res["delta_small"] if qty == "deflection" else eval_res["theta_rad"]

    # Adjust sign to match upward+ deflection / CCW+ slope
    signed_total = -total_integral if qty == "deflection" else total_integral
    if in_terms_of_ei and not solved.is_zoned:
        ei_sym = sp.Symbol("EI")
        final_latex = rf"\frac{{{sp.latex(signed_total)}}}{{EI}}"
    else:
        final_latex = rf"{sp.latex(signed_total)}"

    return {
        "supported": True,
        "target_x": x_clamped,
        "qty": qty,
        "in_terms_of_ei": in_terms_of_ei or solved.is_zoned,
        "virtual_reactions": [
            {"label": sr["label"], "x": sr["x"], "R_y_latex": sr["R_y_latex"], "M_r_latex": sr["M_r_latex"]}
            for sr in virt_solved.support_results if sr["type"] != "hinge"
        ],
        "intervals": intervals,
        "final_symbolic_latex": final_latex,
        "exact_numeric": exact_val,
        "exact_display": exact_display,
        "unit_display": u.small_length if qty == "deflection" else "rad",
    }


def build_conjugate_beam_derivation(
    solved: SolvedBeam, target_x: float, in_terms_of_ei: bool = False
) -> dict[str, Any]:
    dsi = solved.stability.dsi or 0
    if dsi > 0 or solved.has_spring:
        return {
            "supported": False,
            "reason": "Conjugate Beam (moment by parts) currently supports statically determinate beams without springs. Switch to Macaulay for this beam.",
        }

    x_clamped = max(0.0, min(solved.request.length, float(target_x)))
    eval_res = evaluate_at_x(solved, x_clamped)
    u = solved.units

    # Map real supports -> conjugate supports
    conj_map = []
    for sr in solved.support_results:
        t = sr["type"]
        x_f = sr["x"]
        is_end = math.isclose(x_f, 0.0, abs_tol=1e-9) or math.isclose(x_f, solved.request.length, abs_tol=1e-9)
        if t == "fixed":
            c_type = "Free End"
        elif t in ("pin", "roller"):
            c_type = "Pin / Roller (End)" if is_end else "Internal Conjugate Hinge"
        elif t == "hinge":
            c_type = "Conjugate Roller Support"
        else:
            c_type = "Spring"
        conj_map.append({"real": f"{t.title()} @ x={_fmt_num(x_f)}", "conjugate": c_type})

    # Decompose M/EI moment-by-parts by segments up to target_x
    x_sym = sp.Symbol("x")
    parts = []
    for seg in solved.segments:
        if float(seg.a) >= x_clamped - 1e-10 and x_clamped > 0:
            continue
        upper = min(float(seg.b), x_clamped) if x_clamped > float(seg.a) else float(seg.b)
        b_rat = to_rational(upper)
        if b_rat <= seg.a:
            continue
        M_x = seg.M_expr(x_sym)
        ei_denom = seg.ei_mult if (in_terms_of_ei or solved.is_zoned) else seg.ei
        area = sp.simplify(sp.integrate(M_x / ei_denom, (x_sym, seg.a, b_rat)))
        arm_x = sp.simplify(sp.integrate((M_x / ei_denom) * (to_rational(x_clamped) - x_sym), (x_sym, seg.a, b_rat)))
        parts.append({
            "interval_latex": rf"[{sp.latex(seg.a)},\, {sp.latex(b_rat)}]",
            "M_over_EI_latex": sp.latex(sp.expand(M_x / ei_denom)),
            "area_latex": sp.latex(area),
            "moment_arm_integral_latex": sp.latex(arm_x),
        })

    ei_th_exact = eval_res["theta_rad"] * float(solved.ei_base)
    ei_de_exact = eval_res["delta"] * float(solved.ei_base)

    return {
        "supported": True,
        "target_x": x_clamped,
        "conjugate_supports": conj_map,
        "parts": parts,
        "EI_theta": ei_th_exact,
        "EI_delta": ei_de_exact,
        "theta_rad": eval_res["theta_rad"],
        "delta": eval_res["delta"],
        "delta_small": eval_res["delta_small"],
        "small_unit": u.small_length,
        "length_unit": u.length,
    }


def build_area_moment_derivation(
    solved: SolvedBeam, target_x: float, in_terms_of_ei: bool = False
) -> dict[str, Any]:
    dsi = solved.stability.dsi or 0
    if dsi > 0 or solved.has_spring:
        return {
            "supported": False,
            "reason": "Area-Moment Method (AMM) currently supports statically determinate beams without springs. Switch to Macaulay for this beam.",
        }

    x_clamped = max(0.0, min(solved.request.length, float(target_x)))
    eval_res = evaluate_at_x(solved, x_clamped)
    u = solved.units
    sups = solved.support_results

    # Choose reference tangent A: Fixed support if present, else first support
    fixed_sups = [s for s in sups if s["type"] == "fixed"]
    ref_a = fixed_sups[0] if fixed_sups else sups[0]
    other_sups = [s for s in sups if s["type"] in ("pin", "roller") and s["label"] != ref_a["label"]]
    ref_b = other_sups[0] if other_sups else None

    x_sym = sp.Symbol("x")

    def _tangential_dev(x_from: float, x_to: float) -> sp.Expr:
        xa, xb = to_rational(min(x_from, x_to)), to_rational(max(x_from, x_to))
        xt = to_rational(x_to)
        total = sp.Integer(0)
        for seg in solved.segments:
            lo = max(xa, seg.a)
            hi = min(xb, seg.b)
            if hi <= lo:
                continue
            denom = seg.ei_mult if (in_terms_of_ei or solved.is_zoned) else seg.ei
            M_x = seg.M_expr(x_sym)
            # Moment of M/EI area between x_from and x_to about x_to
            total += sp.integrate((M_x / denom) * abs(xt - x_sym), (x_sym, lo, hi))
        return sp.simplify(total)

    t_ba = _tangential_dev(ref_a["x"], ref_b["x"]) if ref_b else sp.Integer(0)
    t_xa = _tangential_dev(ref_a["x"], x_clamped)

    if fixed_sups:
        ref_desc = rf"\text{{Reference tangent at Fixed support }} {ref_a['label']} \; (x_A = {_fmt_num(ref_a['x'])}, \; \theta_A = 0)"
        geom_lines = [
            rf"\text{{Horizontal tangent at }} x_A = {_fmt_num(ref_a['x'])} \implies \theta_A = 0",
            rf"t_{{x/A}} = \int_{{{_fmt_num(min(ref_a['x'], x_clamped))}}}^{{{_fmt_num(max(ref_a['x'], x_clamped))}}} \frac{{M(x)}}{{EI}} ({_fmt_num(x_clamped)} - x)\,dx = {sp.latex(t_xa)}",
            rf"\delta({_fmt_num(x_clamped)}) = {_fmt_num(eval_res['delta_small'], 4)}\,{u.small_length}, \quad \theta({_fmt_num(x_clamped)}) = {_fmt_num(eval_res['theta_rad'], 6)}\,\text{{rad}}",
        ]
    elif ref_b:
        span_ab = ref_b["x"] - ref_a["x"]
        geom_lines = [
            rf"\text{{Reference tangent at }} {ref_a['label']} \; (x_A = {_fmt_num(ref_a['x'])}), \text{{ second support }} {ref_b['label']} \; (x_B = {_fmt_num(ref_b['x'])})",
            rf"t_{{B/A}} = {sp.latex(t_ba)}, \qquad \theta_A = -\frac{{t_{{B/A}}}}{{{_fmt_num(span_ab)}}} = {_fmt_num(ref_a['theta_right'], 6)}\,\text{{rad}}",
            rf"t_{{x/A}} = {sp.latex(t_xa)} \implies \delta({_fmt_num(x_clamped)}) = \theta_A (x - x_A) + t_{{x/A}} = {_fmt_num(eval_res['delta_small'], 4)}\,{u.small_length}",
        ]
    else:
        geom_lines = [rf"\delta({_fmt_num(x_clamped)}) = {_fmt_num(eval_res['delta_small'], 4)}\,{u.small_length}"]

    return {
        "supported": True,
        "target_x": x_clamped,
        "reference_latex": ref_desc if fixed_sups else rf"\text{{Reference tangent at Support }} {ref_a['label']} \; (x_A = {_fmt_num(ref_a['x'])})",
        "geometric_lines": geom_lines,
        "theta_rad": eval_res["theta_rad"],
        "delta": eval_res["delta"],
        "delta_small": eval_res["delta_small"],
        "small_unit": u.small_length,
    }
