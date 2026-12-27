"""Fixed-clock contract tests plus an opt-in independent NYC records check."""
from collections import Counter, defaultdict
from datetime import date,datetime,timedelta
import os
import sqlite3
import unittest
from unittest.mock import patch

import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

from nyc311.data import api
from nyc311.analytics import cases
from nyc311.data import case_times

NOW = datetime(2026,12,23,12)
SCOPE = (date(2026,9,24),date(2026,12,22),None)


class FixtureTests(unittest.TestCase):
    def setUp(self):
        # Evaluate the production filters and aggregation against local records.
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        for field,part in zip(("d","hh","mm","ss"),("day","hour","minute","second")):
            db.create_function("date_extract_"+field,1,lambda d,p=part:getattr(datetime.fromisoformat(d),p))
        db.create_function("date_trunc_ym",1,lambda d:d[:7]+"-01")
        db.execute("CREATE TABLE records(unique_key,created_date,closed_date,status,complaint_type,agency,borough)")
        for i,(status,age,hours) in enumerate([
            ("Open",30,None),("In Progress",29,None),("Closed",70,48),("Closed",65,None),
            ("CLOSED",40,-1),("closed",35,0),("Unspecified",80,None),(None,31,None),
            ("Assigned",60,None),("Pending",33,-2),("New status",45,None),("Closed",91,5)
        ]):
            created = NOW - timedelta(days=age)
            finish = created + timedelta(hours=hours) if hours is not None else None
            db.execute("INSERT INTO records VALUES(?,?,?,?,?,?,?)",
                       (str(i),created.isoformat(timespec="milliseconds"),finish.isoformat(timespec="milliseconds") if finish else None,
                        status,"Noise","DEP","QUEENS"))
        def get(select,where,group=None,order=None,limit=1000,offset=0):
            sql = f"SELECT {select} FROM records WHERE {where}"
            if group:
                sql += " GROUP BY "+group
            if order:
                sql += " ORDER BY "+order
            return [dict(r) for r in db.execute(sql+" LIMIT ? OFFSET ?",(limit,offset))]
        mock=patch("nyc311.data.api._get",side_effect=get)
        mock.start()
        self.addCleanup(mock.stop)

    def test_status_and_duration(self):
        self.assertEqual(cases.status_counts(*SCOPE),(4,4,3))
        self.assertEqual(api.close_stats(*SCOPE,(),closed_only=True),(2,24))
        self.assertEqual(api.close_stats(*SCOPE[:2],"Brooklyn",(),closed_only=True),(0,None))
        self.assertEqual(cases.default_range(NOW.replace(tzinfo=api.NY)),SCOPE[:2])

    def test_flags(self):
        for mode,days,want in [(0,30,{3,4,8,9}),(1,30,{8,9}),(2,30,{3,4,9}),
                               (1,60,set()),(1,90,set())]:
            clause = cases.flag_filter(*SCOPE,cases.FLAGS[mode],days,NOW)
            self.assertEqual(cases.flag_count(clause),len(want))
            rows = cases.flagged(clause,1)
            self.assertEqual({int(r["unique_key"]) for r in rows},want)
        rows = cases.flagged(cases.flag_filter(*SCOPE,cases.FLAGS[0],30,NOW),1)
        flags = {r["unique_key"]:cases.classify(r,30,NOW) for r in rows}
        self.assertNotIn("0",flags)
        later=NOW+timedelta(seconds=1)
        self.assertEqual(cases.flag_count(cases.flag_filter(*SCOPE,cases.FLAGS[1],30,later)),3)
        self.assertEqual(flags["3"],(None,["Missing closed date"]))
        self.assertEqual(flags["4"],(None,["Closed before created"]))
        self.assertEqual(flags["9"],(33,["Open 30+ days","Closed before created"]))
        earlier=NOW-timedelta(seconds=1)
        self.assertEqual(cases.flag_count(cases.flag_filter(*SCOPE,cases.FLAGS[1],30,earlier)),2)

    def test_raw_times(self):
        row={"status":"Closed","created_date":"2026-09-24T01:57:14.000",
             "closed_date":"09/24/2026 02:57:14 AM"}
        self.assertEqual(case_times.check(row).hours,1)
        self.assertEqual(cases.classify(row,30,NOW),(None,[]))
        row["closed_date"]="2026-09-24T05:57:14Z"
        self.assertEqual(case_times.check(row).hours,0)
        for stamp,reason in [("2026-09-24T01:57:00.000","Closed before created"),
                             (None,"Missing closed date"),("bad date","Unparseable timestamp")]:
            row["closed_date"]=stamp
            self.assertEqual(cases.classify(row,30,NOW),(None,[reason]))
            self.assertIsNone(case_times.check(row).hours)
        row.update(status="Open",closed_date=None)
        self.assertEqual(cases.classify(row,30,NOW)[1],["Open 30+ days"])

    def test_no_valid_duration(self):
        with patch("nyc311.data.api._get",return_value=[]):
            self.assertEqual(api.close_stats(*SCOPE,(),closed_only=True),(0,None))

    def test_agency(self):
        self.assertEqual(cases.agencies(*SCOPE),[("DEP",11,["Noise"])])


@unittest.skipUnless(os.getenv("LIVE"),"Requires NYC Open Data")
class OfficialTests(unittest.TestCase):
    def test_brooklyn(self):
        day = date(2026,11,21)
        scope = day,day,"Brooklyn"
        r = requests.get(api.URL,params={"$select":"unique_key,status,created_date,closed_date,agency,complaint_type",
            "$where":"borough='BROOKLYN' AND created_date BETWEEN '2026-11-21' AND '2026-11-21T23:59:59.999'",
            "$limit":50000},timeout=90)
        r.raise_for_status()
        rows=r.json()
        self.assertTrue(0<len(rows)<50000)
        statuses=Counter()
        agencies=defaultdict(Counter)
        durations=[]
        expected=[]
        for row in rows:
            status=(row.get("status") or "").lower()
            active=status in ("open","in progress","assigned","pending","started")
            statuses["active" if active else "closed" if status=="closed" else "unknown"]+=1
            start=datetime.fromisoformat(row["created_date"])
            end=datetime.fromisoformat(row["closed_date"]) if row.get("closed_date") else None
            if status=="closed" and end and end>=start:
                durations.append((end-start).total_seconds())
            if (active and NOW-start>timedelta(days=30)) or (end and end<start) or (status=="closed" and not end):
                expected.append((start,row["unique_key"]))
            agencies[row["agency"]][row.get("complaint_type")]+=1
        self.assertEqual(cases.status_counts(*scope),tuple(statuses[k] for k in ("closed","active","unknown")))
        n,hours=api.close_stats(*scope,(),closed_only=True)
        self.assertEqual(n,len(durations))
        self.assertAlmostEqual(hours,sum(durations)/n/3600,places=6)
        ranked=[(k,sum(c.values()),sorted((x for x in c if x),key=lambda x:(-c[x],x))) for k,c in agencies.items()]
        ranked.sort(key=lambda row:(-row[1],row[0]))
        self.assertEqual(cases.agencies(*scope),ranked)
        clause=cases.flag_filter(*scope,cases.FLAGS[0],30,NOW)
        self.assertEqual(cases.flag_count(clause),len(expected))
        for page in [1,2]:
            self.assertEqual([r["unique_key"] for r in cases.flagged(clause,page)],
                             [k for _,k in sorted(expected)][25*(page-1):25*page])
        for name in ("WATER LEAK", "HEAT/HOT WATER"):
            subset = [r for r in rows if r.get("complaint_type")==name]
            self.assertTrue(subset)
            closed_rows = [r for r in subset if r.get("status")=="Closed"]
            active_rows = [r for r in subset if r.get("status") in ("Open","In Progress","Assigned","Pending","Started")]
            self.assertEqual(cases.status_counts(*scope,(name,)),(len(closed_rows),len(active_rows),
                len(subset)-len(closed_rows)-len(active_rows)))
            samples = [(datetime.fromisoformat(r["closed_date"])-datetime.fromisoformat(r["created_date"])).total_seconds()
                       for r in closed_rows if r.get("closed_date") and r["closed_date"]>=r["created_date"]]
            count,avg = api.close_stats(*scope,(name,),closed_only=True)
            self.assertEqual(count,len(samples))
            self.assertAlmostEqual(avg,sum(samples)/count/3600)
            clause=cases.flag_filter(*scope,cases.FLAGS[0],30,NOW,(name,))
            ids = {r["unique_key"] for r in subset}
            flagged = [key for _,key in sorted(expected) if key in ids]
            self.assertEqual(cases.flag_count(clause),len(flagged))
            self.assertEqual([r["unique_key"] for r in cases.flagged(clause,1)],flagged[:25])
            print(name,len(closed_rows),len(active_rows),count,avg,len(flagged))
        print(len(rows),statuses,n,hours,len(expected),len(ranked))

    def test_page(self):
        st.cache_data.clear()
        at=AppTest.from_file("../app.py",default_timeout=250).run()
        def visit(tab):
            at.session_state["views"]=tab
            at.run()
            self.assertFalse(at.exception)
        def content():
            self.assertFalse(at.exception)
            self.assertFalse(at.error)
            return "".join(e.proto.body for e in at.get("html"))
        visit("Service Performance")
        original=at.session_state.case_scope
        self.assertEqual(original,(*cases.default_range(datetime.now(api.NY)),None))
        day=date(2026,11,21)
        at.selectbox(key="case_area").select("Brooklyn")
        at.date_input(key="case_start").set_value(day)
        at.date_input(key="case_end").set_value(day)
        at.button[0].click().run()
        self.assertEqual(at.session_state.case_scope,(day,day,"Brooklyn"))
        # NYC may update statuses after the fixture date. Check the current snapshot.
        closed,_,_ = cases.status_counts(day,day,"Brooklyn")
        sample,avg = api.close_stats(day,day,"Brooklyn",(),closed_only=True)
        for part in (f"{closed:,}",f"{avg:,.2f} hours",f"{sample:,}","NYPD"):
            self.assertIn(part,content())
        at.button(key="case_next").click().run()
        self.assertIn("26–50",content())
        at.selectbox(key="threshold").set_value(60).run()
        self.assertEqual(at.session_state.case_page,1)
        self.assertNotIn("Open 30+ days",content())
        at.selectbox(key="flag_type").select("Timestamp issues").run()
        self.assertIn(f"{avg:,.2f} hours",content())
        visit("Overview")
        self.assertEqual(at.selectbox(key="area").value,"Citywide")
        visit("Service Performance")
        self.assertEqual(at.selectbox(key="threshold").value,60)
        self.assertEqual(at.selectbox(key="flag_type").value,"Timestamp issues")
        self.assertEqual(at.date_input(key="case_end").value,day)
        at.button[1].click().run()
        self.assertEqual(at.session_state.case_scope,original)
        self.assertEqual(at.selectbox(key="threshold").value,30)
        self.assertEqual(at.selectbox(key="flag_type").value,"All flags")
        self.assertIn("Open 30+ days",content())

    def test_reported_ids(self):
        ids="unique_key IN ('70521082','70526926','70532790')"
        rows=api._get(select="unique_key,status,created_date,closed_date",where=ids)
        self.assertEqual(len(rows),3)
        matched=api._get(select="unique_key",where=ids+" AND "+case_times.INVALID)
        eligible=api._get(select="unique_key",where=ids+" AND "+case_times.CLOSED+" AND "+case_times.VALID)
        self.assertEqual({r["unique_key"] for r in rows if case_times.check(r).issue},
                         {r["unique_key"] for r in matched})
        self.assertEqual({r["unique_key"] for r in rows if case_times.check(r).hours is not None},
                         {r["unique_key"] for r in eligible})
        print(rows)
