#!/usr/bin/env python3
"""Synthetic publisher and real-browser overlay acceptance, no production data."""
import datetime as dt
import importlib.util
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
DASH=ROOT/"production-src/portfolio-capital/dashboard"
spec=importlib.util.spec_from_file_location("capital_publish",DASH/"publish.py")
publisher=importlib.util.module_from_spec(spec);spec.loader.exec_module(publisher)

def fixture(now):
    symbols={}
    for n in range(1,9):
        key=f"DEMO{n:08d}"
        path="ESTABLISHED_RESEARCH" if n<=6 else "EMERGING_RESEARCH"
        symbols[key]={"isin":key,"symbol":f"نمونه {n:02d}","asset_group":"EQUITY",
            "historical_statistics":{"calendar_3_months":{"positive_percent":60,"observations":64},"all":{"maximum_drawdown_percent":-5}},
            "opportunity_intelligence":{"path":path,"identity":"PRIMARY_EQUITY_CANDIDATE","actionable":False,"current_completed_bar":True,
                "momentum":{"returns_percent":{"1":1,"5":n if n!=8 else None,"20":5},"observed_positive_volume_bars":100 if n<=6 else 7,"volume_ratio_20":1.2},
                "liquidity":{"status":"OBSERVED_SNAPSHOT_ONLY","trade_value_irr":1234567},
                "missing_observed_market_dates":0,"warnings":["FORECAST_UNKNOWN"]}}
    return {"schema_version":"capital.1","model_version":"0.3.0-research","validation_status":"RESEARCH_ONLY","decision":"NO_TRADE",
          "trade_actions_available":False,"final_ranking":[],"generated_at":now.isoformat(),
          "source_timestamp":(now.date()-dt.timedelta(days=1)).isoformat(),"symbols":symbols,
          "private_account":{"password":"NOT_FOR_PUBLICATION","portfolio":[123]},"cross_sectional_research":{"horizons":{}}}

def main():
    source=Path(sys.argv[1]).resolve();out=Path(sys.argv[2]).resolve()
    now=dt.datetime.now(dt.timezone.utc)
    d=publisher.summary(fixture(now),now)
    top=d["top"]["ESTABLISHED_RESEARCH"]["PRIMARY_EQUITY_CANDIDATE"]
    assert [r["return_5"] for r in top]==[6,5,4,3,2]
    assert len(d["rows"])==8 and d["decision"]=="NO_TRADE"
    assert len(d["top"]["EMERGING_RESEARCH"]["PRIMARY_EQUITY_CANDIDATE"])==1
    assert "NOT_FOR_PUBLICATION" not in json.dumps(d) and "private_account" not in d
    try:publisher.summary(fixture(now-dt.timedelta(hours=2)),now)
    except ValueError:pass
    else:raise AssertionError("STALE_REPORT_ACCEPTED")
    print("CAPITAL_PUBLISHER_ALLOWLIST_SORT_STALE: PASS")
    with tempfile.TemporaryDirectory(prefix="capital-demo-") as tmp:
        f=Path(tmp)/"latest.json"
        f.write_text(json.dumps(d,ensure_ascii=False));f.chmod(0o644)
        os.environ["CC_CAPITAL_TEST_SUMMARY"]=str(f)
        old=(ROOT/"docs/screenshots/capture_demo.py").read_text()
        anchor='            shot("overview-en.png",True)'
        assert old.count(anchor)==1
        addon="""            page.locator('[data-capital-top] table').first.wait_for()
            assert page.locator('[data-capital-top]').evaluate("(n)=>n===n.parentElement.firstElementChild")
            assert 'NO_TRADE' in page.locator('[data-capital-top]').inner_text()
            assert page.locator('[data-capital-top] tbody tr').first.inner_text().find('نمونه 06')>=0
            assert page.request.get(origin+'/api/capital-dashboard').json()['forecast_status']=='UNKNOWN'
            import urllib.request, urllib.error
            try:
                urllib.request.urlopen(origin+'/api/capital-dashboard')
                raise AssertionError('UNAUTHENTICATED_ACCESS')
            except urllib.error.HTTPError as ex:
                assert ex.code==401
            shot('capital-overview-en.png',True)
            for view_name in ('capital_safety','capital_established','capital_emerging','capital_liquidity','capital_validation'):
                page.locator('nav button[data-view='+view_name+']').click()
                page.locator('#content').get_by_text('NO_TRADE',exact=True).first.wait_for()
                page.wait_for_function("document.getElementById('content').getAttribute('aria-busy')==='false'")
                shot(view_name+'.png',True)
            page.locator('nav button[data-view=overview]').click()
            page.locator('[data-capital-top] table').first.wait_for()
            page.locator('.heat-cell').first.wait_for()
            page.locator('svg .candle').first.wait_for()
            print('CAPITAL_BROWSER_TOP_FIRST_AND_ALL_VIEWS: PASS')
"""
        code=old.replace(anchor,anchor+"\n"+addon)
        sys.argv=[str(ROOT/"docs/screenshots/capture_demo.py"),str(source),str(out)]
        exec(compile(code,str(ROOT/"docs/screenshots/capture_demo.py"),"exec"),{"__name__":"__main__"})
if __name__=="__main__":main()
