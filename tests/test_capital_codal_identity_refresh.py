import datetime as dt
import json
from pathlib import Path
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
import identity_refresh as r
import market_map as m
import discovery as d
from test_capital_codal_market_map import market,codal
class Fake:
    def __init__(self,items):self.items=items;self.count=0
    def get(self,path):
        self.count+=1
        assert path==("v1/companies","v1/IndustryGroup")[self.count-1]
        item=self.items[self.count-1]
        if isinstance(item,Exception):raise item
        return item,"a"*64,100
def inputs():
    rows=[dict(market(1,"فولاد","فولاد مبارکه اصفهان"),isin="IRO1FOLD0001"),
          dict(market(2,"وبملت","بانک ملت"),isin="IRO1BMLT0001")]
    return rows,[codal(1,"فولاد","فولاد مبارکه اصفهان"),codal(2,"وبملت","بانک ملت",57)],[{"Id":27,"Name":"فلزات"},{"Id":57,"Name":"بانک"}]
def setup(root):
    rows,companies,industries=inputs()
    mapped,q,_=m.map_rows(rows,companies,industries)
    prior=(dt.datetime.now(dt.timezone.utc)-dt.timedelta(days=1)).isoformat()
    old=root/"old.json"
    old.write_text(json.dumps(dict(schema_version="capital.codal.market-map.1",status="OFFLINE_CANDIDATE_MAP_ONLY",
        decision="NO_TRADE",ranking_eligible=False,official_isin_mapping_verified=False,
        rows=mapped,queue=q,queue_count=len(q),universe=len(mapped),market_export_at=prior,catalog_discovery_at=prior)))
    universe=root/"universe.json"
    universe.write_text(json.dumps(dict(schema_version="capital.codal.market-universe.1",generated_at=dt.datetime.now(dt.timezone.utc).isoformat(),rows=rows)))
    out=root/"out";out.mkdir(mode=0o700)
    return old,universe,out,companies,industries
class Tests(unittest.TestCase):
    def test_unchanged_queue_and_no_promotion(self):
        with tempfile.TemporaryDirectory() as tmp:
            old,u,out,c,g=setup(Path(tmp))
            before=old.read_bytes()
            fake=Fake([c,g])
            self.assertEqual(r.stage(old,u,out,fake),0)
            report=json.loads((out/"refresh-report.json").read_text())
            self.assertEqual(report["status"],"UNCHANGED_QUEUE_CANDIDATE")
            self.assertEqual(report["unchanged"],2)
            self.assertEqual(report["public_requests"],2)
            self.assertFalse(report["promotion_authorized"])
            self.assertNotEqual(report["candidate_map_sha256"],report["previous_map_sha256"])
            self.assertEqual(old.read_bytes(),before)
    def test_identity_change_and_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            old,u,out,c,g=setup(Path(tmp))
            c[1]["i"]="99"
            self.assertEqual(r.stage(old,u,out,Fake([c,g])),0)
            report=json.loads((out/"refresh-report.json").read_text())
            self.assertEqual(report["status"],"IDENTITY_DIFF_REVIEW")
            self.assertEqual(report["changed"],["IRO1BMLT0001"])
            self.assertFalse(report["promotion_authorized"])
    def test_transport_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            old,u,out,c,g=setup(Path(tmp))
            fake=Fake([d.Stop("HTTP_429")])
            self.assertEqual(r.stage(old,u,out,fake),2)
            self.assertEqual(fake.count,1)
            self.assertFalse((out/"refresh-report.json").exists())
            self.assertFalse((out/"candidate/market-map.json").exists())
if __name__=="__main__":unittest.main()
