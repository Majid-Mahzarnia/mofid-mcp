import datetime as dt
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
from test_capital_codal_identity_refresh import setup,Fake
import identity_refresh as r
import identity_migration as migration
import worker as w
import discovery as d
class Tests(unittest.TestCase):
    def test_rehearsal_preserves_state_and_blocks_changed_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);old,u,out,c,g=setup(root)
            state=root/"state";state.mkdir(mode=0o700)
            queue,digest=w.get_queue(old)
            now=dt.datetime.now(dt.timezone.utc)
            source=state/"persistent-collection.sqlite3"
            db=w.open_db(source,queue,digest,now,scheduled=True)
            with db:
                db.execute("UPDATE queue SET status='BOUNDARY_RECHECK_PASS',attempts=1 WHERE isin='IRO1FOLD0001'")
                db.execute("INSERT INTO runs VALUES(1,'IRO1FOLD0001',?,?,'BOUNDARY_RECHECK_PASS',6,NULL)",(now.isoformat(),now.isoformat()))
                db.execute("INSERT INTO requests VALUES(1,1,1,'SCAN','COMMITTED','{}')")
                db.execute("INSERT INTO versions VALUES('IRO1FOLD0001','1','abc',?,'TITLE_SCOPE_UNVERIFIED','{}')",(now.isoformat(),))
                db.execute("INSERT INTO sightings VALUES(1,1,'IRO1FOLD0001','1','abc')")
            db.close()
            (state/"worker.lock").touch(mode=0o600)
            before=source.read_bytes()
            self.assertEqual(r.stage(old,u,out,Fake([c,g])),0)
            new=out/"candidate/market-map.json"
            dest=root/"rehearsal";dest.mkdir(mode=0o700)
            result=migration.rehearse(old,new,source,dest,dt.datetime.now(dt.timezone.utc))
            self.assertEqual(result["preserved_counts"],{"queue":2,"runs":1,"requests":1,"versions":1,"sightings":1})
            self.assertFalse(result["promotion_authorized"])
            self.assertEqual(source.read_bytes(),before)
            data=json.loads(new.read_text())
            for q in data["queue"]:
                if q["isin"]=="IRO1BMLT0001":q["catalog_id_source"]="99"
            for row in data["rows"]:
                if row["isin"]=="IRO1BMLT0001":row["candidate"]["catalog_id_source"]="99"
            new.write_text(json.dumps(data))
            dest2=root/"rejected";dest2.mkdir(mode=0o700)
            with self.assertRaisesRegex(d.Stop,"IDENTITY_DIFF_REVIEW"):
                migration.rehearse(old,new,source,dest2,dt.datetime.now(dt.timezone.utc))
            self.assertFalse(any(dest2.iterdir()))
            self.assertEqual(source.read_bytes(),before)
if __name__=="__main__":unittest.main()
