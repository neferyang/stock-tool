"""Offline minimal privacy hotfix regression. No live provider calls."""
from pathlib import Path
from datetime import datetime, timezone
import json, os, shutil, subprocess, tempfile, sys, unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from public_macro import parse_public_rows, valid_public_macro
STAMP=datetime.now(timezone.utc).isoformat()
SAFE='VIX｜19.2｜2026-12-24｜2026-12-24｜https://fred.stlouisfed.org/series/VIXCLS'
class TestPublicMacro(unittest.TestCase):
 def test_current_public_report_schema(self):
    report=json.loads((ROOT/'daily-report.json').read_text(encoding='utf-8'))
    self.assertTrue(valid_public_macro(report.get('macroIndicators')))
 def test_valid(self):
    self.assertTrue(valid_public_macro({'fetchedAt':STAMP,'structured':parse_public_rows([SAFE])}))
    self.assertEqual(len(parse_public_rows([SAFE])),1)
 def test_private_prose(self):
    self.assertEqual(parse_public_rows(['Private｜note｜12/24｜2026-12-24｜https://fred.stlouisfed.org/series/VIXCLS']),[])
 def test_query_tokens(self):
    self.assertEqual(parse_public_rows([SAFE+'?token=SYNTHETIC_SECRET']),[])
 def test_wrong_url(self):
    self.assertEqual(parse_public_rows([SAFE.replace('fred.stlouisfed.org','example.invalid')]),[])
 def test_notes_denied(self):
    self.assertFalse(valid_public_macro({'fetchedAt':STAMP,'structured':[],'notes':['SYNTHETIC_PRIVATE']}))
 def test_nested_notes_denied(self):
    rows=parse_public_rows([SAFE]); rows[0]['note']='SYNTHETIC_PRIVATE'
    self.assertFalse(valid_public_macro({'fetchedAt':STAMP,'structured':rows}))
 def test_fallback_not_republished(self):
    with tempfile.TemporaryDirectory() as t:
      p=Path(t); shutil.copy(ROOT/'update-daily-report.js',p)
      (p/'daily-report.json').write_text(json.dumps({'version':'test','markets':[], 'macroIndicators':{'notes':['SYNTHETIC_PRIVATE']}}))
      (p/'market-data.json').write_text(json.dumps({'updatedAt':STAMP,'indices':{},'macroIndicators':None}))
      x=subprocess.run(['node','update-daily-report.js'],cwd=p,capture_output=True,text=True)
      self.assertEqual(x.returncode,0,x.stderr)
      self.assertIsNone(json.loads((p/'daily-report.json').read_text())['macroIndicators'])
 def test_new_notes_stripped(self):
    with tempfile.TemporaryDirectory() as t:
      p=Path(t); shutil.copy(ROOT/'update-daily-report.js',p)
      (p/'daily-report.json').write_text(json.dumps({'version':'test','markets':[]}))
      rows=parse_public_rows([SAFE]); rows[0]['note']='SYNTHETIC_PRIVATE'
      (p/'market-data.json').write_text(json.dumps({'updatedAt':STAMP,'indices':{},'macroIndicators':{'fetchedAt':STAMP,'structured':rows,'notes':['SYNTHETIC_PRIVATE']}}))
      x=subprocess.run(['node','update-daily-report.js'],cwd=p,capture_output=True,text=True)
      self.assertEqual(x.returncode,0,x.stderr)
      result=json.loads((p/'daily-report.json').read_text())['macroIndicators']
      self.assertTrue(valid_public_macro(result))
      self.assertNotIn('SYNTHETIC_PRIVATE',json.dumps(result))
if __name__=='__main__': unittest.main(verbosity=2)
