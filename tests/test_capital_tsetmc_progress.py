from pathlib import Path
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import tsetmc_progress as p
class Tests(unittest.TestCase):
    def test_running_distinct_from_failed(self):
        self.assertEqual(p.classify("RUN_OR_INTERRUPTION",20,0,0,100,1,580,9,False),"RUNNING_OR_INTERRUPTED")
        self.assertEqual(p.classify("RUN_OR_INTERRUPTION",241,0,0,100,1,580,9,False),"HOLD_REVIEW_REQUIRED")
    def test_blocked_precedes_running(self):
        self.assertEqual(p.classify("RUN_OR_INTERRUPTION",20,1,0,100,0,580,9,True),"BLOCKED_REVIEW")
    def test_stale_catalog(self):
        self.assertEqual(p.classify("NONE",0,0,0,172801,0,580,9,True),"CATALOG_STALE")
    def test_exhaustion_and_missing_flow(self):
        self.assertEqual(p.classify("EXHAUSTED",0,0,0,100,0,0,0,True),"INITIAL_QUEUE_EXHAUSTED")
        self.assertEqual(p.classify("EXHAUSTED",0,0,0,100,0,0,1,True),"STATE_REVIEW")
        self.assertEqual(p.classify("NONE",0,0,0,100,0,0,None,False),"FLOW_LEDGER_REVIEW")
    def test_envelope_no_trade(self):
        now=dt.datetime(2026,12,11,tzinfo=dt.timezone.utc)
        d=p.envelope(now,"UNAVAILABLE")
        self.assertEqual(p.w.ts(d["expires_at"])-now,dt.timedelta(seconds=180))
        self.assertFalse(d["ranking_eligible"]);self.assertFalse(d["trade_actions_available"])
        self.assertNotIn("price",d)
    @unittest.skipUnless(os.geteuid()==0,"root ownership contract")
    def test_atomic_publication(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            p.publish({"status":"OLD"},root);p.publish({"status":"NEW"},root)
            self.assertEqual(json.loads((root/"latest.json").read_text()),{"status":"NEW"})
            self.assertEqual((root/"latest.json").stat().st_mode&0o777,0o644)
            self.assertEqual([x.name for x in root.iterdir()],["latest.json"])
if __name__=="__main__":unittest.main()
