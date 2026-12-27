import unittest
from unittest.mock import patch
from datetime import date, datetime

import streamlit as st
from streamlit.testing.v1 import AppTest

from nyc311.analytics import cases
from nyc311.data import api
from nyc311.ui.case_ui import local_time


class PageTests(unittest.TestCase):
    def setUp(self):
        st.cache_data.clear()

    def test_categories(self):
        rows = [dict(agency="A",complaint_type=name,n=str(n)) for name,n in
                [("Z",5),("B",7),("A",7),("E",2),("F",1)]]
        with patch("nyc311.data.api.groups",return_value=rows):
            self.assertEqual(cases.agencies(date(2026,1,1),date(2026,1,1),None),
                             [("A",22,["A","B","Z","E","F"])])
        clause=cases.flag_filter(date(2026,1,1),date(2026,1,1),None,
                                 "All flags",30,datetime(2026,3,1),("Mayor's Office",))
        self.assertIn("complaint_type IN ('Mayor''s Office')",clause)
        self.assertEqual(local_time(None),"—")
        self.assertIn("2026-01-01<br><span>20:00:00",local_time("2026-01-02T01:00:00Z"))

    @patch("nyc311.data.api.category_counts",return_value={"Noise":12501,"Other":5})
    @patch("nyc311.data.api.details",return_value=[{"unique_key":"1"}])
    @patch("nyc311.ui.case_ui.overview",return_value=((10,5,0),(10,4.5)))
    @patch("nyc311.ui.case_ui.agency_rows",return_value=[("DEP",15,["Noise","Other","A","B"])])
    @patch("nyc311.ui.case_ui.count_flags",return_value=12501)
    @patch("nyc311.ui.case_ui.flag_page",return_value=[{"unique_key":"7","status":"Open",
                                           "created_date":"2020-04-03T11:12:13"}])
    def test_direct_pages(self,flags,count,agencies,summary,details,counts):
        at=AppTest.from_file("../app.py",default_timeout=30).run()
        def switch(tab):
            at.session_state["views"]=tab
            at.run()
            self.assertFalse(at.exception)
        def jump(prefix,key,num,expected):
            at.text_input(key=key+"_target").set_value(str(num))
            at.button(key=prefix+"_go").click().run()
            self.assertFalse(at.exception)
            self.assertEqual(at.session_state[key],expected)
        for prefix,key in [("explore","page"),("case","case_page")]:
            if prefix=="case":
                switch("Service Performance")
            jump(prefix,key,500,500)
            if prefix=="explore":
                self.assertEqual([call.args[4] for call in details.call_args_list],[1,500])
            else:
                self.assertEqual([call.args[1] for call in flags.call_args_list],[1,500])
            jump(prefix,key,501,501)
            self.assertTrue(at.button(key=prefix+"_next").disabled)
            for invalid in ("",0,"2.5","x",502,-1):
                jump(prefix,key,invalid,501)
                self.assertTrue(at.warning)
            at.button(key=prefix+"_prev").click().run()
            self.assertFalse(at.warning)
            self.assertEqual(at.session_state[key],500)
        at.selectbox(key="case_category").select("Noise - Residential").run()
        self.assertEqual(at.session_state.case_names,())
        at.button[0].click().run()
        self.assertEqual(at.session_state.case_page,1)
        self.assertIn("complaint_type IN ('Noise - Residential')",flags.call_args.args[0])
        self.assertEqual(summary.call_args.args[1],("Noise - Residential",))
        self.assertEqual(agencies.call_args.args,at.session_state.case_scope)
        switch("Overview")
        self.assertEqual(at.session_state.page,500)
        at.selectbox(key="category").select("Other").run()
        self.assertEqual(at.session_state.page,1)
        self.assertFalse(any(b.label=="Go" for b in at.button))
        switch("Service Performance")
        at.button[1].click().run()
        self.assertEqual(at.session_state.case_names,())
