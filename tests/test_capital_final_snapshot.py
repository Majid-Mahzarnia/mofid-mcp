import datetime as dt
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
CAP=ROOT/"production-src/portfolio-capital"
NOW=dt.datetime(2026,12,10,21,tzinfo=dt.timezone.utc)
def fixture():
    return dict(schema_version="capital.final-decision.1",status="RESEARCH_ONLY",decision="NO_TRADE",forecast_status="UNKNOWN",
        trade_actions_available=False,ranking_eligible=False,strategy_approved=False,independent_holdout_verified=False,
        generated_at=NOW.isoformat(),source_meta={k:{"generated_at":NOW.isoformat()} for k in ("downside","context","readiness","entry","replay","fundamental")},
        universe=609,market_asof="2026-12-09",market_asof_aligned=True,validated_candidates=0,final_ranking=[],
        blocking_reasons=["EXECUTION_UNVERIFIED"],local_blocker_counts={"TECHNICAL_FEATURES_UNAVAILABLE":18},
        fundamental_reports=6,fundamental_scoring_eligible=0,raw_candle_rows=0,valid_money_flow_observations=0,
        replay={h:{"blocks":3,"split":[1,1,1],"sample_floor_met":False,"final":{k:{"resolved":0,"unresolved":1,"loss_gt_1":0,"above_10":0} for k in ("BASE_COST","HIGH_COST")}} for h in ("5","10","15","20","22")},
        private_marker="SECRET",symbols={"PRIVATE":"SECRET"})
class Tests(unittest.TestCase):
    def test_all_readers_identical_and_private_fields_removed(self):
        for path in ("dashboard/final_snapshot.py","dashboard/server_fragment.py","mcp/capital_tools.py"):
            mod=runpy.run_path(str(CAP/path));d=mod["final_decision_view"](fixture(),NOW)
            self.assertNotIn("SECRET",json.dumps(d))
            with tempfile.TemporaryDirectory() as t:
                f=Path(t)/"final-decision.json";f.write_text(json.dumps(d))
                self.assertEqual(mod["read_final_decision"](f,NOW,os.geteuid()),d)
                self.assertEqual(mod["read_final_decision"](f,NOW+dt.timedelta(days=3),os.geteuid())["status"],"STALE")
                f.chmod(0o666);self.assertEqual(mod["read_final_decision"](f,NOW,os.geteuid())["status"],"UNAVAILABLE")
    def test_invalid_reason_rejected(self):
        d=fixture();d["blocking_reasons"]=["SECRET"]
        with self.assertRaises(ValueError):runpy.run_path(str(CAP/"dashboard/final_snapshot.py"))["final_decision_view"](d,NOW)
    def test_build(self):
        data=runpy.run_path(str(CAP/"codal/dashboard/build.py"))["build"]((ROOT/"control-center/one-click-install.sh").read_bytes())
        self.assertIn(b"capFinalDecision(g,d)",data)
        self.assertIn(b"read_final_decision()",data)
        self.assertIn(b"/api/codal-progress",data)
if __name__=="__main__":unittest.main()
