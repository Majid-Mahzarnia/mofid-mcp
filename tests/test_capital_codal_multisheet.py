import datetime as dt
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
import multisheet as m
import discovery as d
SOURCE="https://www.codal.ir/Reports/Decision.aspx?LetterSerial=abc%2B%3D%3D&rt=3"
def html(sheet):
    data={"sheets":[{"tables":[{"cells":[{"address":"A1","rowSequence":1,"columnSequence":1,"value":"درآمد"},
        {"address":"B1","rowSequence":1,"columnSequence":2,"value":"(۱٬۲۳۴)"}]}]}]}
    return ('<html><title>صورت مالی</title><span>میلیون ریال</span><select id="ctl00_ddlTable"><option selected="selected" value="'+sheet+'">Sheet</option></select><script>var datasource = '+json.dumps(data,ensure_ascii=False)+';</script></html>').encode()
class Fake:
    count=0
    def __init__(self,fail=False):self.fail=fail
    def get(self,url,sheet):
        self.count+=1
        if self.fail and self.count==2:raise d.Stop("HTTP_429")
        return html(sheet)
class MultiTests(unittest.TestCase):
    def test_url(self):
        self.assertEqual(m.sheet_url(SOURCE,"1"),"https://www.codal.ir/Reports/InterimStatement.aspx?LetterSerial=abc%2B%3D%3D&sheetId=1")
        for bad in (SOURCE.replace("www.codal.ir","evil.example"),SOURCE.replace("https:","http:"),SOURCE+"&LetterSerial=other"):
            with self.assertRaises(d.Stop):m.sheet_url(bad,"1")
        with self.assertRaises(d.Stop):m.sheet_url(SOURCE,"19")
    def test_data(self):
        x,s=m.analyze(html("1"),"1")
        self.assertEqual(s["structured_cell_count"],2)
        self.assertEqual(s["numeric_looking_structured_cells"],1)
        self.assertEqual(s["unit_source_text"],["میلیون ریال"])
        self.assertTrue(s["selected_sheet_verified"])
        self.assertFalse(s["financial_values_verified"])
        with self.assertRaisesRegex(d.Stop,"RETURNED_SHEET_MISMATCH"):m.analyze(html("0"),"1")
        with self.assertRaisesRegex(d.Stop,"CAPTCHA"):m.analyze(b'<html><input name="captcha"></html>',"1")
    def test_pilot(self):
        for fail in (False,True):
            with tempfile.TemporaryDirectory() as tmp:
                src=Path(tmp)/"source";src.mkdir();out=Path(tmp)/"results";out.mkdir()
                p={"schema_version":"capital.codal.statement-pilot.1","status":"PILOT_ONLY","samples":[]}
                for symbol,trace in m.SAMPLES.items():
                    scope="STANDALONE" if symbol=="وبملت" else "CONSOLIDATED"
                    raw=("<select>"+"".join('<option value="'+sheet+'">'+label+'</option>' for sheet,kind,label in m.SHEETS[scope])+"</select>").encode()
                    name="statement-"+trace+".html";(src/name).write_bytes(raw)
                    p["samples"].append({"symbol":symbol,"status":"HTML_STRUCTURE_EXTRACTED","local_html":name,
                        "sha256":hashlib.sha256(raw).hexdigest(),
                        "candidate":{"tracing_no":trace,"scope":scope,"fiscal_end":"2026-09-22","url":SOURCE}})
                (src/"statement-pilot.json").write_text(json.dumps(p))
                self.assertEqual(m.run(src,out,Fake(fail)),2 if fail else 0)
                data=json.loads((out/"multisheet-pilot.json").read_text())
                self.assertEqual(data["request_count"],2 if fail else 9)
                self.assertFalse(data["verified_accounting_values"])
                self.assertEqual(data["decision"],"NO_TRADE")
                if fail:self.assertEqual(data["stop_reason"],"HTTP_429")
if __name__=="__main__":unittest.main()
