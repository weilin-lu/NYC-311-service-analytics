"""Repeatable bilingual questions, provider contract and cross-tab tests."""
from datetime import date
import os
import unittest
from unittest.mock import patch

import streamlit as st
from streamlit.testing.v1 import AppTest

from nyc311.data import api
from nyc311.ai import nyc311_qwen as ai

TODAY = date(2024, 3, 15)
MONTH = (date(2024, 2, 1), date(2024, 2, 29))
DAYS = (date(2024, 2, 14), date(2024, 3, 14))
FIXED = (date(2025, 1, 1), date(2025, 1, 2))
CASES = [
    (ai.EXAMPLES[0], "Queens", MONTH, None),
    (ai.EXAMPLES[1], "Brooklyn", DAYS, 3),
    ("上个月皇后区有多少条311请求？", "Queens", MONTH, None),
    ("布鲁克林过去30天请求类别前五名", "Brooklyn", DAYS, 5),
    ("How many requests citywide last month?", None, MONTH, None),
    ("全市过去30天请求总数", None, DAYS, None),
    ("过去30天有多少请求？", "Bronx", DAYS, None),
    ("Top 3 categories last month", "Bronx", MONTH, 3),
    ("曼哈顿上个月请求类别排名前十", "Manhattan", MONTH, 10),
    ("Top 2 request categories in Staten Island last month", "Staten Island", MONTH, 2),
    ("2025-01-01至2025-01-02布鲁克林请求总数", "Brooklyn", FIXED, None),
    ("Top 5 request categories in Brooklyn from 2025-01-01 to 2025-01-02", "Brooklyn", FIXED, 5),
    ("2099-01-01至2099-01-02全市请求总数", None, (date(2099,1,1),date(2099,1,2)), None),
]
REJECT = ["How many requests recently?", "纽约上个月平均处理时长是多少？",
          "How many closed requests last month?", "布鲁克林请求总数", "Top 11 categories last month"]


def html(tab):
    return ''.join(e.proto.body for e in tab.get("html"))


def ask(at, question):
    at.text_input[0].set_value(question)
    next(b for b in at.button if b.label == "Ask").click().run()
    assert not at.exception, at.exception
    return html(at.tabs[3])


class Tests(unittest.TestCase):
    def check_questions(self, extract):
        for text, area, dates, n in CASES:
            with self.subTest(question=text):
                query = ai.validate(extract(text), TODAY, "Bronx")
                self.assertEqual((query.borough, query.start, query.end, query.limit), (area, *dates, n))
                self.assertEqual(query.kind, "total" if n is None else "ranking")
        for text in REJECT:
            with self.subTest(question=text), self.assertRaises(ai.QueryError):
                ai.validate(extract(text), TODAY, "Bronx")

    def test_questions(self):
        self.check_questions(ai.parse_local)

    def test_year_boundary_and_invalid_parameters(self):
        raw = ai.parse_local(ai.EXAMPLES[0])
        q = ai.validate(raw, date(2025,1,1), None)
        self.assertEqual((q.start, q.end), (date(2024,12,1),date(2024,12,31)))
        for change in [dict(sql="x"), dict(borough="unknown"), dict(kind="ranking",limit=True),
                       dict(period="range",start="2025-02-29",end="2025-03-01"),
                       dict(period="range",start="2025-02-28",end="2025-02-01")]:
            with self.assertRaises(ai.QueryError):
                ai.validate(raw | change, TODAY, None)

    @patch("nyc311.ai.nyc311_qwen.requests.Session.post")
    def test_structured_model(self, post):
        post.return_value.json.return_value = {"message":{"content":
            '{"kind":"ranking","borough":"inherit","period":"last_month","start":null,"end":null,"limit":3}'}}
        raw = ai.extract("上个月哪三类最多？")
        self.assertEqual(post.call_args.args[0], "http://127.0.0.1:11434/api/chat")
        self.assertFalse(post.call_args.kwargs["allow_redirects"])
        self.assertEqual(post.call_args.kwargs["json"]["format"], ai.SCHEMA)
        self.assertEqual(ai.validate(raw, TODAY, "Queens"), ai.Query("ranking","Queens",*MONTH,3,True))
        post.return_value.json.return_value = {}
        with self.assertRaises(ai.QueryError):
            ai.extract("How many requests last month?")

    @patch("nyc311.data.api.daily", return_value={})
    @patch("nyc311.data.api.borough_categories", return_value={})
    @patch("nyc311.data.api.category_counts", return_value={"Noise": 73, "Heat": 27})
    @patch("nyc311.data.api.details", return_value=[])
    @patch("nyc311.ai.nyc311_qwen.requests.Session.post")
    def test_configured_ui(self, post, details, counts, boroughs, daily):
        post.return_value.json.return_value = {"message": {"content":
            '{"kind":"ranking","borough":"Queens","period":"range","start":"2025-01-01","end":"2025-01-02","limit":1}'}}
        st.cache_data.clear()
        at = AppTest.from_file("../app.py").run()
        at.session_state["views"] = "Ask AI"
        at.run()
        self.assertTrue(at.toggle[0].value)
        answer = ask(at, "皇后区2025年1月1日至2日最常见的类别是什么？")
        self.assertIn("Noise 排名第一", answer)
        self.assertIn("73.0%", answer)
        self.assertNotIn("Heat", answer)
        counts.assert_called_with(*FIXED, "Queens")
        post.assert_called_once()

    @patch("nyc311.data.api.category_counts", return_value={})
    def test_empty_failure_and_rejection(self, counts):
        st.cache_data.clear()
        at = AppTest.from_file("../app.py").run()
        at.session_state["views"] = "Ask AI"
        at.run()
        at.toggle[0].set_value(False).run()
        self.assertIn("Free mode", at.caption[-1].value)
        ask(at, CASES[-1][0])
        self.assertIn("没有服务请求", at.info[-1].value)
        n = counts.call_count
        ask(at, "上个月的平均首次响应时间？")
        self.assertTrue(at.warning)
        self.assertEqual(n, counts.call_count)
        counts.side_effect = api.APIError("offline")
        ask(at, ai.EXAMPLES[0])
        self.assertIn("查询失败", at.error[-1].value)

    @unittest.skipUnless(os.getenv("LIVE"), "Requires NYC Open Data")
    def test_same_official_data(self):
        st.cache_data.clear()
        at = AppTest.from_file("../app.py", default_timeout=200).run()
        at.session_state["views"] = "Ask AI"
        at.run()
        if not os.getenv("LIVE_QWEN"):
            at.toggle[0].set_value(False).run()
        at.session_state["views"] = "Overview"
        at.run()
        at.selectbox[0].select("Brooklyn")
        for control, day in zip(at.date_input, FIXED):
            control.set_value(day)
        at.button[0].click().run()
        explore = html(at.tabs[0])
        counts = api.category_counts(*FIXED, "Brooklyn")
        total = f"{sum(counts.values()):,}"
        self.assertIn(f"<b>{total}</b>", explore)
        at.session_state["views"] = "Ask AI"
        at.run()
        answer = ask(at, "2025-01-01至2025-01-02请求总数")
        self.assertIn("Brooklyn", answer)
        self.assertIn(f"<strong>{total}</strong>", answer)
        answer = ask(at, CASES[-2][0])
        self.assertIn(f"across {total} requests", answer)
        self.assertEqual(explore.split("<ol")[1].split("</ol>")[0],
                         answer.split("<ol")[1].split("</ol>")[0])
        at.session_state["views"] = "Overview"
        at.run()
        self.assertEqual(html(at.tabs[0]), explore)
        at.session_state["views"] = "Ask AI"
        at.run()
        ask(at, CASES[-1][0])
        self.assertIn("没有服务请求", at.info[-1].value)
        print("Explore = Ask AI", total, list(counts.items())[:5])


    @patch("nyc311.data.api.category_counts", return_value={})
    @patch("nyc311.ai.nyc311_qwen.requests.Session.post")
    def test_manual_rule_mode(self, post, counts):
        st.cache_data.clear()
        at = AppTest.from_file("../app.py").run()
        at.session_state["views"] = "Ask AI"
        at.run()
        at.toggle[0].set_value(False).run()
        for text in ai.EXAMPLES:
            ask(at, text)
        post.assert_not_called()
        at.toggle[0].set_value(True).run()
        post.side_effect = ai.requests.ConnectionError()
        ask(at, ai.EXAMPLES[0])
        self.assertIn("本地模型不可用", at.warning[-1].value)
        at.toggle[0].set_value(False).run()
        ask(at, ai.EXAMPLES[0])
        self.assertFalse(at.warning)
        post.assert_called_once()
    @unittest.skipUnless(os.getenv("LIVE_QWEN"), "Requires local Ollama and Qwen")
    def test_local_qwen(self):
        self.check_questions(ai.extract)
