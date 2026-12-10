from pathlib import Path
import sys
import datetime as dt
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import profit_protection as p
NOW=dt.datetime(2026,12,10,21,tzinfo=dt.timezone.utc)
def row():
    return {"symbol":"TEST","quantity":100,"market_price":120,"market_value":12000,
        "break_even_price":100,"net_sale_value":11800,"unrealized_profit":1800}
def reports():
    def r(schema,scope):
        return {"schema_version":schema,"decision":"NO_TRADE","ranking_eligible":False,"generated_at":NOW.isoformat(),"scope":scope}
    return (r("capital.downside-research.1",{"last_calendar_date":"2026-12-09"}),
        r("capital.market-context.1",{"asof":"2026-12-09"}),r("capital.entry-geometry.1",{"asof":"2026-12-09"}))
class Tests(unittest.TestCase):
    def test_existing_holding_no_new_buy_fee(self):
        cost=(.1,.01,.002)
        x=p.holding(row(),{"TEST":cost})
        s=x["cost_scenarios"]["TEST"]
        self.assertEqual(s["current_hypothetical_sale_proceeds_irr"],round(12000*.99*.998,2))
        self.assertEqual(s["reported_profit_implied_cost_irr"],10000)
        self.assertTrue(s["acquisition_fee_not_charged_again"])
        self.assertIsNone(x["profit_protection_price"])
    def test_replacement_hurdle(self):
        c=(.005,.01,.002);g=p.cost_hurdle(c)
        ratio=g["replacement_gross_return_multiplier_to_match_hold"]
        self.assertAlmostEqual(ratio,(1.005*1.002)/(.99*.998))
        self.assertGreater(g["extra_return_required_if_hold_flat_percent"],0)
        self.assertEqual(p.cost_hurdle((0,0,0))["extra_return_required_if_hold_flat_percent"],0)
    def test_invalid_cached_market_value(self):
        r=row();r["market_value"]=100
        self.assertEqual(p.holding(r,p.e.COSTS)["reason"],"MARKET_VALUE_RECONCILIATION_REVIEW")
    def test_stale_report_no_holdings(self):
        r={"provider":"MOFID","currency":"IRR","mode":"LOCAL_REPORT","generated_at":(NOW-dt.timedelta(hours=2)).isoformat(),"portfolio":[row()]}
        x=p.run(r,*reports(),NOW)
        self.assertEqual(x["portfolio_review_status"],"STALE_PORTFOLIO")
        self.assertEqual(x["holdings"],[])
        self.assertIsNone(x["holding_count"])
    def test_fresh_no_replacement_or_orders(self):
        r={"provider":"MOFID","currency":"IRR","mode":"LOCAL_REPORT","generated_at":NOW.isoformat(),"portfolio":[row()]}
        x=p.run(r,*reports(),NOW)
        self.assertEqual(x["holding_count"],1)
        self.assertEqual(x["replacement_candidates"],[])
        self.assertEqual(x["orders"],[])
        self.assertFalse(x["ranking_eligible"])
    def test_duplicate_symbol_fails(self):
        r={"provider":"MOFID","currency":"IRR","mode":"LOCAL_REPORT","generated_at":NOW.isoformat(),"portfolio":[row(),row()]}
        with self.assertRaisesRegex(ValueError,"PORTFOLIO_SYMBOL_AMBIGUITY"):p.run(r,*reports(),NOW)
if __name__=="__main__":unittest.main()
