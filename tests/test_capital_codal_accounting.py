import json
from pathlib import Path
import tempfile
import unittest
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
import accounting as a
import discovery as d
def fact(v):
    return {"value":v}
def facts(**kw):
    return {k:{"current":fact(v[0]),"comparative":fact(v[1])} for k,v in kw.items()}
def specimen(symbol,kind,mapping,values):
    trace,issuer,industry,scope=a.ISSUERS[symbol]
    alias,version,code=a.TEMPLATES[scope,kind]
    prior=a.PRIOR_BALANCE if kind=="BALANCE" else a.PRIOR_FLOW
    cols=[{"column":col,"headers":[{"value":date}],"metadata":{"periodEndToDate":[{"value":date}],"columnCode":[{"value":col}],"isVisible":[{"value":True}]}} for col,date in ((2,a.PERIOD),(3,prior))]
    rows=[];cells=[]
    for k,spec in mapping.items():
        row,rc,name=spec
        if k not in values:continue
        rc=rc if rc is not None else 888
        rows.append({"row":row,"label_code":rc,"label":name,"values":[]})
        for col,date,v in ((2,a.PERIOD,values[k][0]),(3,prior,values[k][1])):
            cells.append({"row":row,"column":col,"address":("B" if col==2 else "C")+str(row),"lexical_status":"NUMBER","decimal_source_units":str(v),"metadata":{"cellGroupName":"Body","isVisible":True,"periodEndToDate":date,"columnCode":col,"rowCode":rc}})
    if kind=="CASH_FLOW":
        row=mapping["opening_cash"][0]+1
        rows.append({"row":row,"label_code":999,"label":"اثر تغییرات نرخ ارز بر موجودی نقد","values":[]})
        for col,date in ((2,a.PERIOD),(3,prior)):
            cells.append({"row":row,"column":col,"address":("B" if col==2 else "C")+str(row),"lexical_status":"NUMBER","decimal_source_units":"5","metadata":{"cellGroupName":"Body","isVisible":True,"periodEndToDate":date,"columnCode":col,"rowCode":999}})
    return {"symbol":symbol,"tracing_no":trace,"scope":scope,"kind":kind,"sheet_id":str(code),"fiscal_end_title":"2026-09-22","sha256":"a"*64,"sheet_metadata":{"aliasName":alias,"versionNo":version,"code":code},"page_metadata":[{"id":key,"text":v} for key,v in (("ctl00_txbSymbol",symbol),("ctl00_txbCompanyName",issuer),("ctl00_lblPeriodEndToDate",a.PERIOD),("ctl00_lblPeriod","6 ماهه"))],"unit_source_text":["کلیه مبالغ درج شده به میلیون ریال می باشد"],"tables":[{"warnings":{},"columns":cols,"row_map":rows,"cells":cells}]}
class Tests(unittest.TestCase):
    def test_numeric_and_hidden(self):
        x=specimen("شپنا","INCOME",a.IND["INCOME"],{"revenue":(100,50)})
        t,prior=a.check_sheet(x,"شپنا","پالایش نفت اصفهان","CONSOLIDATED")
        f=a.amount(t,a.IND["INCOME"]["revenue"],2,a.PERIOD,"MILLION_IRR",x)
        self.assertEqual(f["value"],100)
        t["cells"][0]["metadata"]["isVisible"]=False
        with self.assertRaisesRegex(d.Stop,"VALUE_CELL_METADATA"):
            a.amount(t,a.IND["INCOME"]["revenue"],2,a.PERIOD,"MILLION_IRR",x)
        x["sheet_metadata"]["versionNo"]="99"
        with self.assertRaisesRegex(d.Stop,"TEMPLATE_UNSUPPORTED"):a.check_sheet(x,"شپنا","پالایش نفت اصفهان","CONSOLIDATED")
    def test_ratios_and_gate(self):
        f=facts(revenue=(200,100),net_profit=(40,20),gross_profit=(60,30),assets=(200,100),equity=(100,50),liabilities=(100,50),current_assets=(80,40),current_liabilities=(40,20),eps_source=(3,1),operating_cash_flow=(30,15),ppe_cash_purchase=(-10,-5))
        checks=[{"name":"balance_current","status":"PASS"}]
        ratios,missing=a.ratios(f,checks,"REFINING")
        self.assertEqual(ratios["roa_six_month_pct"],"26.6667")
        self.assertEqual(ratios["revenue_nominal_growth_pct"],"100.0000")
        self.assertEqual(ratios["current_ratio"],"2.0000")
        self.assertNotIn("cfo_less_ppe_purchase_million_irr",ratios)
        checks.append({"name":"gross_current","status":"FAIL"})
        self.assertEqual(a.ratios(f,checks,"REFINING")[0],{})
    def test_observed_bank_fx_bridge(self):
        iv={"revenue":(2224860412,1594430758),"deposit_interest_expense":(-1289783766,-749370339),
            "gross_profit":(935076646,845060419),"operating_profit":(1272272057,944478184),
            "pretax_profit":(1113041828,868832169),"tax":(-87428386,-74240906),
            "continuing_profit":(1025613442,794591263),"discontinued_profit":(0,0),
            "net_profit":(1025613442,794591263),"eps_source":(303,235),"loan_income":(1909534601,1527849628)}
        bv={"cash":(3410822103,2718638069),"assets":(58906014945,47947640334),
            "liabilities":(52423964215,42338659296),"equity":(6482050730,5608981038),
            "total_le":(58906014945,47947640334),"capital":(3382000000,3382000000),
            "customer_deposits":(27423861723,22270416289),"government_loans":(28271151298,22548357059),
            "nongovernment_loans":(16938083501,14263096880)}
        # CFO values below are synthetic test values, not observations from Codal.
        cv={"cash_from_operations_before_tax":(502674101,741153405),"operating_cash_flow":(400000000,600000000),
            "cash_change":(74396734,360148622),"opening_cash":(2718638069,1157771203),"closing_cash":(3410822103,1566779947)}
        sheets=[specimen("وبملت",kind,a.BANK[kind],v) for kind,v in (("INCOME",iv),("BALANCE",bv),("CASH_FLOW",cv))]
        table=sheets[-1]["tables"][0]
        table["row_map"][-1]["label"]="تاثیر تغییرات نرخ ارز موجودی نقد"
        table["cells"][-2]["decimal_source_units"]="617787300"
        table["cells"][-1]["decimal_source_units"]="48860122"
        r=a.analyze_issuer("وبملت",sheets,"2026-12-06T21:56:01+03:30")
        self.assertEqual(r["status"],"INTERNAL_CHECKS_PASS")
        self.assertEqual(r["facts"]["fx_cash_effect"]["current"]["value"],617787300)
        self.assertIn("operating_cash_flow_net_profit_ratio",r["ratios"])
        self.assertFalse(r["ranking_eligible"])
        table["cells"][-2]["decimal_source_units"]="617787301"
        r=a.analyze_issuer("وبملت",sheets,"2026-12-06T21:56:01+03:30")
        self.assertEqual(r["status"],"PARTIAL_OR_FAILED_CHECKS")
        self.assertNotIn("operating_cash_flow_net_profit_ratio",r["ratios"])
        table["row_map"][-1]["label"]="اثر تغییر قیمت سهام"
        r=a.analyze_issuer("وبملت",sheets,"2026-12-06T21:56:01+03:30")
        self.assertNotIn("fx_cash_effect",r["facts"])
    def test_full_accounting_and_sqlite(self):
        iv={"revenue":(200,100),"cost_of_revenue":(-140,-70),"gross_profit":(60,30),"pretax_profit":(50,25),"continuing_profit":(40,20),"discontinued_profit":(0,0),"net_profit":(40,20),"eps_source":(3,1)}
        bv={"cash":(40,20),"noncurrent_assets":(120,60),"current_assets":(80,40),"assets":(200,100),"capital":(40,30),"parent_equity":(95,45),"equity":(100,50),"noncurrent_liabilities":(60,30),"current_liabilities":(40,20),"liabilities":(100,50),"total_le":(200,100)}
        cv={"cash_from_operations_before_tax":(35,20),"operating_cash_flow":(30,15),"ppe_cash_purchase":(-10,-5),"cash_change":(15,10),"opening_cash":(20,5),"closing_cash":(40,20)}
        sheets=[specimen("شپنا",kind,a.IND[kind],v) for kind,v in (("INCOME",iv),("BALANCE",bv),("CASH_FLOW",cv))]
        r=a.analyze_issuer("شپنا",sheets,"2026-12-06T16:04:32+03:30")
        self.assertEqual(r["status"],"INTERNAL_CHECKS_PASS")
        self.assertEqual(r["ratios"]["cfo_less_ppe_purchase_million_irr"],"20")
        self.assertFalse(r["ranking_eligible"])
        with tempfile.TemporaryDirectory() as tmp:
            count=a.write_db(Path(tmp)/"test.sqlite3",{"issuers":[r]})
            self.assertEqual(count["reports"],1)
            self.assertEqual(count["facts"],2*(len(iv)+len(bv)+len(cv)+1))
        sheets[-1]["tables"][0]["row_map"][-1]["label"]="unknown"
        r=a.analyze_issuer("شپنا",sheets,"2026-12-06T16:04:32+03:30")
        self.assertEqual(r["status"],"PARTIAL_OR_FAILED_CHECKS")
        self.assertNotIn("cfo_less_ppe_purchase_million_irr",r["ratios"])
if __name__=="__main__":unittest.main()
