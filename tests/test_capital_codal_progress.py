import datetime as dt
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
from test_capital_codal_scheduler import map_two,last_page
from test_capital_codal_worker import Fake
from test_capital_codal_incremental import record,NOW
import worker as w
import discovery as d
import progress as p

class Tests(unittest.TestCase):
    def test_read_only_snapshot_and_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);mp=root/"map.json";map_two(mp)
            out=root/"state";out.mkdir(mode=0o700)
            public=root/"public";public.mkdir(mode=0o755)
            a=last_page(record(1))
            self.assertEqual(w.run(mp,out,None,6,Fake([a,a]),NOW,scheduled=True),0)
            path=out/"persistent-collection.sqlite3"
            before=hashlib.sha256(path.read_bytes()).hexdigest()
            with sqlite3.connect(path) as db:
                ended=db.execute("SELECT ended_at FROM runs WHERE id=1").fetchone()[0]
            current=max(NOW,p.timestamp(ended))+dt.timedelta(seconds=1)
            info=p.snapshot(path,mp,current)
            self.assertEqual(info["queue_total"],2)
            self.assertEqual(info["boundary_checked"],1)
            self.assertEqual(info["progress_percent"],50)
            self.assertEqual(info["pending"],1)
            self.assertEqual(info["versions"],1)
            self.assertEqual(info["requests_committed"],2)
            self.assertEqual(info["status"],"PENDING")
            self.assertFalse(info["complete_six_month_coverage"])
            p.publish(info,public)
            self.assertEqual(json.loads((public/"latest.json").read_text()),info)
            self.assertEqual((public/"latest.json").stat().st_mode&0o777,0o644)
            self.assertNotIn("strict_candidates",info)
            self.assertNotIn("source_record",info)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),before)
            stale=p.snapshot(path,mp,current+dt.timedelta(days=8))
            self.assertEqual(stale["identity_map_status"],"STALE")
            self.assertEqual(stale["status"],"MAP_STALE")
            p.publish(p.envelope(current,"UNAVAILABLE"),public)
            self.assertEqual(json.loads((public/"latest.json").read_text())["status"],"UNAVAILABLE")
    def test_blocked_and_unknown_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);mp=root/"map.json";map_two(mp)
            out=root/"state";out.mkdir(mode=0o700)
            self.assertEqual(w.run(mp,out,None,6,Fake([d.Stop("HTTP_429")]),NOW,scheduled=True),2)
            path=out/"persistent-collection.sqlite3"
            with sqlite3.connect(path) as db:
                ended=db.execute("SELECT ended_at FROM runs WHERE id=1").fetchone()[0]
            current=max(NOW,p.timestamp(ended))+dt.timedelta(seconds=1)
            info=p.snapshot(path,mp,current)
            self.assertEqual(info["status"],"BLOCKED_REVIEW")
            self.assertEqual(info["blocked"],1)
            self.assertEqual(info["requests_stopped"],1)
            self.assertNotIn("HTTP_429",json.dumps(info))
            with sqlite3.connect(path) as db:db.execute("UPDATE queue SET status='UNSUPPORTED'")
            with self.assertRaisesRegex(ValueError,"UNKNOWN_STATE"):p.snapshot(path,mp,current)
    def test_public_directory_permissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);public=root/"public";public.mkdir()
            public.chmod(0o777)
            with self.assertRaisesRegex(ValueError,"PUBLIC_DIRECTORY"):p.publish({},public)
if __name__=="__main__":unittest.main()
