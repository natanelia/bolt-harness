#!/usr/bin/env python3
"""Negative controls for the published evidence audit. Mutate only in-memory copies."""
import base64
import unittest
import check_examples
import finish_trial
from check_performance import DIR, ROOT, TS_LIMIT, audit_exhausted_example, audit_pairs, audit_support, read, summary
from package import check_fingerprint
from report_performance import completed_pairs, mean_differences


class EvidenceChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.support = audit_support()

    def reject(self, change, name="context"):
        rows = read(DIR/f"{name}.jsonl")
        audit_pairs(name,rows,self.support)
        change(rows)
        with self.assertRaises(ValueError):
            audit_pairs(name,rows,self.support)

    def test_build_binds_all_inputs_and_guest_profile(self):
        sources = {p.relative_to(ROOT).as_posix():p.read_bytes() for p in (ROOT/"src").rglob("*") if p.is_file()}
        for name in ("Cargo.toml","Cargo.lock","build.rs","guest/suite.mjs","guest/suite.py"):
            sources[name] = (ROOT/name).read_bytes()
        image = self.support["runners"]["candidate"]
        expected = self.support["checkers"]["candidate"]
        for name in sources:
            modified = {**sources,name:sources[name]+b"\n"}
            self.assertNotEqual(check_fingerprint(modified,image,True)[1],expected)
        self.assertNotEqual(check_fingerprint(sources,image,False)[1],expected)
        self.assertNotEqual(check_fingerprint(sources,self.support["runners"]["control"],True)[1],expected)
        with self.assertRaises(ValueError):
            check_fingerprint({**sources,"src/unknown.rs":b""},image,True)

    def test_lost_trial(self):
        self.reject(lambda r:r.pop(5))

    def test_unrecorded_warmup(self):
        self.reject(lambda r:r[1].update(warmup=False))

    def test_lost_attempt_keeps_its_deadline_and_no_latency(self):
        rows = read(DIR/"typescript.jsonl")
        values = audit_pairs("typescript",rows,self.support)
        missing, = [r for r in rows if r.get("interrupted")]
        self.assertEqual(missing,finish_trial.preserved()[-1])
        self.assertIsNone(missing["process_us"])
        self.assertEqual(values["control"]["all_elapsed_us"]["n"],TS_LIMIT-1)
        self.assertEqual(values["candidate"]["all_elapsed_us"]["n"],TS_LIMIT)
        self.assertLessEqual(len(list(completed_pairs(rows[3:-1]))),TS_LIMIT-1)
        self.assertEqual(summary([missing])["control"]["charged_us"],180_000_000)

    def test_forbid_another_interruption(self):
        self.reject(lambda r:r[25].update(interrupted=True),"typescript")
        self.reject(lambda r:r[5].update(interrupted=True),"agent")

    def test_preserve_prefix_and_partner(self):
        self.reject(lambda r:r[23].update(process_us=r[23]["process_us"]+1),"typescript")
        self.reject(lambda r:r[24].update(process_us=180_000_000),"typescript")
        self.reject(lambda r:r[24].pop("interrupted"),"typescript")
        self.reject(lambda r:r[24].update(effect="0"*32),"typescript")

    def test_resume_only_at_next_pair(self):
        self.reject(lambda r:r[-1].pop("continuation"),"typescript")
        self.reject(lambda r:r[-1]["continuation"].update(first_pair=11),"typescript")
        self.reject(lambda r:r[-1]["continuation"].update(shortened=False),"typescript")
        self.reject(lambda r:r[-1]["continuation"].update(completed_through=100),"typescript")
        self.reject(lambda r:r[25].update(started_ms=0),"typescript")
        self.reject(lambda r:r[25].update(task=r[24]["task"]),"typescript")
        self.reject(lambda r:r[-1].update(continuation={}),"agent")

    def test_interruption_records_require_intact_frames_and_teardown(self):
        folder = finish_trial.LAB
        encoded = (folder/"journal.b64").read_bytes()
        raw = base64.b64decode(encoded)
        for broken in (raw[:-1],raw[:5]+bytes([raw[5]^1])+raw[6:]):
            with self.assertRaises(ValueError):
                finish_trial.journal_records(base64.b64encode(broken))
        start, intent = finish_trial.journal_records(encoded)
        events = read(folder/"guest.jsonl")
        explain, = read(folder/"explain.jsonl")
        before = read(folder/"prefix.jsonl")[1]
        with self.assertRaises(ValueError):
            finish_trial.observe_loss(start,intent,events[:-1],explain,before)
        with self.assertRaises(ValueError):
            finish_trial.observe_loss(start,intent,events,{**explain,"status":"verified","exit":0},before)
        events[-1]["Actor"]["Attributes"]["org.bolt.effect"] = "0"*32
        with self.assertRaises(ValueError):
            finish_trial.observe_loss(start,intent,events,explain,before)

    def test_duplicate_task(self):
        self.reject(lambda r:r[6].update(task=r[5]["task"]),"ask")

    def test_wrong_working_files(self):
        self.reject(lambda r:r[0].update(project="0"*64),"ask")

    def test_reversed_order(self):
        self.reject(lambda r:r[3].update(arm=r[4]["arm"]))

    def test_changed_patch(self):
        self.reject(lambda r:r[5].update(patch="a"*64))

    def test_old_revision(self):
        self.reject(lambda r:r[5].update(revision=r[5]["base"]))

    def test_known_wrong_observation_on_both_builds(self):
        def change(rows):
            for row in rows[1:-1]:
                row["observable"][1] = row["observable"][0]
        self.reject(change)

    def test_unmeasured_memory(self):
        self.reject(lambda r:r[5].update(pss_sample_kib=None))

    def test_incorrect_tail(self):
        self.reject(lambda r:r[-1]["summary"]["control"]["process_us"].update(p95=1))

    def test_ignored_charge(self):
        self.reject(lambda r:r[-1]["summary"]["candidate"].update(charged_us=0))

    def test_client_total_does_not_equal_timed_parts(self):
        self.reject(lambda r:r[5].update(thread_us=0),"codex")

    def test_wrong_codex_answer_on_both_builds(self):
        def change(rows):
            for row in rows[1:-1]:
                row["observable"].reverse()
        self.reject(change,"codex")

    def test_wrong_contract(self):
        self.reject(lambda r:r[4].update(contract="0"*64),"agent")

    def test_missing_task_id(self):
        self.reject(lambda r:r[4].pop("task"),"agent")

    def test_blocked_result_retains_its_trace_without_a_grade(self):
        def blocked(rows):
            return next(r for r in rows if r.get("pair")==20 and r.get("arm")=="control")
        self.reject(lambda r:blocked(r).update(reasons=[]),"typescript")
        self.reject(lambda r:blocked(r)["observable"].append("a"*64),"typescript")
        self.reject(lambda r:blocked(r)["spans"][-1]["metrics"].update(driver_exit=0),"typescript")
        def forge(rows):
            # Copy a different verified control result, keep the target's ID and position,
            # then recompute all summary statistics. The retained refusal must win.
            lost = blocked(rows)
            good = next(r for r in rows if r.get("arm")=="control" and r["status"]=="verified")
            lost.update({**good,**{key:lost[key] for key in ("pair","position","warmup","task")}})
            rows[-1]["summary"] = summary(rows[3:-1])
        self.reject(forge,"typescript")

    def test_incomplete_example_observations(self):
        data = read(DIR/"agent.jsonl")
        receipt = read(DIR/"examples"/"agent-candidate.jsonl")[-1]["receipt"]
        check_examples.verify("agent","candidate",receipt,self.support,data)
        # The summary still says every case passed. Replacing just the
        # observed body must invalidate that claim.
        receipt["after"]["observed_digest"] = receipt["before"]["observed_digest"]
        with self.assertRaises(ValueError):
            check_examples.verify("agent","candidate",receipt,self.support,data)

    def test_example_checker_tracks_the_exact_selection(self):
        data = read(DIR/"agent.jsonl")
        receipt = read(DIR/"examples"/"agent-candidate.jsonl")[-1]["receipt"]
        # A claimed revision with matching observations still needs the same selection.
        for row in data[3:-1]:
            row["base"] = "0"*64
        with self.assertRaises(ValueError):
            check_examples.verify("agent","candidate",receipt,self.support,data)

    def test_extra_timeout_is_inconclusive(self):
        rows = read(DIR/"typescript.jsonl")
        receipt = read(DIR/"examples"/"typescript-control.jsonl")[-1]["receipt"]
        trace = read(DIR/"examples"/"typescript-control.trace.jsonl")
        audit_exhausted_example(rows,self.support,receipt,trace)
        receipt["after"] = receipt["before"]
        trace[-1]["receipt"] = receipt
        with self.assertRaises(ValueError):
            audit_exhausted_example(rows,self.support,receipt,trace)

    def test_missing_vm(self):
        def omit(rows):
            ok = next(r for r in rows[1:-1] if r["status"] == "verified")
            ok["spans"].pop()
        self.reject(omit,"agent")

    def test_lost_frames_cannot_verify(self):
        def truncate(rows):
            ok = next(r for r in rows[1:-1] if r["status"] == "verified")
            ok["spans"][1]["metrics"]["truncated"] = True
        self.reject(truncate,"javascript")

    def test_skip(self):
        def skip(rows):
            ok = next(r for r in rows[1:-1] if r["status"] == "verified")
            ok["skips"][1] = 1
        self.reject(skip,"typescript")

    def test_never_drop_unsuccessful_attempts(self):
        failed = dict(arm="candidate",status="blocked",process_us=650)
        good = dict(arm="control",status="verified",process_us=300)
        result = summary([failed,good])
        self.assertEqual(result["candidate"]["charged_us"],180_000_000)
        self.assertEqual(result["candidate"]["verified"],0)
        self.assertEqual(result["candidate"]["all_elapsed_us"]["p50"],650)
        self.assertIsNone(result["candidate"]["process_us"])
        self.assertEqual(result["control"]["charged_us"],300)

    def test_decomposition_uses_host_times_and_matched_pairs(self):
        def trial(arm,wall,vm,cpu):
            timing = dict(qemu_elapsed_us=vm*500_000, qemu_cpu_us=cpu*500_000,
                          guest_driver_us=740_000_000)
            return dict(arm=arm, status="verified", process_us=wall*1_000_000,
                        spans=[dict(metrics=timing),dict(metrics=timing)])
        rows = [trial("candidate",12,6,7),trial("control",17,14,15),
                trial("control",20,15,14),dict(arm="candidate",status="blocked"),
                trial("control",30,22,20),trial("candidate",15,8,6)]
        pairs = list(completed_pairs(rows))
        self.assertEqual(len(pairs),2)
        self.assertEqual(mean_differences(pairs),(-10,-11,1,-11))


if __name__ == "__main__":
    unittest.main()
