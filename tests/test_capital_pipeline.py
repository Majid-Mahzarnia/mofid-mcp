from pathlib import Path
import sys
import os
import datetime as dt
import tempfile
import sqlite3
from contextlib import closing
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import pipeline_common as p
import pipeline_market as m
class Tests(unittest.TestCase):
    def test_backup_not_source_write(self):
        with tempfile.TemporaryDirectory() as t:
            src=Path(t)/"a.db";dst=Path(t)/"b.db"
            with closing(sqlite3.connect(src)) as c,c:
                c.execute("CREATE TABLE t(v)");c.execute("INSERT INTO t VALUES(1)")
            before=src.read_bytes();m.snapshot(src,dst)
            self.assertEqual(src.read_bytes(),before)
            with closing(sqlite3.connect(dst)) as c:self.assertEqual(c.execute("SELECT v FROM t").fetchone(),(1,))
    def test_manifest_digest_and_age(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);g=root/"cycle-12345678";g.mkdir(mode=0o700)
            now=dt.datetime.now(dt.timezone.utc);uid=os.geteuid()
            manifest={"generation":g.name,"generated_at":now.isoformat(),"hashes":{k:p.atomic(g/(k+".json"),{"generated_at":now.isoformat()}) for k in p.NAMES}}
            p.atomic(g/"manifest.json",manifest);p.atomic(root/"current.json",manifest)
            self.assertEqual(len(p.generation(root,uid,now)[0]),6)
            with self.assertRaisesRegex(ValueError,"GENERATION_STALE"):p.generation(root,uid,now+dt.timedelta(hours=1))
            p.atomic(g/"entry.json",{"other":1})
            with self.assertRaisesRegex(ValueError,"GENERATION_DIGEST"):p.generation(root,uid,now)
    def test_public_allowlist_mode(self):
        with tempfile.TemporaryDirectory() as t:
            f=Path(t)/"out.json";p.atomic(f,{"status":"UNAVAILABLE"},0o644)
            self.assertEqual(f.stat().st_mode&0o777,0o644)
    def test_lock_excludes_overlap(self):
        with tempfile.TemporaryDirectory() as t:
            with p.lock(Path(t),os.geteuid(),True):
                with self.assertRaises(BlockingIOError):
                    with p.lock(Path(t),os.geteuid(),False):pass
if __name__=="__main__":unittest.main()
