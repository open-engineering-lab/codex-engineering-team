"""Параметры EW-05 для реестра v1. Проверяем записи с полем ew_model.

Пример расширения параметра с status="assumption" и source="Принято для подбора":
"ew_model": {"category": "geometry", "stage": "монтаж", "origin": "assumed"}.
Стадия задаётся по проекту. Для общей величины можно указать "все стадии".
Запись и историю ведёт memory.put. Здесь значения и единицы не преобразуются.
"""
import math

CATEGORIES = (
    "geometry", "material", "design_property", "load", "combination", "stage",
    "section", "connection", "support", "requirement", "result", "document",
)
STATUSES = {
    "approved": ("verified",),
    "assumed": ("assumption",),
    "computed": ("pending", "verified", "conflict"),
}

# Справочник обозначений, включая единицы engops. Разрешение обозначения
# не означает, что engops поддерживает его пересчёт или проверяет размерность.
LENGTHS = ("мм", "см", "м", "км", "mm", "cm", "m", "km")
FORCES = ("Н", "кН", "МН", "кгс", "тс", "N", "kN", "MN", "kgf", "tf")
MASSES = ("г", "кг", "т", "g", "kg", "t")
UNITS = {
    "1", "%", "‰", "шт", "pcs", "°", "рад", "rad", "К", "K", "°C", "°С",
    "с", "s", "мин", "min", "ч", "h", "Гц", "Hz", "м/с", "m/s", "км/ч", "km/h",
    "м/с²", "м/с2", "m/s²", "m/s2", "Па", "кПа", "МПа", "ГПа", "Pa", "kPa",
    "MPa", "GPa", *FORCES, *MASSES,
}
UNITS.update(length + power for length in LENGTHS
             for power in ("", "2", "3", "4", "6", "²", "³", "⁴", "⁶", "^2", "^3", "^4", "^6"))
UNITS.update(force + op + length for force in FORCES for length in LENGTHS for op in ("·", "*", "⋅"))
UNITS.update(n + "/" + length + power for n in FORCES + MASSES for length in LENGTHS
             for power in ("", "2", "3", "²", "³", "^2", "^3"))


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def validate_parameter(row, documents=None):
    """Проверить итоговую запись после merge. При ошибке вызвать ValueError.

    Без documents проверяется только форма ссылки. При записи передайте список
    документов реестра, включая пустой. Файл и SHA-256 проверяет ew.check.
    """
    if not isinstance(row, dict):
        raise ValueError("Параметр должен быть объектом.")
    if "ew_model" not in row:
        return

    def fail(reason):
        raise ValueError(f"Параметр {row.get('id', '?')}: {reason}")

    model = row["ew_model"]
    if not isinstance(model, dict):
        fail("ew_model должен быть объектом.")
    if model.get("category") not in CATEGORIES:
        fail("недопустимая категория ew_model.category.")
    if not _text(model.get("stage")):
        fail("укажите стадию работы конструкции в ew_model.stage.")
    origin = model.get("origin")
    if not _text(origin) or origin not in STATUSES:
        fail("ew_model.origin допускает approved, assumed или computed.")
    if row.get("status") not in STATUSES[origin]:
        fail(f"для {origin} допустим status из списка {', '.join(STATUSES[origin])}.")

    for field in ("id", "name"):
        if not _text(row.get(field)):
            fail(f"укажите {field}.")
    value = row.get("value")
    if (value is None or isinstance(value, str) and not value.strip()
            or isinstance(value, (list, dict)) and not value
            or isinstance(value, float) and not math.isfinite(value)):
        fail("укажите непустое значение value. Число должно быть конечным.")

    unit = row.get("unit")
    if not _text(unit) or unit != unit.strip() or not unit.isprintable():
        fail("некорректная единица unit. Для безразмерного параметра укажите '1'.")
    if unit not in UNITS:
        # Привязка к обозначению защищает от старого определения после merge.
        custom = model.get("unit_definition")
        if not isinstance(custom, dict) or custom.get("symbol") != unit or not _text(custom.get("description")):
            fail(f"неизвестная единица unit={unit!r}. Проверьте обозначение или укажите "
                 "его в ew_model.unit_definition.symbol вместе с описанием description.")

    if "source" in row and not _text(row["source"]):
        fail("source должен содержать описание основания.")
    if row["status"] == "verified" or "source_doc" in row or "locator" in row:
        ref = row.get("source_doc")
        if not _text(ref) or not _text(row.get("locator")):
            fail("нужны источник source_doc и точная ссылка locator.")
        if documents is not None:
            if not isinstance(documents, list):
                fail("для проверки source_doc нужен список документов.")
            matches = [doc for doc in documents if isinstance(doc, dict) and doc.get("id") == ref]
            if len(matches) != 1 or matches[0].get("status") != "active":
                fail(f"source_doc={ref!r} должен ссылаться на один действующий документ.")
    elif "source" not in row:
        fail("укажите основание source либо документ source_doc с точной ссылкой locator.")
