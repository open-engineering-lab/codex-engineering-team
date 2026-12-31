"""Read-only engineering operations. No network, macros, model calls or CAD edits."""
from __future__ import annotations
import argparse
import csv
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

SCHEMA = 1
UNITS = {
    # Dimension and conversion to base unit; intentionally limited.
    "мм": ("length", Decimal("1")), "mm": ("length", Decimal("1")),
    "см": ("length", Decimal("10")), "cm": ("length", Decimal("10")),
    "м": ("length", Decimal("1000")), "m": ("length", Decimal("1000")),
    "мм2": ("area", Decimal("1")), "mm2": ("area", Decimal("1")),
    "см2": ("area", Decimal("100")), "cm2": ("area", Decimal("100")),
    "м2": ("area", Decimal("1000000")), "m2": ("area", Decimal("1000000")),
    "Н": ("force", Decimal("1")), "N": ("force", Decimal("1")),
    "кН": ("force", Decimal("1000")), "kN": ("force", Decimal("1000")),
    "МПа": ("stress", Decimal("1")), "MPa": ("stress", Decimal("1")),
    "кПа": ("stress", Decimal("0.001")), "kPa": ("stress", Decimal("0.001")),
    "кг": ("mass", Decimal("1")), "kg": ("mass", Decimal("1")),
    "т": ("mass", Decimal("1000")), "t": ("mass", Decimal("1000")),
    "1": ("countless", Decimal("1")), "шт": ("count", Decimal("1")),
    "pcs": ("count", Decimal("1")),
}

def require(condition, msg):
    if not condition:
        raise ValueError(msg)

def nonempty(x):
    return isinstance(x, str) and bool(x.strip())

def safe_path(root, rel):
    require(nonempty(rel), "Пустой путь")
    require(not rel.startswith(("/", "\\")) and not re.match(r"^[A-Za-z]:", rel),
            f"Путь должен быть относительным: {rel}")
    p = Path(rel.replace("\\", "/"))
    require(".." not in p.parts, f"Небезопасный путь: {rel}")
    resolved = (root / p).resolve()
    require(resolved.is_relative_to(root), f"Путь за пределами проекта: {rel}")
    return resolved

def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()

def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))

def decimal(x):
    require(isinstance(x, (str, int, float)) and not isinstance(x,bool), "Ожидается число")
    try:
        # Decimal comma and thousands separators intentionally not guessed.
        d = Decimal(str(x).strip())
    except InvalidOperation as e:
        raise ValueError(f"Некорректное число: {x!r}") from e
    require(d.is_finite(), f"Не конечное число: {x!r}")
    return d

def convert(v, from_u, to_u):
    require(from_u in UNITS and to_u in UNITS, f"Неподдерживаемые единицы: {from_u}/{to_u}")
    left, k1 = UNITS[from_u]
    right, k2 = UNITS[to_u]
    require(left == right, f"Несовместимые единицы: {from_u}/{to_u}")
    return decimal(v) * k1 / k2

def csv_rows(path, fields, key="key"):
    path = Path(path)
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        require(reader.fieldnames and len(set(reader.fieldnames)) == len(reader.fieldnames)
                and set(fields).issubset(reader.fieldnames), f"Неверные заголовки: {path.name}")
        out = {}
        for i, row in enumerate(reader, 2):
            require(None not in row and all(row.get(x) is not None for x in fields),
                    f"Лишние/отсутствующие поля в строке {i}: {path.name}")
            ident = row[key].strip()
            require(bool(ident) and ident not in out, f"Пустой/повторный ключ {ident!r}: {path.name}:{i}")
            out[ident] = {k: row[k].strip() for k in fields}
        return out

def source_data(root, source, cache):
    require(isinstance(source,dict), "Описание источника должно быть объектом")
    for k in ("document", "revision", "sha256", "snapshot", "snapshot_sha256"):
        require(nonempty(source.get(k)), f"Нет поля источника: {k}")
    claimed = source["sha256"].lower()
    require(re.fullmatch(r"[a-f0-9]{64}", claimed) is not None, "Неверный SHA-256 источника")
    doc = safe_path(root, source["document"])
    snapshot = safe_path(root, source["snapshot"])
    require(doc != snapshot, "Снимок не может быть исходным документом")
    require(doc.is_file(), f"Нет исходного документа: {source['document']}")
    require(snapshot.is_file(), f"Нет снимка: {source['snapshot']}")
    if doc not in cache:
        cache[doc] = sha(doc)
    require(cache[doc] == claimed, f"Устаревший снимок: {source['document']}")
    require(re.fullmatch(r"[a-f0-9]{64}", source["snapshot_sha256"].lower()) is not None, "Неверный SHA-256 снимка")
    require(sha(snapshot) == source["snapshot_sha256"].lower(), f"Изменён снимок: {source['snapshot']}")
    rows = csv_rows(snapshot, ("key","value","unit","locator"))
    return rows

def compare(root, spec):
    root = Path(root).resolve()
    require(isinstance(spec,dict) and spec.get("schema_version") == SCHEMA, "Неизвестная схема сверки")
    sources = spec.get("sources")
    checks = spec.get("checks")
    require(isinstance(sources,dict) and sources, "Не заданы источники")
    require(isinstance(checks,list) and checks, "Не заданы правила сверки")
    data, blocked, cache = {}, {}, {}
    for sid, source in sources.items():
        try:
            data[sid] = source_data(root, source, cache)
        except (ValueError, OSError, csv.Error) as e:
            blocked[sid] = str(e)
    results, seen, used = [], set(), set()
    for c in checks:
        require(isinstance(c,dict), "Каждое правило — объект")
        ident = c.get("id")
        require(nonempty(ident) and ident not in seen, "Пустой/повторный ID проверки")
        seen.add(ident)
        result = {"id":ident}
        try:
            pair = []
            for side in ("expected","actual"):
                ref = c.get(side)
                require(isinstance(ref,dict) and nonempty(ref.get("source")) and nonempty(ref.get("key")),
                        f"Недействительная ссылка {side}")
                sid, key = ref["source"], ref["key"]
                used.add((sid,key))
                require(sid in sources, f"Неизвестный источник: {sid}")
                require(sid not in blocked, blocked.get(sid, "Недоступный источник"))
                require(key in data[sid], f"Нет ключа: {sid}/{key}")
                row = data[sid][key]
                require(bool(row["locator"]), f"Нет адреса извлечения: {sid}/{key}")
                require(bool(row["value"]), f"Пустое значение: {sid}/{key}")
                pair.append(row)
                result[side] = {"value":row["value"],"unit":row["unit"],"locator":row["locator"],
                                "document":sources[sid]["document"],"revision":sources[sid]["revision"]}
            a,b = pair
            require(c["expected"] != c["actual"], "Сравнение записи с самой собой")
            kind = c.get("kind")
            if kind == "number":
                unit = c.get("unit")
                require(nonempty(unit) and "abs_tol" in c, "Нужны единица и явный абсолютный допуск")
                tol = decimal(c["abs_tol"])
                require(tol >= 0, "Отрицательный допуск")
                av, bv = convert(a["value"], a["unit"], unit), convert(b["value"], b["unit"], unit)
                diff = bv-av
                result.update({"delta":str(diff),"unit":unit,"abs_tol":str(tol),
                               "status":"MATCH" if abs(diff) <= tol else "MISMATCH"})
            elif kind == "text":
                require(not a["unit"] and not b["unit"], "Текстовые значения не должны иметь единицы")
                result["status"] = "MATCH" if a["value"] == b["value"] else "MISMATCH"
            else:
                raise ValueError("Неизвестный вид проверки")
        except (ValueError, KeyError, TypeError, ArithmeticError) as e:
            result.update(status="UNVERIFIED", reason=str(e))
        results.append(result)
    counts = {s:sum(r["status"]==s for r in results) for s in ("MATCH","MISMATCH","UNVERIFIED")}
    unused = [{"source":sid,"key":key} for sid, rows in data.items() for key in rows if (sid,key) not in used]
    return {"schema_version":SCHEMA,"counts":counts,"results":results,"blocked_sources":blocked,
            "unmapped_count":len(unused),"unmapped_sample":unused[:30],
            "scope":"Только явно сопоставленные снимки; извлечение и нормативная пригодность не подтверждаются."}

def manifest(root, spec):
    root=Path(root).resolve()
    require(isinstance(spec,dict) and spec.get("schema_version")==SCHEMA, "Неизвестная схема комплекта")
    files=spec.get("files")
    require(isinstance(files,list) and files, "Пустой перечень комплекта")
    ret=[]; seen=set()
    for item in files:
        require(isinstance(item,dict) and nonempty(item.get("revision"))
                and isinstance(item.get("required"),bool), "Нужны path, revision, required")
        p=safe_path(root,item.get("path"))
        require(p not in seen, f"Повторный файл: {item['path']}")
        seen.add(p)
        row={k:item[k] for k in ("path","revision","required")}
        if p.is_file():
            row.update(status="PRESENT",size_bytes=p.stat().st_size,sha256=sha(p))
        else:
            row.update(status="MISSING")
        ret.append(row)
    return {"schema_version":SCHEMA,"files":ret,"missing_required":sum(r["required"] and r["status"]=="MISSING" for r in ret),
            "scope":"Наличие файлов и SHA-256; не удостоверяет утверждение или готовность документации."}

def diff_manifest(old,new):
    require(old.get("schema_version")==new.get("schema_version")==SCHEMA,"Неизвестная схема снимков")
    def index(obj):
        out={}
        for r in obj["files"]:
            p=r["path"]; require(nonempty(p) and p not in out,"Повторный/пустой путь в снимке")
            out[p]=r
        return out
    a,b=index(old),index(new)
    changes=[]
    for p in sorted(a.keys()|b.keys()):
        oldr,newr=a.get(p),b.get(p)
        if oldr is None: kind="ADDED"
        elif newr is None: kind="REMOVED"
        elif oldr==newr: continue
        else: kind="CHANGED"
        changes.append({"path":p,"change":kind,"before":oldr,"after":newr})
    return {"schema_version":SCHEMA,"changes":changes,"count":len(changes)}

def xlsx_audit(path):
    # Read-only structural inspection of Open XML. Never launches Excel.
    require(Path(path).suffix.lower() in (".xlsx",".xlsm"),"Поддерживаются только .xlsx/.xlsm")
    max_part=20*1024*1024
    ns="{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(path) as z:
        names=z.namelist()
        require(len(names)==len(set(names)), "Повторяющиеся ZIP-элементы")
        sheetnames=[n for n in names if re.fullmatch(r"xl/worksheets/sheet[0-9]+\.xml",n)]
        require(bool(sheetnames),"Не найдены XML листов")
        hits=[]; count=0; cached_error_count=0; suspect_ref_count=0; uncached=0; formulas=0
        for n in sorted(sheetnames):
            info=z.getinfo(n)
            require(info.file_size<=max_part, f"XML листа превышает лимит: {n}")
            raw=z.read(n)
            require(b"<!DOCTYPE" not in raw and b"<!ENTITY" not in raw, "DTD/entity запрещены")
            tree=ET.fromstring(raw)
            for cell in tree.iter(ns+"c"):
                count+=1
                val=cell.find(ns+"v"); f=cell.find(ns+"f")
                if f is not None: formulas+=1
                if f is not None and (val is None or val.text is None): uncached+=1
                if cell.get("t")=="e":
                    cached_error_count+=1
                    if len(hits)<100: hits.append({"part":n,"cell":cell.get("r"),"kind":"CACHED_ERROR","value":val.text if val is not None else None})
                if f is not None and "#REF!" in (f.text or "").upper():
                    suspect_ref_count+=1
                    if len(hits)<100: hits.append({"part":n,"cell":cell.get("r"),"kind":"POSSIBLE_REF_TOKEN"})
        return {"worksheet_xml_parts":len(sheetnames),"cells":count,"formulas":formulas,
                "cached_errors":cached_error_count,"possible_ref_tokens":suspect_ref_count,
                "formulas_missing_cached_value":uncached,"findings_sample":hits,
                "external_links":any(n.startswith("xl/externalLinks/") for n in names),
                "vba_present":any(n.lower()=="xl/vbaproject.bin" for n in names),
                "scope":"XML и кеш, не пересчёт формул; адреса по XML-частям, не отображаемым именам листов."}

def mass(path):
    rows=csv_rows(path,("id","area_mm2","length_mm","count","density_kg_m3"),key="id")
    require(bool(rows),"Нет позиций")
    result=[]; total=Decimal(0)
    for k,r in rows.items():
        a,l,n,rho=(decimal(r[f]) for f in ("area_mm2","length_mm","count","density_kg_m3"))
        require(a>0 and l>0 and rho>0 and n>0 and n==n.to_integral_value(), f"Недопустимый размер/плотность/количество: {k}")
        m=a*l*Decimal("1e-9")*rho*n
        result.append({"id":k,"mass_kg":str(m)}); total+=m
    return {"items":result,"total_kg":str(total),"scope":"Геометрическая масса постоянного сечения; не учитывает вырезы, швы, припуски, крепёж."}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    sp=p.add_subparsers(dest="cmd",required=True)
    for cmd in ("sync","manifest"):
        a=sp.add_parser(cmd); a.add_argument("project"); a.add_argument("spec")
    a=sp.add_parser("diff"); a.add_argument("old"); a.add_argument("new")
    a=sp.add_parser("xlsx-audit"); a.add_argument("file")
    a=sp.add_parser("mass"); a.add_argument("csv")
    args=p.parse_args(argv)
    try:
        if args.cmd in ("sync","manifest"):
            root=Path(args.project).resolve(strict=True)
            require(root.is_dir(),"Проект должен быть каталогом")
            spec=load_json(args.spec)
            result=compare(root,spec) if args.cmd=="sync" else manifest(root,spec)
            rc=(1 if result["counts"]["MISMATCH"] or result["counts"]["UNVERIFIED"] or result["blocked_sources"] or result["unmapped_count"] else 0) if args.cmd=="sync" else (1 if result["missing_required"] else 0)
        elif args.cmd=="diff":
            result=diff_manifest(load_json(args.old),load_json(args.new)); rc=1 if result["count"] else 0
        elif args.cmd=="xlsx-audit":
            result=xlsx_audit(args.file); rc=1 if result["cached_errors"] or result["possible_ref_tokens"] or result["formulas_missing_cached_value"] or result["external_links"] else 0
        else: result=mass(args.csv); rc=0
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return rc
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,csv.Error,zipfile.BadZipFile,ET.ParseError) as e:
        print(json.dumps({"error":str(e)},ensure_ascii=False),file=sys.stderr)
        return 2

if __name__=="__main__":
    sys.exit(main())
