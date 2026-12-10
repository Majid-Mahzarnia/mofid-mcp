from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
from test_capital_codal_scheduler import map_two,last_page,other_record,OTHER
from test_capital_codal_worker import Fake
from test_capital_codal_incremental import record,NOW,payload
import worker as w
import statement_plan as p
class Tests(unittest.TestCase):
    def test_select_only_original_label_audited_and_latest_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);mp=root/"map.json";map_two(mp);out=root/"out";out.mkdir(mode=0o700)
            rev=dict(record(3,"1405/09/16 10:00:00"),Title=record(1)["Title"]+" (اصلاحیه)")
            a=dict(payload(rev,record(1)),Total=2,Page=1)
            b=last_page(other_record(2))
            self.assertEqual(w.run(mp,out,None,6,Fake([a,a]),NOW,scheduled=True),0)
            self.assertEqual(w.run(mp,out,None,6,Fake([b,b]),NOW,scheduled=True),0)
            path=out/"persistent-collection.sqlite3"
            with sqlite3.connect(path) as db:
                data=p.plan(db,mp,NOW)
                self.assertEqual(data["eligible_reports"],1)
                self.assertEqual(data["reports"][0]["isin"],OTHER)
                self.assertEqual(len(data["reports"][0]["sheets"]),3)
                self.assertFalse(data["financial_values_verified"])
                self.assertFalse(data["ranking_eligible"])
                self.assertEqual(data["excluded_group_counts"]["RESTATEMENT_OR_CONFLICT_REVIEW"],1)
                db.execute("UPDATE queue SET status='BUDGET_REVIEW_REQUIRED' WHERE isin=?",(OTHER,))
                self.assertEqual(p.plan(db,mp,NOW)["eligible_reports"],0)
if __name__=="__main__":unittest.main()
