from pathlib import Path
import sys
import datetime as dt
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import tsetmc_daily_pilot as p
TODAY=dt.date(2026,12,11)
class Tests(unittest.TestCase):
    def row(self):
        return {"insCode":p.CODE,"dEven":20261209,"priceFirst":100,"priceMax":110,"priceMin":90,"pClosing":105,"pDrCotVal":108,"priceYesterday":99,"qTotTran5J":1000,"zTotTran":5,"qTotCap":105000}
    def test_identity(self):
        r={"insCode":p.CODE,"instrumentID":p.ISIN,"cIsin":p.COMPANY_ISIN,"lVal18AFC":"فملي","flow":1,"yVal":"300"}
        self.assertTrue(p.identity({"instrumentInfo":r})["identity_contract_match"])
        r["instrumentID"]=p.COMPANY_ISIN
        with self.assertRaises(ValueError):p.identity({"instrumentInfo":r})
    def test_last_not_closing(self):
        r=self.row();r["pClosing"]=80
        v=p.record(r,TODAY)
        self.assertEqual(v["status"],"TRADED_CLOSING_OUTSIDE_RANGE")
        self.assertEqual(v["pDrCotVal"],108)
    def test_invalid_prices_and_dates(self):
        for k,v in (("priceMin",120),("dEven",20261212),("insCode","wrong"),("qTotTran5J",True),("pDrCotVal",0),("zTotTran",0)):
            r=self.row();r[k]=v
            with self.assertRaises(ValueError):p.record(r,TODAY)
    def test_duplicate_date(self):
        with self.assertRaisesRegex(ValueError,"DUPLICATE_DATE"):p.history({"closingPriceDaily":[self.row(),self.row()]},TODAY)
    def test_zero_trade_not_candle(self):
        r=self.row();r["zTotTran"]=r["qTotTran5J"]=0
        self.assertEqual(p.record(r,TODAY)["status"],"NO_TRADES")
    def test_adjustment_scope(self):
        self.assertFalse(p.adjustment({"priceAdjust":[{"insCode":p.CODE,"dEven":20261209}]},TODAY)["corporate_action_completeness_verified"])
        with self.assertRaises(ValueError):p.adjustment({"priceAdjust":[{"insCode":"wrong","dEven":20261209}]},TODAY)
    def test_endpoint_scope(self):
        c=p.Client(Path("/tmp"))
        with self.assertRaisesRegex(ValueError,"ENDPOINT_SCOPE"):c.get("instrument","https://example.com")
        self.assertEqual(c.requests,[])
if __name__=="__main__":unittest.main()
