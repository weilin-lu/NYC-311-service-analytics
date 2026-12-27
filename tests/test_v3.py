"""Core regression tests: no API, model, or browser needed."""
from datetime import date
from unittest.mock import patch
import unittest

from nyc311.data import api
from nyc311.analytics import analysis311 as a

REF = date(2026,12,23)
JUNE, NOV = date(2026,6,1),date(2026,11,30)


class Analytics(unittest.TestCase):
    def test_bilingual(self):
        for text in a.EXAMPLES[:2]:
            q = a.plan(text,REF,"Manhattan")
            self.assertEqual(q.areas,("Brooklyn","Queens"))
            self.assertEqual(q.periods,((JUNE,NOV),))
            self.assertEqual(q.names,a.NOISE)
            self.assertIn("Noise - Vehicle",q.names)
            self.assertIn("Noise",q.names)
            self.assertEqual(len(q.names),9)
        self.assertEqual(a.periods("past six months",date(2024,3,1)),
                         ((date(2023,9,1),date(2024,2,29)),))

    def test_single_and_inheritance(self):
        for text in ("Noise - Residential last month","上个月住宅噪音有多少条？"):
            q = a.plan(text,REF,"Bronx")
            self.assertEqual(q.names,("Noise - Residential",))
            self.assertEqual(q.areas,("Bronx",))
            self.assertTrue(q.inherited)
        self.assertEqual(a.plan('How many "Noise" requests last month?',REF,None).names,("Noise",))
        self.assertEqual(a.plan("Illegal Parking in Queens last month",REF,None).names,("Illegal Parking",))
        self.assertEqual(a.plan("全市过去30天噪音请求",REF,"Queens").periods,
                         ((date(2026,11,23),date(2026,12,22)),))

    def test_two_months(self):
        q = a.plan(a.EXAMPLES[2],REF,None)
        self.assertEqual(q.periods, ((date(2026,10,1),date(2026,10,31)),(date(2026,11,1),NOV)))
        self.assertEqual(q.names,("Noise - Residential",))
        self.assertEqual(q,a.plan("Compare Brooklyn residential noise in October and November 2026",REF,None))
        with patch("nyc311.data.api.monthly",side_effect=[{("Brooklyn",date(2026,10,1)):8},{}]):
            totals,lead,gap = a.comparison(a.compute(q))
            self.assertEqual(list(totals.values()),[8,0])
            self.assertEqual(gap,8)

    def test_invalid(self):
        for q in ("Compare noise in Queens and Brooklyn recently", "上个月和过去30天噪音请求",
                  "Compare Brooklyn and Queens last month for spaceship complaints",
                  "上个月飞机噪音有多少", "过去6个月对比Queens和Bronx和Brooklyn的噪音",
                  "2026-02-30至2026-03-11噪音", "compare noise in Queens last month"):
            with self.subTest(q=q), self.assertRaises(a.QueryError):
                a.plan(q,REF,None)

    def test_zeros_and_failure(self):
        q = a.plan(a.EXAMPLES[0],REF,None)
        with patch("nyc311.data.api._get",return_value=[]):
            series = a.compute(q)
            self.assertEqual(list(series["Queens"].values()),[0]*6)
            self.assertEqual(a.comparison(series)[1:],(None,0))
        with patch("nyc311.data.api._get",return_value=[dict(borough="QUEENS",month_start="2026-06-01T00:00:00",n="12")]):
            series = a.compute(q)
            self.assertEqual(a.comparison(series)[1:],("Queens",12))
            self.assertEqual(series["Queens"]["2026-07"],0)
        for rows in ([{}],[{"borough":"QUEENS","month_start":"invalid","n":"1"}]):
            with patch("nyc311.data.api._get",return_value=rows), self.assertRaises(api.APIError):
                a.compute(q)
        with patch("nyc311.data.api._get",side_effect=api.APIError("network")), self.assertRaises(api.APIError):
            a.compute(q)

    def test_no_valid_close(self):
        q = a.plan(a.EXAMPLES[3],REF,None)
        with patch("nyc311.data.api._get",return_value=[]) as get:
            self.assertEqual(a.compute(q),(0,None))
            self.assertIn("closed_date >= created_date",get.call_args.kwargs["where"])
            self.assertIn("closed_date IS NOT NULL",get.call_args.kwargs["where"])

    def test_close_leap_month(self):
        # Feb 29 23:00 to Mar 1 01:00, plus a valid zero-duration row.
        rows = [dict(a="2024-02-01",b="2024-03-01",n="1",seconds=str(7200-29*86400)),
                dict(a="2024-02-01",b="2024-02-01",n="1",seconds="0")]
        with patch("nyc311.data.api._get",return_value=rows):
            self.assertEqual(api.close_stats(date(2024,2,1),date(2024,2,29),None,()),(2,1.0))

    def test_model_and_summary(self):
        q = a.plan(a.EXAMPLES[0],REF,None)
        raw = dict(kind="trend",areas=["Brooklyn","Queens"],category=a.GROUP,
                   dates="2026-06-01 to 2026-11-30",grain="month")
        with patch("nyc311.ai.nyc311_qwen.structured",return_value=raw):
            self.assertEqual(a.plan(a.EXAMPLES[0],REF,None,True),q)
            raw["category"]="untrusted"
            with self.assertRaises(a.QueryError):
                a.plan(a.EXAMPLES[0],REF,None,True)
        data = {"Brooklyn":{"2026-06":2,"2026-07":6},"Queens":{"2026-06":0,"2026-07":0}}
        for zh in (True,False):
            with patch("nyc311.ai.nyc311_qwen.structured",return_value=dict(lead="0",area0="0",area1="0")):
                text = a.narrative(data,zh,True)
                self.assertIn("8",text)
                self.assertIn("Brooklyn",text)
                self.assertIn("Queens",text)
        with patch("nyc311.ai.nyc311_qwen.structured",return_value={"lead":"invent 99"}),self.assertRaises(a.QueryError):
            a.narrative(data,False,True)


class PageTests(unittest.TestCase):
    @patch("nyc311.data.api.category_counts",return_value={})
    @patch("nyc311.analytics.analysis311.compute",return_value={"Brooklyn":{"2026-01":4},"Queens":{"2026-01":7}})
    @patch("nyc311.analytics.analysis311.narrative",side_effect=[a.QueryError("offline"), "Queens had 3 more requests."])
    def test_summary_failure_keeps_chart(self, summary, compute, daily):
        import streamlit as st
        from streamlit.testing.v1 import AppTest
        from tests.test_ai import ask
        st.cache_data.clear()
        q = a.plan(a.EXAMPLES[0],REF,None)
        with patch("nyc311.analytics.analysis311.plan",return_value=q):
            at = AppTest.from_file("../app.py",default_timeout=30).run()
            at.session_state["views"] = "Ask AI"
            at.run()
            body = ask(at,a.EXAMPLES[0])
            self.assertIn("Queens leads by",body)
            self.assertIn("AI unavailable",body)
            self.assertIn("Queens had 3",body)
            self.assertTrue(any("vega_lite" in e.type for e in at),[e.type for e in at])

    @patch("nyc311.data.api.category_counts",return_value={})
    @patch("nyc311.analytics.analysis311.compute",side_effect=api.APIError("failure"))
    def test_error_is_not_zero(self, compute, daily):
        import streamlit as st
        from streamlit.testing.v1 import AppTest
        from tests.test_ai import ask
        st.cache_data.clear()
        at = AppTest.from_file("../app.py",default_timeout=30).run()
        at.session_state["views"] = "Ask AI"
        at.run()
        at.toggle[0].set_value(False).run()
        body = ask(at,a.EXAMPLES[0])
        self.assertTrue(at.error)
        self.assertNotIn("insights",body)

    @patch("nyc311.data.api.category_counts",return_value={})
    @patch("nyc311.data.api.monthly",return_value={})
    def test_clarification_and_empty(self, monthly, daily):
        import streamlit as st
        from streamlit.testing.v1 import AppTest
        from tests.test_ai import ask
        st.cache_data.clear()
        at = AppTest.from_file("../app.py",default_timeout=30).run()
        at.session_state["views"] = "Ask AI"
        at.run()
        at.toggle[0].set_value(False).run()
        ask(at,"Compare construction noise complaints in Queens and Brooklyn last month")
        self.assertTrue(at.warning)
        monthly.assert_not_called()
        at.selectbox(key="category_choice").select("Noise - Commercial")
        next(b for b in at.button if b.label=="Apply category").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(monthly.call_args.args[-1],("Noise - Commercial",))
        self.assertIn("No matching requests",at.info[-1].value)

    @patch("nyc311.data.api.category_counts",return_value={})
    @patch("nyc311.data.api.close_stats",return_value=(0,None))
    def test_empty_time_ui(self, close, daily):
        import streamlit as st
        from streamlit.testing.v1 import AppTest
        from tests.test_ai import ask
        st.cache_data.clear()
        at = AppTest.from_file("../app.py",default_timeout=30).run()
        at.session_state["views"] = "Ask AI"
        at.run()
        at.toggle[0].set_value(False).run()
        html = ask(at,a.EXAMPLES[3])
        self.assertIn("Time to close / 结案耗时",html)
        self.assertNotIn("0.00 h",html)
        self.assertIn("No valid",at.info[-1].value)
