import datetime as dt
import json
from pathlib import Path
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
import statements as s
import discovery as d
NOW=dt.datetime(2026,12,10,19,tzinfo=dt.timezone.utc)
def letter(symbol="وبملت",title="اطلاعات و صورت‌های مالی میاندوره‌ای  دوره ۶ ماهه منتهی به  ۱۴۰۵/۰۶/۳۱ (حسابرسی شده)",**extra):
    return {"Symbol":symbol,"CompanyName":"بانک ملت","Title":title,"IsEstimate":False,"HasHtml":True,
      "PublishDateTime":"۱۴۰۵/۰۹/۱۵ ۲۱:۵۶:۰۱","TracingNo":1650595,"Url":"/Reports/Decision.aspx?LetterSerial=abc",**extra}
class Tests(unittest.TestCase):
    def test_strict_scope_and_dates(self):
        x=letter();c,e=s.candidate(x,"وبملت",NOW)
        self.assertIsNone(e)
        self.assertEqual(c["scope"],"STANDALONE")
        self.assertEqual(c["fiscal_end"],"2026-09-22")
        self.assertEqual(c["published_at"],"2026-12-06T21:56:01+03:30")
        self.assertEqual(s.cutoff(NOW),dt.date(2026,6,10))
        self.assertFalse(c["issuer_identity_verified"])
        self.assertIsNone(s.candidate(letter(Title=x["Title"]+" (شرکت زیرمجموعه)"),"وبملت",NOW)[0])
        self.assertIsNone(s.candidate(letter(IsEstimate=True),"وبملت",NOW)[0])
        self.assertIsNone(s.candidate(letter(PublishDateTime="۱۴۰۵/۰۹/۳۰ ۰۰:۰۰:۰۰"),"وبملت",NOW)[0])
        self.assertIsNone(s.candidate(letter(PublishDateTime="۱۴۰۵/۰۱/۰۱ ۰۰:۰۰:۰۰"),"وبملت",NOW)[0])
        self.assertIsNone(s.shamsi("۱۴۰۵/۱۲/۳۰"))
        y=letter(Title=x["Title"].replace("دوره ۶","تلفیقی دوره ۶")+"(اصلاحیه)")
        c,e=s.candidate(y,"وبملت",NOW)
        self.assertEqual(c["scope"],"CONSOLIDATED")
        self.assertTrue(c["revision_title_label"])
    def test_prefer_audited_not_merge(self):
        a=letter();b=letter(Title=a["Title"].replace("حسابرسی شده","حسابرسی نشده"),TracingNo=1650999,PublishDateTime="۱۴۰۵/۰۹/۱۶ ۰۰:۰۰:۰۰")
        c,rejected,n=s.select([b,a,a],"وبملت",NOW)
        self.assertEqual(n,2);self.assertEqual(c["tracing_no"],"1650595")
        self.assertEqual(rejected,{"DUPLICATE_TRACE":1})
    def test_redirect_policy(self):
        src="https://www.codal.ir/Reports/Decision.aspx?LetterSerial=abc%3d%3d&rt=3"
        ok="/Reports/InterimStatement.aspx?LetterSerial=abc%3D%3D"
        self.assertEqual(s.interim_target(src,ok),"https://www.codal.ir"+ok)
        for target in (
            "https://evil.example"+ok,"http://www.codal.ir"+ok,
            "https://codal.ir"+ok,"https://www.codal.ir:443"+ok,
            "/Reports/InterimStatement.aspx?LetterSerial=other",
            ok+"&LetterSerial=abc%3D%3D",ok+"&extra=1",ok+"#fragment",
            "/Reports/Decision.aspx?LetterSerial=abc%3D%3D",
            "/Reports/InterimStatement.aspx?LetterSerial=",
            None):
            with self.subTest(target=target),self.assertRaises(d.Stop):
                s.interim_target(src,target)
        client=s.Client()
        calls=[]
        def request(url):
            calls.append(url)
            return (None,ok) if len(calls)==1 else (b"<html></html>",None)
        client._request=request
        self.assertEqual(client.get(src),b"<html></html>")
        self.assertEqual(len(calls),2)
        calls.clear()
        def repeated(url):
            calls.append(url)
            return None,ok
        client._request=repeated
        with self.assertRaisesRegex(d.Stop,"ADDITIONAL_REDIRECT_BLOCKED"):client.get(src)
        self.assertEqual(len(calls),2)
    def test_html_structure(self):
        x=s.extract('<html><select><option value="1">Income</option></select><table id="outer"><tr><td>Outer<table id="inner"><tr><td>100</td></tr></table></td></tr></table><script>var datasource = {"sheets":[{"cells":[1,2]}]};</script><script>var dataSource = executeCode();</script></html>'.encode())
        self.assertEqual(x["html_cell_count"],2);self.assertEqual(len(x["html_tables"]),2)
        self.assertEqual(len(x["embedded_json"]),1)
        self.assertEqual(x["sheet_options"][0]["value"],"1")
        self.assertFalse(x["verified_statement_values"])
    def test_pilot_from_discovery(self):
        class Fake:
            count=0
            def get(self,url):
                self.count+=1
                return b'<table><tr><td>100</td></tr></table>'
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/"source";src.mkdir();out=Path(tmp)/"results";out.mkdir()
            requests=[]
            for n,symbol in enumerate(d.SAMPLES,3):
                requests.append({"endpoint":"v2/q","symbol":symbol,"local_response":f"response-{n:02d}.json"})
                (src/f"response-{n:02d}.json").write_text(json.dumps({"Letters":[letter(symbol,TracingNo=n)]}))
            (src/"codal-discovery.json").write_text(json.dumps({"schema_version":"capital.codal.discovery.1","status":"DISCOVERY_ONLY","requests":requests}))
            (src/"response-01.json").write_text("[]");(src/"response-02.json").write_text("[]")
            self.assertEqual(s.run(src,out,Fake(),NOW),0)
            r=json.loads((out/"statement-pilot.json").read_text())
            self.assertEqual(r["request_count"],4)
            self.assertFalse(r["financial_statement_values_verified"])
            self.assertEqual(r["decision"],"NO_TRADE")
            self.assertEqual(len(list(out.glob("*.html"))),4)
if __name__=="__main__":unittest.main()
