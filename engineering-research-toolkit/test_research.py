import unittest
from unittest.mock import patch
from pathlib import Path
import research as r
class Tests(unittest.TestCase):
 def test_doi(self): self.assertEqual(r.doi('https://doi.org/10.1/ABC'),'10.1/abc')
 def test_crossref(self): self.assertEqual(list(r.normalize('crossref',{'message':{'items':[{'title':['Test'],'DOI':'10.1/A'}]}}))[0]['doi'],'10.1/a')
 def test_openalex(self): self.assertEqual(list(r.normalize('openalex',{'results':[{'display_name':'Test'}]}))[0]['title'],'Test')
 def test_semantic(self): self.assertEqual(list(r.normalize('semantic',{'data':[{'title':'Test','externalIds':None}]}))[0]['doi'],'')
 def test_merge(self):
  x={'doi':'10.1/a','title':'A','year':2020}; self.assertEqual(len(r.merge([x,x])[0]['evidence']),2)
 def test_error(self):
  with patch('research.fetch',side_effect=OSError('offline')): self.assertEqual(r.search('test',['crossref'],2,Path('.'))['log'][0]['status'],'error')
 def test_success(self):
  with patch('research.fetch',return_value=({'message':{'items':[{'title':['Test']}]}},True)): self.assertTrue(r.search('test',['crossref'],2,Path('.'))['log'][0]['cache_hit'])
if __name__=='__main__': unittest.main()
