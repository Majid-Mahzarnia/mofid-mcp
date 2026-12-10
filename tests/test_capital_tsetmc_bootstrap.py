from pathlib import Path
from unittest.mock import patch
from contextlib import contextmanager
import sys
import tempfile
import unittest
import sqlite3
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import tsetmc_bootstrap as b
@contextmanager
def no_lock(root):
    yield
class Tests(unittest.TestCase):
    def test_progress(self):
        before={"pending":598,"completed":2,"requests":6}
        self.assertTrue(b.progress(before,{"pending":597,"completed":3,"requests":9}))
        self.assertTrue(b.progress(before,{"pending":597,"completed":3,"requests":10}))
        self.assertFalse(b.progress(before,before))
        self.assertFalse(b.progress(before,{"pending":597,"completed":3,"requests":13}))
        self.assertFalse(b.progress(before,{"pending":598,"completed":3,"requests":10}))
    def test_hold_atomic_replacement_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            b.hold(root,"RUN_IN_PROGRESS")
            with self.assertRaises(FileExistsError):b.hold(root,"OTHER")
            b.finish_hold(root,"STOP")
            self.assertEqual(b.json.loads((root/b.HOLD).read_text())["reason"],"STOP")
    def test_interrupted_hold_prevents_worker(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            b.hold(root,"RUN_IN_PROGRESS")
            with patch.object(b,"enabled"),patch.object(b.w,"locked",no_lock),patch.object(b.w,"work") as work:
                self.assertEqual(b.execute(root),2);work.assert_not_called()
    def test_preflight_failure_latches(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with patch.object(b,"enabled"),patch.object(b.w,"locked",no_lock),patch.object(b.w,"work") as work:
                self.assertEqual(b.execute(root),2);work.assert_not_called()
            self.assertEqual(b.json.loads((root/b.HOLD).read_text())["reason"],"QUEUE_MISSING")
    def test_success_and_failure_latches(self):
        for rc in (0,2):
            with tempfile.TemporaryDirectory() as d:
                root=Path(d);(root/"queue.db").touch()
                before={"pending":598,"completed":2,"requests":6}
                after={"pending":597,"completed":3,"requests":9}
                with patch.object(b,"enabled"),patch.object(b.w,"locked",no_lock),patch.object(b.w,"connect",side_effect=lambda p:sqlite3.connect(":memory:")),patch.object(b.w,"gate"),patch.object(b,"counts",side_effect=[before,after]),patch.object(b.w,"work",return_value=rc):
                    self.assertEqual(b.execute(root),rc)
                self.assertEqual((root/b.HOLD).exists(),rc!=0)
    def test_complete_no_request(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"queue.db").touch()
            with patch.object(b,"enabled"),patch.object(b.w,"locked",no_lock),patch.object(b.w,"connect",side_effect=lambda p:sqlite3.connect(":memory:")),patch.object(b.w,"gate"),patch.object(b,"counts",return_value={"pending":0,"completed":600,"requests":2397}),patch.object(b.w,"work") as work:
                self.assertEqual(b.execute(root),0);work.assert_not_called()
            self.assertEqual(b.json.loads((root/b.HOLD).read_text())["reason"],"INITIAL_QUEUE_EXHAUSTED")
    def test_quarantine_is_progress_not_completion(self):
        before={"pending":596,"completed":3,"quarantined":1,"requests":11}
        self.assertTrue(b.progress(before,{"pending":595,"completed":3,"quarantined":2,"requests":13}))
        self.assertFalse(b.progress(before,{"pending":595,"completed":3,"quarantined":2,"requests":11}))
        self.assertFalse(b.progress(before,{"pending":595,"completed":5,"quarantined":0,"requests":15}))
if __name__=="__main__":unittest.main()
