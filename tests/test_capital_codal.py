import datetime as dt
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("codal",ROOT/"production-src/portfolio-capital/codal/discovery.py")
c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)
class FakeClient:
    def __init__(self,fail=False):self.count=0;self.fail=fail
    def get(self,path,params=None):
        self.count+=1
        if self.fail and self.count==2:raise c.Stop("HTTP_429")
        if path=="v2/q":
            symbol=params["Symbol"]
            d={"Letters":[{"Symbol":symbol,"TracingNo":123,"Title":"نمونه","Url":"/Reports/Decision.aspx?LetterSerial=abc"},{"Symbol":"دیگر","TracingNo":124},{"Symbol":symbol,"TracingNo":123}],"Total":100,"Page":1}
        else:d=[{"Code":1,"Name":"Example"}]
        return d,"fixture",100
class CodalTests(unittest.TestCase):
    def test_links(self):
        self.assertIsNone(c.report_link("https://evil.example/Reports/Decision.aspx"))
        self.assertIsNone(c.report_link("https://www.codal.ir@evil.example/Reports/Decision.aspx"))
        self.assertIsNone(c.report_link("http://www.codal.ir/Reports/Decision.aspx"))
        self.assertIsNone(c.report_link("/other"))
        self.assertTrue(c.report_link("/Reports/Decision.aspx?LetterSerial=abc").startswith("https://www.codal.ir/"))
    def test_identity(self):
        d={"Letters":[{"Symbol":"كيان","TracingNo":1},{"Symbol":"کیان","TracingNo":1},{"Symbol":"other","TracingNo":2},{"Symbol":"کیان","TracingNo":"bad"}]}
        r=c.letters(d,"کیان")
        self.assertEqual(r["exact_symbol_candidate_count"],1)
        self.assertFalse(r["letters"][0]["issuer_identity_verified"])
        self.assertEqual(r["rejected"],{"DUPLICATE_TRACING_NUMBER":1,"SYMBOL_MISMATCH":1,"INVALID_TRACING_NUMBER":1})
    def test_pilot_and_stop(self):
        rows=[(f"TEST{i:07d}1",s,None,"EQUITY",None) for i,s in enumerate(c.SAMPLES)]
        for fail in (False,True):
            with tempfile.TemporaryDirectory() as tmp:
                out=Path(tmp);client=FakeClient(fail)
                self.assertEqual(c.run(rows,out,client),2 if fail else 0)
                d=json.loads((out/"codal-discovery.json").read_text())
                self.assertEqual(d["request_count"],2 if fail else 6)
                self.assertFalse(d["codal_statements_collected"])
                self.assertFalse(d["trade_actions_available"])
                self.assertEqual(d["decision"],"NO_TRADE")
                self.assertEqual((out/"codal-discovery.json").stat().st_mode&0o777,0o600)
                if fail:self.assertEqual(d["stop_reason"],"HTTP_429")
    def test_no_arbitrary_endpoint(self):
        with self.assertRaises(c.Stop):c.Client().get("https://example.com/")
if __name__=="__main__":unittest.main()
