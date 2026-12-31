import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import toolkit

class FinalAcceptance(unittest.TestCase):
    def test_process_cache(self):
        program = """
import io, sys, research
from pathlib import Path
from unittest.mock import patch
with patch('urllib.request.urlopen',return_value=io.BytesIO(b'{"value":123}')):
 data,hit=research.fetch('https://example.org/works',{},Path(sys.argv[1]))
 assert data=={'value':123}
 print(int(hit))
"""
        with tempfile.TemporaryDirectory() as tmp:
            procs=[subprocess.Popen([sys.executable,'-c',program,tmp],stdout=subprocess.PIPE) for _ in range(8)]
            hits=[int(p.communicate(timeout=30)[0]) for p in procs]
            self.assertEqual(sum(hits),7)
            self.assertTrue(all(p.returncode==0 for p in procs))
            self.assertEqual(json.loads(next(Path(tmp).glob('*.json')).read_text()),{'value':123})

    def test_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            index=Path(tmp)/'index.json'
            index.write_text('[{"id":"old","source":"https://doi.org/10.1234/X"}]')
            x=dict(title='Paper',doi='10.1234/x',url='https://example.org',status='primary_checked',evidence_level='abstract',checked='2026-12-20',evidence_locator='abstract',summary='sample',limitations='sample',topic='test',grade='B',grade_reason='similar detail')
            for _ in range(2):
                self.assertEqual(toolkit.save_workspace(x,index),'old')
            rows=json.loads(index.read_text())
            self.assertEqual((len(rows),len(rows[0]['research_findings'])),(1,1))
            for field,value in [('grade','F'),('evidence_level','metadata'),('evidence_level','scientific_conclusion')]:
                with self.assertRaises(ValueError):
                    toolkit.save_workspace(dict(x,**{field:value}),index)
