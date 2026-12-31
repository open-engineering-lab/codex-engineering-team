import unittest,tempfile
from pathlib import Path
from unittest.mock import patch
import toolkit as t
class Tests(unittest.TestCase):
 def test_verify(self):
  with patch('research.fetch',return_value=({'message':{'DOI':'10.1234/a','title':['A']}},False)): self.assertEqual(t.verify('10.1234/a',Path('.'))['status'],'doi_metadata_verified')
 def test_bad_doi(self):
  with self.assertRaises(ValueError): t.verify('bad',Path('.'))
 def test_oa(self):
  with patch('research.fetch',return_value=({'is_oa':True,'best_oa_location':{'url':'https://example.org'}},True)): self.assertTrue(t.oa('10.1234/a','a@example.org',Path('.'))['is_oa'])
 def test_leads(self): self.assertTrue(all(x['status']=='unsearched' for x in t.leads('CFRP & steel')))
 def test_card(self): self.assertEqual(t.card({'title':'A','url':'https://example.org'})['status'],'metadata_only')
 def test_primary(self):
  with self.assertRaises(ValueError): t.card({'title':'A','url':'https://example.org','status':'primary_checked'})
 def test_standard(self):
  with self.assertRaises(ValueError): t.card(dict(title='A',url='https://example.org',status='primary_checked',kind='standard',checked='today',evidence_locator='p1',summary='s',limitations='l'))
 def test_export(self):
  with tempfile.TemporaryDirectory() as d:
   t.export([dict(title='=1+1',url='https://example.org',status='metadata_only')],d); self.assertIn("'=1+1",(Path(d)/'records.csv').read_text(encoding='utf-8-sig'))
 def test_roundtrip(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'a.json'; t.write(p,{'a':1}); self.assertEqual(t.read(p),{'a':1})
