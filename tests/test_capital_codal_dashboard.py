#!/usr/bin/env python3
import datetime as dt
import json
import os
from pathlib import Path
import re
import runpy
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
DASH=ROOT/"production-src/portfolio-capital/codal/dashboard"
def fixture():
    now=dt.datetime.now(dt.timezone.utc)
    return dict(schema_version="capital.codal.progress.1",status="PENDING",decision="NO_TRADE",ranking_eligible=False,
        complete_six_month_coverage=False,financial_values_verified=False,trade_actions_available=False,
        generated_at=now.isoformat(),queue_total=464,boundary_checked=5,pending=459,running=0,blocked=0,budget_review=0,
        runs=7,requests_total=23,requests_committed=22,requests_stopped=1,requests_in_flight=0,
        versions=136,active_versions_at_stored_cutoff=136,sightings=298,
        queue_status_counts={"BOUNDARY_RECHECK_PASS":5,"PENDING":459},last_run=None,
        stored_cutoff=(now.date()-dt.timedelta(days=180)).isoformat(),
        identity_map_status="FRESH",market_export_at=now.isoformat(),catalog_discovery_at=now.isoformat(),
        source_record={"private":"NOT_FOR_PUBLICATION"},progress_percent=99)
class Tests(unittest.TestCase):
    def test_api_allowlist_and_fail_closed(self):
        env={"TEST":True,"Path":Path,"os":os,"json":json}
        exec(compile((DASH/"server_fragment.py").read_text(),"server_fragment.py","exec"),env)
        fn=env["codal_progress"]
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"latest.json"
            old=os.environ.get("CC_CODAL_TEST_SUMMARY")
            os.environ["CC_CODAL_TEST_SUMMARY"]=str(path)
            def write(data):
                path.write_text(json.dumps(data));path.chmod(0o644)
            try:
                write(fixture())
                result=fn()
                self.assertEqual(result["status"],"PENDING")
                self.assertEqual(result["progress_percent"],1.0776)
                self.assertNotIn("NOT_FOR_PUBLICATION",json.dumps(result))
                data=fixture();data["generated_at"]=(dt.datetime.now(dt.timezone.utc)-dt.timedelta(seconds=181)).isoformat()
                write(data);self.assertEqual(fn()["status"],"STALE")
                for key,value in (("pending",458),("ranking_eligible",True),("requests_total",99),("queue_status_counts",{"PENDING":464}),("status","FIRST_PASS_IDLE"),("generated_at","invalid")):
                    data=fixture();data[key]=value;write(data)
                    self.assertEqual(fn()["status"],"UNAVAILABLE",key)
                data=fixture();data["catalog_discovery_at"]=(dt.datetime.now(dt.timezone.utc)-dt.timedelta(days=8)).isoformat()
                write(data);self.assertEqual(fn()["status"],"MAP_STALE")
                path.chmod(0o666);self.assertEqual(fn()["status"],"UNAVAILABLE")
                path.unlink();path.symlink_to("/etc/passwd");self.assertEqual(fn()["status"],"UNAVAILABLE")
            finally:
                if old is None:os.environ.pop("CC_CODAL_TEST_SUMMARY",None)
                else:os.environ["CC_CODAL_TEST_SUMMARY"]=old
    def test_build_only_server_and_app_changed(self):
        base=(ROOT/"control-center/one-click-install.sh").read_bytes()
        original=runpy.run_path(str(DASH.parent.parent/"dashboard"/"build.py"))["build"](base)
        candidate=runpy.run_path(str(DASH/"build.py"))["build"](base)
        pattern=re.compile(rb"^cat > ([a-z.]+) <<'CC_EMBED_(\d+)_END'\n([\s\S]*?)^CC_EMBED_\2_END$",re.M)
        a={m[1]:m[3] for m in pattern.finditer(original)}
        b={m[1]:m[3] for m in pattern.finditer(candidate)}
        self.assertEqual(a.keys(),b.keys())
        self.assertEqual({k for k in a if a[k]!=b[k]},{b"server.py",b"app.js"})
        compile(b[b"server.py"],"server.py","exec")
        server=b[b"server.py"].decode()
        self.assertLess(server.index("if not u:return self.fail(401,'Login required')"),server.index("if path=='/api/codal-progress':"))
        self.assertIn("return self.send(200,codal_progress())",server)
        self.assertIn(b"pollCodalProgress();",b[b"app.js"])
        self.assertIn(b"assert req('GET','/api/codal-progress')[0]==401",candidate)
if __name__=="__main__":unittest.main()
