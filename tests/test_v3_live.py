"""Independent API checks: no production filters, category list or monthly functions used for baselines."""
from datetime import date, datetime
import os
import unittest

import requests

from nyc311.data import api
from nyc311.analytics import analysis311 as a


def independent(where, select, group=None):
    params = {"$select":select, "$where":where, "$limit":50000}
    if group:
        params["$group"] = group
    r = requests.get(api.URL, params=params, timeout=90)
    r.raise_for_status()
    return r.json()


@unittest.skipUnless(os.getenv("LIVE"), "Set LIVE=1 for NYC Open Data")
class Live(unittest.TestCase):
    def test_both_languages(self):
        plans = [a.plan(text, date(2026,12,23), None) for text in a.EXAMPLES[:2]]
        self.assertEqual(*plans)
        result = a.compute(plans[0])
        baseline = {}
        for area in ("Brooklyn","Queens"):
            w = ("created_date between '2026-06-01T00:00:00' and '2026-11-30T23:59:59.999' "
                 f"and borough='{area.upper()}' and upper(complaint_type) like '%NOISE%'")
            total = int(independent(w, "count(unique_key) as n")[0]["n"])
            rows = independent(w, "date_extract_m(created_date) as m,count(unique_key) as n",
                               "date_extract_m(created_date)")
            months = {f"2026-{int(r['m']):02d}":int(r["n"]) for r in rows}
            self.assertEqual(months,result[area])
            self.assertEqual(total, sum(result[area].values()))
            baseline[area] = total
            print(area, total, result[area],flush=True)
        self.assertEqual(abs(baseline["Brooklyn"]-baseline["Queens"]),
                         abs(sum(result["Brooklyn"].values())-sum(result["Queens"].values())))
        print("Gap", abs(baseline["Brooklyn"]-baseline["Queens"]))

    def test_dates_and_duration(self):
        plan = a.plan(a.EXAMPLES[2], date(2026,12,23), None)
        result = a.compute(plan)
        for m, n in zip([10,11], result.values()):
            w = ("borough='BROOKLYN' AND complaint_type='Noise - Residential' "
                 f"AND created_date >= '2026-{m}-01' AND created_date < '2026-{m+1}-01'")
            total = int(independent(w,"count(*) as n")[0]["n"])
            self.assertEqual(total,sum(n.values()))
            print(m, total,flush=True)
        w = ("borough='BROOKLYN' AND complaint_type='Noise - Residential' "
             "AND created_date >= '2026-10-31' AND created_date < '2026-11-01'")
        rows = independent(w,"created_date,closed_date")
        self.assertLess(len(rows),50000)
        times = [(datetime.fromisoformat(r["closed_date"])-datetime.fromisoformat(r["created_date"])).total_seconds()
                 for r in rows if r.get("closed_date") and r["closed_date"]>=r["created_date"]]
        n,hours = api.close_stats(date(2026,10,31),date(2026,10,31),"Brooklyn",plan.names)
        self.assertEqual(n,len(times))
        self.assertAlmostEqual(hours,sum(times)/n/3600)
        print("Time to close", n,hours,flush=True)
