"""Offline controls for the paired release, Codex and recovery experiments."""
from copy import deepcopy
from html.parser import HTMLParser
import json
from pathlib import Path
import tempfile
import unittest

import bench_client
import report_alpha6
from index_ir import index
from verify_release import DIRECT_MARKERS, PLATFORM_MARKERS, check_index, check_provider
from check_alpha6 import connections, direct_reads, direct_repair, local_quick, residency, standalone

from check_alpha6 import LAB, barriers, check_models, context, guest_probes, login, paired, preflight, queries, read, warm


class RecordedComparisons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = context()

    def test_direct_reads(self):
        report=json.loads((LAB/"decisions/report.json").read_bytes())
        result=direct_reads(self.ctx,report)
        self.assertEqual([result[k]["requests"] for k in ("single","group","read","focus")],[5,2,2,1])
        for mode in result:
            changed=deepcopy(report)
            changed["trials"][mode]["bodies"][0]-=1
            with self.assertRaises(ValueError):
                direct_reads(self.ctx,changed)

    def test_standalone(self):
        data=json.loads((LAB/"standalone.json").read_bytes())
        standalone(data,self.ctx)
        for call in ("socket","execve","connect"):
            bad=deepcopy(data)
            bad["cases"][6]["observed"].append(call)
            with self.assertRaises(ValueError):
                standalone(bad,self.ctx)

    def test_direct_repair(self):
        live=read(LAB/"direct/fix.jsonl")
        report=json.loads((LAB/"direct/report.json").read_bytes())
        direct_repair(self.ctx,report,live)
        for key,value in [("patch","0"*64),("calls",report["calls"][:-1]),("live_login",True)]:
            with self.subTest(key=key),self.assertRaises(ValueError):
                direct_repair(self.ctx,dict(report,**{key:value}),live)
        for key,value in [("input_tokens",84),("checks",2),("codex_invocations",1)]:
            bad=deepcopy(live)
            bad[-1]["receipt"]["usage"][key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):
                direct_repair(self.ctx,report,bad)
        grades=[e for e in live if e.get("operation")=="evidence"]
        with self.assertRaises(ValueError):
            direct_repair(self.ctx,report,[e for e in live if e!=grades[1]])

    def test_local_only(self):
        rows=read(LAB/"quick-local.jsonl")
        local_quick(rows,self.ctx)
        with self.assertRaises(ValueError):
            local_quick([dict(rows[0],clients=["external"]),*rows[1:]],self.ctx)
        with self.assertRaises(ValueError):
            local_quick(rows[:5]+rows[6:],self.ctx)

    def test_paired(self):
        rows = read(LAB/"paired.jsonl")
        result = paired(rows,self.ctx)
        self.assertEqual(result["repair"]["control"]["process_us"]["n"],100)
        for name,key,value in (
            ("search","checker","0"*64),("large","process_ns",1),("reads","pages",2),
            ("repair","patch","1"*64),("repair-wide","base",self.ctx["repairs"]["repair"][0]),
            ("repair","checks",2),("repair-wide","to_eligible_us",0),("mcp","references",[]),
            ("session","pss_kib",0),("session","task",rows[1]["task"]),
        ):
            with self.subTest(case=name,key=key):
                copy = list(rows)
                i = next(i for i,r in enumerate(rows) if r.get("name")==name and r["trial"]==23)
                copy[i] = {**rows[i],key:value}
                with self.assertRaises(ValueError):
                    paired(copy,self.ctx)
        for altered in (rows[:1]+rows[2:],rows[:1]+[rows[2],rows[1]]+rows[3:],
                        [dict(rows[0],source={}),*rows[1:]]):
            with self.assertRaises(ValueError):
                paired(altered,self.ctx)

    def test_independent_queries(self):
        rows = read(LAB/"queries.jsonl")
        summary = queries(rows,self.ctx)
        self.assertEqual(summary["group"]["wall_ns"]["n"],100)
        for i,key,value in [(0,"queries",rows[0]["queries"][::-1]),(1,"decisions",2),
                            (2,"references",rows[2]["references"][:-1]),(3,"sha256","0"*64)]:
            altered = list(rows)
            altered[i] = {**rows[i],key:value}
            with self.assertRaises(ValueError):
                queries(altered,self.ctx)

    def test_warm_focus(self):
        rows = read(LAB/"client-focus.jsonl")
        result = warm(rows,self.ctx,"focus")
        self.assertEqual(result["explicit"]["task_ns"]["n"],100)
        self.assertEqual(result["focus"]["task_ns"]["n"],100)
        for key,value in (("trial",3),("focus",False),("candidate","0"*64),("calls",rows[2]["calls"]),
                          ("checks",1),("evidence",[]),("observation","a"*64),("unsubscribe_ns",0)):
            bad = list(rows)
            bad[3] = {**rows[3],key:value}
            with self.assertRaises(ValueError):
                warm(bad,self.ctx,"focus")

    def test_same_client_search(self):
        rows = read(LAB/"client-search.jsonl")
        result = warm(rows,self.ctx,"search")
        self.assertEqual(result["native"]["n"],100)
        self.assertEqual(result["mcp"]["n"],100)
        for field in ("measurements","native"):
            bad = deepcopy(rows[2])
            bad[field]["sha256"] = "0"*64
            with self.assertRaises(ValueError):
                warm([*rows[:2],bad,*rows[3:]],self.ctx,"search")
        self.assertEqual(sum(x for i,x in bench_client.sequence("search",100) if i),50)

    def test_warm_read(self):
        rows = read(LAB/"client-read.jsonl")
        warm(rows,self.ctx,"read")
        for kind in ("native","measurements"):
            bad = list(rows)
            bad[2] = deepcopy(rows[2])
            bad[2][kind]["large"]["bytes"] -= 1
            with self.assertRaises(ValueError):
                warm(bad,self.ctx,"read")
        broken = rows[:2]+rows[3:]
        with self.assertRaises(ValueError):
            warm(broken,self.ctx,"read")
        child = dict(name="bh",exit=-9)
        incident = [*rows[:-1],dict(rows[-1],helpers=[child])]
        self.assertEqual(warm(incident,self.ctx,"read")["helper_failures"],[child])

    def test_require_local_sign_in_confirmation(self):
        data = json.loads((LAB/"login.json").read_bytes())
        login(data,self.ctx)
        for name in ("wrong_issuer","tamper","cancel","timeout","uncertain_revoke","lost","no_plan","sequence_gap"):
            bad = deepcopy(data)
            bad["cases"][name]["exit"] = 0
            with self.assertRaises(ValueError):
                login(bad,self.ctx)
        for name in ("first","concurrent","rotate","ask","fix","disconnected"):
            bad = deepcopy(data)
            bad["cases"][name]["calls"].pop()
            with self.assertRaises(ValueError):
                login(bad,self.ctx)
        with self.assertRaises(ValueError):
            login(dict(data,real_inference=True),self.ctx)

    def test_fail_fast(self):
        rows = read(LAB/"login-timing.jsonl")
        self.assertEqual(preflight(rows,self.ctx)["n"],100)
        for index,key,item in [(5,"trial",3),(4,"first","bad"),(-2,"arm","current"),(-3,"calls",["version"])]:
            modified=list(rows)
            modified[index]={**rows[index],key:item}
            with self.assertRaises(ValueError):
                preflight(modified,self.ctx)
        modified=deepcopy(rows)
        modified[-3]["receipt"]["usage"]["guest_attempts"]=1
        with self.assertRaises(ValueError):
            preflight(modified,self.ctx)

    def test_residency(self):
        rows=read(LAB/"residency.jsonl")
        result=residency(rows,self.ctx)
        self.assertEqual(result["candidate"]["ready"]["Pss_File"]["n"],100)
        for field in ("Pss_Anon","Pss_File","Pss_Shmem"):
            bad=deepcopy(rows)
            bad[11]["cited"][field]+=10
            with self.assertRaises(ValueError):
                residency(bad,self.ctx)

    def test_connection(self):
        rows=read(LAB/"connection.jsonl")
        out=connections(rows,self.ctx)
        self.assertEqual(out["scoped"]["connect_ns"]["n"],100)
        for altered in ([rows[0],rows[2],rows[1],*rows[3:]],rows[:10]+rows[11:],
                        [*rows[:-1],dict(rows[-1],abnormal_exit_trials={})]):
            with self.assertRaises(ValueError):
                connections(altered,self.ctx)

    def test_guest_observations(self):
        data = json.loads((LAB/"guest-probes.json").read_bytes())
        guest_probes(data,self.ctx)
        for index,key,value in ((0,"runner","unexpected"),(1,"status","verified"),(2,"guest_attempts",2)):
            altered = deepcopy(data)
            altered["trials"][index][key]=value
            with self.assertRaises(ValueError):
                guest_probes(altered,self.ctx)

    def test_failed_sync_never_grants_delivery(self):
        data = json.loads((LAB/"barriers.json").read_bytes())
        barriers(data,self.ctx)
        for index,item in enumerate(data["runs"]):
            if item["fault"]:
                for key in ("review","live"):
                    altered = deepcopy(data)
                    altered["runs"][index][key] = [0,"verified"]
                    with self.assertRaises(ValueError):
                        barriers(altered,self.ctx)
        altered = deepcopy(data)
        altered["runs"][2]["truncated"] = 0
        with self.assertRaises(ValueError):
            barriers(altered,self.ctx)

    def test_missing_model_probe(self):
        data = json.loads((LAB/"formal.json").read_bytes())
        check_models(data)
        for engine in data.values():
            del engine["models"]["ReadBarrier"]["counterexamples"]["cached_delivery"]
        with self.assertRaises(ValueError):
            check_models(data)


class ReadbackControls(unittest.TestCase):
    def test_report_is_current_and_self_contained(self):
        ids=set()
        links=set()
        labels=set()
        choices=set()
        class Structure(HTMLParser):
            def handle_starttag(parser,tag,attrs):
                attrs=dict(attrs)
                self.assertFalse(tag in {"script","iframe","embed","object","link","base","form"})
                self.assertFalse("src" in attrs or any(k.startswith("on") for k in attrs))
                if "id" in attrs:
                    self.assertNotIn(attrs["id"],ids)
                    ids.add(attrs["id"])
                if tag=="a":
                    self.assertTrue(attrs["href"].startswith("#"))
                    links.add(attrs["href"][1:])
                if tag=="input":
                    self.assertEqual(attrs["type"],"radio")
                    choices.add(attrs["id"])
                if tag=="label":
                    labels.add(attrs["for"])
        html=(LAB/"report.html").read_text(encoding="utf-8")
        self.assertEqual(html,report_alpha6.render())
        Structure().feed(html)
        self.assertEqual(links,{"top",*[f"s{i}" for i in range(1,9)]})
        self.assertLessEqual(links,ids)
        self.assertEqual(labels,choices)
        self.assertEqual(choices,{"mid","tail"})
        for metric in ("p50","p95"):
            self.assertEqual(html.count(f'class="row {metric}"'),26)
        self.assertEqual(html.count('class="sr"'),104)

    def test_provider_markers(self):
        for label,local in PLATFORM_MARKERS.items():
            platform=label+"-x86_64"
            binary="\0".join((*DIRECT_MARKERS,*local)).encode()
            self.assertFalse(check_provider(platform,binary)["test_markers"])
            with self.assertRaises(ValueError):
                check_provider(platform,binary+b"BOLT_UNIT_PORT")
            for marker in (*DIRECT_MARKERS,*local):
                with self.subTest(marker=marker),self.assertRaises(ValueError):
                    check_provider(platform,binary.replace(marker.encode(),b""))

    def test_chart_reports_both_directions_without_active_content(self):
        faster = dict(n=100,p50=1000000,p95=6000000)
        slower = dict(n=100,p50=2000000,p95=4000000)
        html = report_alpha6.row("Read <file>","A & B",faster,slower,77)
        self.assertNotIn("<file>",html)
        self.assertIn("50.0% less",html)
        self.assertIn("50.0% more",html)
        self.assertEqual(html.count("77 of 100 quicker"),2)
        with self.assertRaises(ValueError):
            report_alpha6.row("Incomplete","",dict(faster,n=99),slower)

    def test_changed_function_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"sample.ll"
            path.write_bytes(b"define i32 @sample() {\n  ret i32 1\n}\n")
            with path.open("rb") as source:
                table = index(source,1)
            check_index(path,table,1)
            damaged = table.replace(b"\t0\t",b"\t1\t")
            self.assertNotEqual(damaged,table)
            with self.assertRaises(ValueError):
                check_index(path,damaged,1)
            with self.assertRaises(ValueError):
                check_index(path,table,2)


if __name__=="__main__":
    unittest.main()
