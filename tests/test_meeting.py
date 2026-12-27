from datetime import datetime
from unittest import TestCase
from unittest.mock import patch
import json
import re
from nyc311.analytics import civic as c
from nyc311.ai import meeting as m

NOW=datetime(2026,12,26,15,30)
EN="给我一份 Brooklyn 11 月的英文社区会议简报。重点是长期未结案，开场约 30 秒，再给我一句会上可以直接问的话。"
BI="Prepare a bilingual community brief for Brooklyn in November. Focus on long-open requests and include one question for the meeting."
DATA=({"Parking":100},{"Parking":95,"Noise":12},{"Noise":6})
def generate(text,model=True):
    q=c.parse(text,NOW.date())
    return m.build(q,NOW,*DATA,text,model)

def first(prompt,text,schema):
    return {key:value["enum"][0] for key,value in schema["properties"].items()}

class Meeting(TestCase):
    @patch("nyc311.ai.nyc311_qwen.structured",side_effect=first)
    def test_same_data(self,llm):
        en,failed=generate(EN)
        self.assertFalse(failed)
        both,failed=generate(BI)
        self.assertEqual(en,both[:1])
        self.assertEqual(len(both),2)
        a,b=[m.export([v]) for v in both]
        self.assertCountEqual(re.findall(r"\d+",a.replace("November","11")),re.findall(r"\d+",b))
        self.assertEqual((a.count("?"),b.count("？")),(1,1))
        self.assertIn("开场白",b)
        self.assertIn("Key findings",a)
        self.assertIn("2026-11-30",a)
        self.assertIn(str(NOW),b)
        self.assertIn(c.SOURCE,a)
        self.assertEqual(json.loads(llm.call_args.args[1])["long_open"],6)
        self.assertIn("long-open",json.loads(llm.call_args.args[1])["request"])

    @patch("nyc311.ai.nyc311_qwen.structured",side_effect=first)
    def test_preferences(self,llm):
        def opening(t):
            return generate(t)[0][0][2][0][1][0]
        zh="Brooklyn 11 月简报，面向居民，关注长期未结案"
        self.assertIn("街坊",opening(zh))
        self.assertLess(len(opening(zh+"，15 秒")),len(opening(zh)))
        self.assertGreater(len(opening(zh+"，1 分钟")),len(opening(zh)))
        out=m.export(generate("Prepare a Chinese brief for Brooklyn in November about long-open cases by agency.")[0])
        self.assertIn("按负责部门",out)
        self.assertNotIn("Opening",out)
        self.assertIn("主要发现",out)

    @patch("nyc311.ai.nyc311_qwen.structured")
    def test_free_and_errors(self,llm):
        free,failed=generate(c.EXAMPLES[2],False)
        self.assertFalse(failed)
        self.assertIn("Questions for follow-up",m.export(free))
        llm.assert_not_called()
        for error in (TimeoutError(),c.a.QueryError("offline"),None):
            llm.side_effect=error
            llm.return_value={"lead":"fake"}
            result,failed=generate(BI)
            self.assertTrue(failed)
            self.assertEqual(result,generate(BI,False)[0])
            self.assertNotIn("Opening",m.export(result))

    @patch("nyc311.ai.nyc311_qwen.structured",side_effect=first)
    def test_separate_counts(self,llm):
        for request in (c.EXAMPLES[2],c.ENGLISH[2],BI.replace("one question","two questions"),
                        "给我一份 Brooklyn 11 月中英双语简报，写三条重点和2个值得跟进的问题。"):
            for model in (True,False):
                versions,failed=generate(request,model)
                self.assertFalse(failed)
                for version in versions:
                    blocks=dict(version[2])
                    findings=blocks.get("Key findings",blocks.get("主要发现"))
                    self.assertEqual(len(findings),3)
                    questions=version[2][2 if model else -1][1]
                    self.assertEqual(len(set(questions)),2)
                    text=m.export([version])
                    self.assertEqual(text.count("?")+text.count("？"),2)
                    self.assertIn("2. "+questions[1],text)
        self.assertIsNone(m.requested_questions("11 月简报，30 秒，三条重点"))
        self.assertEqual(m.requested_questions("三条重点和一个问题"),1)
        self.assertEqual(m.requested_questions("three findings and four follow-up questions"),4)
