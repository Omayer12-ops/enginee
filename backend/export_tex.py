"""Standalone LaTeX (.tex) generator for Solution Manual & Step-by-Step exports."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .solver import SolvedBeam


def build_latex_document(
    solved: SolvedBeam,
    eqm: dict[str, Any],
    equations: dict[str, Any],
    macaulay: dict[str, Any],
    vw: dict[str, Any] | None = None,
    mode: str = "complete",
) -> str:
    """Build a clean, compilable standalone LaTeX (.tex) document."""
    u = solved.units
    L = solved.request.length
    dsi = solved.stability.dsi or 0
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    lines = [
        r"\documentclass[11pt,a4paper]{article}",
        r"\usepackage[utf8]{inputenc}",
        r"\usepackage{amsmath,amssymb,booktabs,geometry}",
        r"\geometry{margin=0.85in}",
        r"\title{Beam Analysis Solution Manual}",
        rf"\date{{Generated {now}}}",
        r"\begin{document}",
        r"\maketitle",
        r"\section*{1. Problem Specifications}",
        r"\begin{itemize}",
        rf"  \item \textbf{{Total Span:}} $L = {L:g}\;\text{{{u.length}}}$",
        rf"  \item \textbf{{Flexural Rigidity:}} $\text{{{solved.ei_display}}}$",
        rf"  \item \textbf{{Degree of Static Indeterminacy:}} $\text{{DSI}} = {dsi}$",
        r"\end{itemize}",
        r"\section*{2. Support Reactions \& Node Analysis}",
        r"\begin{tabular}{llrrr}",
        r"\toprule",
        rf"Label & Type & $x$ ({u.length}) & $R_y$ ({u.force}) & $M_r$ ({u.moment}) \\",
        r"\midrule",
    ]
    for sr in solved.support_results:
        lines.append(
            rf"{sr['label']} & {sr['type'].title()} & {sr['x']:g} & ${sr['R_y_latex']}$ ({sr['R_y']:.3f}) & ${sr['M_r_latex']}$ ({sr['M_r']:.3f}) \\"
        )
    lines.extend([r"\bottomrule", r"\end{tabular}"])

    lines.append(rf"\section*{{3. Equilibrium ({eqm['method']})}}")
    lines.append(rf"\[ {eqm['governing_latex']} \]")
    for step in eqm["steps"]:
        lines.append(rf"\subsection*{{{step['title']}}}")
        for ltx in step["lines_latex"]:
            lines.append(rf"\[ {ltx} \]")

    if mode == "complete":
        lines.append(r"\section*{4. Piecewise Beam Equations}")
        for sec in equations["sections"]:
            lines.append(rf"\subsection*{{Interval ${sec['interval_latex']}$}}")
            lines.append(rf"\[ V(x) = {sec['V_frac']} \]")
            lines.append(rf"\[ M(x) = {sec['M_frac']} \]")
            lines.append(rf"\[ {equations['ei_label']}\,\theta(x) = {sec['EI_theta_frac']} \]")
            lines.append(rf"\[ {equations['ei_label']}\,\delta(x) = {sec['EI_delta_frac']} \]")

    lines.append(r"\section*{5. Macaulay Singularity Expressions}")
    lines.append(rf"\[ {macaulay['m_equation_latex']} \]")
    lines.append(rf"\[ {macaulay['theta_equation_latex']} \]")
    lines.append(rf"\[ {macaulay['delta_equation_latex']} \]")
    lines.append(rf"\[ {macaulay['constants']['C1_latex']}, \qquad {macaulay['constants']['C2_latex']} \]")

    if vw and vw.get("supported"):
        lines.append(rf"\section*{{6. Virtual Work Derivation ($x = {vw['target_x']:g}\;\text{{{u.length}}}$)}}")
        for iv in vw["intervals"]:
            lines.append(rf"\[ \int_{{{iv['interval_latex']}}} \frac{{({iv['M_latex']})({iv['m_latex']})}}{{EI}}\,dx = {iv['val_latex']} \]")
        lines.append(rf"\[ \text{{Result}} = {vw['final_symbolic_latex']} \approx {vw['exact_display']:.6f}\;\text{{{vw['unit_display']}}} \]")

    if solved.stress_result.get("available"):
        st = solved.stress_result
        lines.append(r"\section*{7. Maximum Flexural \& Shear Stress}")
        lines.append(rf"\begin{{itemize}}")
        lines.append(rf"  \item \textbf{{Cross Section:}} {st['description']}")
        if st.get("sigma_max") is not None:
            lines.append(rf"  \item $\sigma_{{\max}} = \frac{{|M|_{{\max}} c}}{{I}} = {st['sigma_max']:.4f}\;\text{{{st['stress_unit']}}}$")
        if st.get("tau_max") is not None:
            lines.append(rf"  \item $\tau_{{\max}} = \frac{{|V|_{{\max}} Q}}{{I b}} = {st['tau_max']:.4f}\;\text{{{st['stress_unit']}}}$")
        lines.append(r"\end{itemize}")

    lines.append(r"\end{document}")
    return "\n".join(lines)
