from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
import template_batch as b
import multisheet as m
import discovery as d
class Fake:
    count=0
    def get(self,url,sheet):
        self.count+=1
        raise d.Stop("HTTP_429")
def candidates():
    return [({"isin":i,"tracing_no":t,"scope":sc,"fiscal_end":end,"period_months":6,
        "audit_title_label":"AUDITED","decision_url":"https://www.codal.ir/Reports/Decision.aspx?LetterSerial=abc",
        "symbol":"TEST","sheets":[{"sheet_id":j,"kind":k,"menu_label":l} for j,k,l in m.SHEETS[sc]]},"TEST")
        for i,t,sc,end in b.TARGETS]
class Tests(unittest.TestCase):
    def test_no_retry_on_transport_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            client=Fake()
            self.assertEqual(b.collect(candidates(),Path(tmp),client),2)
            self.assertEqual(client.count,1)
    def test_wrong_scope_rejected_before_io(self):
        with tempfile.TemporaryDirectory() as tmp:
            client=Fake();selected=candidates();selected[0][0]["scope"]="CONSOLIDATED"
            with self.assertRaisesRegex(d.Stop,"PINNED_TARGETS"):b.collect(selected,Path(tmp),client)
            self.assertEqual(client.count,0)
    def test_replay_rejects_missing_hash_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);(p/"financial-evidence.json").write_text("{}")
            with self.assertRaisesRegex(d.Stop,"REPLAY_SOURCE"):b.replay(p,p)
if __name__=="__main__":unittest.main()
