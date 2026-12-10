from pathlib import Path
import sys
import sqlite3
from contextlib import closing
import tempfile
import datetime as dt
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import downside_research as d
class Tests(unittest.TestCase):
    def test_terminal_profit_does_not_hide_path_loss(self):
        rows={"0":("0",100,100,100,100,1),"1":("1",100,115,95,115,1)}
        x,reason=d.observe(rows,"0",["1"],(0,0,0))
        self.assertIsNone(reason)
        self.assertTrue(x["terminal_above_10"])
        self.assertTrue(x["path_loss_gt_1"])
        self.assertFalse(x["target_without_observed_path_loss_gt_1"])
    def test_missing_path_kept_in_denominator(self):
        rows={"0":("0",100,100,100,100,1),"1":("1",100,115,100,115,1)}
        g=d.summary(rows,[("0",["1"]),("0",["2"])],(0,0,0))
        self.assertEqual((g["scheduled"],g["resolved"],g["unresolved"]),(2,1,1))
        self.assertEqual(g["events"]["terminal_above_10"]["bounds_percent"],[50,100])
        self.assertIsNone(g["events"]["terminal_above_10"]["frequency_percent"])
        self.assertIsNone(g["es95_loss_percent"])
    def test_disjoint_grids_and_envelope(self):
        cal=list(map(str,range(120)))
        for phase in d.phases(22):
            blocks=d.schedules(cal,22,phase)
            seen=set()
            for signal,path in blocks:
                self.assertFalse(seen.intersection([signal]+path))
                seen.update([signal]+path)
        grids=[{"events":{"terminal_above_10":{"bounds_percent":[0,25]}}},
               {"events":{"terminal_above_10":{"bounds_percent":[25,75]}}}]
        self.assertEqual(d.phase_envelope(grids,"terminal_above_10"),[0,75])
    def test_zero_volume_unresolved(self):
        rows={"0":("0",100,100,100,100,1),"1":("1",100,115,95,115,0)}
        x,reason=d.observe(rows,"0",["1"],(0,0,0))
        self.assertIsNone(x)
        self.assertEqual(reason,"PATH_MISSING_OR_ZERO_VOLUME")
    def market_fixture(self,path,stamps):
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("CREATE TABLE market_universe(isin TEXT,symbol TEXT,asset_group TEXT); CREATE TABLE daily_candles(isin TEXT,candle_time,open REAL,high REAL,low REAL,close REAL,volume REAL,adjusted INTEGER);")
            db.execute("INSERT INTO market_universe VALUES('IRO1FOLD0001','TEST','EQUITY')")
            db.executemany("INSERT INTO daily_candles VALUES('IRO1FOLD0001',?,100,115,95,110,1,1)",[(x,) for x in stamps])
    def test_numeric_and_iso_dates_in_real_sqlite(self):
        now=dt.datetime(2026,12,10,20,tzinfo=dt.timezone.utc)
        days=[dt.datetime(2026,11,1,tzinfo=dt.timezone.utc)+dt.timedelta(days=i) for i in range(35)]
        formats=(lambda x:int(x.timestamp()),lambda x:int(x.timestamp()*1000),lambda x:x.isoformat(),lambda x:x.strftime("%Y%m%d"))
        for fmt in formats:
            with self.subTest(fmt=fmt),tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/"market.db"
                self.market_fixture(path,[fmt(x) for x in days]+[fmt(dt.datetime(2026,1,1,tzinfo=dt.timezone.utc))])
                r=d.run(path,now)
                self.assertEqual(r["source_candles"],36)
                self.assertEqual(r["scope"]["calendar_dates"],35)
                self.assertEqual(r["date_scope_counts"]["BEFORE_CUTOFF"],1)
                self.assertEqual(r["horizon_evidence"]["5"]["symbols_with_any_resolved_grid"],1)
    def test_empty_or_old_market_is_not_pass(self):
        for stamps,reason in (([],"NO_SOURCE_CANDLES"),([1767225600],"NO_IN_WINDOW_CANDLES")):
            with self.subTest(stamps=stamps),tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/"market.db";self.market_fixture(path,stamps)
                with self.assertRaisesRegex(ValueError,reason):
                    d.run(path,dt.datetime(2026,12,10,20,tzinfo=dt.timezone.utc))
    def test_cost_floor_cannot_be_confused_with_realized_loss(self):
        for cost in d.e.COSTS.values():
            self.assertLess(d.e.net_return(100,100,cost),-1)
    def test_raw_and_net_loss_are_distinct(self):
        rows={"0":("0",105,105,105,105,1),"1":("1",100,120,100,120,1)}
        x,reason=d.observe(rows,"0",["1"],d.e.COSTS["BASE_COST"])
        self.assertIsNone(reason)
        self.assertTrue(x["terminal_above_10"])
        self.assertTrue(x["path_loss_gt_1"])
        self.assertFalse(x["raw_path_loss_gt_1"])
        self.assertTrue(x["entry_gap_loss_gt_1"])
        self.assertFalse(x["holding_gap_loss_gt_1"])
        self.assertTrue(x["net_target_with_raw_path_loss_at_most_1"])
        self.assertFalse(x["target_without_observed_path_loss_gt_1"])
    def test_cost_geometry_inverts_net_return(self):
        for cost in d.e.COSTS.values():
            g=d.cost_geometry(cost)
            self.assertFalse(g["immediate_net_loss_limit_1_feasible"])
            self.assertFalse(g["verified_actual_fees"])
            for key,expected in (("price_change_for_break_even_percent",0),("price_change_for_net_loss_1_percent",-1),("price_change_for_net_profit_10_percent",10)):
                self.assertAlmostEqual(d.e.net_return(100,100+g[key],cost),expected,places=5)
        self.assertTrue(d.cost_geometry((0,0,0))["immediate_net_loss_limit_1_feasible"])
    def test_holding_gap_separate_from_pre_entry(self):
        rows={"0":("0",100,100,100,100,1),"1":("1",100,110,100,110,1),"2":("2",100,105,98,105,1)}
        x,_=d.observe(rows,"0",["1","2"],(0,0,0))
        self.assertFalse(x["entry_gap_loss_gt_1"])
        self.assertTrue(x["holding_gap_loss_gt_1"])
        self.assertAlmostEqual(x["holding_gap"],100*(100/110-1))
if __name__=="__main__":unittest.main()
