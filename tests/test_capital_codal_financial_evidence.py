from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
import financial_evidence as f
import discovery as d
import multisheet as m
from test_capital_codal_incremental import NOW
def candidate():
    return {"isin":f.ISIN,"tracing_no":f.TRACE,"symbol":"فایرا","scope":"CONSOLIDATED","fiscal_end":"2026-09-22","period_months":6,"audit_title_label":"AUDITED",
        "decision_url":"https://www.codal.ir/Reports/Decision.aspx?LetterSerial=abc","published_at":NOW.isoformat(),
        "sheets":[{"sheet_id":i,"kind":k,"menu_label":l} for i,k,l in m.SHEETS["CONSOLIDATED"]]}
class Fake:
    def __init__(self):self.count=0
    def get(self,url,sheet):
        self.count+=1
        return b"fixture"
class Tests(unittest.TestCase):
    def test_wrong_sheet_stops_first_request(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(f.multi,"analyze",return_value=({},{"selected_sheet_verified":False})):
            client=Fake();out=Path(tmp)
            self.assertEqual(f.fetch(candidate(),"شرکت",out,client,NOW),2)
            self.assertEqual(client.count,1)
            result=json.loads((out/"financial-evidence.json").read_text())
            self.assertEqual(result["status"],"STOPPED_INCOMPLETE")
            self.assertFalse(result["financial_values_verified"])
    def test_three_sheets_then_unknown_template(self):
        def analyze(raw,sheet):
            label=next(l for i,k,l in m.SHEETS["CONSOLIDATED"] if i==sheet)
            return {},{"selected_sheet_verified":True,"selected_sheet_source":[{"text":label}]}
        def inspect(raw,e):
            return {"kind":e["kind"],"page_metadata":[{"id":"ctl00_txbSymbol","text":"فایرا"},{"id":"ctl00_txbCompanyName","text":"شرکت"},{"id":"ctl00_lblPeriodEndToDate","text":"1405/06/31"},{"id":"ctl00_lblPeriod","text":"6 ماهه"}],
                "tables":[{"cell_count":1,"warnings":{},"row_map":[]}],"sheet_metadata":{}}
        with tempfile.TemporaryDirectory() as tmp,patch.object(f.multi,"analyze",side_effect=analyze),patch.object(f.n,"inspect_sheet",side_effect=inspect),patch.object(f.a,"analyze_issuer",side_effect=d.Stop("TEMPLATE_UNSUPPORTED")):
            out=Path(tmp);client=Fake()
            self.assertEqual(f.fetch(candidate(),"شرکت",out,client,NOW),0)
            result=json.loads((out/"financial-evidence.json").read_text())
            self.assertEqual(result["status"],"TEMPLATE_REVIEW_REQUIRED")
            self.assertEqual(client.count,3)
            self.assertFalse(result["ranking_eligible"])
            self.assertFalse((out/"fundamental-research.sqlite3").exists())
    def test_bad_trace_rejected_before_io(self):
        with tempfile.TemporaryDirectory() as tmp:
            client=Fake();c=candidate();c["tracing_no"]="999"
            with self.assertRaisesRegex(d.Stop,"PINNED_REPORT_SCOPE"):
                f.fetch(c,"شرکت",Path(tmp),client,NOW)
            self.assertEqual(client.count,0)
if __name__=="__main__":unittest.main()
