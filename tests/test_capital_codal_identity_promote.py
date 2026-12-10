import datetime as dt
import hashlib
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
from test_capital_codal_identity_refresh import setup,Fake
import identity_refresh as r
import identity_promote as p
import worker as w
class Tests(unittest.TestCase):
    def test_promotion_and_rollback(self):
        for fail in (False,True):
            with self.subTest(fail=fail),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);old,u,out,c,g=setup(root);old.chmod(0o640)
                state=root/"state";state.mkdir(mode=0o700)
                q,h=w.get_queue(old);source=state/"persistent-collection.sqlite3"
                db=w.open_db(source,q,h,dt.datetime.now(dt.timezone.utc),scheduled=True);db.close()
                (state/"worker.lock").touch(mode=0o600)
                raw=source.read_bytes();prior=old.read_bytes()
                self.assertEqual(r.stage(old,u,out,Fake([c,g])),0)
                candidate=out/"candidate/market-map.json"
                new_hash=hashlib.sha256(candidate.read_bytes()).hexdigest()
                backup=root/"backup";backup.mkdir(mode=0o700)
                def replace(path,*args):
                    if fail and path==source:raise OSError("injected replacement failure")
                    p.atomic(path,*args)
                args=(old,candidate,source,backup,h,new_hash,os.geteuid(),os.getegid(),dt.datetime.now(dt.timezone.utc))
                if fail:
                    with self.assertRaises(OSError):p.promote(*args,replace=replace)
                    self.assertEqual(source.read_bytes(),raw);self.assertEqual(old.read_bytes(),prior)
                else:
                    self.assertEqual(p.promote(*args)["queue"],2)
                    self.assertEqual(old.read_bytes(),candidate.read_bytes())
                    with sqlite3.connect(source) as db:self.assertEqual(dict(db.execute("SELECT key,value FROM meta"))["map_sha256"],new_hash)
                self.assertEqual((backup/"old.sqlite3").read_bytes(),raw)
if __name__=="__main__":unittest.main()
