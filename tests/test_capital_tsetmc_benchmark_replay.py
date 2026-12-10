from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import tsetmc_benchmark_replay as p
class Tests(unittest.TestCase):
    def setUp(self):
        self.v={"2026-12-06":100,"2026-12-07":110,"2026-12-08":120,"2026-12-09":130}
    def test_anchors(self):
        x=p.proxy(self.v,"2026-12-06","2026-12-07","2026-12-09",3)
        self.assertAlmostEqual(x["signal_close"],30)
        self.assertAlmostEqual(x["entry_close"],100*(130/110-1))
    def test_missing(self):
        self.assertEqual(p.proxy(self.v,"2026-12-05","2026-12-07","2026-12-09",3)["status"],"MISSING_BENCHMARK_DATE")
    def test_mismatch(self):
        self.assertIsNone(p.proxy(self.v,"2026-12-06","2026-12-08","2026-12-09",3)["signal_close"])
    def test_unresolved(self):
        rows=[{"strategy":{"BASE_COST":10},"benchmarks":{"TEDPIX":{"r":5}}},{"strategy":{"BASE_COST":None},"benchmarks":{"TEDPIX":{"r":3}}}]
        x=p.summarize(rows,"TEDPIX","BASE_COST","r")
        self.assertEqual(x["matched_resolved_blocks"],1)
        self.assertEqual(x["mean_excess_on_matched_percentage_points"],5)
        self.assertIsNone(x["paired_compound_excess_percentage_points"])
    def test_complete(self):
        self.assertEqual(p.compound([10,10]),21)
        self.assertIsNone(p.compound([]))
    def test_invalid(self):
        with self.assertRaises(ValueError):p.compound([-101])
if __name__=="__main__":unittest.main()
