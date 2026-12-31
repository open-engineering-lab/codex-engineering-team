"""EW-07. Аналитические задачи в СИ. Условия и примеры см. в CALCULATIONS.md."""
from fractions import Fraction
from io import BytesIO
import math
import sys


def _rectangle(b, h):
    area = b * h
    ix, iy = area * h**2 / 12, area * b**2 / 12
    return {
        "A": (area, "m^2", "b h"),
        "Ix": (ix, "m^4", "b h³ / 12"),
        "Iy": (iy, "m^4", "h b³ / 12"),
        "Wx": (2 * ix / h, "m^3", "2 Ix / h"),
        "Wy": (2 * iy / b, "m^3", "2 Iy / b"),
    }


def _udl(L, q, E, I, x):
    d = L - x
    return {
        "RA": (q * L / 2, "N", "q L / 2"),
        "RB": (q * L / 2, "N", "q L / 2"),
        "M": (q * x * d / 2, "N*m", "q x (L − x) / 2"),
        "Mmax": (q * L**2 / 8, "N*m", "q L² / 8"),
        "w": (q * x * d * (L**2 + x * d) / (24 * E * I), "m",
              "q x (L − x) [L² + x (L − x)] / (24 E I)"),
        "wmax": (5 * q * L**4 / (384 * E * I), "m", "5 q L⁴ / (384 E I)"),
    }


def _ordinate(L, a, x):
    return min(a, x) * (L - max(a, x)) / L


def _influence(L, a, x):
    return {"eta": (_ordinate(L, a, x), "m", "min(a, x) [L − max(a, x)] / L")}


def _point(L, P, E, I, a, x):
    # При x > a отражаем расчётную схему относительно середины пролёта.
    t, c = (x, L - a) if x <= a else (L - x, a)
    return {
        "RA": (P * (L - a) / L, "N", "P (L − a) / L"),
        "RB": (P * a / L, "N", "P a / L"),
        "M": (P * _ordinate(L, a, x), "N*m", "P min(a, x) [L − max(a, x)] / L"),
        "Mmax": (P * a * (L - a) / L, "N*m", "P a (L − a) / L"),
        "w": (P * c * t * (L**2 - c**2 - t**2) / (6 * L * E * I), "m",
              "P c t (L² − c² − t²) / (6 L E I)"),
    }


_BEAM = ("Две шарнирные опоры. Постоянная жёсткость EI, малые упругие прогибы. "
         "Нагрузка и прогиб положительны вниз, реакции вверх. "
         "Положительный момент растягивает нижние волокна. ")
_METHODS = {
    "rectangle": (_rectangle, "b h", "Сплошной прямоугольник. Центральная ось x вдоль b, y вдоль h."),
    "udl": (_udl, "L q E I x", _BEAM + "Равномерная нагрузка на всём пролёте. Сечение x."),
    "point": (_point, "L P E I a x", _BEAM + "Сила в a, сечение x. "
              "При x ≤ a принимаем t = x, c = L − a. При x > a принимаем t = L − x, c = a."),
    "influence": (_influence, "L a x", "Две шарнирные опоры. Линия влияния момента в сечении a. "
                  "В точке x действует единичная сила вниз. Растяжение снизу даёт знак плюс."),
}
_UNITS = {"b": "m", "h": "m", "L": "m", "x": "m", "a": "m",
          "q": "N/m", "P": "N", "E": "Pa", "I": "m^4"}


def _checked(name, pair):
    if type(pair) not in (tuple, list) or len(pair) != 2:
        raise ValueError(f"{name}: требуется пара (значение, единица СИ)")
    value, unit = pair
    if type(unit) is not str or unit != _UNITS[name]:
        raise ValueError(f"{name}: требуется единица {_UNITS[name]}")
    if type(value) not in (int, float) or abs(value) > sys.float_info.max or not math.isfinite(value):
        raise ValueError(f"{name}: требуется конечное число в диапазоне float")
    if value < 0 or (value == 0 and name not in ("a", "x", "P", "q")):
        raise ValueError(f"{name}: недопустимый знак или ноль")
    return Fraction(str(value))


def _number(name, exact):
    try:
        value = float(exact)
    except OverflowError as exc:
        raise ValueError(f"{name}: превышен диапазон float") from exc
    if not math.isfinite(value) or (exact and abs(value) < sys.float_info.min):
        raise ValueError(f"{name}: результат вне нормального диапазона float")
    return value


def _solve(method, inputs):
    if type(method) is not str or method not in _METHODS:
        raise ValueError("Неизвестная методика")
    algorithm, names, model = _METHODS[method]
    keys = names.split()
    if set(inputs) != set(keys):
        raise ValueError(f"{method}: требуется точный набор параметров {names}")
    values = {k: _checked(k, inputs[k]) for k in keys}
    for k in ("a", "x"):
        if k in values and values[k] > values["L"]:
            raise ValueError(f"{k}: координата вне пролёта")
    result = algorithm(**values)
    rows = [("Вход", k, inputs[k][0], _UNITS[k], "") for k in keys]
    rows.extend(("Итог", k, _number(k, value), unit, formula)
                for k, (value, unit, formula) in result.items())
    return model, rows


def calculate(method, **inputs):
    """Вернуть результаты как словарь пар (число, единица СИ)."""
    _, rows = _solve(method, inputs)
    return {name: (value, unit) for kind, name, value, unit, _ in rows if kind == "Итог"}


_HEADER = ("Раздел", "Параметр", "Значение", "Единица СИ", "Формула")
_NOTE = "Координаты отсчитываются от левой опоры балки. Нормативные проверки не выполнялись."


def report(method, **inputs):
    """Вернуть расчётный отчёт Markdown с исходными данными и формулами."""
    model, rows = _solve(method, inputs)
    lines = [f"# EW-07 / {method}", "", model, "", _NOTE, "",
             " | ".join(_HEADER), "--- | --- | ---: | --- | ---"]
    lines.extend(f"{kind} | {name} | {value} | `{unit}` | {formula}"
                 for kind, name, value, unit, formula in rows)
    return "\n".join(lines) + "\n"


def xlsx(method, **inputs):
    """Вернуть байты XLSX. Формулы пояснительные, числа статические."""
    model, rows = _solve(method, inputs)
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = method
    for idx, line in enumerate((f"EW-07 / {method}", model, _NOTE), 1):
        ws.merge_cells(start_row=idx, start_column=1, end_row=idx, end_column=5)
        ws.cell(idx, 1, line).alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[2].height = 62
    ws.append(_HEADER)
    for row in rows:
        # Excel хранит примерно 15 значащих цифр. Сохраняем также исходное представление.
        value = row[2]
        if value and not 1e-307 <= abs(value) <= 1e307:
            raise ValueError(f"{row[1]}: значение вне диапазона экспорта Excel")
        ws.append((*row, str(value)))
    ws["F4"] = "Число в Python (текст)"
    ws.freeze_panes = "C5"
    for column, width in zip("ABCDEF", (13, 15, 24, 15, 49, 29)):
        ws.column_dimensions[column].width = width
    for cell in ws[4]:
        cell.fill = PatternFill("solid", fgColor="173651")
        cell.font = Font(bold=True, color="FFFFFF")
    for cell in ws["C"][4:]:
        cell.number_format = "0.000000000000E+00"
    out = BytesIO()
    wb.save(out)
    wb.close()
    return out.getvalue()
