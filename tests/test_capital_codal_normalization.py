import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
import normalization_preflight as n
import multisheet as m
import discovery as d
def cell(address,row,col,value,group="Body",**extra):
    return {"address":address,"rowSequence":row,"columnSequence":col,"value":value,
            "cellGroupName":group,"financialConcept":"SOURCE_CONCEPT","rowCode":10,"columnCode":col,
            "periodEndToDate":"1405/06/31","isAudited":True,"isVisible":True,**extra}
def fixture(sheet):
    data={"sheets":[{"id":123,"tables":[{"cells":[cell("A1",1,1,"شرح","Header"),
         cell("B1",1,2,"1405/06/31","Header"),cell("A3",3,1,"درآمدهای عملیاتی"),
         cell("B3",3,2,"(۱٬۲۳۴)"),cell("C3",3,3,"-")]}]}]}
    return ('<html><title>صورت مالی</title><span id="lblCompanyName">شرکت نمونه</span><span>میلیون ریال</span><select id="ctl00_ddlTable"><option selected="selected" value="'+sheet+'">Sheet</option></select><script>var datasource = '+json.dumps(data,ensure_ascii=False)+';</script></html>').encode()
class Tests(unittest.TestCase):
    def test_numeric(self):
        for raw,expected in [(0,("NUMBER","0")),("۰",("NUMBER","0")),("(۱٬۲۳۴)",("NUMBER","-1234")),("۱٫۵",("NUMBER","1.5")),("−5",("NUMBER","-5")),("-",("DASH_UNINTERPRETED",None)),("",("MISSING",None)),(None,("MISSING",None)),("12,34",("TEXT",None)),(True,("NON_NUMERIC",None)),(1.5,("JSON_FLOAT_REVIEW","1.5"))]:
            self.assertEqual(n.normalize_lexical(raw),expected)
    def test_coordinate_warnings_and_metadata(self):
        c=cell("A3",3,1,"شرح")
        table=n.inspect_table({"cells":[c,c,cell("B9",3,2,"10")]},0,"INCOME")
        self.assertEqual(table["warnings"],{"DUPLICATE_COORDINATE":1,"ADDRESS_SEQUENCE_MISMATCH":1})
        self.assertEqual(table["cells"][2]["decimal_source_units"],"10")
        self.assertTrue(table["cells"][2]["metadata"]["isAudited"])
    def test_offline_nine_sheets_and_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/"source";src.mkdir();out=Path(tmp)/"out";out.mkdir()
            entries=[]
            for symbol,trace in m.SAMPLES.items():
                scope="STANDALONE" if symbol=="وبملت" else "CONSOLIDATED"
                for sheet,kind,_ in m.SHEETS[scope]:
                    raw=fixture(sheet)
                    name="sheet-"+trace+"-"+sheet+".html"
                    (src/name).write_bytes(raw)
                    entries.append({"symbol":symbol,"tracing_no":trace,"scope":scope,"sheet_id":sheet,"kind":kind,
                        "fiscal_end_title":"2026-09-22","sha256":hashlib.sha256(raw).hexdigest(),
                        "status":"RAW_TABLE_EVIDENCE","local_html":name,"structure":{"structured_cell_count":5}})
            (src/"multisheet-pilot.json").write_text(json.dumps({"schema_version":"capital.codal.multisheet.1","status":"PILOT_ONLY","request_count":9,"sheets":entries}))
            n.run(src,out)
            result=json.loads((out/"normalization-preflight.json").read_text())
            self.assertEqual(result["total_cells"],45)
            self.assertEqual(result["external_requests"],0)
            self.assertFalse(result["accounting_values_verified"])
            self.assertEqual(result["decision"],"NO_TRADE")
            self.assertEqual(result["sheets"][0]["page_metadata"],[{"id":"lblCompanyName","text":"شرکت نمونه"}])
            e=entries[0]
            with self.assertRaisesRegex(d.Stop,"SOURCE_HASH_MISMATCH"):
                n.inspect_sheet(b"changed",e)
if __name__=="__main__":unittest.main()
