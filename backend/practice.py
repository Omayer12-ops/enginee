"""Textbook-clean Practice Beam Problem Generator across 4 difficulty tiers."""

from __future__ import annotations

import random
from typing import Literal

from .models import BeamSolveRequest, LoadItem, RigiditySpec, SupportItem, ZoneItem
from .units import get_unit_system

Difficulty = Literal["easy", "medium", "hard", "advanced"]


def generate_practice_beam(difficulty: Difficulty, unit_system: str = "metric_kn") -> BeamSolveRequest:
    """Generate a guaranteed-stable, textbook-clean practice problem."""
    u = get_unit_system(unit_system)
    is_us = unit_system.startswith("us_")
    rng = random.Random()

    L = float(rng.choice([18, 24, 30, 36] if is_us else [6, 8, 10, 12]))
    f_step = 5.0 if unit_system in ("metric_kn", "us_kip") else 100.0
    w_step = 5.0 if unit_system in ("metric_kn", "us_kip") else 50.0

    def pick_pos(lo: float, hi: float) -> float:
        opts = [float(x) for x in range(int(lo), int(hi) + 1) if lo <= x <= hi]
        return rng.choice(opts) if opts else (lo + hi) / 2.0

    rigidity = RigiditySpec(
        mode="separate",
        E=u.default_E,
        shape="rectangle",
        shape_params={"width": u.default_rect_b, "height": u.default_rect_h},
        constant_ei=u.default_E * (u.default_rect_b * (u.default_rect_h ** 3) / 12.0) * u.ei_from_e_i_factor,
    )

    if difficulty == "easy":
        # Simply supported or cantilever with 1-2 clean loads
        if rng.random() < 0.65:
            supports = [SupportItem(type="pin", x=0.0), SupportItem(type="roller", x=L)]
        else:
            supports = [SupportItem(type="fixed", x=0.0)]
        p1 = rng.choice([2, 4, 6, 8]) * f_step
        w1 = rng.choice([2, 3, 4, 5]) * w_step
        loads = [
            LoadItem(type="udl", mag=w1, start=0.0, end=L),
            LoadItem(type="point", mag=p1, start=pick_pos(2, L - 2)),
        ]
        return BeamSolveRequest(unit_system=unit_system, length=L, rigidity=rigidity, supports=supports, loads=loads)

    if difficulty == "medium":
        # Overhanging beam or determinate with UVL + moment
        pattern = rng.choice(["overhang", "cantilever_uvl", "hinge_simple"])
        if pattern == "overhang":
            a = float(rng.choice([2, 3]) if not is_us else rng.choice([4, 6]))
            b = L - a
            supports = [SupportItem(type="pin", x=a), SupportItem(type="roller", x=b)]
            loads = [
                LoadItem(type="udl", mag=rng.choice([2, 4, 6]) * w_step, start=0.0, end=b),
                LoadItem(type="point", mag=rng.choice([3, 5, 8]) * f_step, start=L),
            ]
        elif pattern == "cantilever_uvl":
            supports = [SupportItem(type="fixed", x=0.0)]
            split = L / 2.0
            loads = [
                LoadItem(type="uvl", mag=0.0, end_mag=rng.choice([4, 6, 8]) * w_step, start=0.0, end=split),
                LoadItem(type="point", mag=rng.choice([3, 4, 5]) * f_step, start=L),
                LoadItem(type="moment", mag=rng.choice([-2, 2, 4]) * f_step * 2.0, start=split),
            ]
        else:
            h_x = round(L * 0.4)
            supports = [
                SupportItem(type="fixed", x=0.0),
                SupportItem(type="hinge", x=float(h_x)),
                SupportItem(type="roller", x=L),
            ]
            loads = [
                LoadItem(type="udl", mag=rng.choice([2, 3, 4]) * w_step, start=0.0, end=L),
                LoadItem(type="point", mag=rng.choice([3, 5]) * f_step, start=float(h_x + 2)),
            ]
        return BeamSolveRequest(unit_system=unit_system, length=L, rigidity=rigidity, supports=supports, loads=loads)

    if difficulty == "hard":
        # Continuous 2-span or propped cantilever indeterminate beam
        mid = L / 2.0
        if rng.random() < 0.6:
            supports = [
                SupportItem(type="pin", x=0.0),
                SupportItem(type="roller", x=mid),
                SupportItem(type="roller", x=L),
            ]
        else:
            supports = [SupportItem(type="fixed", x=0.0), SupportItem(type="roller", x=L)]
        loads = [
            LoadItem(type="udl", mag=rng.choice([3, 4, 5]) * w_step, start=0.0, end=mid),
            LoadItem(type="uvl", mag=0.0, end_mag=rng.choice([4, 6]) * w_step, start=mid, end=L),
            LoadItem(type="point", mag=rng.choice([4, 6]) * f_step, start=pick_pos(1, mid - 1)),
        ]
        return BeamSolveRequest(unit_system=unit_system, length=L, rigidity=rigidity, supports=supports, loads=loads)

    # advanced: Continuous multi-span with zoned EI or elastic spring + settlement
    mid = L / 2.0
    if rng.random() < 0.5:
        rigidity_zoned = RigiditySpec(
            mode="zoned",
            zoned_type="multiplier",
            zones=[
                ZoneItem(start=0.0, end=mid, value=1.0),
                ZoneItem(start=mid, end=L, value=2.0),
            ],
        )
        supports = [
            SupportItem(type="fixed", x=0.0),
            SupportItem(type="roller", x=mid),
            SupportItem(type="roller", x=L),
        ]
        loads = [
            LoadItem(type="udl", mag=rng.choice([3, 4, 5]) * w_step, start=0.0, end=L),
            LoadItem(type="moment", mag=rng.choice([2, 3]) * f_step * 2.0, start=mid),
        ]
        return BeamSolveRequest(unit_system=unit_system, length=L, rigidity=rigidity_zoned, supports=supports, loads=loads)

    k_val = 5000.0 if not is_us else 500.0
    settle_val = 0.015 if not is_us else 0.04
    supports = [
        SupportItem(type="pin", x=0.0),
        SupportItem(type="spring", x=mid, k=k_val, settlement=settle_val),
        SupportItem(type="roller", x=L),
    ]
    loads = [
        LoadItem(type="udl", mag=rng.choice([2, 3, 4]) * w_step, start=0.0, end=L),
        LoadItem(type="point", mag=rng.choice([3, 5]) * f_step, start=pick_pos(1, mid - 1)),
    ]
    return BeamSolveRequest(
        unit_system=unit_system,
        length=L,
        rigidity=rigidity,
        supports=supports,
        enable_settlement=True,
        loads=loads,
    )
