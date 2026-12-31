"""Synthetic structural examples, revision 1. Units: N, mm. See structures.md."""

from math import hypot, isclose


def check(label: str, actual: float, expected: float) -> None:
    if not isclose(actual, expected, rel_tol=1e-10, abs_tol=1e-10):
        raise SystemExit(f"FAIL {label}: {actual:g} != {expected:g}")


def cantilever() -> None:
    length, modulus, inertia = 3000.0, 200_000.0, 90_000_000.0
    tip, uniform = 6000.0, 4.0  # N, N/mm
    rigidity = modulus * inertia
    reaction = tip + uniform * length
    moment = tip * length + uniform * length**2 / 2
    deflection = tip * length**3 / (3 * rigidity) + uniform * length**4 / (8 * rigidity)

    # Unit-load method. x starts at the fixed end. The integrand is cubic,
    # so one Simpson panel integrates it exactly up to rounding.
    def integrand(x: float) -> float:
        arm = length - x
        bending = -moment + reaction * x - uniform * x**2 / 2
        return bending * (-arm) / rigidity

    integral = length * (integrand(0) + 4 * integrand(length / 2) + integrand(length)) / 6
    check("vertical reaction (N)", reaction, 18_000)
    check("support moment (N mm)", moment, 36_000_000)
    check("tip deflection (mm)", deflection, 5.25)
    check("unit-load integral (mm)", integral, deflection)
    print(f"1. Cantilever | EI = {rigidity:g} N mm^2 | R = {reaction/1000:g} kN up | "
          f"M = {moment/1e6:g} kN m counterclockwise")
    print(f"   Tip down (mm): closed form = {deflection:.6f}, unit load = {integral:.6f}")


def two_bar_hanger() -> None:
    # Upper anchors at (+/-run, 0), lower joint at (0, drop). Positive y down.
    run, drop, load = 3000.0, 4000.0, 80_000.0
    modulus, left_area, right_area = 200_000.0, 2000.0, 1000.0
    length = hypot(run, drop)
    c, s = run / length, drop / length
    left = modulus * left_area / length
    right = modulus * right_area / length

    # Assemble the two translations of the lower joint and solve K u = (0, load).
    xx, yy = (left + right) * c**2, (left + right) * s**2
    xy = (left - right) * c * s
    det = xx * yy - xy**2
    ux, uy = -xy * load / det, xx * load / det

    # Independent route: equilibrium gives equal tensions despite unequal areas.
    tension = load / (2 * s)
    dl = tension * length / (modulus * left_area)
    dr = tension * length / (modulus * right_area)
    x_ref, y_ref = (dl - dr) / (2 * c), (dl + dr) / (2 * s)
    check("left tension (N)", left * (c * ux + s * uy), tension)
    check("right tension (N)", right * (-c * ux + s * uy), tension)
    check("ux (mm)", ux, x_ref)
    check("uy (mm)", uy, y_ref)
    check("ux benchmark (mm)", ux, -25 / 48)
    check("uy benchmark (mm)", uy, 75 / 64)
    print(f"2. Two-bar hanger | EA/L (N/mm): left = {left:g}, right = {right:g} | "
          f"tension = {tension/1000:g} kN each")
    print(f"   Joint (right, down) in mm: stiffness = ({ux:.6f}, {uy:.6f}), "
          f"compatibility = ({x_ref:.6f}, {y_ref:.6f})")


if __name__ == "__main__":
    cantilever()
    two_bar_hanger()
    print("PASS: numerical checks only. No design or code compliance assessment.")
