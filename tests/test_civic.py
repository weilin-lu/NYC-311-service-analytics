from datetime import datetime,date,timedelta
import os
import unittest
from unittest.mock import patch
import streamlit as st
from streamlit.testing.v1 import AppTest
from nyc311.data import api
from nyc311.analytics import civic as c
from tests.test_ai import ask,html

NOW=datetime(2026,12,23,12)
TODAY=NOW.date()
OCT=(date(2026,10,1),date(2026,10,31))
NOV=(date(2026,11,1),date(2026,11,30))
TASKS=[c.parse(t,TODAY) for t in c.EXAMPLES]
ROW=dict(unique_key="700",status="Assigned",created_date="2026-11-01T08:00:00",agency="DOB",borough="QUEENS",complaint_type="Building/Use")


class Civic(unittest.TestCase):
    def test_examples(self):
        for text,q in zip(c.ENGLISH,TASKS):
            self.assertEqual(c.parse(text,TODAY),c.replace(q,zh=False))
        f,r,b=TASKS
        self.assertEqual(f,c.Task("follow","Brooklyn",(TODAY-timedelta(days=90),TODAY-timedelta(days=1)),None,("Noise - Residential",),strict=True))
        self.assertEqual(r,c.Task("review","Queens",NOV,OCT))
        self.assertEqual(b,c.Task("brief","Brooklyn",NOV,OCT,zh=False))
        self.assertIsNone(c.parse("Compare noise in Brooklyn and Queens over the last six months",TODAY))

    def test_custom(self):
        f=c.parse("列出 Queens 2026-08-01 至 2026-09-30 创建的违停未结案满 45 天的 20 条",TODAY)
        self.assertEqual((f.current,f.days,f.limit,f.names),((date(2026,8,1),date(2026,9,30)),45,20,("Illegal Parking",)))
        r=c.parse("Queens 2026 年 8 月和 10 月优先核查清单，未结案满 60 天",TODAY)
        self.assertEqual((r.baseline,r.current,r.days),((date(2026,8,1),date(2026,8,31)),OCT,60))
        self.assertEqual(c.drill(r,"A").current,r.current)
        self.assertEqual(c.parse("Brooklyn 上个月的中文简报",TODAY).zh,True)
        self.assertTrue(c.too_recent(c.parse("Queens 本月优先核查",TODAY),NOW))
        self.assertIn("created_date <=",c.clause(r,NOW))
        self.assertNotIn("'CLOSED'",c.clause(r,NOW))
        with patch("nyc311.data.api._get",return_value=[]) as query:
            self.assertEqual(c.follow(f,NOW),[])
            self.assertEqual(query.call_args.kwargs["limit"],20)
            self.assertEqual(query.call_args.kwargs["order"],"created_date ASC,unique_key ASC")

    def test_priority_and_brief(self):
        self.assertEqual(c.priorities({"a":5,"c":1,"d":8},{"a":7,"b":5,"c":2,"d":6,"e":100},{"a":2,"b":2,"c":3,"d":9}),
                         [("c",1,2,1,3),("b",0,5,5,2),("a",5,7,2,2)])
        self.assertFalse(c.priorities({},{"a":4},{}))
        facts=c.findings(TASKS[2],{"a":12},{"A":10},{"A":2},NOW)
        self.assertEqual(len(facts),3)
        self.assertFalse(c.findings(TASKS[2],{},{},{},NOW))
        with patch("nyc311.ai.nyc311_qwen.structured",return_value={"lead":"open","next":"volume","questions":["Which cases remain open?","What changed?"]}):
            self.assertEqual(c.organize(facts,False,True)[0][0],facts["open"])

    @patch("nyc311.data.api.category_counts",side_effect=lambda s,e,b:{"Building/Use": 10 if s.month==10 else 12})
    @patch("nyc311.ui.case_ui.now",return_value=NOW)
    @patch("nyc311.ui.civic_ui.cached_open",return_value={"Building/Use":2})
    @patch("nyc311.ui.civic_ui.cached_follow",return_value=[dict(ROW,age=52)])
    @patch("nyc311.ui.civic_ui.cached_parse",side_effect=lambda text,q:q)
    @patch("nyc311.ai.nyc311_qwen.structured",side_effect=c.a.QueryError("offline"))
    def test_drill_and_failure(self,llm,parse,follow,aged,now,counts):
        st.cache_data.clear()
        at=AppTest.from_file("../app.py",default_timeout=40).run()
        at.session_state["views"]="Ask AI"
        at.run()
        with patch("nyc311.ui.civic_ui.resolve",return_value=TASKS[1]):
            ask(at,c.EXAMPLES[1])
        next(b for b in at.button if b.label=="View follow-up list").click().run()
        self.assertEqual(follow.call_args.args,(c.drill(TASKS[1],"Building/Use"),NOW))
        self.assertIn("700",html(at.tabs[3]))
        follow.return_value=[]
        ask(at,c.EXAMPLES[0])
        self.assertTrue(at.info)
        with patch("nyc311.ui.civic_ui.resolve",return_value=TASKS[2]):
            body=ask(at,c.EXAMPLES[2])
        self.assertTrue(at.warning)
        self.assertIn("Key findings",body)
        self.assertTrue(any(b.label=="Retry brief" for b in at.button))
        self.assertIn(c.SOURCE,at.code[0].value)


@unittest.skipUnless(os.getenv("LIVE"),"Official data audit")
class Audit(unittest.TestCase):
    def test_review(self):
        q=TASKS[1]
        now=datetime.now(api.NY).replace(tzinfo=None,microsecond=0)
        rows=c.priorities(api.category_counts(*OCT,q.area),api.category_counts(*NOV,q.area),c.long_counts(q,now))
        name,x,y,d,n=next(row for row in rows if row[0]=="Building/Use")
        for period,count in ((OCT,x),(NOV,y)):
            raw=api._get(select="unique_key,created_date,status,complaint_type,borough,agency",
                         where=api.where(*period,"Queens")+" AND complaint_type='Building/Use'",limit=5000)
            self.assertEqual(len(raw),count)
        active=sorted((r for r in raw if r.get("status","").upper() in c.cases.OPEN and
                       (now-datetime.fromisoformat(r["created_date"])).days>=30),key=lambda r:(r["created_date"],r["unique_key"]))
        self.assertEqual(len(active),n)
        follow=c.follow(c.drill(q,name),now)
        self.assertEqual([r["unique_key"] for r in active[:10]],[r["unique_key"] for r in follow])
        print(now,name,x,y,d,n,follow[0])


class Grounding(unittest.TestCase):
    def test_slots(self):
        for text in c.EXAMPLES+c.ENGLISH:
            task=c.parse(text,TODAY)
            raw=dict(task=task.kind,area=task.area,category=" + ".join(task.names) or "All",
                     language="zh" if task.zh else "en",threshold=str(task.days),rows=str(task.limit),dates="relative")
            with patch("nyc311.ai.nyc311_qwen.structured",return_value=raw):
                self.assertEqual(c.parse(text,TODAY,model=True),task)
                raw["area"]="unsupported"
                with self.assertRaises(c.a.QueryError):
                    c.parse(text,TODAY,model=True)

    def test_status_boundary(self):
        q=c.parse("Brooklyn 跟进清单",TODAY)
        self.assertEqual((q.days,q.limit,q.names),(30,10,()))
        row=dict(ROW,created_date=(NOW-timedelta(days=30)).isoformat())
        with patch("nyc311.data.api._get",return_value=[row]):
            self.assertEqual(c.follow(q,NOW)[0]["age"],30)
            with self.assertRaises(api.APIError):
                c.follow(c.replace(q,strict=True),NOW)
            for status in ("Closed","Other",None):
                row["status"]=status
                with self.assertRaises(api.APIError):
                    c.follow(q,NOW)

    @patch("nyc311.data.api.category_counts",return_value={})
    @patch("nyc311.ui.case_ui.now",return_value=NOW)
    @patch("nyc311.ui.civic_ui.cached_open")
    def test_too_recent(self,opened,now,counts):
        st.cache_data.clear()
        at=AppTest.from_file("../app.py",default_timeout=40).run()
        at.session_state["views"]="Ask AI"
        at.run()
        with patch("nyc311.ui.civic_ui.resolve",return_value=c.parse("Queens 本月优先核查清单",TODAY)):
            ask(at,"Queens 本月优先核查清单")
        self.assertIn("调低阈值",at.info[0].value)
        opened.assert_not_called()

    @patch("nyc311.ai.nyc311_qwen.structured",return_value={"lead":"open","next":"volume","questions":["How many were open at month end?","What should agencies check?"]})
    def test_reject_changed_reference_time(self,model):
        facts=c.findings(TASKS[2],{"x":12},{"x":5},{"x":2},NOW)
        lines,questions=c.organize(facts,False,True)
        self.assertEqual(lines[0],facts["open"])
        self.assertIn("What should agencies check?",questions)
        self.assertNotIn("month end"," ".join(questions))

    @patch("nyc311.ai.nyc311_qwen.structured",return_value={"lead":"category","next":"open","questions":["What's most reported category?","Which agencies should provide an update?"]})
    def test_brief_questions_are_followups(self,model):
        facts=c.findings(TASKS[2],{"x":12},{"x":5},{"x":2},NOW)
        _,questions=c.organize(facts,False,True)
        self.assertNotIn("What's most reported category?",questions)
        self.assertIn("Which agencies should provide an update?",questions)
        self.assertEqual(len(questions),2)
