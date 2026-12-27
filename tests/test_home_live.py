"""Independent checks against NYC Open Data. Run with LIVE=1."""
import os
from datetime import date
import unittest
import requests

from nyc311.data import api
from nyc311.analytics import analysis311 as a
from nyc311.ui.explore_charts import trend_plan

START, END = date(2026,6,1), date(2026,11,30)
AREAS = ("Brooklyn","Queens")
NAME = "Noise - Residential"


@unittest.skipUnless(os.getenv("LIVE"), "Set LIVE=1 to check the official API")
class HomeLive(unittest.TestCase):
    def test_residential(self):
        ask = a.plan("Compare Noise - Residential in Brooklyn and Queens over the past 6 months",
                     date(2026,12,23), None)
        explore = trend_plan(START,END,AREAS,NAME,"Monthly")
        self.assertEqual(explore, ask)
        result = a.compute(explore)
        self.assertEqual(result,a.compute(ask))
        for area in AREAS:
            where = (f"borough='{area.upper()}' and complaint_type='Noise - Residential' "
                     "and created_date between '2026-06-01' and '2026-11-30T23:59:59.999'")
            def query(**params):
                r = requests.get(api.URL,params={"$where":where,**params},timeout=90)
                r.raise_for_status()
                return r.json()
            monthly = query(**{"$select":"date_extract_m(created_date) as m,count(unique_key) as n",
                               "$group":"date_extract_m(created_date)"})
            independent = {f"2026-{int(r['m']):02d}":int(r['n']) for r in monthly}
            total = int(query(**{"$select":"count(unique_key) as n"})[0]["n"])
            self.assertEqual(result[area],independent)
            self.assertEqual(sum(result[area].values()),total)
            print(area,total,result[area],flush=True)

    def test_heat(self):
        matrix = a.heat_matrix(api.borough_categories(START,END))
        city = api.category_counts(START,END)
        self.assertEqual(list(matrix),list(city)[:10])
        for area in api.BOROUGHS:
            counts = api.category_counts(START,END,area)
            total = sum(counts.values())
            for name,row in matrix.items():
                count = counts.get(name,0)
                self.assertEqual(row[area][0],count)
                self.assertAlmostEqual(row[area][1],count/total)
            print(area,total,matrix[NAME][area],flush=True)

    def test_daily_week(self):
        start,end=date(2026,12,14),date(2026,12,20)
        result=a.compute(trend_plan(start,end,[None],"All categories","Daily"))["Citywide"]
        r=requests.get(api.URL,params={"$select":"date_extract_d(created_date) as day,count(unique_key) as n",
            "$group":"date_extract_d(created_date)",
            "$where":"created_date BETWEEN '2026-12-14' AND '2026-12-20T23:59:59.999'"},timeout=90)
        r.raise_for_status()
        self.assertEqual(result,{f"2026-12-{int(row['day'])}":int(row["n"]) for row in r.json()})
        self.assertEqual(len(result),7)
        print(result,sum(result.values()))
