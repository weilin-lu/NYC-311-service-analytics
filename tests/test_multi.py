from datetime import date
from itertools import product
import os
import unittest
from unittest.mock import patch
import streamlit as st
from streamlit.testing.v1 import AppTest

from nyc311.data import api
from nyc311.analytics import changes
from nyc311.analytics import multi as m
from tests.test_ai import ask,html

REF=date(2026,12,23)
Q=m.parse(m.EXAMPLE,REF,None)
EN="Compare residential noise, street noise and illegal parking in Brooklyn, Queens and Manhattan over the past six complete months. Which month changed the most?"
WHY="为什么过去 6 个月 Brooklyn 和 Queens 的住宅噪音和非法停车请求 11 月比 10 月上涨？"


def fixture(q):
    return {(d,b,k): [0,3,1,12,10,10][i]+j+l
            for (i,d),(j,b),(l,k) in product(enumerate(q.months),enumerate(q.areas),enumerate(q.names))}


class Multi(unittest.TestCase):
    def test_language(self):
        self.assertEqual(Q,m.parse(EN,REF,None))
        self.assertEqual(Q.months,tuple(date(2026,i,1) for i in range(6,12)))
        self.assertEqual(Q.areas,("Brooklyn","Queens","Manhattan"))
        self.assertEqual(Q.names,("Noise - Residential","Noise - Street/Sidewalk","Illegal Parking"))
        follow=m.parse("为什么 11 月比 10 月上涨？",REF,None,Q)
        self.assertEqual((follow.areas,follow.names,follow.months,follow.pair),(Q.areas,Q.names,Q.months,Q.months[-2:]))
        follow=m.parse("Why did requests rise in November compared to October?",REF,None,Q)
        self.assertEqual(follow.pair,Q.months[-2:])
        self.assertEqual(m.parse(WHY,REF,None).pair,Q.months[-2:])
        self.assertIn("Noise - Park",m.parse("过去6个月布鲁克林和皇后区噪音类、非法停车变化最大的是哪个月",REF,None).names)
        self.assertIsNone(m.parse("为什么 Brooklyn 11月住宅噪音增加？",REF,None))

    def test_conservation(self):
        data=fixture(Q)
        by_b,by_k,t=m.aggregate(data)
        self.assertEqual(len(data),54)
        for d in Q.months:
            self.assertEqual(sum(by_b[d,b] for b in Q.areas),t[d])
            self.assertEqual(sum(by_k[d,k] for k in Q.names),t[d])
        self.assertEqual(m.largest(t),Q.months[2:4])
        for x,y in zip(Q.months,Q.months[1:]):
            self.assertEqual(sum(r[-1] for r in m.breakdown(data,x,y)),t[y]-t[x])
        self.assertEqual(t[Q.months[-1]],t[Q.months[-2]])
        self.assertIsNone(changes.measures(tuple(map(m.period,Q.months[:2])),(0,5))["pct"])

    def test_batch(self):
        row=dict(month_start="2026-06-01",borough="BROOKLYN",complaint_type=Q.names[0],n="27")
        with patch("nyc311.data.api._get",return_value=[row]) as http:
            cells=m.fetch(Q)
            self.assertEqual(sum(cells.values()),27)
            self.assertEqual(len(cells),54)
            self.assertEqual(http.call_count,1)
        def partial(*args):
            yield row
            raise api.APIError("timeout")
        with patch("nyc311.data.api.groups",partial),self.assertRaises(api.APIError):
            m.fetch(Q)
        with patch("nyc311.data.api.groups",return_value=[dict(row,n="oops")]),self.assertRaises(api.APIError):
            m.fetch(Q)

    @patch("nyc311.data.api.category_counts",return_value={})
    @patch("nyc311.ui.multi_ui.cached",side_effect=fixture)
    def test_interactions(self,cached,counts):
        st.cache_data.clear()
        at=AppTest.from_file("../app.py",default_timeout=20).run()
        at.session_state["views"]="Ask AI"
        at.run()
        with patch("nyc311.analytics.multi.parse",return_value=Q):
            ask(at,m.EXAMPLE)
        self.assertEqual(at.selectbox(key="matrix_base").value,"2026-08")
        at.radio(key="matrix_view").set_value("By category").run()
        at.selectbox(key="matrix_base").select("2026-06").run()
        at.selectbox(key="matrix_new").select("2026-11").run()
        self.assertIn("+90",html(at.tabs[3]))
        self.assertFalse(any("Analyze possible reasons" in b.label for b in at.button))
        self.assertEqual(len(at.dataframe),2)
        self.assertEqual(cached.call_count,1)
        at.selectbox(key="matrix_base").select("2026-10").run()
        self.assertIn("持平",html(at.tabs[3]))
        with patch("nyc311.analytics.multi.parse",return_value=m.parse(WHY,REF,None)):
            ask(at,WHY)
        self.assertFalse(any("Analyze possible reasons" in b.label for b in at.button))
        self.assertEqual(at.selectbox(key="matrix_base").value,"2026-10")
        self.assertFalse(at.exception)

    def test_months_and_zero(self):
        self.assertEqual(m.parse("过去三个月 Brooklyn、Queens 的住宅噪音和违规停车",REF,None).months,Q.months[-3:])
        explicit=m.parse("Compare illegal parking and residential noise for Brooklyn and Queens, June through November 2026",REF,None)
        self.assertEqual(explicit.months,Q.months)
        self.assertEqual(m.largest(dict.fromkeys(Q.months,0)),Q.months[:2])
        with self.assertRaises(m.a.QueryError):
            m.parse("比较 Brooklyn、Queens 和 Manhattan 2026年10月至2026年12月的非法停车",REF,None)

    @unittest.skipUnless(os.getenv("LIVE"),"Requires official API")
    def test_independent(self):
        cells=m.fetch(Q)
        totals=m.aggregate(cells)[2]
        print(totals)
        self.assertEqual(len(cells),54)
        for i,k in [(0,"Noise - Residential"),(0,"Illegal Parking"),(1,"Illegal Parking")]:
            d=Q.months[i]
            separate=api.category_counts(*m.period(d),"Brooklyn")
            print(d,k,cells[d,"Brooklyn",k],separate.get(k,0))
            self.assertEqual(cells[d,"Brooklyn",k],separate.get(k,0))
