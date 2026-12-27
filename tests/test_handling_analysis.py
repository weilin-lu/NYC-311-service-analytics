from datetime import date,datetime,timedelta
from dataclasses import replace
from fractions import Fraction
import json
import os
import unittest
from unittest.mock import patch

import streamlit as st
from streamlit.testing.v1 import AppTest
from nyc311.data import api
from nyc311.analytics import cases
from nyc311.analytics import handling_analysis as h
from tests.test_ai import ask,html

NOW=datetime(2026,12,24,12)
DATES=tuple(h.multi.period(date(2026,i,1)) for i in range(6,12))
AREAS=("Brooklyn","Queens","Staten Island")
NAMES=("Noise - Residential","Illegal Parking","Noise - Street/Sidewalk")
Q=h.Plan("pace",AREAS,NAMES,DATES)
C=h.Counts


def fixture_model(prompt,text,schema):
    question,slots=json.loads(text)
    return dict(slots,kind="wait" if any(x in question for x in ("低量","量不多","low-volume","long waits")) else "pace")


class Tests(unittest.TestCase):
    @patch("nyc311.ai.nyc311_qwen.structured",side_effect=fixture_model)
    def test_bilingual(self,llm):
        for zh,texts in [(True,h.CARDS.values()),(False,h.ENGLISH)]:
            for i,text in enumerate(texts):
                self.assertTrue(h.matches(text))
                q=h.plan(text,NOW.date())
                self.assertEqual(q,replace(Q,kind="wait" if i else "pace",areas=AREAS if i else AREAS[:2],names=() if i else NAMES[:2],zh=zh))
        text="Queens 和 Brooklyn 2026年6月和10月的住宅噪音和违停，结案率有没有跟上？"
        self.assertEqual(h.plan(text,NOW.date()).periods,(DATES[0],DATES[4]))
        q=h.plan("Queens 2026-05-12 至 2026-08-19 低量，未结案满 45 天，最小样本量 60，每个区给我 4 个",NOW.date())
        self.assertEqual((q.days,q.minimum,q.limit,q.periods[0][0],q.periods[-1][1]),(45,60,4,date(2026,5,12),date(2026,8,19)))
        with self.assertRaises(h.a.QueryError):
            h.plan("处理跟上了吗？",NOW.date())

    def test_maturity(self):
        q=replace(Q,areas=AREAS[:1],names=NAMES[:1],periods=DATES[-3:])
        b,k=q.areas[0],q.names[0]
        rows=h.compare(q,{(b,k,DATES[i][0]):c for i,c in zip((-3,-2,-1),(C(100,100,90),C(130,120,108),C(140,20,8)))},NOW)
        self.assertEqual(rows[0].pp,0)
        self.assertFalse(rows[0].slipped)
        self.assertEqual(rows[0].after.excluded,10)
        self.assertFalse(rows[1].mature)
        self.assertIsNone(rows[1].pp)
        self.assertFalse(rows[1].slipped)
        self.assertIsNone(h.compare(q,{},NOW)[0].pp)

    def test_decline(self):
        q=replace(Q,areas=AREAS[:1],names=NAMES[:1],periods=(DATES[0],DATES[3]))
        rows=h.compare(q,{("Brooklyn",NAMES[0],p[0]):c for p,c in zip(q.periods,(C(100,100,90),C(120,100,75)))},NOW)
        self.assertEqual((rows[0].pp,rows[0].delta,rows[0].slipped),(-15,20,True))

    def test_pooled_rates(self):
        q=replace(Q,kind="wait",names=())
        d,e=DATES[0][0],DATES[1][0]
        cells={("Queens","too small",d):C(29,29,29),("Queens","a",d):C(10,10,9),
               ("Queens","a",e):C(40,40,1),("Queens","b",e):C(51,40,12),
               ("Queens","c",e):C(52,52,52),("Queens","d",e):C(60,60,30)}
        rows,sizes=h.rank(q,cells)
        self.assertEqual(sizes["Queens"],(4,2))
        self.assertEqual([k for b,k,v in rows],["b","a"])
        self.assertEqual(rows[1][-1].rate,Fraction(1,5))
        self.assertFalse(h.rank(replace(q,minimum=100),cells)[0])
        self.assertFalse(h.rank(q,{})[0])

    def test_fail_closed(self):
        with patch("nyc311.data.api.groups",side_effect=api.APIError("failed")),self.assertRaises(api.APIError):
            h.fetch(Q,NOW)
        with patch("nyc311.ai.nyc311_qwen.structured",return_value=dict(kind="pace",areas="not an area")),self.assertRaises(h.a.QueryError):
            h.plan(h.ENGLISH[0],NOW.date())

    @patch("nyc311.data.api.category_counts",return_value={})
    @patch("nyc311.ui.handling_ui.extract",side_effect=h.a.QueryError("Local Qwen unavailable"))
    def test_offline(self,extract,counts):
        st.cache_data.clear()
        at=AppTest.from_file("../app.py",default_timeout=45).run()
        at.session_state["views"]="Ask AI"
        at.run()
        ask(at,h.ENGLISH[1])
        self.assertIn("Ollama",at.warning[-1].value)
        at.toggle[0].set_value(False).run()
        ask(at,h.ENGLISH[0])
        self.assertIn("Enable local AI",at.warning[-1].value)
        extract.assert_called_once()
        ask(at,"How many 311 requests were created in Queens last month?")
        self.assertFalse(at.warning)


@unittest.skipUnless(os.getenv("LIVE"),"Real NYC Open Data audit")
class Audit(unittest.TestCase):
    def test_cube(self):
        now=datetime.now(api.NY).replace(tzinfo=None,microsecond=0)
        raw=api._get(select="created_date,status,closed_date",where=api.where(*DATES[4],"Queens")+api.category_clause(("Illegal Parking",)),limit=50000)
        self.assertLess(len(raw),50000)
        known=active=sample=ontime=0
        for r in raw:
            start=datetime.fromisoformat(r["created_date"])
            end=datetime.fromisoformat(r["closed_date"]) if r.get("closed_date") else None
            status=r.get("status","").upper()
            if (now-start).days<30:
                continue
            known+=status in cases.OPEN or status=="CLOSED"
            active+=status in cases.OPEN
            if status=="CLOSED" and end and start<=end<=now:
                sample+=1
                ontime+=end<=start+timedelta(days=30)
            elif status in cases.OPEN and end is None:
                sample+=1
        for kind,expected in [("pace",C(len(raw),sample,ontime)),("wait",C(len(raw),known,active))]:
            cells=h.fetch(replace(Q,kind=kind),now)
            self.assertEqual(len(cells),54)
            cell=cells["Queens","Illegal Parking",DATES[4][0]]
            print(now,kind,cell,expected)
            self.assertEqual(cell,expected)


class BoroughRegression(unittest.TestCase):
    @patch("nyc311.data.api.category_counts",return_value={})
    def test_wrong_model_kind_and_visible_rows(self,counts):
        def reversed_model(prompt,text,schema):
            question,slots=json.loads(text)
            return dict(slots,kind="pace" if h.WAIT.search(question) else "wait")

        def data(q,now):
            return {(b,k,d):C(40+i,40,35-i) for b in q.areas
                    for i,k in enumerate(q.names or ("A","B","C","D")) for d,_ in q.periods}

        st.cache_data.clear()
        with patch("nyc311.ai.nyc311_qwen.structured",side_effect=reversed_model), \
             patch("nyc311.ui.handling_ui.load",side_effect=data),patch("nyc311.ui.handling_ui.write",return_value="FOLLOWUP"):
            at=AppTest.from_file("../app.py",default_timeout=45).run()
            at.session_state["views"]="Ask AI"
            at.run()
            for i in (1,0):
                title=list(h.CARDS)[i]
                next(b for b in at.button if title in b.label).click().run()
                self.assertFalse(at.exception)
                body=html(at)
                self.assertIn(f"<h2>{title}</h2>",body)
                for b in (AREAS if i else AREAS[:2]):
                    self.assertEqual(body.count(f"<td>{b}</td>"),2 if i else 12)
                if not i:
                    self.assertEqual(body.count("FOLLOWUP"),1)
                    for k in NAMES[:2]:
                        self.assertEqual(body.count(f"<td>{k}</td>"),12)
                self.assertEqual(h.plan(h.ENGLISH[i],NOW.date()).kind,"wait" if i else "pace")
        st.cache_data.clear()

    def test_same_month_summary(self):
        from nyc311.ui.handling_ui import borough_summaries
        q=replace(Q,periods=DATES[3:5],names=NAMES[:2],zh=True)
        cells={(b,k,d):C(n,n,n-int(b=="Queens" and i==1 and k==NAMES[1]))
               for b in AREAS[:2] for k in q.names
               for i,(d,_) in enumerate(q.periods)
               for n in [100+i*(5 if b=="Brooklyn" else 4 if k==NAMES[1] else -4)]}
        rows=h.compare(q,cells,NOW)
        self.assertEqual(rows[0].area,"Queens")
        brook,queens,empty=borough_summaries(q,rows)
        self.assertIn("合计增加 10 条",brook)
        self.assertEqual(brook.count("结案率持平"),2)
        self.assertIn("未增加，数量持平",queens)
        self.assertIn("未增加，减少 4 条",queens)
        self.assertIn("结案率下降",queens)
        self.assertIn("两期均无请求",empty)

    def test_question_counts(self):
        for text,n in [("6 个完整月，三件事",3),("3个问题",3),("两个追问",2),
                       ("three follow-up questions",3),("one question",1),("过去 6 个月",1)]:
            self.assertEqual(h.question_count(text),n)
        with self.assertRaises(h.a.QueryError):
            h.question_count("11件事")
        pair=h.Comparison("Bronx","Parking",DATES[0][0],DATES[1][0],C(50,50,50),C(80,80,72),True)
        other=replace(pair,name="Noise")
        later=replace(pair,first=pair.second,second=DATES[2][0])
        self.assertEqual(h.priorities([pair,later,other,replace(other,mature=False)],4),(pair,other,later))

    @patch("nyc311.data.api.category_counts",return_value={})
    def test_three_followups(self,counts):
        def model(prompt,text,schema):
            if "q1" in schema["properties"]:
                return dict.fromkeys(schema["properties"],"A")
            return fixture_model(prompt,text,schema)
        def data(q,now):
            return {(b,k,d):C(50+i,50,49) for b in q.areas for k in q.names for i,(d,_) in enumerate(q.periods)}
        st.cache_data.clear()
        with patch("nyc311.ai.nyc311_qwen.structured",side_effect=model),patch("nyc311.ui.handling_ui.load",side_effect=data),patch("nyc311.ui.case_ui.now",return_value=NOW):
            at=AppTest.from_file("../app.py",default_timeout=45).run()
            at.session_state["views"]="Ask AI"
            at.run()
            question=list(h.CARDS.values())[0].replace("Brooklyn 和 Queens","Bronx 和 Manhattan")
            for word,n in [("三",3),("一",1)]:
                body=ask(at,question.replace("一件事",word+"件事"))
                self.assertEqual(body.split("向处理部门追问")[-1].split("</section>")[0].count("？"),n)
        st.cache_data.clear()
