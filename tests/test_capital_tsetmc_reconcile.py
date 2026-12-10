from pathlib import Path
import sys
import unittest
import datetime as dt
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import tsetmc_reconcile as r
def row(day,close=100,last=105,status="TRADED"):
    return {"date":day,"priceFirst":99,"priceMax":110,"priceMin":90,"pClosing":close,"pDrCotVal":last,
        "priceYesterday":98,"qTotTran5J":1000,"qTotCap":100000,"status":status}
class Tests(unittest.TestCase):
    def test_close_last_not_interchanged(self):
        day="2026-07-24";rows={day:row(day)}
        items=r.compare(rows,{day:(99,110,90,105,1000)},{})
        s=r.summarize(items)
        self.assertEqual(s["close_exact_matches_closing"],0)
        self.assertEqual(s["close_exact_matches_last"],1)
        self.assertEqual(s["common_snapshot_days"],0)
    def test_no_trade_and_missing_not_zero(self):
        rows={"2026-07-24":row("2026-07-24"),"2026-07-25":row("2026-07-25",status="NO_TRADES")}
        s=r.summarize(r.compare(rows,{},{}))
        self.assertEqual(s["tsetmc_traded_days"],1)
        self.assertEqual(s["common_adjusted_days"],0)
        self.assertIsNone(s["adjusted_close_to_tsetmc_closing_ratio"])
    def test_event_partition(self):
        dates=("2026-07-24","2026-07-25","2026-07-26")
        rows={k:row(k) for k in dates}
        items=r.compare(rows,{k:(99,110,90,100,1000) for k in dates},{})
        e=r.event_review({"date":dates[1],"pClosing":98,"pClosingNotAdjusted":100},items,rows)
        self.assertEqual([e[k]["tsetmc_traded_days"] for k in ("before","event_day","after")],[1,1,1])
        self.assertFalse(e["event_semantics_verified"])
        self.assertEqual(e["near_event"][2]["previous_traded_close"],100)
    def test_snapshot_matches_separate(self):
        day="2026-07-24"
        s=r.summarize(r.compare({day:row(day)},{},{day:(dt.datetime.now(dt.timezone.utc),100,105,100000)}))
        self.assertEqual(s["snapshot_closing_exact_matches"],1)
        self.assertEqual(s["snapshot_last_exact_matches"],1)
        self.assertEqual(s["snapshot_trade_value_exact_matches"],1)
    def test_event_kind_numeric_and_string(self):
        for v in (2,2.0,"2"):
            d=r.event_kind(v)
            self.assertEqual(d["corporate_type_code"],"2")
            self.assertEqual(d["corporate_type_status"],"UNINTERPRETED_CODE")
        self.assertEqual(r.event_kind(2.0)["corporate_type_source_type"],"float")
    def test_unknown_event_kind_not_coerced(self):
        for v in (None,True,2.5,float("nan"),float("inf"),10**20,{},[], "unexpected value"):
            d=r.event_kind(v)
            self.assertIsNone(d["corporate_type_code"])
            self.assertEqual(d["corporate_type_status"],"UNKNOWN_CODE_REVIEW")
if __name__=="__main__":unittest.main()
