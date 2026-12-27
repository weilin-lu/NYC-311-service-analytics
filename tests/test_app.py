import os
import re
from html import unescape
import unittest
from datetime import date, datetime
from unittest.mock import patch

import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

from nyc311.data import api

START, END = date(2025, 1, 1), date(2025, 1, 2)


def app():
    st.cache_data.clear()
    return AppTest.from_file("../app.py", default_timeout=240).run()


def select_dates(at, start, end):
    at.date_input[0].set_value(start)
    at.date_input[1].set_value(end)
    return at.button[0].click().run()


class Tests(unittest.TestCase):
    def test_dates(self):
        self.assertEqual(api.default_dates(datetime.fromisoformat("2025-03-10T03:30:00+00:00")),
                         (date(2025, 2, 7), date(2025, 3, 8)))
        for day in (date(2025, 3, 9), date(2025, 11, 2)):
            self.assertEqual(api.where(day, day),
                             f"created_date >= '{day}T00:00:00' AND created_date < '{day.replace(day=day.day+1)}T00:00:00'")
        with self.assertRaises(ValueError):
            api.where(END, START)

    @patch("nyc311.data.api._get", return_value=[])
    def test_empty_and_invalid(self, get):
        at = app()
        self.assertTrue(at.info)
        self.assertTrue(any("Total requests<b>0" in e.proto.body for e in at.get("html")))
        select_dates(at, END, START)
        self.assertTrue(at.warning)
        self.assertEqual(get.call_count, 1)
        self.assertFalse(at.exception)

    @patch("nyc311.data.api.requests.get", side_effect=requests.Timeout)
    def test_failure(self, get):
        at = app()
        self.assertTrue(at.error)
        self.assertFalse(at.exception)
        self.assertFalse(at.metric)
        self.assertEqual(at.button[2].label, "Retry")

    @patch("nyc311.data.api._get", side_effect=[[{"complaint_type":"A","n":"1"}], api.APIError("Offline")])
    def test_details_failure(self, get):
        at = app()
        self.assertIn("Offline", at.error[0].value)
        self.assertFalse(at.exception)
        self.assertTrue(at.selectbox(key="category"))

    @patch("nyc311.data.api._get", return_value=[])
    def test_escape_and_offset(self, get):
        api.details(START, END, "Brooklyn", "Mayor's Office", 2)
        args = get.call_args.kwargs
        self.assertIn("Mayor''s Office", args["where"])
        self.assertEqual((args["limit"],args["offset"]), (25,25))

    @unittest.skipUnless(os.getenv("LIVE"), "Set LIVE=1 for NYC Open Data")
    def test_live(self):
        at = app()
        self.assertFalse(at.exception)
        self.assertFalse(at.error)
        at.selectbox[0].select("Brooklyn")
        select_dates(at, START, END)
        self.assertFalse(at.exception)
        self.assertFalse(at.error)
        where = "borough='BROOKLYN' AND created_date BETWEEN '2025-01-01T00:00:00' AND '2025-01-02T23:59:59.999'"
        def query(select, **kwargs):
            params = {"$select":select, "$where":where, **kwargs}
            response = requests.get(api.URL, params=params, timeout=40)
            response.raise_for_status()
            return response.json()
        result = query("count(*) as total,min(created_date) as first,max(created_date) as last")[0]
        top = query("complaint_type,count(unique_key) as qty",
                    **{"$group":"complaint_type","$order":"count(unique_key) DESC,complaint_type","$limit":10})
        print(result, top)
        def section(marker):
            return next(e.proto.body for e in at.get("html") if marker in e.proto.body)

        def rows():
            return [[unescape(re.sub("<[^>]+>", "", cell)) for cell in re.findall("<td>(.*?)</td>", row)]
                    for row in re.findall("<tr>(.*?)</tr>", section('class="records"'), re.S) if "<td>" in row]

        self.assertEqual(section("<ol").count("<li>"), 5)
        at.button[2].click().run()
        metrics = section('class="metrics"')
        rank = section("<ol")
        total = int(result["total"])
        self.assertIn(f'<b>{total:,}</b>', metrics)
        self.assertIn(f'{int(top[0]["qty"])/total:.1%}', metrics)
        for i, group in enumerate(top, 1):
            row = rank.split("<li>")[i].split("</li>")[0]
            qty = int(group["qty"])
            self.assertIn(group["complaint_type"], unescape(row))
            self.assertIn(f'{qty:,} <small>{qty/total:.1%}', row)
        self.assertEqual(len(rows()), 25)
        at.selectbox(key="category").select("Illegal Parking").run()
        first = rows()
        at.button[4].click().run()
        second = rows()
        for frame in (first, second):
            self.assertEqual(len(frame), 25)
            self.assertEqual({r[2] for r in frame}, {"Illegal Parking"})
            self.assertEqual({r[3] for r in frame}, {"Brooklyn"})
            self.assertTrue(all(r[1][:10] in (str(START), str(END)) for r in frame))
        self.assertFalse({r[0] for r in first} & {r[0] for r in second})
        self.assertEqual(metrics, section('class="metrics"'))
        self.assertEqual(rank, section("<ol"))
        at.selectbox(key="category").select("HEAT/HOT WATER").run()
        self.assertEqual(at.session_state.page, 1)
        self.assertEqual({r[2] for r in rows()}, {"HEAT/HOT WATER"})
        select_dates(at, date(2099,1,1), date(2099,1,1))
        self.assertTrue(at.info)
        self.assertFalse(at.exception)
        at.button[1].click().run()
        self.assertEqual(at.session_state.applied, (*api.default_dates(), None))
        self.assertFalse(at.exception)
