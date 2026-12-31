from pathlib import Path
from tempfile import TemporaryDirectory
import copy
import csv
import json
import unittest
import zipfile
import subprocess
import sys

import engops as e

class Operations(unittest.TestCase):
    def setUp(self):
        self.t=TemporaryDirectory(); self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name)
        self.spec={"schema_version":1,"sources":{},"checks":[
            {"id":"width","kind":"number","unit":"mm","abs_tol":"0.5",
             "expected":{"source":"calc","key":"flange.width"},
             "actual":{"source":"cad","key":"flange.width"}}]}
        self.create_source("calc","800","mm")
        self.create_source("cad","0.8","m")

    def create_source(self, sid, value, unit, locator="test:B4"):
        doc=self.root/(sid+".txt"); doc.write_text("synthetic original "+sid, encoding="utf-8")
        snap=self.root/(sid+".csv")
        with snap.open("w",encoding="utf-8",newline="") as f:
            w=csv.writer(f); w.writerow(["key","value","unit","locator"]); w.writerow(["flange.width",value,unit,locator])
        self.spec["sources"][sid]={"document":doc.name,"snapshot":snap.name,"sha256":e.sha(doc),"snapshot_sha256":e.sha(snap),"revision":"R1"}

    def compare(self):
        return e.compare(self.root,self.spec)

    def test_equal_with_units(self):
        self.assertEqual(self.compare()["counts"],{"MATCH":1,"MISMATCH":0,"UNVERIFIED":0})

    def test_boundary(self):
        self.create_source("cad","800.5","mm")
        self.assertEqual(self.compare()["counts"]["MATCH"],1)

    def test_mismatch(self):
        self.create_source("cad","799.49","mm")
        r=self.compare()["results"][0]
        self.assertEqual(r["status"],"MISMATCH"); self.assertEqual(r["delta"],"-0.51")

    def test_incompatible(self):
        self.create_source("cad","800","kg")
        self.assertEqual(self.compare()["counts"]["UNVERIFIED"],1)

    def test_unsupported(self):
        self.create_source("cad","800","unknown")
        self.assertEqual(self.compare()["counts"]["UNVERIFIED"],1)

    def test_stale(self):
        (self.root/"cad.txt").write_text("changed")
        self.assertIn("cad",self.compare()["blocked_sources"])

    def test_tampered_snapshot(self):
        (self.root/"cad.csv").write_text("edited")
        self.assertIn("cad",self.compare()["blocked_sources"])

    def test_missing_key(self):
        self.spec["checks"][0]["actual"]["key"]="unknown"
        self.assertEqual(self.compare()["counts"]["UNVERIFIED"],1)

    def test_missing_locator(self):
        self.create_source("cad","800","mm","")
        self.assertEqual(self.compare()["counts"]["UNVERIFIED"],1)

    def test_duplicate_keys(self):
        p=self.root/"cad.csv"
        with p.open("a",encoding="utf-8") as f:f.write("flange.width,800,mm,another\n")
        self.spec["sources"]["cad"]["snapshot_sha256"]=e.sha(p)
        self.assertIn("cad",self.compare()["blocked_sources"])

    def test_invalid_decimal(self):
        for x in ("NaN","Infinity","800,0",""):
            with self.subTest(x=x):
                self.create_source("cad",x,"mm")
                self.assertEqual(self.compare()["counts"]["UNVERIFIED"],1)

    def test_negative_tol(self):
        self.spec["checks"][0]["abs_tol"]="-1"
        self.assertEqual(self.compare()["counts"]["UNVERIFIED"],1)

    def test_same_reference(self):
        self.spec["checks"][0]["actual"]=self.spec["checks"][0]["expected"].copy()
        self.assertEqual(self.compare()["counts"]["UNVERIFIED"],1)

    def test_text(self):
        self.create_source("calc","steel","")
        self.create_source("cad","Steel","")
        self.spec["checks"][0]["kind"]="text"
        self.assertEqual(self.compare()["counts"]["MISMATCH"],1)

    def test_path_escape(self):
        for path in ("../escape","C:/outside","/etc/passwd","..\\escape"):
            with self.subTest(path=path):
                self.spec["sources"]["cad"]["document"]=path
                self.assertIn("cad",self.compare()["blocked_sources"])

    def test_unmapped(self):
        p=self.root/"cad.csv"
        with p.open("a",encoding="utf-8") as f:f.write("other,25,mm,another\n")
        self.spec["sources"]["cad"]["snapshot_sha256"]=e.sha(p)
        self.assertEqual(self.compare()["unmapped_count"],1)

    def test_duplicate_check(self):
        self.spec["checks"]*=2
        with self.assertRaises(ValueError): self.compare()

    def test_manifest(self):
        spec={"schema_version":1,"files":[{"path":"calc.txt","revision":"R1","required":True},{"path":"missing.txt","revision":"R1","required":True}]}
        old=e.manifest(self.root,spec)
        self.assertEqual(old["missing_required"],1)
        (self.root/"missing.txt").write_text("new")
        new=e.manifest(self.root,spec)
        self.assertEqual(new["missing_required"],0)
        self.assertEqual(e.diff_manifest(old,new)["count"],1)
        self.assertEqual(e.diff_manifest(new,new)["count"],0)

    def test_manifest_hash_change(self):
        spec={"schema_version":1,"files":[{"path":"calc.txt","revision":"R1","required":True}]}
        old=e.manifest(self.root,spec)
        (self.root/"calc.txt").write_text("changed")
        self.assertEqual(e.diff_manifest(old,e.manifest(self.root,spec))["changes"][0]["change"],"CHANGED")

    def test_xlsx_audit_synthetic(self):
        p=self.root/"test.xlsm"
        xml='<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row><c r="A1" t="e"><f>1/0</f><v>#DIV/0!</v></c><c r="A2"><f>#REF!</f></c><c r="A3"><f>1+1</f><v>2</v></c></row></sheetData></worksheet>'
        with zipfile.ZipFile(p,"w") as z:
            z.writestr("xl/worksheets/sheet1.xml",xml)
            z.writestr("xl/vbaProject.bin",b"synthetic")
            z.writestr("xl/externalLinks/externalLink1.xml","<test/>")
        original=e.sha(p); r=e.xlsx_audit(p)
        self.assertEqual(r["cached_errors"],1); self.assertEqual(r["possible_ref_tokens"],1)
        self.assertEqual(r["formulas_missing_cached_value"],1)
        self.assertTrue(r["external_links"]); self.assertTrue(r["vba_present"])
        self.assertEqual(original,e.sha(p))

    def test_xlsx_no_worksheet(self):
        p=self.root/"invalid.xlsx"
        with zipfile.ZipFile(p,"w") as z:z.writestr("empty","")
        with self.assertRaises(ValueError):e.xlsx_audit(p)

    def test_mass(self):
        p=self.root/"mass.csv"
        p.write_text("id,area_mm2,length_mm,count,density_kg_m3\nP1,1000,1000,2,7850\n")
        self.assertEqual(e.decimal(e.mass(p)["total_kg"]),e.Decimal("15.7"))

    def test_mass_bad_count(self):
        p=self.root/"mass.csv"
        p.write_text("id,area_mm2,length_mm,count,density_kg_m3\nP1,1000,1000,1.5,7850\n")
        with self.assertRaises(ValueError):e.mass(p)

    def test_cli_mass_and_sync(self):
        script=Path(e.__file__)
        p=self.root/"проверка массы.csv"
        p.write_text("id,area_mm2,length_mm,count,density_kg_m3\nP1,1000,1000,2,7850\n")
        r=subprocess.run([sys.executable,"-X","utf8",str(script),"mass",str(p)],capture_output=True,text=True,encoding="utf-8")
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(e.decimal(json.loads(r.stdout)["total_kg"]),e.Decimal("15.7"))
        self.create_source("cad","798","mm")
        spec=self.root/"spec.json"; spec.write_text(json.dumps(self.spec),encoding="utf-8")
        r=subprocess.run([sys.executable,"-X","utf8",str(script),"sync",str(self.root),str(spec)],capture_output=True,text=True,encoding="utf-8")
        self.assertEqual(r.returncode,1,r.stderr)
        self.assertEqual(json.loads(r.stdout)["counts"]["MISMATCH"],1)

if __name__=="__main__":unittest.main()
