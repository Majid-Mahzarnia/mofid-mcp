import datetime as dt
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
CAP=ROOT/"production-src/portfolio-capital"
NOW=dt.datetime(2026,12,10,22,33,14,343815,tzinfo=dt.timezone.utc)
def fixture():
    return {"schema_version":"capital.tsetmc.progress.1","generated_at":NOW.isoformat(),
        "expires_at":(NOW+dt.timedelta(seconds=180)).isoformat(),"status":"RUNNING_OR_INTERRUPTED",
        "decision":"NO_TRADE","ranking_eligible":False,"raw_basis_verified":False,"flow_finality_verified":False,"trade_actions_available":False,
        "universe":609,"mapped":600,"missing_mapping":9,"price":{"completed":15,"quarantined":2,"pending":583,"running":0,"blocked":0,
        "candidate_days":1920,"processed_percent":2.8333,"requests_total":61,"requests_captured":61,"requests_in_flight":0},
        "flow":None,"catalog":{"captured_at":"2026-12-10T22:31:02.825387+00:00","age_seconds":131,"refresh_sequence_verified":None,"fresh":True},"hold":"RUN_OR_INTERRUPTION"}
class Tests(unittest.TestCase):
    def readers(self):
        for path in ("dashboard/server_fragment.py","mcp/capital_tools.py"):
            yield runpy.run_path(str(CAP/path))["read_tsetmc_progress"]
    def test_same_view_and_null(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"latest.json";d=fixture();d["private_marker"]="SECRET";d["price"]["raw"]="SECRET";p.write_text(json.dumps(d))
            values=[r(p,NOW,os.geteuid()) for r in self.readers()]
            self.assertEqual(values[0],values[1]);self.assertEqual(values[0]["status"],"RUNNING_OR_INTERRUPTED")
            self.assertIsNone(values[0]["flow"]);self.assertNotIn("SECRET",json.dumps(values[0]))
    def test_stale_and_future(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"latest.json";p.write_text(json.dumps(fixture()))
            for r in self.readers():
                self.assertEqual(r(p,NOW+dt.timedelta(seconds=181),os.geteuid())["status"],"STALE")
                self.assertEqual(r(p,NOW-dt.timedelta(seconds=1),os.geteuid())["status"],"UNAVAILABLE")
    def test_bad_counts_and_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"latest.json"
            for bad in (dict(fixture(),ranking_eligible=True),dict(fixture(),price=dict(fixture()["price"],pending=582)),dict(fixture(),flow={"completed":16,"review":0,"pending":0,"matched_days":1,"network_requests":26,"archive_bytes":1})):
                p.write_text(json.dumps(bad))
                for r in self.readers():self.assertEqual(r(p,NOW,os.geteuid())["status"],"UNAVAILABLE")
    def test_valid_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"latest.json";d=fixture();d["flow"]={"completed":5,"review":0,"pending":10,"matched_days":532,"network_requests":4,"archive_bytes":4499732}
            p.write_text(json.dumps(d))
            for r in self.readers():self.assertEqual(r(p,NOW,os.geteuid())["flow"],d["flow"])
    def test_writable_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"latest.json";p.write_text(json.dumps(fixture()));p.chmod(0o666)
            for r in self.readers():self.assertEqual(r(p,NOW,os.geteuid())["status"],"UNAVAILABLE")
            p.unlink();p.symlink_to("/etc/passwd")
            for r in self.readers():self.assertEqual(r(p,NOW,os.geteuid())["status"],"UNAVAILABLE")
    def test_build(self):
        data=runpy.run_path(str(CAP/"codal/dashboard/build.py"))["build"]((ROOT/"control-center/one-click-install.sh").read_bytes())
        self.assertIn(b"capTsetmcProgress(root,d)",data);self.assertIn(b"read_tsetmc_progress()",data)
        self.assertIn(b"/api/codal-progress",data);self.assertIn(b"read_final_decision()",data)
if __name__=="__main__":unittest.main()
