import datetime as dt
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
import incremental as i
import discovery as d
NOW=dt.datetime(2026,12,10,20,tzinfo=dt.timezone.utc)
ISSUER="فولاد مبارکه اصفهان"
def record(trace,date="1405/09/15 10:00:00",name=ISSUER):
    return {"TracingNo":trace,"Symbol":i.SYMBOL,"CompanyName":name,
            "PublishDateTime":date,"Title":"اطلاعات و صورت‌های مالی میاندوره‌ای دوره ۶ ماهه منتهی به ۱۴۰۵/۰۶/۳۱ (حسابرسی شده)",
            "IsEstimate":False,"HasHtml":True,"Url":"/Reports/Decision.aspx?LetterSerial=abc%3d%3d"}
def payload(*records):
    return {"Letters":list(records),"Total":708,"Page":36,"IsAttacker":False}
class Fake:
    def __init__(self,pages):self.pages=pages;self.count=0
    def get(self,path,params):
        self.count+=1
        assert path=="v2/q" and params["PageNumber"]==self.count and params["Symbol"]==i.SYMBOL
        p=self.pages[self.count-1]
        if isinstance(p,Exception):raise p
        return p,"a"*64,100
def map_file(p):
    q={"isin":i.ISIN,"symbol":i.SYMBOL,"catalog_id_source":"271018","status":"PENDING_METADATA","priority":0,"next_page":1,"request_count":0}
    row={"isin":i.ISIN,"symbol":i.SYMBOL,"collection_route":"METADATA_DISCOVERY_PENDING","candidate":{"catalog_id_source":"271018","name_source":ISSUER}}
    p.write_text(json.dumps({"schema_version":"capital.codal.market-map.1","status":"OFFLINE_CANDIDATE_MAP_ONLY","decision":"NO_TRADE","queue":[q],"rows":[row],"queue_count":1,"universe":1}))
class Tests(unittest.TestCase):
    def test_scoped_metadata(self):
        r=i.inspect(payload(record(1),record(2,name="شرکت فرعی"),record(3,"1405/02/01 10:00:00"),record(4,"1405/09/15"),record(5,"1405/10/01 10:00:00")),ISSUER,NOW)
        self.assertEqual(len(r["records"]),2)
        self.assertEqual(r["counts"],{"STRICT_TITLE_AND_NAME_CANDIDATE":1,"ISSUER_NAME_REVIEW":1,"OUTSIDE_SIX_MONTH_WINDOW":1,"UNVERIFIED_PUBLICATION_DATE":1,"FUTURE_PUBLICATION":1})
        self.assertIsNone(r["records"][1]["strict_candidate"])
        p=payload(record(1));p["IsAttacker"]=True
        with self.assertRaisesRegex(d.Stop,"SOURCE_SECURITY"):i.inspect(p,ISSUER,NOW)
    def test_transactional_checkpoint_and_versions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);out=root/"out";out.mkdir();mp=root/"map.json";map_file(mp)
            changed=record(1);changed["Title"]+=" (اصلاحیه)"
            client=Fake([payload(record(1)),payload(changed,record(2)),payload(record(2),record(3)),payload()])
            self.assertEqual(i.run(mp,out,client,NOW),0)
            r=json.loads((out/"incremental-pilot.json").read_text())
            self.assertEqual(r["sqlite_counts"],{"queue":1,"pages":4,"report_versions":4,"occurrences":5})
            self.assertEqual(r["checkpoint"]["next_page"],5)
            self.assertFalse(r["complete_six_month_coverage"])
            self.assertFalse(r["safe_cross_run_resume_verified"])
    def test_repeat_and_http_stop(self):
        for bad,reason in ((payload(record(1)),"REPEATED_PAGE"),(d.Stop("HTTP_429"),"HTTP_429")):
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);out=root/"out";out.mkdir();mp=root/"map.json";map_file(mp)
                self.assertEqual(i.run(mp,out,Fake([payload(record(1)),bad]),NOW),2)
                r=json.loads((out/"incremental-pilot.json").read_text())
                self.assertEqual(r["stop_reason"],reason)
                self.assertEqual(r["request_count"],2)
                self.assertEqual(r["checkpoint"]["next_page"],2)
                self.assertEqual(r["sqlite_counts"]["pages"],1)
if __name__=="__main__":unittest.main()
