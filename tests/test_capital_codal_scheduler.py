import datetime as dt
import json
from pathlib import Path
import tempfile
import sqlite3
import unittest
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
from test_capital_codal_worker import Fake,make_map,read_report
from test_capital_codal_incremental import record,payload,NOW
import worker as w
import incremental as i
import discovery as d
OTHER="IRO1BMLT0001"
def map_two(p,when=NOW):
    make_map(p)
    x=json.loads(p.read_text())
    x.update(market_export_at=when.isoformat(),catalog_discovery_at=when.isoformat())
    q=dict(x["queue"][0],isin=OTHER,symbol="وبملت",catalog_id_source="571924",priority=1)
    row=dict(x["rows"][0],isin=OTHER,symbol="وبملت",company="بانک ملت")
    row["candidate"]=dict(row["candidate"],catalog_id_source="571924",name_source="بانک ملت",symbol_source="وبملت")
    x["queue"].append(q);x["rows"].append(row);x["queue_count"]=x["universe"]=2
    p.write_text(json.dumps(x))
def other_record(trace):
    return dict(record(trace),Symbol="وبملت",CompanyName="بانک ملت")
def last_page(r):
    return dict(payload(r),Total=1,Page=1)
class Tests(unittest.TestCase):
    def test_scheduled_rollover_and_next_issuer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);mp=root/"map.json";map_two(mp);out=root/"out";out.mkdir(mode=0o700)
            a=last_page(record(1))
            self.assertEqual(w.run(mp,out,None,6,Fake([a,a]),NOW,scheduled=True),0)
            r=read_report(out,1)
            self.assertEqual(r["isin"],i.ISIN)
            self.assertEqual(r["boundary"],"OBSERVED_LAST_PAGE")
            self.assertTrue(r["head_recheck_pass"])
            self.assertFalse(r["complete_six_month_coverage"])
            b=last_page(other_record(2))
            later=NOW+dt.timedelta(days=1)
            self.assertEqual(w.run(mp,out,None,6,Fake([b,b]),later,scheduled=True),0)
            r=read_report(out,2)
            self.assertEqual(r["isin"],OTHER)
            self.assertEqual(r["active_cutoff"],"2026-06-11")
            self.assertEqual(r["active_versions"],2)
            c=Fake([])
            self.assertEqual(w.run(mp,out,None,6,c,later,scheduled=True),0)
            self.assertEqual(c.count,0)
    def test_previous_year_boundary_and_head_recheck(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);mp=root/"map.json";map_two(mp);out=root/"out";out.mkdir(mode=0o700)
            a=last_page(record(1))
            self.assertEqual(w.run(mp,out,None,6,Fake([a,a]),NOW,scheduled=True),0)
            head=payload(other_record(2))
            mixed=payload(dict(other_record(3),PublishDateTime="1405/04/01 10:00:00"),
                          dict(other_record(4),PublishDateTime="1405/01/30 13:44:45"))
            old=payload(dict(other_record(5),PublishDateTime="1405/01/30 10:21:17"),
                        dict(other_record(6),PublishDateTime="۱۴۰۴/۱۲/۰۴ ۱۰:۵۳:۱۶"),
                        dict(other_record(7),PublishDateTime="۱۴۰۴/۱۱/۲۹ ۱۵:۱۷:۰۴"),
                        dict(other_record(8),PublishDateTime="۱۴۰۴/۱۱/۲۶ ۱۲:۲۵:۳۰"))
            c=Fake([head,mixed,old,head])
            self.assertEqual(w.run(mp,out,None,6,c,NOW,scheduled=True),0)
            self.assertEqual(c.pages,[1,2,3,1])
            r=read_report(out,2)
            self.assertEqual(r["isin"],OTHER)
            self.assertEqual(r["status"],"BOUNDARY_RECHECK_PASS")
            self.assertEqual(r["boundary"],"OLDER_PAGE")
            self.assertTrue(r["head_recheck_pass"])
            self.assertEqual(r["new_versions"],2)
            self.assertEqual(r["sqlite_counts"]["versions"],3)
            self.assertFalse(r["complete_six_month_coverage"])
            self.assertFalse(r["ranking_eligible"])
            self.assertEqual(r["decision"],"NO_TRADE")
    def test_valid_future_and_invalid_previous_year_still_block(self):
        for date in ("1406/01/01 10:00:00","1404/12/30 10:00:00","1404/12/04"):
            with self.subTest(date=date),self.assertRaisesRegex(d.Stop,"PUBLICATION_DATE_REVIEW"):
                w.inspect_page(payload(record(1,date)),i.SYMBOL,"فولاد مبارکه اصفهان",NOW)
    def test_budget_not_replayed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);mp=root/"map.json";map_two(mp);out=root/"out";out.mkdir(mode=0o700)
            self.assertEqual(w.run(mp,out,None,1,Fake([payload(record(1))]),NOW,scheduled=True),0)
            self.assertEqual(read_report(out,1)["status"],"BUDGET_REVIEW_REQUIRED")
            b=last_page(other_record(2))
            self.assertEqual(w.run(mp,out,None,6,Fake([b,b]),NOW,scheduled=True),0)
            self.assertEqual(read_report(out,2)["isin"],OTHER)
    def test_stale_map_stops_before_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);mp=root/"map.json";map_two(mp,NOW-dt.timedelta(days=8));out=root/"out";out.mkdir(mode=0o700)
            c=Fake([])
            with self.assertRaisesRegex(d.Stop,"IDENTITY_MAP_REFRESH"):w.run(mp,out,None,6,c,NOW,scheduled=True)
            self.assertEqual(c.count,0)
    def test_no_retry_after_transport_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);mp=root/"map.json";map_two(mp);out=root/"out";out.mkdir(mode=0o700)
            c=Fake([d.Stop("HTTP_429")])
            self.assertEqual(w.run(mp,out,None,6,c,NOW,scheduled=True),2)
            self.assertEqual(c.count,1)
            c=Fake([])
            with self.assertRaisesRegex(d.Stop,"BLOCKED_QUEUE"):w.run(mp,out,None,6,c,NOW,scheduled=True)
            self.assertEqual(c.count,0)
if __name__=="__main__":unittest.main()
