"""FastAPI server exposing the structural solver, derivations, practice generator, and exports."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .derivations import (
    build_area_moment_derivation,
    build_conjugate_beam_derivation,
    build_equilibrium_derivation,
    build_macaulay_derivation,
    build_piecewise_equations,
    build_virtual_work_derivation,
)
from .export_tex import build_latex_document
from .models import BeamSolveRequest
from .practice import Difficulty, generate_practice_beam
from .solver import evaluate_at_x, solve_beam
from .stability import analyze_stability
from .units import UNIT_SYSTEMS

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT_DIR / "frontend"

app = FastAPI(title="Beam Studio — Structural Analysis API", version="1.0.0")


class InspectRequest(BaseModel):
    beam: BeamSolveRequest
    x: float


class DeflectionMethodRequest(BaseModel):
    beam: BeamSolveRequest
    method: str = "macaulay"
    target_x: float = 5.0
    qty: str = "deflection"
    in_terms_of_ei: bool = False


class ExportTexRequest(BaseModel):
    beam: BeamSolveRequest
    mode: str = "complete"
    include_vw: bool = False
    target_x: float = 5.0


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/units")
def get_units() -> dict[str, Any]:
    return {
        uid: {
            "id": u.id,
            "label": u.label,
            "length": u.length,
            "small_length": u.small_length,
            "small_per_length": u.small_per_length,
            "force": u.force,
            "distributed": u.distributed,
            "moment": u.moment,
            "spring_k": u.spring_k,
            "modulus": u.modulus,
            "inertia": u.inertia,
            "first_moment": u.first_moment,
            "ei": u.ei,
            "stress": u.stress,
            "default_L": u.default_L,
            "default_E": u.default_E,
            "default_rect_b": u.default_rect_b,
            "default_rect_h": u.default_rect_h,
            "default_udl": u.default_udl,
            "default_point_load": u.default_point_load,
        }
        for uid, u in UNIT_SYSTEMS.items()
    }


@app.post("/api/validate")
def validate_beam(req: BeamSolveRequest) -> dict[str, Any]:
    rep = analyze_stability(req)
    return {
        "is_valid": rep.is_valid,
        "is_stable": rep.is_stable,
        "dsi": rep.dsi,
        "title": rep.title,
        "detail": rep.detail,
        "actionable_fix": rep.actionable_fix,
        "errors": rep.errors or [],
    }


@app.post("/api/solve")
def solve_endpoint(req: BeamSolveRequest) -> dict[str, Any]:
    rep = analyze_stability(req)
    if not rep.is_valid or not rep.is_stable:
        raise HTTPException(
            status_code=400,
            detail={
                "title": rep.title,
                "detail": rep.detail,
                "actionable_fix": rep.actionable_fix,
                "errors": rep.errors or [],
            },
        )
    try:
        solved = solve_beam(req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail={"title": "Solver Error", "detail": str(exc)}) from exc

    target_x = req.inspect_x if req.inspect_x is not None else round(req.length * 0.485, 3)
    vw_x = req.virtual_work_x if req.virtual_work_x is not None else target_x
    cb_x = req.conjugate_x if req.conjugate_x is not None else target_x
    amm_x = req.amm_x if req.amm_x is not None else target_x

    eqm = build_equilibrium_derivation(solved)
    equations = build_piecewise_equations(solved)
    macaulay = build_macaulay_derivation(solved, target_x)
    vw = build_virtual_work_derivation(solved, vw_x, req.virtual_work_qty)
    cb = build_conjugate_beam_derivation(solved, cb_x)
    amm = build_area_moment_derivation(solved, amm_x)
    inspection = evaluate_at_x(solved, target_x)

    return {
        "units": get_units()[req.unit_system],
        "dsi": solved.stability.dsi,
        "ei_base": float(solved.ei_base),
        "ei_display": solved.ei_display,
        "is_zoned": solved.is_zoned,
        "has_hinge": solved.has_hinge,
        "has_spring": solved.has_spring,
        "has_settlement": solved.has_settlement,
        "equilibrium_residual": {
            "sum_fy": solved.equilibrium_residual[0],
            "sum_m0": solved.equilibrium_residual[1],
        },
        "support_results": solved.support_results,
        "extremes": solved.extremes,
        "chart_data": solved.chart_data,
        "inspection": inspection,
        "stress": solved.stress_result,
        "equilibrium": eqm,
        "equations": equations,
        "deflection_methods": {
            "macaulay": macaulay,
            "virtual_work": vw,
            "conjugate_beam": cb,
            "area_moment": amm,
        },
    }


@app.post("/api/inspect")
def inspect_x_endpoint(payload: InspectRequest) -> dict[str, Any]:
    solved = solve_beam(payload.beam)
    return {
        "inspection": evaluate_at_x(solved, payload.x),
        "macaulay": build_macaulay_derivation(solved, payload.x),
    }


@app.post("/api/deflection-method")
def deflection_method_endpoint(payload: DeflectionMethodRequest) -> dict[str, Any]:
    solved = solve_beam(payload.beam)
    m = payload.method
    if m == "macaulay":
        return build_macaulay_derivation(solved, payload.target_x)
    if m == "virtual_work":
        return build_virtual_work_derivation(solved, payload.target_x, payload.qty, payload.in_terms_of_ei)
    if m == "conjugate_beam":
        return build_conjugate_beam_derivation(solved, payload.target_x, payload.in_terms_of_ei)
    if m == "area_moment":
        return build_area_moment_derivation(solved, payload.target_x, payload.in_terms_of_ei)
    raise HTTPException(status_code=400, detail=f"Unknown method: {m}")


@app.get("/api/practice")
def practice_endpoint(
    difficulty: Difficulty = Query("easy"),
    unit_system: str = Query("metric_kn"),
) -> dict[str, Any]:
    beam_req = generate_practice_beam(difficulty, unit_system)
    return beam_req.model_dump()


@app.post("/api/export/tex")
def export_tex_endpoint(payload: ExportTexRequest) -> PlainTextResponse:
    solved = solve_beam(payload.beam)
    eqm = build_equilibrium_derivation(solved)
    equations = build_piecewise_equations(solved)
    macaulay = build_macaulay_derivation(solved, payload.target_x)
    vw = build_virtual_work_derivation(solved, payload.target_x) if payload.include_vw else None
    tex = build_latex_document(solved, eqm, equations, macaulay, vw=vw, mode=payload.mode)
    return PlainTextResponse(
        content=tex,
        headers={"Content-Disposition": f'attachment; filename="beam_solution_{payload.mode}.tex"'},
    )


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "index.html"))
