import json
from pathlib import Path
import tempfile
import unittest
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
import market_map as m
import discovery as d
def market(i,symbol,company,group="EQUITY",suffix="1"):
    return {"isin":"IRO1"+str(i).zfill(7)+suffix,"symbol":symbol,"company":company,"asset_group":group,"sector_source":27}
def codal(i,symbol,name,group=27):
    return {"i":str(i),"sy":symbol,"n":name,"IG":group,"RT":1000000,"st":0,"t":1}
class Tests(unittest.TestCase):
    def test_map_all_and_fail_closed_queue(self):
        rows=[market(1,"فملی","ملی صنایع مس ایران"),market(2,"وبملت","بانک ملت"),
              market(3,"الف","نام متفاوت"),market(4,"ب","نام"),market(5,"ج","نام"),
              market(6,"صندوق","صندوق الف","EQUITY_FUND"),market(7,"فملی","ملی صنایع مس ایران",suffix="3"),
              market(8,"د","نام"),market(9,"د","نام"),market(10,"هـ","نام")]
        companies=[codal(1,"فملي","ملي صنايع مس ايران"),codal(2,"وبملت","بانک ملت",57),
                   codal(3,"الف","شرکت دیگر"),codal(4,"ب","نام"),codal(5,"ب","نام دیگر"),
                   codal(6,"صندوق","صندوق الف"),codal(7,"د","نام"),codal(8,"هـ","نام",999)]
        mapped,queue,counts=m.map_rows(rows,companies,[{"Id":27,"Name":"فلزات"},{"Id":57,"Name":"بانک"}])
        by={x["isin"]:x for x in mapped}
        self.assertEqual(len(mapped),10)
        self.assertEqual({q["symbol"] for q in queue},{"فملی","وبملت"})
        self.assertEqual(by[rows[2]["isin"]]["match_status"],"SYMBOL_ONLY_NAME_MISMATCH")
        self.assertEqual(by[rows[3]["isin"]]["match_status"],"AMBIGUOUS_CATALOG_SYMBOL")
        self.assertEqual(by[rows[4]["isin"]]["match_status"],"NO_CATALOG_MATCH")
        self.assertEqual(by[rows[5]["isin"]]["collection_route"],"FUND_MODEL_REQUIRED")
        self.assertEqual(by[rows[7]["isin"]]["match_status"],"AMBIGUOUS_MARKET_PRIMARY")
        self.assertFalse(any(x["official_isin_mapping_verified"] or x["ranking_eligible"] for x in mapped))
        self.assertTrue(all(q["request_count"]==0 and not q["complete_six_month_coverage"] for q in queue))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(m.write_db(Path(tmp)/"test.db",mapped,queue,{"decision":"NO_TRADE"}),{"universe":10,"queue":2})
    def test_duplicate_catalog_id_and_market_isin(self):
        rows=[market(1,"الف","نام")]
        c=[codal(1,"الف","نام"),codal(1,"ب","دیگر")]
        g=[{"Id":27,"Name":"صنعت"}]
        mapped,q,_=m.map_rows(rows,c,g)
        self.assertEqual(mapped[0]["match_status"],"CATALOG_ID_REVIEW")
        self.assertEqual(q,[])
        with self.assertRaisesRegex(d.Stop,"DUPLICATE_MARKET_ISIN"):
            m.map_rows(rows+rows,c,g)
    def test_duplicate_and_missing_industries_quarantined(self):
        rows=[market(1,"الف","نام اول"),market(2,"ب","نام دوم"),market(3,"ج","نام سوم")]
        companies=[codal(1,"الف","نام اول",93),codal(2,"ب","نام دوم",81),codal(3,"ج","نام سوم",27)]
        industries=[{"Id":93,"Name":"گروه اول"},{"Id":93,"Name":"فعالیتهای فرهنگی و ورزشی"},{"Id":27,"Name":"فلزات"}]
        mapped,q,counts=m.map_rows(rows,companies,industries)
        by={x["symbol"]:x for x in mapped}
        self.assertEqual(len(mapped),3)
        self.assertEqual([x["symbol"] for x in q],["ج"])
        self.assertEqual(by["الف"]["candidate"]["industry_status"],"AMBIGUOUS_INDUSTRY_ID")
        self.assertIsNone(by["الف"]["candidate"]["industry_name_source"])
        self.assertEqual(by["الف"]["candidate"]["industry_candidates_source"],["گروه اول","فعالیتهای فرهنگی و ورزشی"])
        self.assertEqual(by["ب"]["candidate"]["industry_status"],"UNMAPPED_INDUSTRY_ID")
        self.assertEqual(by["ب"]["collection_route"],"INDUSTRY_REVIEW")
        self.assertEqual(counts["industry_rows"],3)
        self.assertEqual(counts["industry_distinct_ids"],2)
        self.assertEqual(counts["catalog_unmapped_industry_ids"],{"81":1})
        self.assertEqual(counts["catalog_ambiguous_industry_ids"],{"93":1})
        self.assertEqual(counts["industry_duplicate_ids"],{"93":["گروه اول","فعالیتهای فرهنگی و ورزشی"]})
        self.assertFalse(any(x["ranking_eligible"] for x in mapped))
    def test_full_offline_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);src=root/"source";src.mkdir();out=root/"out";out.mkdir()
            (src/"response-01.json").write_text(json.dumps([codal(1,"وبملت","بانک ملت",57)]))
            (src/"response-02.json").write_text(json.dumps([{"Id":57,"Name":"بانک"}]))
            (src/"codal-discovery.json").write_text(json.dumps({"schema_version":"capital.codal.discovery.1","status":"DISCOVERY_ONLY","generated_at":"2026-12-10T18:40:00+00:00","requests":[{"endpoint":"v1/companies","local_response":"response-01.json","status":"RESPONSE_RECEIVED"},{"endpoint":"v1/IndustryGroup","local_response":"response-02.json","status":"RESPONSE_RECEIVED"}]}))
            u=root/"universe.json"
            u.write_text(json.dumps({"schema_version":"capital.codal.market-universe.1","generated_at":"2026-12-10T19:00:00+00:00","rows":[market(1,"وبملت","بانک ملت")]}))
            m.run(src,u,out)
            r=json.loads((out/"market-map.json").read_text())
            self.assertEqual(r["queue_count"],1)
            self.assertEqual(r["external_requests"],0)
            self.assertFalse(r["queue_execution_enabled"])
            self.assertEqual(r["decision"],"NO_TRADE")
if __name__=="__main__":unittest.main()
