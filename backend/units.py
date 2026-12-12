"""Unit system definitions and physical conversion helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

UnitSystemId = Literal["metric_kn", "metric_n", "us_kip", "us_lb"]


@dataclass(frozen=True)
class UnitSystem:
    """Defines display labels and exact conversion factors for a unit system.

    Internal solver consistency:
      Beam length `L` and positions `x` are solved directly in the active
      `length_unit` (m or ft), forces in `force_unit`, moments in `moment_unit`,
      and `EI` in `ei_unit` (`force_unit * length_unit^2`).
      Therefore:
        - V(x) is in `force_unit`
        - M(x) is in `moment_unit`
        - slope(x) = (EI*theta) / EI is dimensionless (radians)
        - deflection(x) = (EI*y) / EI is in `length_unit`
    """

    id: UnitSystemId
    label: str
    length: str
    small_length: str  # mm or in (for cross-section & deflection display)
    small_per_length: float  # 1000 for m->mm, 12 for ft->in
    force: str
    distributed: str
    moment: str
    spring_k: str
    modulus: str
    inertia: str
    first_moment: str
    ei: str
    stress: str
    # Factor converting (E_input * I_input) -> EI in (force * length^2)
    ei_from_e_i_factor: float
    # Factor converting (M_moment * c_small / I_inertia) -> stress_unit
    bending_stress_factor: float
    # Factor converting (V_force * Q_first_moment / (I_inertia * b_small)) -> stress_unit
    shear_stress_factor: float
    # Sensible defaults when switching unit system
    default_L: float
    default_E: float
    default_rect_b: float
    default_rect_h: float
    default_udl: float
    default_point_load: float


UNIT_SYSTEMS: dict[UnitSystemId, UnitSystem] = {
    "metric_kn": UnitSystem(
        id="metric_kn",
        label="Metric (kN, m, MPa)",
        length="m",
        small_length="mm",
        small_per_length=1000.0,
        force="kN",
        distributed="kN/m",
        moment="kN·m",
        spring_k="kN/m",
        modulus="GPa",
        inertia="mm⁴",
        first_moment="mm³",
        ei="kN·m²",
        stress="MPa",
        # E[GPa]=1e6 kN/m^2, I[mm^4]=1e-12 m^4 => factor = 1e-6
        ei_from_e_i_factor=1e-6,
        # M[kN*m]*c[mm]/I[mm^4] * 1e6 -> MPa
        bending_stress_factor=1e6,
        # V[kN]*Q[mm^3]/(I[mm^4]*b[mm]) * 1e3 -> MPa
        shear_stress_factor=1e3,
        default_L=10.0,
        default_E=200.0,
        default_rect_b=200.0,
        default_rect_h=400.0,
        default_udl=100.0,
        default_point_load=50.0,
    ),
    "metric_n": UnitSystem(
        id="metric_n",
        label="Metric (N, m, Pa)",
        length="m",
        small_length="mm",
        small_per_length=1000.0,
        force="N",
        distributed="N/m",
        moment="N·m",
        spring_k="N/m",
        modulus="GPa",
        inertia="mm⁴",
        first_moment="mm³",
        ei="N·m²",
        stress="Pa",
        # E[GPa]=1e9 N/m^2, I[mm^4]=1e-12 m^4 => factor = 1e-3
        ei_from_e_i_factor=1e-3,
        # M[N*m]*c[mm]/I[mm^4] * 1e9 -> Pa
        bending_stress_factor=1e9,
        # V[N]*Q[mm^3]/(I[mm^4]*b[mm]) * 1e6 -> Pa
        shear_stress_factor=1e6,
        default_L=10.0,
        default_E=200.0,
        default_rect_b=200.0,
        default_rect_h=400.0,
        default_udl=1000.0,
        default_point_load=500.0,
    ),
    "us_kip": UnitSystem(
        id="us_kip",
        label="US Customary (kips, ft, ksi)",
        length="ft",
        small_length="in",
        small_per_length=12.0,
        force="kips",
        distributed="kips/ft",
        moment="kip·ft",
        spring_k="kips/ft",
        modulus="ksi",
        inertia="in⁴",
        first_moment="in³",
        ei="kips·ft²",
        stress="ksi",
        # E[ksi]=144 kips/ft^2, I[in^4]=1/12^4 ft^4 => factor = 1/144
        ei_from_e_i_factor=1.0 / 144.0,
        # M[kip*ft]*12[in/ft]*c[in]/I[in^4] -> ksi
        bending_stress_factor=12.0,
        # V[kip]*Q[in^3]/(I[in^4]*b[in]) -> ksi
        shear_stress_factor=1.0,
        default_L=30.0,
        default_E=29000.0,
        default_rect_b=8.0,
        default_rect_h=16.0,
        default_udl=2.0,
        default_point_load=10.0,
    ),
    "us_lb": UnitSystem(
        id="us_lb",
        label="US Customary (lb, ft, psi)",
        length="ft",
        small_length="in",
        small_per_length=12.0,
        force="lb",
        distributed="lb/ft",
        moment="lb·ft",
        spring_k="lb/ft",
        modulus="psi",
        inertia="in⁴",
        first_moment="in³",
        ei="lb·ft²",
        stress="psi",
        ei_from_e_i_factor=1.0 / 144.0,
        bending_stress_factor=12.0,
        shear_stress_factor=1.0,
        default_L=30.0,
        default_E=29000000.0,
        default_rect_b=8.0,
        default_rect_h=16.0,
        default_udl=200.0,
        default_point_load=1000.0,
    ),
}


def get_unit_system(unit_id: str) -> UnitSystem:
    if unit_id not in UNIT_SYSTEMS:
        raise ValueError(f"Unsupported unit system: {unit_id!r}")
    return UNIT_SYSTEMS[unit_id]  # type: ignore[index]
