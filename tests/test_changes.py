"""Monthly drivers: isolated fixtures, Streamlit interaction and optional API audit."""
from collections import Counter
from datetime import date, datetime
import os
import unittest
from unittest.mock import patch

import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

from nyc311.analytics import analysis311 as a
from nyc311.data import api
from nyc311.analytics import changes as c

TODAY=date(2026,12,23)
ASK="比较 Brooklyn 10 月和 11 月的住宅噪音请求"
WHY="为什么 Brooklyn 11 月的住宅噪音请求增加了？"
PLAN=c.parse(ASK,TODAY,None)


@unittest.skipUnless(os.getenv("LIVE"),"Requires official NYC API")
class Live(unittest.TestCase):
    def test_independent(self):
        # Audit the grouped SoQL by counting individual records in Python.
        totals=tuple(sum(series.values()) for series in a.compute(PLAN).values())
        data,errors=c.collect(PLAN,totals)
        self.assertFalse(errors)
        independent=[]
        for month,last in ((10,31),(11,30)):
            r=requests.get(api.URL,params={"$select":"unique_key,created_date,incident_zip,descriptor",
                "$where":f"borough='BROOKLYN' AND complaint_type='Noise - Residential' AND created_date BETWEEN '2026-{month}-01' AND '2026-{month}-{last}T23:59:59.999'",
                "$limit":50000,"$order":"unique_key"},timeout=100)
            r.raise_for_status()
            raw=r.json()
            self.assertLess(len(raw),50000)
            self.assertEqual(len(raw),totals[month-10])
            groups={k:Counter() for k in ("time","zip","detail")}
            for row in raw:
                stamp=datetime.fromisoformat(row["created_date"])
                first=stamp.hour//6*6
                groups["time"][f"{stamp:%A} {first:02d}:00–{first+5:02d}:59"]+=1
                groups["zip"][row.get("incident_zip") or "Unknown"]+=1
                groups["detail"][row.get("descriptor") or "Unknown"]+=1
            independent.append(groups)
        print(totals)
        for dim,rows in data.items():
            older,newer=[x[dim] for x in independent]
            self.assertEqual(set(older)|set(newer),{r["group"] for r in rows})
            for row in rows:
                key=row["group"]
                self.assertEqual((row["base"],row["new"],row["delta"]),
                                 (older[key],newer[key],newer[key]-older[key]))
            print(dim,len(rows),rows[0])


class Logic(unittest.TestCase):
    def test_heat_and_street(self):
        for term in ("供暖和热水","暖气及热水","供暖 / 热水","heat and hot water"):
            q=c.parse(f"为什么 Bronx 2026 年 11 月的{term}投诉发生了变化？",TODAY,None)
            self.assertTrue(c.supported(q,TODAY))
            self.assertEqual(set(q.names),{"HEAT/HOT WATER","Heat/Hot Water"})
            self.assertEqual(q.areas,("Bronx",))
            self.assertEqual(q.periods,PLAN.periods)
        with patch("nyc311.data.api.groups",return_value=[{"descriptor":"ENTIRE BUILDING","n":"5"},
                                              {"descriptor":"Entire Building","n":"3"}]):
            self.assertEqual(c.grouped(q,q.periods[0],"detail"),{"ENTIRE BUILDING":8})
        for exact in a.HEAT_NAMES:
            self.assertEqual(c.parse(f"为什么 Bronx 2026年11月 {exact} 投诉发生变化？",TODAY,None).names,(exact,))
        q=c.parse("为什么 Manhattan 2026 年 10 月的街道噪音投诉发生了变化？",TODAY,None)
        self.assertEqual(q.names,("Noise - Street/Sidewalk",))
        with self.assertRaises(a.QueryError):
            c.parse("为什么 Bronx 2026年11月供暖和热水及违规停车投诉变化？",TODAY,None)


    def test_parking_aliases(self):
        for term in ("违规停车","违停","违章停车","违法停车","非法停车","Illegal Parking"):
            with self.subTest(term=term):
                q=c.parse(f"为什么 Brooklyn 2026 年 9 月的{term}投诉发生了变化？",TODAY,None)
                self.assertEqual(q.names,("Illegal Parking",))
                self.assertEqual(q.areas,("Brooklyn",))
                self.assertEqual(q.periods,((date(2026,8,1),date(2026,8,31)),
                                            (date(2026,9,1),date(2026,9,30))))
                self.assertTrue(a.advanced(f"上个月{term}有多少条？"))
        with self.assertRaises(a.QueryError):
            c.parse("为什么 Brooklyn 2026 年 9 月停车投诉有变化？",TODAY,None)


    def test_both_languages(self):
        self.assertEqual(PLAN,c.parse(WHY,TODAY,None))
        self.assertEqual(PLAN,c.parse("Why did residential noise complaints rise in Brooklyn in November 2026?",TODAY,None))
        self.assertEqual(PLAN,c.parse("Compare Brooklyn residential noise in October and November",TODAY,None))
        self.assertEqual(PLAN.periods,((date(2026,10,1),date(2026,10,31)),(date(2026,11,1),date(2026,11,30))))
        self.assertEqual(c.parse("为什么皇后区1月住宅噪音减少了",date(2026,2,1),None).periods[0],
                         (date(2025,12,1),date(2025,12,31)))
        self.assertEqual(c.parse("Why did residential noise rise last month?",TODAY,"Brooklyn").periods,PLAN.periods)
        self.assertIsNone(c.parse(a.EXAMPLES[0],TODAY,None))
        self.assertIsNone(c.parse("上个月皇后区有多少条311请求？",TODAY,None))

    def test_ask_only_for_missing(self):
        for question,term in [("为什么 Brooklyn 11 月请求增加？","类别"),
                              ("为什么 Brooklyn 住宅噪音增加？","自然月"),
                              ("为什么11月住宅噪音增加？","行政区"),
                              ("为什么 Brooklyn 2026年12月住宅噪音增加？","自然月")]:
            with self.assertRaises(a.QueryError) as exc:
                c.parse(question,TODAY,None)
            self.assertEqual([x for x in ("类别","自然月","行政区") if x in str(exc.exception)],[term])

    def test_math(self):
        for counts,d,p in [((10,15),5,50),((10,4),-6,-60),((4,4),0,0),((0,5),5,None),((0,0),0,None)]:
            m=c.measures(PLAN.periods,counts)
            self.assertEqual((m['delta'],m['pct']),(d,p))
            self.assertEqual(m["daily"],[counts[0]/31,counts[1]/30])
        self.assertEqual(c.differences({"a":3},{"b":4},1)[0],dict(group="b",base=0,new=4,delta=4))
        self.assertEqual(c.differences({"a":3},{"b":4},-1)[0],dict(group="a",base=3,new=0,delta=-3))
        self.assertEqual(c.differences({}, {},0),[])

    def test_missing_and_outage(self):
        with patch("nyc311.data.api.groups",return_value=[{"n":"5"}]):
            for dim in c.DIMENSIONS:
                self.assertEqual(c.grouped(PLAN,PLAN.periods[0],dim),{"Unknown":5})
        def fetch(q,p,dim):
            if dim=="zip":
                raise api.APIError("offline")
            if dim=="time":
                return {}
            return {"Unknown":5}
        data,errors=c.collect(PLAN,(5,5),fetch)
        self.assertEqual(errors,dict(zip="api",time="mismatch",detail="missing"))
        self.assertNotIn("zip",data)
        self.assertEqual(c.collect(PLAN,(0,0),lambda *args:{})[1],{})


class Interaction(unittest.TestCase):
    @patch("nyc311.data.api.category_counts",return_value={})
    @patch("nyc311.data.api.monthly",side_effect=[{("Brooklyn",date(2026,10,1)):100},{("Brooklyn",date(2026,11,1)):50}]*2)
    @patch("nyc311.analytics.changes.collect")
    def test_comparison_only(self,collect,monthly,counts):
        from tests import test_ai
        st.cache_data.clear()
        with patch("nyc311.analytics.changes.month_dates",return_value=PLAN.periods):
            at=AppTest.from_file("../app.py",default_timeout=30).run()
            at.session_state["views"]="Ask AI"
            at.run()
            for text in (ASK,WHY):
                body=test_ai.ask(at,text)
                self.assertTrue(any("vega_lite" in e.type for e in at))
                self.assertNotIn("Possible reasons",body)
                self.assertNotIn("How to verify",body)
                self.assertFalse(any("Analyze possible reasons" in b.label for b in at.button))
            collect.assert_not_called()
