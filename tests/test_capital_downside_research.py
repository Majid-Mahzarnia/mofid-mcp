from pathlib import Path
import sys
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
if __name__=="__main__":unittest.main()
