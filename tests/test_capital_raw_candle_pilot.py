from pathlib import Path
import sys
import datetime as dt
import json
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import raw_candle_pilot as p
NOW=dt.datetime(2026,12,10,12,tzinfo=dt.timezone.utc)
T=int(dt.datetime(2026,12,9,9,tzinfo=dt.timezone.utc).timestamp())
class Tests(unittest.TestCase):
    def fixture(self):
        return {"s":"ok","t":[T],"o":[100],"h":[110],"l":[90],"c":[105],"v":[20],"token":"secret"}
    def test_strips_unrelated_values(self):
        clean,rows=p.decode(json.dumps(self.fixture()).encode(),NOW)
        self.assertNotIn("token",clean);self.assertEqual(rows["2026-12-09"],(100,110,90,105,20))
    def test_invalid_prices_and_timestamp(self):
        for k,v in (("l",[120]),("t",[T+86400*2]),("o",[True]),("v",[-1]),("c",[None])):
            x=self.fixture();x[k]=v
            with self.assertRaises(ValueError):p.decode(json.dumps(x).encode(),NOW)
    def test_duplicate_day_rejected(self):
        x=self.fixture()
        for k in p.KEYS:x[k]=x[k]*2
        x["t"][1]+=60
        with self.assertRaisesRegex(ValueError,"DUPLICATE_DAILY_DATE"):p.decode(json.dumps(x).encode(),NOW)
    def test_same_provider_never_independent(self):
        a={"2026-12-09":(100,110,90,105,20)}
        b={"2026-12-09":(200,220,180,210,20)}
        c=p.comparison(a,b,("2026-12-09",210))
        self.assertEqual(c["different_ohlc_dates"],1)
        self.assertTrue(c["broker_closing_price_comparison"]["raw_requested_equal"])
        self.assertFalse(c["broker_closing_price_comparison"]["independent_source"])
if __name__=="__main__":unittest.main()
