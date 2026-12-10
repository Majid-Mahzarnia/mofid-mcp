from pathlib import Path
import sys
import datetime as dt
import json
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import source_readiness as s
NOW=dt.datetime(2026,12,10,20,tzinfo=dt.timezone.utc)
ISIN="IRO1FOLD0001"
def flow():
    p={"isin":ISIN,"symbol":"TEST","trade_date":"2026-12-09","status":s.FLOW_STATUS,
        "identity_validation":"CORRELATED_UI_AND_FULLINFO","flow_timestamp_verified":False,
        "identity_evidence":{"selected_symbol":"TEST","expected_isin":ISIN,"fullinfo_response_isin":ISIN,
            "component_changed":True,"component_stable":True},"source_precision":"DISPLAY_ROUNDED"}
    p.update(dict(zip(s.m.FIELDS,(200,100,2.0,10))))
    return p
def row(p):return (ISIN,"2026-12-10T12:00:00+00:00","2026-12-09",s.FLOW_STATUS,json.dumps(p))
class Tests(unittest.TestCase):
    def test_provisional_never_promoted(self):
        r,reason=s.flow_review(row(flow()),"TEST",NOW)
        self.assertIsNone(reason)
        self.assertFalse(r["ranking_eligible"])
        self.assertFalse(r["component_identity_verified"])
        self.assertFalse(r["flow_timestamp_verified"])
    def test_wrong_identity_rejected(self):
        p=flow();p["identity_evidence"]["fullinfo_response_isin"]="IRO1BMLT0001"
        self.assertEqual(s.flow_review(row(p),"TEST",NOW)[1],"CORRELATION_EVIDENCE_MISSING")
    def test_adjustment_contract(self):
        r={"source":"chart_history","path":s.CHART_PATH,"method":"GET","file":"001-chart_history.json",
            "request_metadata":{"query":{"resolution":"D","symbol":ISIN}}}
        self.assertEqual(s.chart_contract(r)[1],"ADJUSTMENT_UNSPECIFIED")
        r["request_metadata"]["query"]["adjusted"]="false"
        self.assertFalse(s.chart_contract(r)[0]["adjusted_requested"])
        r["file"]="../001-chart_history.json"
        self.assertEqual(s.chart_contract(r)[1],"FILE_REVIEW")
    def test_chart_dates_and_lengths(self):
        t=int(dt.datetime(2026,12,9,tzinfo=dt.timezone.utc).timestamp())
        chart={"s":"ok","t":[t],"o":[100],"h":[110],"l":[90],"c":[105],"v":[1]}
        self.assertEqual(s.chart_rows(chart,NOW.date())[0][0],"2026-12-09")
        chart["c"].append(100)
        with self.assertRaisesRegex(ValueError,"CHART_LENGTH"):s.chart_rows(chart,NOW.date())
if __name__=="__main__":unittest.main()
