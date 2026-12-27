from datetime import date, datetime
import unittest
from unittest.mock import patch

import streamlit as st
from streamlit.testing.v1 import AppTest

from nyc311.analytics import analysis311 as a
from nyc311.data import api
from nyc311.ui.explore_charts import heat_html


class ExploreTests(unittest.TestCase):
    def test_clipped_intervals(self):
        first, last = date(2026,1,31), date(2026,2,9)
        weeks = list(a.intervals(first,last,"Weekly"))
        self.assertEqual(weeks[0],("2026-01-26",first,date(2026,2,1)))
        self.assertEqual(weeks[-1],("2026-02-09",last,last))
        self.assertEqual(list(a.intervals(first,last,"Monthly")),
                         [("2026-01",first,first),("2026-02",date(2026,2,1),last)])
        with patch("nyc311.data.api.daily",return_value={("Queens",first):6,("Queens",date(2026,2,1)):3}):
            data = a.trend(first,last,("Queens","Brooklyn"),(),"Weekly")
            self.assertEqual(list(data["Queens"].values()),[9,0,0])
            self.assertEqual(list(data["Brooklyn"].values()),[0,0,0])

    def test_week_edges(self):
        from nyc311.ui.explore_charts import latest_week
        for today in (date(2027,1,4),date(2027,1,10)):
            self.assertEqual(latest_week(today),(date(2026,12,28),date(2027,1,3)))
        week=latest_week(date(2026,12,23))
        with patch("nyc311.data.api.daily",return_value={("Queens",week[0]):12,("Queens",week[1]):9}):
            result=a.trend(*week,("Queens",),(),"Daily")
            self.assertEqual(list(result["Queens"].values()),[12,0,0,0,0,0,9])

    def test_heat(self):
        counts = {("QUEENS",str(i)):i for i in range(1,11)}
        counts[("QUEENS",None)] = 45
        counts[("BROOKLYN","1")] = 100
        matrix = a.heat_matrix(counts)
        self.assertEqual(list(matrix),["1","10","9","8","7","6","5","4","3","2"])
        self.assertEqual(matrix["10"]["Queens"],(10,.10))
        self.assertEqual(matrix["10"]["Brooklyn"],(0,0))
        self.assertEqual(matrix["10"]["Bronx"],(0,None))
        self.assertIn("N/A",heat_html(matrix,"Share of borough requests"))

    def setUp(self):
        st.cache_data.clear()

    @patch("nyc311.data.api.category_counts",return_value={"Noise - Residential":30,"Heat":5})
    @patch("nyc311.data.api.details",return_value=[])
    @patch("nyc311.data.api.borough_categories",return_value={("QUEENS","Heat"):9,("QUEENS","Other"):3})
    @patch("nyc311.data.api.daily",return_value={})
    @patch("nyc311.data.api.monthly",return_value={})
    @patch("nyc311.ui.explore_charts.today_ny",return_value=date(2026,12,23))
    def test_controls(self,today,monthly,daily,heat,details,counts):
        at = AppTest.from_file("../app.py").run()
        def go(tab):
            at.session_state["views"] = tab
            at.run()
            self.assertFalse(at.exception)
        self.assertEqual([t.label for t in at.tabs], ["Overview","Trends & Comparisons","Service Performance","Ask AI"])
        monthly.assert_not_called()
        heat.assert_not_called()
        at.selectbox(key="area").select("Bronx")
        at.button[0].click().run()
        at.selectbox(key="category").select("Heat").run()
        original = at.session_state.applied
        go("Trends & Comparisons")
        dates = (date(2026,6,1),date(2026,11,30))
        self.assertEqual(at.radio(key="grain").value,"Monthly")
        self.assertEqual(at.selectbox(key="chart_range").value,"Last 6 complete months")
        monthly.assert_called_with(*dates,(None,),())
        at.selectbox(key="chart_area").select("Queens").run()
        monthly.assert_called_with(*dates,("Queens",),())
        at.selectbox(key="trend_category").select("Noise - Residential").run()
        at.checkbox(key="compare").check().run()
        monthly.assert_called_with(*dates,("Brooklyn","Queens"),("Noise - Residential",))
        at.multiselect(key="compare_areas").set_value(list(api.BOROUGHS)).run()
        monthly.assert_called_with(*dates,tuple(api.BOROUGHS),("Noise - Residential",))
        at.radio(key="grain").set_value("Weekly").run()
        week = (date(2026,12,14),date(2026,12,20))
        daily.assert_called_with(*week,tuple(api.BOROUGHS),("Noise - Residential",))
        self.assertEqual(len(at.table[0].value),7)
        self.assertFalse(at.date_input)
        self.assertTrue(at.button(key="next_week").disabled)
        at.button(key="prev_week").click().run()
        self.assertEqual(at.session_state.trend_dates,(date(2026,12,7),date(2026,12,13)))
        self.assertFalse(at.button(key="next_week").disabled)
        at.button(key="next_week").click().run()
        self.assertEqual(at.session_state.trend_dates,week)
        self.assertTrue(at.button(key="next_week").disabled)
        at.radio(key="heat_mode").set_value("Share of borough requests").run()
        self.assertTrue(any(">75.00%<span" in h.proto.body for h in at.get("html")))
        self.assertEqual(heat.call_count,3)
        at.selectbox(key="chart_range").select("Custom dates").run()
        previous = daily.call_count
        custom = (date(2025,1,2),date(2025,1,9))
        at.date_input(key="chart_start").set_value(custom[0])
        at.date_input(key="chart_end").set_value(custom[1]).run()
        self.assertEqual(at.session_state.trend_dates,week)
        self.assertEqual(daily.call_count,previous)
        at.button(key="apply_dates").click().run()
        heat.assert_called_with(*custom)
        self.assertEqual(at.selectbox(key="chart_range").value,"Custom dates")
        self.assertIn("2025-01-02 – 2025-01-05",at.caption[0].value)
        go("Overview")
        self.assertEqual(at.selectbox(key="category").value,"Heat")
        self.assertEqual(at.session_state.applied,original)
        at.button[1].click().run()
        go("Trends & Comparisons")
        self.assertTrue(at.checkbox(key="compare").value)
        self.assertEqual(at.selectbox(key="trend_category").value,"Noise - Residential")
        self.assertEqual(at.radio(key="grain").value,"Weekly")
        self.assertEqual(at.radio(key="heat_mode").value,"Share of borough requests")
        self.assertEqual(at.date_input(key="chart_start").value,custom[0])
        at.radio(key="grain").set_value("Monthly").run()
        self.assertEqual(at.session_state.trend_dates,dates)
        self.assertFalse(at.date_input)
        self.assertEqual(len(at.table[0].value),6)
        at.selectbox(key="chart_range").select("Custom dates").run()
        at.date_input(key="chart_start").set_value(custom[0])
        at.date_input(key="chart_end").set_value(custom[1])
        at.button(key="apply_dates").click().run()
        monthly.assert_called_with(*custom,tuple(api.BOROUGHS),("Noise - Residential",))
        self.assertIn("Partial periods",at.caption[0].value)

    @patch("nyc311.data.api.category_counts",return_value={"Heat":5})
    @patch("nyc311.data.api.details",return_value=[])
    @patch("nyc311.data.api.borough_categories",side_effect=api.APIError("offline"))
    @patch("nyc311.data.api.monthly",side_effect=api.APIError("offline"))
    def test_isolated_errors(self,*mocks):
        at = AppTest.from_file("../app.py").run()
        at.session_state["views"] = "Trends & Comparisons"
        at.run()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.error),2)
        self.assertTrue(at.button(key="trends_retry"))
        self.assertTrue(at.button(key="heat_retry"))
        self.assertTrue(at.selectbox(key="trend_category"))
        self.assertFalse(any("series-key" in h.proto.body and "<span>" in h.proto.body for h in at.get("html")))
