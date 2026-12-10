import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
import sqlite3
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
from test_capital_codal_incremental import record,payload,NOW,ISSUER,map_file
import worker as w
import incremental as i
import discovery as d
def make_map(p):
    map_file(p)
    x=json.loads(p.read_text())
    x["rows"][0].update(identity="PRIMARY_EQUITY_CANDIDATE",match_status="EXACT_SYMBOL_AND_NAME_CANDIDATE",company=ISSUER)
    x["rows"][0]["candidate"].update(industry_status="UNIQUE_CATALOG_ID",symbol_source=i.SYMBOL)
    p.write_text(json.dumps(x))
class Fake:
    def __init__(self,items):self.items=items;self.count=0;self.pages=[]
    def get(self,path,params):
        self.pages.append(params["PageNumber"])
        item=self.items[self.count];self.count+=1
        if isinstance(item,BaseException):raise item
        return item,"a"*64,100
def read_report(out,rid):
    return json.loads((out/("worker-run-%06d.json"%rid)).read_text())
class Tests(unittest.TestCase):
    def test_checkpoint_restart_head_and_dedup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);mp=root/"map.json";make_map(mp);out=root/"out";out.mkdir(mode=0o700)
            a=payload(record(1));b=payload(record(2,"1405/07/01 10:00:00"));old=payload(record(3,"1405/02/01 10:00:00"))
            c=Fake([a,b])
            self.assertEqual(w.run(mp,out,i.ISIN,2,c,NOW),0)
            self.assertEqual(read_report(out,1)["status"],"BUDGET_CHECKPOINT")
            new=payload(record(4,"1405/09/16 10:00:00"),record(1))
            c=Fake([new,b,old,new])
            self.assertEqual(w.run(mp,out,i.ISIN,6,c,NOW),0)
            r=read_report(out,2)
            self.assertEqual(c.pages,[1,2,3,1])
            self.assertEqual(r["status"],"BOUNDARY_RECHECK_PASS")
            self.assertEqual(r["new_versions"],1)
            self.assertEqual(r["sqlite_counts"]["versions"],3)
            self.assertFalse(r["complete_six_month_coverage"])
    def test_changed_head_stops_and_blocks_future_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);mp=root/"map.json";make_map(mp);out=root/"out";out.mkdir(mode=0o700)
            a=payload(record(1));old=payload(record(2,"1405/02/01 10:00:00"))
            c=Fake([a,old,payload(record(3))])
            self.assertEqual(w.run(mp,out,i.ISIN,6,c,NOW),2)
            self.assertEqual(read_report(out,1)["stop_reason"],"HEAD_CHANGED_DURING_SCAN")
            c=Fake([])
            with self.assertRaisesRegex(d.Stop,"BLOCKED_QUEUE"):w.run(mp,out,i.ISIN,6,c,NOW)
            self.assertEqual(c.count,0)
    def test_interrupted_attempt_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);mp=root/"map.json";make_map(mp);out=root/"out";out.mkdir(mode=0o700)
            with self.assertRaises(KeyboardInterrupt):w.run(mp,out,i.ISIN,2,Fake([payload(record(1)),KeyboardInterrupt()]),NOW)
            c=Fake([])
            with self.assertRaisesRegex(d.Stop,"INTERRUPTED_RUN"):w.run(mp,out,i.ISIN,2,c,NOW)
            self.assertEqual(c.count,0)
            with sqlite3.connect(out/"persistent-collection.sqlite3") as db:
                self.assertEqual(db.execute("SELECT status FROM queue").fetchone()[0],"BLOCKED_INTERRUPTED")
                self.assertEqual(db.execute("SELECT COUNT(*) FROM versions").fetchone()[0],1)
    def test_cross_page_order_and_unknown_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);mp=root/"map.json";make_map(mp);out=root/"out";out.mkdir(mode=0o700)
            c=Fake([payload(record(1)),payload(record(2,"1405/09/16 10:00:00"))])
            self.assertEqual(w.run(mp,out,i.ISIN,2,c,NOW),2)
            self.assertEqual(read_report(out,1)["stop_reason"],"CROSS_PAGE_DATE_ORDER")
        with self.assertRaisesRegex(d.Stop,"PUBLICATION_DATE_REVIEW"):
            w.inspect_page(payload(record(1,"1405/09/15")),i.SYMBOL,ISSUER,NOW)
if __name__=="__main__":unittest.main()
