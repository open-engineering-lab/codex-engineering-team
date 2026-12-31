"""EW-09. Проверка заданных объектов DXF в плоскости XY модели. Только чтение."""
import argparse
import hashlib
import io
import json
import math
import re
from collections import Counter
from pathlib import Path
from fractions import Fraction


def _number(x):
    if type(x) not in (int, float) or not math.isfinite(x):
        raise ValueError("Требуется конечное число")
    return x


def _exact(value):
    # Кратчайшая десятичная запись прочитанного числа. Вычитать после преобразования.
    return value if isinstance(value, Fraction) else Fraction(str(value))


def _span(start, end):
    return _exact(end) - _exact(start)


def _rules(rules):
    required = {"source", "tolerance_mm", "units", "frame"}
    optional = {"bolts": ("layer", "block", "count"), "ribs": ("layer", "pitch_mm"),
                "plate": ("layer", "width_mm", "height_mm"), "holes": ("layer",),
                "chain": ("layer", "style", "x0_mm", "x1_mm", "dimscale")}
    if (not isinstance(rules, dict) or not required <= rules.keys()
            or rules.keys() - required - optional.keys() or not optional.keys() & rules.keys()):
        raise ValueError("Проверьте состав задания")
    if rules["units"] != "mm" or rules["frame"] != "WCS-XY":
        raise ValueError("Поддерживаются мм и WCS-XY")
    if not isinstance(rules["source"], str) or not rules["source"].strip():
        raise ValueError("Нужна ссылка на источник расчётных параметров")
    if _number(rules["tolerance_mm"]) < 0:
        raise ValueError("Отрицательный допуск")
    for name in optional.keys() & rules.keys():
        group = rules[name]
        if not isinstance(group, dict) or group.keys() != set(optional[name]):
            raise ValueError(f"Проверьте поля {name}")
        for k, v in group.items():
            if k in ("block", "layer", "style"):
                if not isinstance(v, str) or not v.strip():
                    raise ValueError(k)
            elif k == "count":
                if type(v) is not int or v < 1:
                    raise ValueError(k)
            elif _number(v) <= 0 and k not in ("x0_mm", "x1_mm"):
                raise ValueError(k)
        if name == "chain" and group["x1_mm"] <= group["x0_mm"]:
            raise ValueError("Проверьте направление цепочки по X")


def _load(data):
    import ezdxf
    from ezdxf.filemanagement import dxf_stream_info
    if data.startswith((b"AC10", b"AutoCAD Binary DXF")) or data.rstrip().rsplit(None, 2)[-2:] != [b"0", b"EOF"]:
        raise ValueError("Ожидается полный текстовый DXF")
    info = dxf_stream_info(io.StringIO(data.decode("latin1"), newline=None))
    doc = ezdxf.read(io.StringIO(data.decode(info.encoding), newline=None))
    if doc.header.get("$INSUNITS") != 4:
        raise ValueError("DXF должен явно задавать миллиметры ($INSUNITS=4)")
    return doc


def _xy(pt):
    if len(pt) > 2 and pt[2] != 0:
        raise ValueError("Объект вне плоскости XY")
    return (_number(float(pt[0])), _number(float(pt[1])))


def _geometry(e):
    d = e.dxf
    kind = e.dxftype()
    if tuple(getattr(d, "extrusion", (0, 0, 1))) != (0, 0, 1) or getattr(d, "thickness", 0):
        raise ValueError("Нестандартная нормаль или толщина")
    if kind == "LINE":
        a, b = sorted((_xy(d.start), _xy(d.end)))
        if a == b or a[0] != b[0]:
            raise ValueError("Для ребра нужен вертикальный отрезок")
        return {"a": a, "b": b}
    if kind == "CIRCLE":
        if _number(d.radius) <= 0:
            raise ValueError("Неположительный радиус")
        return {"center": _xy(d.center), "radius": d.radius}
    if kind == "LWPOLYLINE":
        if len(e) != 4 or not e.closed or e.has_arc or e.has_width or d.elevation != 0:
            raise ValueError("Нужен замкнутый контур из четырёх прямых сторон без ширины")
        pts = [_xy(p) for p in e.get_points("xy")]
        xs, ys = map(sorted, map(set, zip(*pts)))
        if (len(xs) != 2 or len(ys) != 2 or len(set(pts)) != 4 or
                any(a[0] != b[0] and a[1] != b[1] for a, b in zip(pts, pts[1:] + pts[:1]))):
            raise ValueError("Нужен прямоугольник со сторонами вдоль осей")
        return {"x": xs, "y": ys, "width_mm": float(_span(*xs)),
                "height_mm": float(_span(*ys))}
    if kind == "INSERT":
        block = e.block()
        if (block is None or block.block.is_xref or block.block.is_xref_overlay or
                d.row_count != 1 or d.column_count != 1 or not len(block)):
            raise ValueError("Неодиночная, пустая или внешняя вставка")
        return {"point": _xy(d.insert), "block": d.name, "angle": _number(d.rotation),
                "scale": [_number(d.xscale), _number(d.yscale), _number(d.zscale)]}
    if kind == "DIMENSION":
        if e.dimtype != 0 or d.angle % 180 != 0 or not all(d.hasattr(k) for k in ("defpoint", "defpoint2", "defpoint3")):
            raise ValueError("Нужен горизонтальный линейный размер с двумя точками")
        a, b = sorted((_xy(d.defpoint2), _xy(d.defpoint3)))
        block = e.get_geometry_block()
        if block is None or not len(block) or block.block.is_xref or block.block.is_xref_overlay:
            raise ValueError("Блок геометрии размера отсутствует, пуст или является внешней ссылкой")
        labels = [item.dxf.text for item in block if item.dxftype() in ("TEXT", "MTEXT")]
        override = e.override()
        unsupported = sorted(set(override.dimstyle_attribs) - {"dimscale", "dimlfac"})
        return {"a": a, "b": b, "length_mm": float(_span(a[0], b[0])), "style": d.dimstyle,
                "line_y_mm": _xy(d.defpoint)[1], "text": d.text,
                "geometry_block": block.name, "block_labels": labels,
                "unsupported_overrides": unsupported,
                "dimrnd": _number(override.get("dimrnd", 0)),
                "dimpost": override.get("dimpost", ""),
                "dimscale": _number(override.get("dimscale", 1)),
                "dimlfac": _number(override.get("dimlfac", 1))}
    raise ValueError(kind)


def audit_dxf(path, rules, expected_sha256=None):
    """Проверить сохранённую ревизию DXF. Не открывает приложение и не меняет файл."""
    _rules(rules)
    path = Path(path)
    if path.suffix.lower() != ".dxf":
        raise ValueError("Поддерживается только DXF. Приёмка DWG не выполнена")
    data = path.read_bytes()
    revision = hashlib.sha256(data).hexdigest()
    if expected_sha256 is not None and revision != expected_sha256:
        raise ValueError("Ревизия DXF изменилась")
    doc = _load(data)
    entities = list(doc.modelspace())
    checks, objects, skipped = [], [], []
    tol = rules["tolerance_mm"]

    def check(code, actual, expected, ids=(), length=False):
        row = dict(code=code, handles=list(ids), tolerance=tol if length else 0)
        if length:
            deviation = _exact(actual) - _exact(expected)
            row.update(actual=float(actual), expected=float(expected), deviation_mm=float(deviation),
                       ok=abs(deviation) <= _exact(tol))
        else:
            row.update(actual=actual, expected=expected, ok=actual == expected)
        checks.append(row)

    for role, kind in (("bolts", "INSERT"), ("holes", "CIRCLE"), ("plate", "LWPOLYLINE"),
                       ("ribs", "LINE"), ("chain", "DIMENSION")):
        if role not in rules:
            continue
        r = rules[role]
        layer = r["layer"]
        selected = [e for e in entities if e.dxf.layer.casefold() == layer.casefold()]
        check(role + ".layer", doc.layers.has_entry(layer), True)
        if doc.layers.has_entry(layer):
            entry = doc.layers.get(layer)
            check(role + ".visible", entry.is_on() and not entry.is_frozen(), True)
            check(role + ".plot", bool(entry.dxf.plot), True)
        check(role + ".nonempty", bool(selected), True)
        rows = []
        for e in selected:
            uid = e.dxf.handle
            try:
                if e.dxftype() != kind:
                    raise ValueError(f"Ожидался {kind}")
                g = _geometry(e)
                if role == "bolts" and g["block"].casefold() != r["block"].casefold():
                    raise ValueError("Другое имя блока")
            except (ValueError, AttributeError, KeyError) as exc:
                skipped.append(dict(role=role, handle=uid, kind=e.dxftype(), reason=str(exc)))
                continue
            rows.append((uid, g))
            objects.append(dict(role=role, layer=layer, handle=uid, kind=kind, geometry=g))
            check(role + ".entity_visible", e.dxf.get("invisible", 0), 0, [uid])
        ids = [uid for uid, _ in rows]
        if role == "bolts":
            centers = {}
            for uid, g in rows:
                check("bolts.unit_scale", g["scale"], [1, 1, 1], [uid])
                if g["point"] in centers:
                    check("bolts.duplicate_position", True, False, [centers[g["point"]], uid])
                centers[g["point"]] = uid
            check("bolts.count", len(centers), r["count"], ids)
        elif role == "holes":
            circles = sorted(rows, key=lambda pair: pair[1]["center"][0] - pair[1]["radius"])
            for i, (uid, a) in enumerate(circles):
                for j in range(i+1, len(circles)):
                    other, b = circles[j]
                    if b["center"][0]-b["radius"] >= a["center"][0]+a["radius"]:
                        break
                    gap = math.dist(a["center"], b["center"])-a["radius"]-b["radius"]
                    if a == b:
                        check("holes.duplicate", True, False, [uid, other])
                    elif gap < 0:
                        check("holes.overlap_mm", -gap, 0, [uid, other])
        elif role == "plate":
            check("plate.count", len(rows), 1, ids)
            for uid, g in rows:
                for key, axis in (("width_mm", "x"), ("height_mm", "y")):
                    check("plate."+key, _span(*g[axis]), r[key], [uid], True)
        elif role == "ribs":
            check("ribs.at_least_two", len(rows) >= 2, True, ids)
            rows.sort(key=lambda pair: pair[1]["a"])
            for (uid, a), (other, b) in zip(rows, rows[1:]):
                check("ribs.pitch_mm", _span(a["a"][0], b["a"][0]), r["pitch_mm"], [uid, other], True)
                if a["a"][0] == b["a"][0]:
                    check("ribs.duplicate_axis", True, False, [uid, other])
        elif role == "chain" and rows:
            rows.sort(key=lambda pair: pair[1]["a"])
            end = r["x0_mm"]
            previous = []
            for uid, g in rows:
                check("chain.start_mm", g["a"][0], end, previous+[uid], True)
                if previous:
                    check("chain.line_y_mm", g["line_y_mm"], rows[0][1]["line_y_mm"],
                          [rows[0][0], uid], True)
                check("chain.positive", g["length_mm"] > 0, True, [uid])
                check("chain.style", g["style"], r["style"], [uid])
                check("chain.style_exists", doc.dimstyles.has_entry(g["style"]), True, [uid])
                check("chain.text_automatic", g["text"] in ("", "<>"), True, [uid])
                check("chain.unsupported_overrides", g["unsupported_overrides"], [], [uid])
                check("chain.dimrnd", g["dimrnd"], 0, [uid])
                check("chain.dimpost", g["dimpost"], "", [uid])
                labels = g["block_labels"]
                plain = len(labels) == 1 and bool(re.fullmatch(r"[0-9]+(?:[.,][0-9]+)?", labels[0]))
                check("chain.plain_label", plain, True, [uid])
                if plain:
                    # Текст в блоке может устареть после изменения точек привязки.
                    value = labels[0].replace(",", ".")
                    check("chain.block_label_mm", value, _span(g["a"][0], g["b"][0]), [uid], True)
                check("chain.dimscale", g["dimscale"], r["dimscale"], [uid])
                check("chain.dimlfac", g["dimlfac"], 1, [uid])
                end, previous = g["b"][0], [uid]
            check("chain.end_mm", end, r["x1_mm"], previous, True)
            check("chain.sum_mm", sum(_span(g["a"][0], g["b"][0]) for uid, g in rows),
                  _span(r["x0_mm"], r["x1_mm"]), ids, True)
    if hashlib.sha256(path.read_bytes()).hexdigest() != revision:
        raise ValueError("DXF изменён в ходе проверки")
    result = dict(scope="DXF_MODEL_SELECTED_ONLY", dwg_verified=False, path=str(path.resolve()),
                  dimension_scope="MEASURED_WCS_X_ONLY", presentation_verified=False,
                  sha256=revision, dxfversion=doc.dxfversion, units="mm", frame="WCS-XY",
                  source=rules["source"], rules=rules, model_counts=dict(Counter(e.dxftype() for e in entities)),
                  layers=[layer.dxf.name for layer in doc.layers], blocks=[b.name for b in doc.blocks],
                  layouts=doc.layouts.names(), objects=objects, checks=checks, skipped=skipped,
                  selected_ok=bool(objects) and not skipped and all(c["ok"] for c in checks))
    json.dumps(result, allow_nan=False)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dxf")
    parser.add_argument("rules")
    parser.add_argument("--expected-sha256")
    args = parser.parse_args()
    try:
        rules = json.loads(Path(args.rules).read_text(encoding="utf-8-sig"))
        report = audit_dxf(args.dxf, rules, args.expected_sha256)
    except Exception as exc:
        parser.error(f"{type(exc).__name__}: {exc}")
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if report["selected_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
