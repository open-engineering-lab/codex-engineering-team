"""Учебные расчёты по данным examples/README.md, ревизия 1."""

from math import isclose


def check(label: str, actual: float, expected: float) -> None:
    if not isclose(actual, expected, rel_tol=1e-10, abs_tol=1e-10):
        raise SystemExit(f"FAIL {label}: {actual:g} != {expected:g}")


def line_load() -> None:
    pressure, width, length = 4.0, 2.5, 12.0  # kN/m², m, m
    q = pressure * width
    force = q * length
    check("q (kN/m)", q, 10)
    check("F (kN)", force, 120)
    check("area check (kN)", force, pressure * (width * length))
    print(f"OK 1  q = {q:g} kN/m, F = {force:g} kN")


def beam() -> None:
    span, x, load = 8.0, 3.0, 24.0  # m, m, kN
    rb = load * x / span
    ra = load - rb
    moment = ra * x
    check("RA (kN)", ra, 15)
    check("RB (kN)", rb, 9)
    check("Mmax (kN m)", moment, 45)
    check("right section (kN m)", moment, rb * (span - x))
    print(f"OK 2  RA = {ra:g} kN, RB = {rb:g} kN, Mmax = {moment:g} kN m")


def stress() -> None:
    force_kn, area_mm2 = 60.0, 300.0
    raw = force_kn / area_mm2
    mpa = force_kn * 1000 / area_mm2
    check("raw (kN/mm^2)", raw, 0.2)
    check("stress (MPa)", mpa, 200)
    check("conversion factor", mpa / raw, 1000)
    print(f"OK 3  {raw:g} kN/mm^2 = {mpa:g} MPa")


if __name__ == "__main__":
    line_load()
    beam()
    stress()
