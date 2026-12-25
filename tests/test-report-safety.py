"""Offline synthetic end-to-end publication gate regression suite. Does not call live APIs."""
import copy, importlib.util, json, os, pathlib, shutil, subprocess, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from public_macro import parse_public_rows, valid_public_macro
from report_provenance import synthesis_digest
spec=importlib.util.spec_from_file_location('validator',ROOT/'validate-daily-report.py')
v=importlib.util.module_from_spec(spec); spec.loader.exec_module(v)
NOW=datetime.now(timezone.utc)
STAMP=(NOW-timedelta(minutes=10)).isoformat()
DAY=(NOW-timedelta(days=1)).date().isoformat()
MD=DAY[5:].replace('-','/')
SYMBOLS=[
 ('^DJI','道瓊','US'), ('^GSPC','S&P 500','US'), ('^IXIC','那斯達克','US'),('^SOX','費城半導體指數','US'),
 ('^N225','日經225','JP'), ('^KS11','KOSPI','KR'), ('^BSESN','SENSEX','IN'),('^NSEI','NIFTY 50','IN'),
 ('^TWII','台灣加權指數','TW'), ('GC=F','黃金','GOLD'), ('DX-Y.NYB','美元指數','FX'),('TWD=X','美元兌新台幣','FX'),
 ('BZ=F','布蘭特原油','FX'),('CL=F','WTI','FX')
]
MARKETS=['美國股市','日經225','南韓 KOSPI','印度','台灣加權指數','匯率商品','越南 VN-Index']
def dump(path,data):path.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
def sample():
    return {'version':'test', 'lastUpdated':STAMP, 'date':'fixture','markets':[{'name':n,'items':['old'], 'rows':[], 'analysis':'previous text'} for n in MARKETS],
            'riskDashboard': {'layers':[{'indicators':[{'name':'fixture','status':'🟢'}]}],'readableCount':1,'totalCount':1,'rating':'正常觀察'},
            'synthesis':'old text', 'macroIndicators':{'notes':['SYNTHETIC_PRIVATE_SENTINEL']}, 'news':[{'title':'old'}], 'keyObservations':[{'title':'old'}]}

class TestSafety(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
    cls.temp=tempfile.TemporaryDirectory(); p=pathlib.Path(cls.temp.name);cls.p=p
    for f in ('update-daily-report.js','generate-synthesis.py','report_provenance.py','validate-daily-report.py','public_macro.py'):
        shutil.copy(ROOT/f,p/f)
    indices={k:{'name':n,'group':g,'price':100,'changePct':0,'arrow':'▲','date':MD,'tradeDate':DAY} for k,n,g in SYMBOLS}
    dump(p/'daily-report.json',sample())
    dump(p/'market-data.json',{'updatedAt':STAMP,'indices':indices,'marketOverview':{},'macroIndicators':None})
    dump(p/'market-analysis.json',{'updatedAt':STAMP,'marketDataUpdatedAt':STAMP,'markets':{g:{'analysis':'本輪測試文字'} for _,_,g in SYMBOLS}|{'VN':{'analysis':'越南測試'}}})
    dump(p/'news-highlights.json',{'updatedAt':STAMP,'marketDataUpdatedAt':STAMP,'news':[{'title':'fixture'}],'observations':[{'title':'fixture'}],'keyObservations':[{'title':'fixture'}]})
    cls.env={**os.environ,'REPORT_RUN_STARTED_AT':(NOW-timedelta(hours=1)).isoformat(),'GEMINI_API_KEY':''}
    subprocess.run(['node','update-daily-report.js'],cwd=p,env=cls.env,check=True,stdout=subprocess.DEVNULL)
    r=json.loads((p/'daily-report.json').read_text())
    r['riskDashboard'].update(generatedAt=datetime.now(timezone.utc).isoformat(),basedOnLastUpdated=r['lastUpdated'])
    dump(p/'daily-report.json',r)
    subprocess.run([sys.executable,'generate-synthesis.py'],cwd=p,env=cls.env,check=True,stdout=subprocess.DEVNULL)
    cls.good=json.loads((p/'daily-report.json').read_text())
 @classmethod
 def tearDownClass(cls):cls.temp.cleanup()
 def run_gate(self,d):
    dump(self.p/'candidate.json',d)
    return subprocess.run([sys.executable,'validate-daily-report.py','candidate.json'],cwd=self.p,env=self.env,capture_output=True,text=True)
 def test_good_pipeline(self):
    r=self.run_gate(self.good);self.assertEqual(r.returncode,0,r.stdout+r.stderr)
 def test_notes_not_carried(self):
    self.assertNotIn('SYNTHETIC_PRIVATE_SENTINEL',json.dumps(self.good));self.assertIsNone(self.good['macroIndicators'])
 def test_strict_parser(self):
    row='VIX｜19.2｜2026-12-24｜2026-12-24｜https://fred.stlouisfed.org/series/VIXCLS'
    result=parse_public_rows([row,'private｜note｜has｜12/24｜https://fred.stlouisfed.org/series/VIXCLS',row+'?token=SYNTHETIC_SECRET',row.replace('VIX','私有')])
    self.assertEqual(len(result),1)
 def test_macro_notes_gate(self):
    d=copy.deepcopy(self.good);d['macroIndicators']={'fetchedAt':STAMP,'structured':[],'notes':['SYNTHETIC_PRIVATE_SENTINEL']}
    r=self.run_gate(d);self.assertNotEqual(r.returncode,0);self.assertNotIn('SYNTHETIC_PRIVATE_SENTINEL',r.stdout+r.stderr)
 def test_macro_nested_note(self):
    d=copy.deepcopy(self.good);d['macroIndicators']={'fetchedAt':STAMP,'structured':[{'name':'VIX','note':'private'}]}
    self.assertNotEqual(self.run_gate(d).returncode,0)
 def test_stale_trade_date(self):
    d=copy.deepcopy(self.good);d['markets'][0]['rows'][0].update(tradeDate='2020-01-02', date='01/02')
    d['synthesisInputDigest']=synthesis_digest(d)
    self.assertNotEqual(self.run_gate(d).returncode,0)
 def test_missing_market_row(self):
    d=copy.deepcopy(self.good);d['markets'][0]['rows'].pop();d['synthesisInputDigest']=synthesis_digest(d)
    self.assertNotEqual(self.run_gate(d).returncode,0)
 def test_missing_synthesis_timestamp(self):
    d=copy.deepcopy(self.good);d.pop('synthesisGeneratedAt')
    self.assertNotEqual(self.run_gate(d).returncode,0)
 def test_mismatched_synthesis_digest(self):
    d=copy.deepcopy(self.good);d['markets'][0]['analysis']='different snapshot'
    self.assertNotEqual(self.run_gate(d).returncode,0)
 def test_stale_source(self):
    d=copy.deepcopy(self.good);d['publicationProvenance']['marketDataUpdatedAt']='2020-01-01T00:00:00Z'
    self.assertNotEqual(self.run_gate(d).returncode,0)
 def test_legacy_report_not_fresh(self):
    self.assertNotEqual(self.run_gate(sample()).returncode,0)
 def test_mismatched_stage_input(self):
    p=self.p;raw=json.loads((p/'market-analysis.json').read_text()); backup=raw.copy()
    raw['marketDataUpdatedAt']='2020-01-01T00:00:00Z';dump(p/'market-analysis.json',raw)
    try:
      r=subprocess.run(['node','update-daily-report.js'],cwd=p,env=self.env,capture_output=True,text=True)
      self.assertNotEqual(r.returncode,0)
    finally:dump(p/'market-analysis.json',backup)
 def test_prior_date_regression(self):
    d=copy.deepcopy(self.good);prev=copy.deepcopy(d);prev['markets'][0]['rows'][0]['tradeDate']=(NOW.date()+timedelta(days=1)).isoformat()
    v.FAIL.clear();v.check_market_rows(d,NOW,prev);self.assertTrue(any('上一輪' in x for x in v.FAIL));v.FAIL.clear()
if __name__=='__main__':unittest.main(verbosity=2)
