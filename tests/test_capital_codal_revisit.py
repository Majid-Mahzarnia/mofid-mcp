import datetime as dt
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
from test_capital_codal_scheduler import map_two,last_page,other_record,OTHER
from test_capital_codal_worker import Fake,read_report
from test_capital_codal_incremental import record,NOW,payload
import worker as w
import restatement_inventory as r
import incremental as i
class Tests(unittest.TestCase):
    def test_revisit_prioritizes_pending_then_oldest_due(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);mp=root/"map.json";map_two(mp);out=root/"out";out.mkdir(mode=0o700)
            a=last_page(record(1));b=last_page(other_record(2))
            self.assertEqual(w.run(mp,out,None,6,Fake([a,a]),NOW,scheduled=True,revisit_completed=True),0)
            path=out/"persistent-collection.sqlite3"
            with sqlite3.connect(path) as db:db.execute("UPDATE runs SET ended_at=?",(NOW.isoformat(),))
            later=NOW+dt.timedelta(days=3)
            self.assertEqual(w.run(mp,out,None,6,Fake([b,b]),later,scheduled=True,revisit_completed=True),0)
            self.assertEqual(read_report(out,2)["isin"],OTHER)
            with sqlite3.connect(path) as db:db.execute("UPDATE runs SET ended_at=? WHERE id=2",(later.isoformat(),))
            revised=dict(record(3,"1405/09/16 10:00:00"),Title=record(1)["Title"]+" (اصلاحیه)")
            new=dict(payload(revised,record(1)),Total=2,Page=1)
            self.assertEqual(w.run(mp,out,None,6,Fake([new,new]),later,scheduled=True,revisit_completed=True),0)
            report=read_report(out,3)
            self.assertEqual(report["isin"],i.ISIN)
            self.assertEqual(report["new_versions"],1)
            self.assertEqual(report["sqlite_counts"]["versions"],3)
            with sqlite3.connect(path) as db:
                db.execute("UPDATE runs SET ended_at=? WHERE id=3",(later.isoformat(),))
                data=r.audit(db,mp,later)
                self.assertEqual(data["group_counts"],{"TITLE_SEQUENCE_CANDIDATE_ONLY":1,"ORIGINAL_LABEL_ONLY":1})
                self.assertFalse(data["restatement_chain_verified"])
                self.assertEqual(db.execute("SELECT COUNT(*) FROM versions").fetchone()[0],3)
            idle=Fake([])
            self.assertEqual(w.run(mp,out,None,6,idle,later,scheduled=True,revisit_completed=True),0)
            self.assertEqual(idle.count,0)
    def test_chain_labels_fail_closed(self):
        now=NOW
        original={"trace":"1","revision":False,"published":now}
        later={"trace":"2","revision":True,"published":now+dt.timedelta(seconds=1)}
        self.assertEqual(r.classify([later]),"ORIGINAL_NOT_OBSERVED")
        self.assertEqual(r.classify([original,later]),"TITLE_SEQUENCE_CANDIDATE_ONLY")
        self.assertEqual(r.classify([original,dict(later,trace="1")]),"TRACE_VERSION_CONFLICT_REVIEW")
        self.assertEqual(r.classify([original,dict(later,published=now)]),"PUBLICATION_SEQUENCE_REVIEW")
        self.assertEqual(r.classify([original,dict(original,trace="3"),later]),"AMBIGUOUS_ORIGINAL_REVIEW")
if __name__=="__main__":unittest.main()
