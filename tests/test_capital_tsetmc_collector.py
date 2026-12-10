from pathlib import Path
import sys
import unittest
import sqlite3
import datetime as dt
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import tsetmc_collector as p
TODAY=dt.date(2026,12,11)
CODE="46348559193224090"
def row(**kw):
    d=dict(insCode=CODE,dEven=20261209,priceFirst=100,priceMax=110,priceMin=90,pClosing=105,pDrCotVal=108,priceYesterday=99,qTotTran5J=1000,zTotTran=5,qTotCap=105000)
    d.update(kw);return d
class Tests(unittest.TestCase):
    def test_generic_history(self):
        rows,traded,n=p.history({"closingPriceDaily":[row(),row(dEven=20261208,zTotTran=0,qTotTran5J=0)]},CODE,TODAY)
        self.assertEqual((len(rows),len(traded),n),(2,1,2))
        self.assertEqual(traded["2026-12-09"][5:7],(105,108))
    def test_invalid_identity_and_duplicates(self):
        for x in (row(insCode="1"),row(dEven=20261212),row(qTotTran5J=0),row(priceMin=120)):
            with self.assertRaises(ValueError):p.row_record(x,CODE,TODAY)
        with self.assertRaises(ValueError):p.history({"closingPriceDaily":[row(),row()]},CODE,TODAY)
    def test_session_today_excluded(self):
        with self.assertRaisesRegex(ValueError,"NO_COMPLETED_TRADES"):p.history({"closingPriceDaily":[row(dEven=20261211)]},CODE,TODAY)
    def test_adjustment_scope(self):
        a=p.adjust({"priceAdjust":[{"insCode":CODE,"dEven":20261201,"corporateTypeCode":None}]},CODE,TODAY)
        self.assertFalse(a["corporate_action_completeness_verified"])
        with self.assertRaises(ValueError):p.adjust({"priceAdjust":[{"insCode":"1","dEven":20261201}]},CODE,TODAY)
    def test_endpoint_scope(self):
        self.assertEqual(p.endpoint(CODE,"single","2026-12-09"),"ClosingPrice/GetClosingPriceDaily/"+CODE+"/20261209")
        for code,purpose,day in (("x/1","daily",None),(CODE,"other",None),(CODE,"single","20261209")):
            with self.assertRaises(ValueError):p.endpoint(code,purpose,day)
    def test_interrupted_blocks(self):
        with sqlite3.connect(":memory:") as db:
            db.executescript(p.SCHEMA)
            db.execute("INSERT INTO queue VALUES ('x','s','1','candidate','RUNNING',NULL,NULL,NULL)")
            db.execute("INSERT INTO requests(isin,purpose,endpoint,started_at,status) VALUES ('x','daily','e','t','IN_FLIGHT')")
            self.assertEqual(p.interrupted(db),1)
            self.assertEqual(db.execute("SELECT status FROM queue").fetchone()[0],"BLOCKED_INTERRUPTED")
            self.assertEqual(db.execute("SELECT status FROM requests").fetchone()[0],"BLOCKED_INTERRUPTED")
            with self.assertRaises(sqlite3.IntegrityError):db.execute("INSERT INTO requests(isin,purpose,endpoint,started_at,status) VALUES ('x','daily','e','t','IN_FLIGHT')")
    def test_candidate_schema_separate(self):
        with sqlite3.connect(":memory:") as db:
            db.executescript(p.SCHEMA)
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='daily_candles'").fetchone())
            vals=row();v=p.row_record(vals,CODE,TODAY)
            db.execute("INSERT INTO queue VALUES ('x','s','1','candidate','RUNNING',NULL,NULL,NULL)")
            db.execute("INSERT INTO daily_candidates VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",("x",*v,"hash"))
            self.assertEqual(db.execute("SELECT closing_price,last_price FROM daily_candidates").fetchone(),(105,108))
    def test_geometry_does_not_mask_identity_or_duplicate(self):
        bad=row(priceFirst=0)
        with self.assertRaises(p.GeometryReview) as cm:
            p.history({"closingPriceDaily":[bad,row(dEven=20261208)]},CODE,TODAY)
        self.assertEqual(cm.exception.dates,("2026-12-09",))
        with self.assertRaisesRegex(ValueError,"DAILY_IDENTITY"):
            p.history({"closingPriceDaily":[bad,row(insCode="1")]},CODE,TODAY)
        with self.assertRaisesRegex(ValueError,"DUPLICATE_DATE"):
            p.history({"closingPriceDaily":[bad,row()]},CODE,TODAY)
    def test_quarantine_keeps_captured_evidence_without_candidates(self):
        with sqlite3.connect(":memory:") as db:
            db.executescript(p.SCHEMA)
            db.execute("INSERT INTO queue VALUES ('x','s','1','candidate','RUNNING',NULL,NULL,NULL)")
            pin="a"*64
            db.execute("INSERT INTO requests(isin,purpose,endpoint,started_at,status,sha256) VALUES ('x','daily','e','t','CAPTURED',?)",(pin,))
            p.quarantine_geometry(db,"x",pin,["2026-12-09"])
            status,summary=db.execute("SELECT status,summary_json FROM queue").fetchone()
            self.assertEqual(status,"QUARANTINED_GEOMETRY")
            self.assertFalse(p.json.loads(summary)["ranking_eligible"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM daily_candidates").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT status FROM requests").fetchone()[0],"CAPTURED")
if __name__=="__main__":unittest.main()
