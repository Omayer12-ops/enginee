"""Pydantic data models for the Beam Solver API."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

from .units import UnitSystemId
from .sections import ShapeType


SupportType = Literal["pin", "roller", "fixed", "hinge", "spring"]
LoadType = Literal["point", "udl", "uvl", "moment"]
ApplyToSide = Literal["auto", "left", "right"]
RigidityMode = Literal["separate", "constant", "zoned"]
ZonedType = Literal["multiplier", "exact_inertia"]


class ZoneItem(BaseModel):
    start: float
    end: float
    value: float


class RigiditySpec(BaseModel):
    mode: RigidityMode = "separate"
    constant_ei: float = 213333.3333333333
    E: float = 200.0
    shape: ShapeType = "rectangle"
    shape_params: dict[str, float] = Field(
        default_factory=lambda: {"width": 200.0, "height": 400.0}
    )
    zoned_type: ZonedType = "multiplier"
    zones: list[ZoneItem] = Field(
        default_factory=lambda: [
            ZoneItem(start=0.0, end=5.0, value=1.0),
            ZoneItem(start=5.0, end=10.0, value=2.0),
        ],
        max_length=25,
    )


class SupportItem(BaseModel):
    type: SupportType
    x: float
    k: float | None = None
    settlement: float = 0.0


class LoadItem(BaseModel):
    type: LoadType
    mag: float
    end_mag: float | None = None
    start: float
    end: float | None = None
    apply_to: ApplyToSide = "auto"


class BeamSolveRequest(BaseModel):
    unit_system: UnitSystemId = "metric_kn"
    length: float = Field(default=10.0, gt=0.0, le=10000.0)
    rigidity: RigiditySpec = Field(default_factory=RigiditySpec)
    supports: list[SupportItem] = Field(
        default_factory=lambda: [
            SupportItem(type="pin", x=0.0),
            SupportItem(type="roller", x=10.0),
        ],
        max_length=25,
    )
    enable_settlement: bool = False
    loads: list[LoadItem] = Field(
        default_factory=lambda: [
            LoadItem(type="udl", mag=100.0, start=0.0, end=10.0),
            LoadItem(type="point", mag=50.0, start=3.0),
        ],
        max_length=40,
    )
    inspect_x: float | None = None
    virtual_work_x: float | None = None
    virtual_work_qty: Literal["deflection", "slope"] = "deflection"
    conjugate_x: float | None = None
    amm_x: float | None = None
