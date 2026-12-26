#!/usr/bin/env python3
"""Offline bounded checks and counterexample tests. Each model runs in a fresh directory."""
import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from functools import partial
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

from recorded import recorded, SAMPLES

HERE = Path(__file__).resolve().parent
TS = HERE / "node_modules/tla-ts"
TLC_SHA = "b6cd3c359d6b9f5ee8af6699fb8e0e87606cbbff644954fbe79fd8f4b68da6f7"
SUCCESS = "Model checking completed. No error has been found."
COVERAGE = {"LargeFile": (109, 61, 5), "OrderedPages": (47, 32, 12), "EnginePin": (189, 103, 7), "GateWait": (103, 63, 7), "FrameBudget": (304, 212, 5), "PatchCursor": (141, 111, 9), "BoltAgent": (8069, 5616, 27), "PrivateFork": (478, 322, 10),
            "CleanBoot": (408, 227, 12), "Flush": (285, 156, 10),
            "Citation": (1600, 1200, 6), "GroupRead": (178, 118, 11),
            "ReadBarrier": (333, 185, 10), "SignIn": (144, 88, 5),
            "Direct": (196, 111, 9), "Quota": (83, 66, 17),
            "ReviewGate": (82, 46, 7), "Retention": (403, 213, 6),
            "Launcher": (212, 128, 12), "Acknowledgement": (967, 681, 7),
            "Guidance": (447, 273, 10), "Cleanup": (142, 79, 8),
            "Inverse": (145, 82, 12), "Session": (175, 83, 7),
            "ScanBinding": (369, 194, 5), "SharedPool": (3612, 1092, 10),
            "TaskLauncher": (150, 95, 15), "Regrade": (57, 30, 9),
            "ExtendedFork": (57, 31, 8), "Principal": (128, 70, 6),
            "PathChange": (568, 294, 5), "EarlyReject": (393, 217, 4),
            "LivePage": (224, 118, 8), "GroupRejection": (547, 291, 7),
            "RecentLookup": (821, 471, 5), "ExportPrompt": (73, 41, 10),
            "ReviewNote": (352, 190, 7),
            "LocalStop": (114, 86, 12),
            "LocalReset": (97, 65, 8),
            "RetryOrder": (187, 103, 5),
            "SearchPick": (197, 105, 4),
            "PickGroup": (327, 179, 5),
            "SelectFile": (247, 133, 5), "WitnessChoice": (124, 68, 6),
            "AddonAuthority": (411, 208, 8)}

# Mutate exactly one guard and require the named property to catch the error.
# A parse error, deadlock or incomplete search never passes a control.
MUTANTS = {
    "AddonAuthority": {
        "implicit": ('open == selection = "explicit"', 'open == selection # "invalid"', "Selected"),
        "write": (r'builtin == op \in {"read","checks"}', 'builtin == op # "delegate"', "LocalOnly"),
        "delegate": (r'builtin == op \in {"read","checks"}', 'builtin == op # "write"', "LocalOnly"),
        "outside": (r'builtin /\ gate = "current"', r'builtin /\ gate \in {"current","outside"}', "ReadScope"),
        "stale_read": (r'builtin /\ gate = "current"', r'builtin /\ gate \in {"current","changed"}', "ReadScope"),
        "revoked_read": (r'builtin /\ gate = "current"', r'builtin /\ gate \in {"current","revoked"}', "ReadScope"),
        "overrun": (r'builtin /\ gate = "current"', r'builtin /\ gate \in {"current","exhausted"}', "ReadScope"),
        "other_grant": ('grant == approval = "exact"', 'grant == approval # "missing"', "Bound"),
        "restore_grant": (r'!.grant = a.grant /\ ~crash', '!.grant = a.grant', "Recovered"),
        "unsynced": (r'send == a.intent /\ a.grant', 'send == a.grant', "Durable"),
        "changed_args": (r'a.grant /\ gate = "current"', r'a.grant /\ gate \in {"current","otherArgs"}', "Reauthorized"),
        "revoked_send": (r'a.grant /\ gate = "current"', r'a.grant /\ gate \in {"current","revoked"}', "Reauthorized"),
        "keep_grant": ('!.grant = FALSE', '!.grant = a.grant', "Once"),
        "forget_loss": ('!.pending = reply # "ack"', '!.pending = reply = "crash"', "Uncertain"),
        "repeat_unknown": (r'retry == ~a.pending /\ a.grant', 'retry == a.pending', "Once"),
        "release_unknown": (r'release == review = "current" /\ ~a.pending', 'release == review = "current"', "Held"),
        "unscreened": ('release == review = "current"', 'release == review # "changed"', "Screened"),
        "fabricate_result": ('IF allowed THEN "finish"', 'IF TRUE THEN "finish"', "Origin"),
        "trust_advice": (r'!.verified = release /\ grade', r'!.verified = release /\ (grade \/ claim)', "Independent"),
    },
    "LargeFile": {
        "release_sensitive": ('accept == result = "safe"', 'accept == result # "unavailable"', "Screened"),
        "release_lost": ('accept == result = "safe"', 'accept == result # "sensitive"', "Screened"),
        "legacy_page": (r'allow == f.origin = "cli" /\ ~exact', 'allow == ~exact', "Separate"),
        "restored": ('pair == result = "same"', 'pair == result \\in {"same","restored"}', "Current"),
        "missing_second": ('pair == result = "same"', 'pair == result # "changed"', "Current"),
        "wrong_id": (r'matched == ~f.legacy \/ old', "matched == TRUE", "Exact"),
        "return_new_for_old": ('choice == IF f.legacy THEN "old" ELSE "new"', 'choice == "new"', "Exact"),
        "stale_page": ('THEN IF exact THEN "authorize"', 'THEN IF TRUE THEN "authorize"', "Exact"),
        "ignore_revocation": ('!.shown = permission = "current"', '!.shown = permission # "deadline"', "Authorized"),
        "suppress_all": ('!.shown = permission = "current"', '!.shown = FALSE', "Delivered"),
    },
    "OrderedPages": {
        "two_unsent": ("p.screened = p.sent\n", "p.screened >= p.sent\n", "Capacity"),
        "two_unconsumed": ("p.sent = p.consumed\n    /\\ p' = [p EXCEPT !.sent", "TRUE\n    /\\ p' = [p EXCEPT !.sent", "Capacity"),
        "lost_overlap": ("2 * p.screened + 1", "0", "Carry"),
        "repeat_overlap": ("p.stream * 100 + (IF p.consumed = 1 THEN 45 ELSE 67)", "p.stream * 1000 + (IF p.consumed = 1 THEN 345 ELSE 567)", "Order"),
        "skip_last": ("THEN 45 ELSE 67", "THEN 45 ELSE 6", "Order"),
        "out_of_order": ("THEN 45 ELSE 67", "THEN 67 ELSE 45", "Order"),
        "early_join": ("p.sent = p.consumed\n    /\\ p' = [p EXCEPT !.joined", "TRUE\n    /\\ p' = [p EXCEPT !.joined", "Drained"),
        "skip_join": ("!.joined = TRUE", "!.joined = FALSE", "Joined"),
        "unfinished": ('IF p.failed THEN "done"', 'IF FALSE THEN "done"', "Complete"),
        "keep_reading": ('!.pc = "drain", !.failed = TRUE', '!.pc = "read", !.failed = TRUE', "Stopped"),
        "old_view": ('!.released = status = "same"', '!.released = status # "unavailable"', "Fresh"),
        "missing_view": ('!.released = status = "same"', '!.released = status # "changed"', "Fresh"),
        "no_results": ('!.released = status = "same"', '!.released = FALSE', "Delivered"),
    },
    "EnginePin": {
        "without_sync": ('IF synced THEN "check"', 'IF TRUE THEN "check"', "Durable"),
        "ignore_initial": (r'ok == p.pin /\ observed = "same"', "ok == p.pin", "SameBefore"),
        "accept_lost": ('IF reply = "exact" THEN "start"', 'IF TRUE THEN "start"', "Known"),
        "lose_hold": ('!.create = reply', '!.create = reply, !.pending = reply = "exact"', "Held"),
        "stale_probe": ('allowed == now = "same"', 'allowed == p.pre = "same"', "Fresh"),
        "legacy_removal": (r'bound == p.pin /\ owner = "same"', 'bound == owner = "same"', "Physical"),
        "foreign_removal": (r'target == bound /\ match = "id"', r'target == p.pin /\ match = "id"', "Owner"),
        "wrong_id": (r'target == bound /\ match = "id"', r'target == bound /\ match # "absent"', "Target"),
        "missing_receipt": (r'gone == bound /\ match = "absent" /\ p.mode = "new"', r'gone == bound /\ match = "absent"', "NoInference"),
        "wrong_daemon": ('confirmed == result = "absent"', r'confirmed == result \in {"absent","foreign"}', "Evidence"),
        "empty_label": ('confirmed == result = "absent"', r'confirmed == result \in {"absent","idPresent"}', "Evidence"),
        "empty_id": ('confirmed == result = "absent"', r'confirmed == result \in {"absent","labelPresent"}', "Evidence"),
        "skip_dispatch": (r'!.eligible = confirmed /\ p.sent', '!.eligible = confirmed', "Eligible"),
        "no_teardown": (r'!.eligible = confirmed /\ p.sent', '!.eligible = p.sent', "Eligible"),
        "block_everything": (r'!.eligible = confirmed /\ p.sent', '!.eligible = FALSE', "CleanPath"),
    },
    "GateWait": {
        "forever": ("g.sleeps < 2", "g.sleeps < 3", "Bound"),
        "immediate_refusal": ("g.sleeps < 2", "g.sleeps < 0", "Waits"),
        "ignore_cancel": (r'eligible == ~g.stopped /\ ~g.late', 'eligible == ~g.late', "Timely"),
        "ignore_clock": (r'eligible == ~g.stopped /\ ~g.late', 'eligible == ~g.stopped', "Timely"),
        "double_hold": (r'locked == eligible /\ ~g.held', 'locked == eligible', "Exclusive"),
        "skip_identity": (r'fresh == g.linked /\ sample # "loss"', 'fresh == sample # "loss"', "Identity"),
        "lost_gate": (r'allowed == fresh /\ sample = "ok"', r'allowed == g.linked /\ sample \in {"ok","loss"}', "Identity"),
        "old_sample": (r'allowed == fresh /\ sample = "ok"', r'allowed == fresh /\ sample # "cancel"', "Fresh"),
        "lost_cancel": (r'allowed == fresh /\ sample = "ok"', r'allowed == fresh /\ sample \in {"ok","cancel"}', "Fresh"),
        "old_ledger": ("used == g.live", "used == 0", "Capacity"),
        "spend_margin": ("used + 1 + 1 <= 2", "used + 1 <= 2", "Capacity"),
        "never_admit": (r'grant == allowed /\ fits', "grant == FALSE", "Available"),
    },
    "FrameBudget": {
        "ignore_slots": (r'allowed == f.slot /\ f.room > 3', 'allowed == f.room > 3', "Admission"),
        "empty_body": ('f.room > 3', 'f.room >= 3', "Admission"),
        "unbounded_frame": ('n <= 4', 'TRUE', "Capacity"),
        "lose_checksum": ('2 + n + 1 <= f.room', '2 + n <= f.room', "Capacity"),
        "compare_before_escape": ('n == f.body + Item.chunks[i]', 'n == f.body + 1', "ExactBody"),
        "truncate_input": ('more == i < Len(Item.chunks)', 'more == FALSE', "ExactBody"),
        "copy_prefix": ('ELSE [f EXCEPT !.pc = "done"]', 'ELSE [f EXCEPT !.pc = "done", !.disk = 1]', "RejectClean"),
        "exact_fit_lost": ('2 + n + 1 <= f.room', '2 + n + 1 < f.room', "Progress"),
        "unsynced_send": ('!.sent = durable', '!.sent = outcome # "short"', "Durable"),
        "short_advance": ('!.advanced = durable', '!.advanced = outcome # "unsynced"', "NoAdvance"),
        "skip_dispatch": ('!.sent = durable', '!.sent = FALSE', "Progress"),
    },
    "PatchCursor": {
        "raw_insert": (r'IF local /\ insert THEN p.read', 'IF FALSE THEN p.read', "Reached"),
        "raw_delete": (r'IF local /\ delete THEN Len(p.out)', 'IF FALSE THEN Len(p.out)', "Reached"),
        "repair_import": ('local == p.mode = "local"', 'local == TRUE', "Offsets"),
        "ignore_old": (r'pos == at = p.read /\ dst = Len(p.out)', 'pos == dst = Len(p.out)', "Offsets"),
        "ignore_new": (r'pos == at = p.read /\ dst = Len(p.out)', 'pos == at = p.read', "Offsets"),
        "skip_preimage": ('matches == selected = supplied', 'matches == TRUE', "ExactSource"),
        "drop_bulk": (r'!.out = p.out \o bytes', r'!.out = IF Len(bytes) > 1 THEN p.out ELSE p.out \o bytes', "Reached"),
        "advance_one": ('!.read = p.read + Len(r.before)', '!.read = p.read + (IF r.before = <<>> THEN 0 ELSE 1)', "Reached"),
        "lose_tail": (r'!.accepted = whole /\ agreed', '!.accepted = agreed', "Complete"),
        "trust_bytes": (r'!.accepted = whole /\ agreed', '!.accepted = whole', "Result"),
    },
    "LocalReset": {
        "ignore_error": ('!.latched = signal # "open"', r'!.latched = signal \in {"disconnect","extra"}', "Latched"),
        "borrow_first": ('!.owner = "none"', '!.owner = "first"', "Single"),
        "abort_returns_text": ('p.pc = "finish" /\\ p.returned = "text"', 'p.returned = "text"', "Discarded"),
        "deliver_error": ('p.pc = "finish" /\\ p.returned = "text"', 'p.pc = "finish"', "Discarded"),
        "skip_sync": ('p.latched THEN "sync"', 'p.latched THEN "clear"', "Waited"),
        "skip_clear": ('ok THEN "clear"', 'ok THEN "reset"', "Emptied"),
        "skip_reset": ('ok THEN "reset"', 'ok THEN "abandon"', "Reusable"),
        "sync_error": ('THEN "clear" ELSE "stop"', 'THEN "clear" ELSE "finish"', "FailedClosed"),
        "kv_error": ('THEN "reset" ELSE "stop"', 'THEN "reset" ELSE "finish"', "FailedClosed"),
        "reset_error": ('THEN "abandon" ELSE "stop"', 'THEN "abandon" ELSE "abandon"', "FailedClosed"),
        "sticky_abort": ('!.latched = ~ok', '!.latched = TRUE', "Reusable"),
        "stale_socket": ('!.owner = "next"', '!.owner = "first"', "Single"),
    },
    "LocalStop": {
        "underfunded": ('ok == grant = "ready"',r'ok == grant \in {"ready","noMemory"}',"Permitted"),
        "changed": ('ok == grant = "ready"',r'ok == grant \in {"ready","mismatch"}',"Permitted"),
        "denied": ('ok == grant = "ready"',r'ok == grant \in {"ready","denied"}',"Permitted"),
        "unbound": ('IF ok THEN "first" ELSE "none"','"none"',"Bound"),
        "multiple": ('!.started = IF ok THEN @ + 1','!.started = IF ok THEN @ + 2',"Single"),
        "before": ('IF ok THEN "native" ELSE "reset"','IF ok THEN "native" ELSE "before"',"Stopped"),
        "running": ('IF ok THEN next ELSE "reset"','IF ok THEN next ELSE "before"',"Stopped"),
        "short": ('next == IF p.started = 3','next == IF p.started = 2',"Complete"),
        "duplicate": ('complete == shape','complete == shape = "duplicate" \\/ shape',"Complete"),
        "truncated": ('complete == shape','complete == shape = "truncated" \\/ shape',"Complete"),
        "cancelled": ('complete == shape','complete == shape = "cancelled" \\/ shape',"Complete"),
        "oversize": ('complete == shape','complete == shape = "oversize" \\/ shape',"Complete"),
        "revoked": ('valid == p.message = "one"',r'valid == p.message \in {"one","revoked"}',"Authorized"),
        "invalid": ('valid == p.message = "one"',r'valid == p.message \in {"one","badAction"}',"Authorized"),
        "late": ('!.dispatch = valid','!.dispatch = p.message = "one"',"Authorized"),
        "release": ('!.callback = "none"','!.callback = p.callback',"Cleared"),
        "reuse": ('!.callback = "fresh"','!.callback = "first"',"Fresh"),
    },
    "RetryOrder": {
        "stale": ('[] OTHER -> 0', '[] OTHER -> 3', "Ordered"),
        "disabled": ('prior = "three"', r'prior \in {"three","disabled"}', "Ordered"),
        "other_task": ('prior = "two"', r'prior \in {"two","otherTask"}', "Ordered"),
        "wrong_order": ('n = 3 -> <<3,1,2>>', 'n = 3 -> <<3,2,1>>', "Ordered"),
        "underfunded": ('available >= Len(Full)', 'available > 0', "Capacity"),
        "free_launch": ('IF enough THEN Len(Full)', 'IF enough THEN 1', "Capacity"),
        "repeat": ('t.order[Len(t.seen)+1]', 't.order[1]', "Prefix"),
        "short_green": ('full == Len(next) = Len(Full)', 'full == Len(next) = 1', "Complete"),
        "missing": (r'valid == event \in {"pass","failure"}',r'valid == event \in {"pass","failure","missing"}',"Uncertain"),
        "misbound": (r'valid == event \in {"pass","failure"}',r'valid == event \in {"pass","failure","wrongFile"}',"Uncertain"),
        "revoked": (r'valid == event \in {"pass","failure"}',r'valid == event \in {"pass","failure","revoked"}',"Uncertain"),
        "accept_failure": (r'valid /\ ~failed /\ full',r'valid /\ full',"Accepted"),
        "keep_going": (r'final == ~valid \/ failed \/ full',r'final == ~valid \/ full',"Stop"),
        "normalize_prefix": ('IF full THEN Full ELSE next', 'Full', "Canonical"),
        "permuted_result": ('IF full THEN Full ELSE next','next',"Canonical"),
        "primary_hint": (r'failed /\ member > 1','failed',"NewHint"),
        "sticky_hint": ('THEN member ELSE 0','THEN member ELSE t.order[1]',"NewHint"),
    },
    "SearchPick": {
        "omission": (r'eligible == outcome \in {"two","same"}',r'eligible == outcome \in {"two","same","miss"}',"Complete"),
        "truncate": (r'eligible == outcome \in {"two","same"}',r'eligible == outcome \in {"two","same","truncated"}',"Complete"),
        "private": (r'eligible == outcome \in {"two","same"}',r'eligible == outcome \in {"two","same","private"}',"Complete"),
        "extra": ('IF eligible THEN distinct ELSE <<>>','IF eligible THEN distinct ELSE <<"B">>',"Minimal"),
        "reorder": ('ELSE <<"B","A">>\n       IN','ELSE <<"A","B">>\n       IN',"Ordered"),
        "repeat": ('IF outcome = "same" THEN <<"B">>','IF outcome = "same" THEN <<"B","B">>',"Ordered"),
        "reuse": ('!.pending = FALSE','!.pending = s.pending',"Consumed"),
        "policy": (r'same == event \in {"stable","filteredOut"}',r'same == event \in {"stable","filteredOut","policy"}',"Rechecked"),
        "membership": (r'same == event \in {"stable","filteredOut"}',r'same == event \in {"stable","filteredOut","membership"}',"Rechecked"),
        "other": (r'same == event \in {"stable","filteredOut"}',r'same == event \in {"stable","filteredOut","otherFile"}',"Rechecked"),
        "chosen": (r'same == event \in {"stable","filteredOut"}',r'same == event \in {"stable","filteredOut","selectedBytes"}',"Rechecked"),
        "root": (r'same == event \in {"stable","filteredOut"}',r'same == event \in {"stable","filteredOut","root"}',"Rechecked"),
        "stale": ('kept == shown = "full"',r'kept == shown \in {"full","changedSelected"}',"Unchanged"),
        "partial": ('kept == shown = "full"',r'kept == shown \in {"full","partial"}',"Unchanged"),
        "skip": ('!.focus = IF kept THEN s.stored','!.focus = IF kept THEN <<"B">>',"Narrow"),
        "dispatch": ('!.sent = FALSE','!.sent = kept',"Local"),
    },
    "ReviewNote": {
        "foreign": ('ready == basis = "current"',r'ready == basis \in {"current","foreign"}',"Current"),
        "effect": ('ready == basis = "current"',r'ready == basis \in {"current","effect"}',"Current"),
        "early": ('seen == result = "all"',r'seen == result \in {"all","partial"}',"Complete"),
        "paste": ('valid == key = "fresh"',r'valid == key \in {"fresh","pasted"}',"Explicit"),
        "replay": ('valid == key = "fresh"',r'valid == key \in {"fresh","old"}',"Explicit"),
        "competing": ('ok == status = "synced"',r'ok == status \in {"synced","competing"}',"Prepared"),
        "missed_sync": ('ok == status = "synced"',r'ok == status \in {"synced","directory"}',"Prepared"),
        "changed": ('publish == now = "same"',r'publish == now \in {"same","source"}',"Fresh"),
        "revoked": ('publish == now = "same"',r'publish == now \in {"same","policy"}',"Fresh"),
        "early_read": ('!.locked = publish','!.locked = FALSE',"Withheld"),
        "draft": ('THEN "partial" ELSE "none"','THEN v.choice ELSE "none"',"Withheld"),
        "failed_save": (r'saved == delivered \/ result = "lostAck"','saved == TRUE',"Withheld"),
        "substitute": ('IF saved THEN v.note','IF saved THEN "accept"',"Bound"),
        "lost_ack": ('!.announced = delivered','!.announced = saved',"Acknowledged"),
        "publish": ('!.grant = FALSE','!.grant = TRUE',"NoPromotion"),
        "promote": ('!.verdict = v.verdict','!.verdict = "verified"',"NoPromotion"),
    },
    "PickGroup": {
        "outside": (r'all == peer \in {"code","test","repeat"}', 'all == TRUE', "Members"),
        "tree_pin": (r'valid == result \in {"ok","existingPin"}', r'valid == result \in {"ok","existingPin","treePin"}', "Complete"),
        "over_budget": (r'valid == result \in {"ok","existingPin"}', r'valid == result \in {"ok","aggregate"}', "Complete"),
        "last_missing": (r'valid == result \in {"ok","existingPin"}', r'valid == result \in {"ok","lastMissing"}', "Complete"),
        "partial_output": ('commit == output = "whole"', r'commit == output \in {"whole","prefix"}', "Unchanged"),
        "partial_pin": ('!.pins = IF commit THEN Wanted ELSE {}','!.pins = IF commit THEN Wanted ELSE {"A"}',"Unchanged"),
        "keep_tree": ('!.active = IF commit THEN "files"','!.active = IF FALSE THEN "files"',"Narrow"),
        "extra_file": ('!.files = IF commit THEN Wanted',r'!.files = IF commit THEN Wanted \cup {"B"}',"Narrow"),
        "one_pin": ('!.pins = IF commit THEN Wanted','!.pins = IF commit THEN {"A"}',"PinAll"),
        "promote": ('!.edits = IF commit THEN Rights','!.edits = IF commit THEN Wanted',"LocalRights"),
        "edit_test": ('!.edits = IF commit THEN Rights','!.edits = IF commit THEN (IF p.tree = "edit" THEN Wanted ELSE {})',"LocalRights"),
        "second_changes": (r'update = "B" /\ p.second = "repeat"', 'update = "B"', "Current"),
        "unseen_line": ('allowed == update = "unchanged"',r'allowed == update \in {"unchanged","otherLine"}',"Current"),
        "revocation": ('allowed == update = "unchanged"',r'allowed == update \in {"unchanged","policy"}',"Current"),
    },
    "WitnessChoice": {
        "replace": ('eligible == draft = "one"', r'eligible == draft \in {"one","complete"}', "Reviewed"),
        "ambiguous": ('eligible == draft = "one"', r'eligible == draft \in {"one","many"}', "Reviewed"),
        "denied": ('eligible == draft = "one"', r'eligible == draft \in {"one","denied"}', "Reviewed"),
        "accept_model": (r'allowed == choice \in {"value","null"}', r'allowed == choice \in {"value","model"}', "Developer"),
        "reuse": ('!.pending = FALSE', '!.pending = TRUE', "Once"),
        "read_only": (r'apply == task \in {"check","fix"}', r'apply == task \in {"ask","fix"}', "Task"),
        "changed": ('valid == file = "same"', r'valid == file \in {"same","changed"}', "Current"),
        "revoked": ('valid == file = "same"', r'valid == file \in {"same","revoked"}', "Current"),
        "coerce_null": ('THEN w.supplied ELSE', 'THEN "value" ELSE', "Bound"),
        "store_failed": ('THEN w.supplied ELSE "none"', 'THEN w.supplied ELSE "value"', "Unchanged"),
        "missing": ('passed == result = "pass"', r'passed == result \in {"pass","missing"}', "Supported"),
        "wrong": ('passed == result = "pass"', r'passed == result \in {"pass","wrong"}', "Supported"),
        "prior_answer": ('passed == result = "pass"', r'passed == result \in {"pass","changedAnswer"}', "Supported"),
    },
    "SelectFile": {
        "private": (r'single == tree \in {"read","edit"}','single == TRUE',"OneTree"),
        "outside": (r'member == file \in {"code","check","protected"}','member == TRUE',"Member"),
        "drop_tree_pin": ('allowed == result = "ok"',r'allowed == result \in {"ok","treePin"}',"Input"),
        "unsafe": ('allowed == result = "ok"',r'allowed == result \in {"ok","unsafe"}',"Input"),
        "disconnected": ('apply == seen = "complete"','apply == TRUE',"Visible"),
        "read_to_edit": (r'writable == s.tree = "edit" /\ s.file = "code"','writable == s.file = "code"',"Restricted"),
        "check_to_edit": (r'writable == s.tree = "edit" /\ s.file = "code"','writable == s.tree = "edit"',"Restricted"),
        "pin_absent": ('!.pinned = apply','!.pinned = FALSE',"Exact"),
        "pin_on_failure": ('!.pinned = apply','!.pinned = TRUE',"NoCommit"),
        "keep_tree": ('IF apply THEN "one"', 'IF FALSE THEN "one"',"Exact"),
        "forget_checks": ('!.checks = s.checks','!.checks = FALSE',"Preserve"),
        "stale": ('open == status = "same"',r'open == status \in {"same","differentLine"}',"Dispatch"),
        "revoked": ('open == status = "same"',r'open == status \in {"same","revoked"}',"Dispatch"),
    },
    "ExportPrompt": {
        "other_project": ('admit == basis = "verified"',r'admit == basis \in {"verified","foreign"}',"Eligible"),
        "partial_display": ('prompt == proof = "delivered"', 'prompt == TRUE',"Displayed"),
        "buffered": ('accept == input = "fresh"',r'accept == input \in {"fresh","pasted"}',"FreshKey"),
        "prior_prompt": ('accept == input = "fresh"',r'accept == input \in {"fresh","previous"}',"FreshKey"),
        "changed_review": ('current == state = "same"',r'current == state \in {"same","review"}',"Rebound"),
        "moved_parent": ('current == state = "same"',r'current == state \in {"same","parent"}',"Rebound"),
        "raced_create": (r'start == e.grant /\ dest = "absent"','start == e.grant',"Exclusive"),
        "leak_grant": (r'!.grant = e.grant /\ current','!.grant = e.grant',"NoGrant"),
        "unspent": ('!.uses = e.uses + 1','!.uses = e.uses',"Consumed"),
        "reuse": ('!.uses = e.uses + 1','!.uses = e.uses + 2',"Single"),
        "truncated": ('IF total = 2 THEN','IF total = 1 THEN',"Complete"),
        "mixed": ('valid == result = "same"',r'valid == result \in {"same","mixed"}',"Exact"),
        "no_marker": ('!.marker = valid','!.marker = FALSE',"Sealed"),
    },
    "RecentLookup": {
        "bypass_slot": ('eligible == context /\\ source = request','eligible == TRUE',"Slot"),
        "wrong_policy": (r'status = "same" /\ v.match',r'status = "same"',"Domain"),
        "external_pin": (r'v.match /\ v.old = v.kind', r'v.match /\ (v.old = v.kind \/ v.old = "cli")',"Domain"),
        "names_as_source": (r'v.match /\ v.old = v.kind', r'v.match /\ (v.old = v.kind \/ v.old = "names")',"Domain"),
        "other_grant": (r'v.match /\ v.old = v.kind',r'v.match',"Domain"),
        "ignore_change": ('equal == status = "same"','equal == usable',"Fresh"),
        "missed_walk": ('!.walks = 1,','!.walks = 0,',"Fresh"),
        "unsafe": ('usable == status \\in {"same","changed"}','usable == TRUE',"Screened"),
        "mix_pages": ('v.kind = "names" THEN "done"', 'FALSE THEN "done"',"Pinned"),
        "unchecked_repeat": ('ready == second = "ok"', 'ready == TRUE',"Independent"),
        "skip_reopen": ('!.walks = v.walks + 1','!.walks = v.walks',"Independent"),
        "leak": ('!.content = display /\\ v.kind # "names"','!.content = display',"NamesOnly"),
        "late_deny": ('display == policy = "current"','display == TRUE',"Current"),
    },
    "GroupRejection": {
        "skip_base": ('start == before = "reproduced"','start == TRUE',"BaseReady"),
        "skip_reservation": ('reserved == mode # "underfunded"','reserved == TRUE',"Reserved"),
        "implicit": (r'stop == g.request = "fast" /\ n', r'stop == n',"Authorized"),
        "passing_file": (r'valid /\ first = n /\ consistent', r'valid /\ consistent',"CompleteFile"),
        "partial": (r'n < 3 /\ valid /\ first', r'n < 3 /\ first',"CompleteFile"),
        "shorten_full": (r'first = n /\ consistent', r'first = n',"Original"),
        "no_omission": ('IF stop THEN 3 - n ELSE 0','0',"Accounted"),
        "false_green": ('g.bad # 0 THEN "failed"', 'g.bad # 0 THEN "verified"', "Sound"),
        "stale_gate": (r'current == outcome = "ok" /\ g.valid', 'current == g.valid',"Current"),
        "repeat_pass": (r'agrees == g.parent # "short" \/ g.bad = 1','agrees == TRUE',"Repeat"),
        "false_failure": ('g.bad # 0 THEN "failed"','g.bad >= 0 THEN "failed"',"Disproved"),
    },
    "LivePage": {
        "external_pin": ('issue == kind = "live"',r'issue == kind \in {"live","cliPin"}',"Issued"),
        "listing": ('issue == kind = "live"',r'issue == kind \in {"live","listing"}',"Issued"),
        "reuse_private": ('issue == kind = "live"',r'issue == kind \in {"live","private"}',"Issued"),
        "lost_origin": (r'ready == s.cursor /\ op', r'ready == op',"Bound"),
        "old_policy": ('op = "same"',r'op \in {"same","policy"}',"Bound"),
        "wrong_offset": ('op = "same"',r'op \in {"same","offset"}',"Bound"),
        "new_grant": ('op = "same"',r'op \in {"same","newGrant"}',"Bound"),
        "unconsumed": ('!.cursor = FALSE','!.cursor = ready',"Consumed"),
        "changed_tail": ('matched == observation = "same"',r'matched == observation \in {"same","tail"}',"Complete"),
        "identity": ('matched == observation = "same"',r'matched == observation \in {"same","identity"}',"Complete"),
        "short_read": ('matched == observation = "same"',r'matched == observation \in {"same","lost"}',"Complete"),
        "missing_comparison": ('!.seen = s.seen + 1','!.seen = s.seen',"Charged"),
        "revoked": ('display == gate = "allowed"',r'display == gate \in {"allowed","revoked"}',"Current"),
        "retry_after_error": ('!.cursor = another,',r'!.cursor = another \/ ~display,',"NoRetry"),
    },
    "EarlyReject": {
        "unknown_host": ('allowed == structure \\in {"fail"',r'allowed == structure \in {"missing","fail"',"Inputs"),
        "reject_pass": ('shortcut == structure = "fail"',r'shortcut == structure \in {"pass","fail"}',"Sufficient"),
        "omit_prior": ('prefix \\in {"new","rejected"}',r'prefix \in {"new","rejected","full"}',"NoPriorLoss"),
        "start_anyway": ('ELSE IF shortcut THEN "replay"','ELSE IF shortcut THEN "guest"',"Avoided"),
        "startup": ('complete == result \\in {"pass","fail"}',r'complete == result \in {"pass","fail","startup"}',"Inventory"),
        "injected": ('complete == result \\in {"pass","fail"}',r'complete == result \in {"pass","fail","injected"}',"Inventory"),
        "truncated": ('complete == result \\in {"pass","fail"}',r'complete == result \in {"pass","fail","truncated"}',"Inventory"),
        "stale": (r'known == same /\ consistent','known == consistent',"ReplayBound"),
        "ignore_prior": (r'known == same /\ consistent','known == same',"ReplayBound"),
        "ignore_calls": (r'pass == a.host = "pass" /\ a.calls = "pass"','pass == a.host = "pass"',"Complete"),
        "baseline_verdict": (r'known /\ negative /\ a.stage = "change"',r'known /\ negative',"Failure"),
        "silent_failure": (r'negative == a.host = "fail" \/ a.calls = "fail"','negative == a.calls = "fail"',"CannotExport"),
    },
    "PathChange": {
        "overlap": ('permitted == kind \\in {"create"', 'permitted == kind \\in {"overlap","create"', "Authorized"),
        "managed": ('permitted == kind \\in {"create"', 'permitted == kind \\in {"policy","create"', "Authorized"),
        "protected": ('permitted == kind \\in {"create"', 'permitted == kind \\in {"protected","create"', "Authorized"),
        "parent": ('permitted == kind \\in {"create"', 'permitted == kind \\in {"parent","create"', "Authorized"),
        "edit_removes": ('p.right = "edit" /\\ request = "empty"',r'p.right = "edit" /\ request \in {"delete","empty"}',"Removal"),
        "delete_edits": ('allowed == (p.right = request',r'allowed == ((p.right = "delete" /\ request = "edit") \/ p.right = request',"Separate"),
        "implicit_create": ('allowed == (p.right = request',r'allowed == ((p.right = "create" /\ request = "edit") \/ p.right = request',"Creation"),
        "mixed": ('status = "ok"',r'status \in {"ok","mix"}',"Whole"),
        "partial": ('status = "ok"',r'status \in {"ok","part"}',"Whole"),
        "denied_peer": ('status = "ok"',r'status \in {"ok","otherDenied"}',"Whole"),
        "stale": ('status = "ok"',r'status \in {"ok","stale"}',"Whole"),
        "leaked_change": ('IF ready THEN next ELSE p.before','next',"Unchanged"),
        "empty_is_missing": ('present == actual # "absent"',r'present == actual \notin {"empty","absent"}',"Required"),
        "false_green": (r'pass == known /\ correct', 'pass == correct', "Evidence"),
        "weak_check": (r'correct /\ adjacent', 'correct', "Evidence"),
        "recreated": ('matches == post = "same"',r'matches == post \in {"same","recreated"}',"Current"),
        "moved_parent": ('matches == post = "same"',r'matches == post \in {"same","differentParent"}',"Current"),
        "bad_inverse": ('IF matches THEN p.before', 'IF matches THEN p.candidate', "Inverse"),
        "host_write": ('!.export = matches', '!.host = matches, !.export = matches', "Inert"),
    },
    "Principal": {
        "review_credentials": ("!.looked = open", "!.looked = grant", "ReadOnly"),
        "policy": (r'open == grant /\ provider', 'open == provider', "Auth"),
        "legacy": (r"matched /\ known /\ clean", r"matched /\ clean", "Continuity"),
        "unresolved": (r"matched /\ known /\ clean", r"matched /\ known", "Continuity"),
        "alias": ('owner = "same"', r'owner \in {"same","substituted"}', "Owner"),
        "key_rotation": (r'owner = "renewed" /\ a.route = "chatgpt"', 'owner = "renewed"', "Owner"),
        "route": ('owner = "same"', r'owner \in {"same","routeChange"}', "Owner"),
        "stale_login": ('IF latest = "same"', r'IF latest \in {"same","replaced"}', "Current"),
        "revoked": ('IF latest = "same"', r'IF latest \in {"same","revoke"}', "Current"),
        "unfunded": (r"budget /\ sync", "sync", "Reserve"),
        "unstored": (r"budget /\ sync", "budget", "Reserve"),
        "lost": ("!.pending = missed", "!.pending = FALSE", "Uncertain"),
        "disclosure": ("!.public = FALSE", "!.public = TRUE", "Private"),
    },
    "ExtendedFork": {
        "resume": (r"IF explicit /\ kept", "IF kept", "Selected"),
        "weaken": (r"kept /\ exact THEN", "exact THEN", "Selected"),
        "changed_profile": (r"kept /\ exact THEN", "kept THEN", "Selected"),
        "base": ("IF reproduced THEN", "IF TRUE THEN", "Reproduced"),
        "seed": ("IF matches THEN", "IF TRUE THEN", "Reproduced"),
        "revoked": (r"IF grant /\ budget", "IF budget", "Authorized"),
        "overspend": (r"IF grant /\ budget", "IF grant", "Authorized"),
        "lost_seed": ("!.saved = change", "!.saved = FALSE", "Recovery"),
        "old_revision": (r"IF specific /\ complete", "IF complete", "Specific"),
        "failed": (r"IF specific /\ complete", "IF specific", "Specific"),
        "parent_write": ("!.changed = change", "!.changed = change, !.original = 2", "Private"),
        "no_sync": (r"!.published = sync /\ now", "!.published = now", "Durable"),
        "late": (r"!.published = sync /\ now", "!.published = sync", "Durable"),
    },
    "Regrade": {
        "pending": ("IF allowed THEN", "IF TRUE THEN", "Eligible"),
        "unstable": ("IF same THEN", "IF TRUE THEN", "Identity"),
        "drop_check": ("IF kept THEN", "IF TRUE THEN", "Superset"),
        "provider": ("!.dispatched = TRUE", "!.dispatched = TRUE, !.provider = TRUE", "Independent"),
        "edit_parent": ("!.durable = synchronized", "!.durable = synchronized, !.parent = 2", "Isolated"),
        "reuse_base": ("IF fresh THEN", "IF TRUE THEN", "Fresh"),
        "flake": (r"IF prior /\ current", r"IF TRUE /\ current", "Agreement"),
        "prefix": (r"current /\ complete THEN", "current THEN", "Sufficient"),
        "revoked": (r"!.ok = ~revoked /\ synchronized", "!.ok = synchronized", "Durable"),
        "missing_sync": (r"!.ok = ~revoked /\ synchronized", "!.ok = ~revoked", "Durable"),
    },
    "TaskLauncher": {
        "missing_lease": ("!.held = TRUE", "!.held = FALSE", "Recorded"),
        "missing_intent": ("!.recorded = @ + 1", "!.recorded = @", "Recorded"),
        "revocation": ("ok == valid", "ok == TRUE", "Current"),
        "changed": (r"t.started = 0 \/ t.clean", "TRUE", "Cold"),
        "stale": ('success == result = "fresh"', r'success == result \in {"fresh","old"}', "Quiescent"),
        "unreserved": ("!.paid = TRUE", "!.paid = FALSE", "Meter"),
        "unknown_reply": ("!.paid = unknown", "!.paid = FALSE", "Outstanding"),
        "forgot_on_crash": ("!.lost = TRUE", "!.lost = TRUE, !.held = FALSE", "Recovered"),
        "unconfirmed_removal": ("!.held = ~absent", "!.held = FALSE", "Held"),
        "premature": ("!.accepted = t.closed", "!.accepted = TRUE", "Closed"),
        "one_grade": (r"t.evidence = 2 /\ ~t.paid", r"t.evidence >= 1 /\ ~t.paid", "Complete"),
    },
    "ScanBinding": {
        "filtered_out": ('visible == view = "ok"',r'visible == view \in {"ok","filteredOut"}',"Disclosure"),
        "old_filter_page": (r'continued == op = "more"',r'continued == op \in {"more","newFilter"}',"Page"),
        "same_files": ('unchanged == drift = "same"',r'unchanged == drift \in {"same","filterSet"}',"File"),
        "tail": ('visible == view = "ok"', 'visible == view # "lostBytes"', "Disclosure"),
        "split_page": (r'continued == op = "more" /\ ~s.tree', r'continued == op = "more"', "Page"),
        "stale_page": (r'continued == op = "more"', r'continued == op \in {"more","stalePage"}', "Page"),
        "short_id": (r'accepted == op \in {"live","replacement"}', r'accepted == op \in {"live","prefix","replacement"}', "Requirement"),
        "private_copy": (r'accepted == op \in {"live","replacement"}', r'accepted == op \in {"live","private","replacement"}', "Requirement"),
        "replace": ('!.pinned = IF accepted THEN 1', '!.pinned = IF accepted THEN 2', "Requirement"),
        "grant": (r'ready == selected /\ unchanged', r'ready == TRUE /\ unchanged', "Authority"),
        "same_bytes": ('unchanged == drift = "same"', r'unchanged == drift \in {"same","identity"}', "File"),
        "unseen": ('unchanged == drift = "same"', r'unchanged == drift \in {"same","unseenTail"}', "File"),
        "uncertain": ('unchanged == drift = "same"', r'unchanged == drift \in {"same","uncertain"}', "File"),
        "absence": (r'~s.tree /\ drift \in', r'TRUE /\ drift \in', "Absence"),
        "not_bound": ('!.started = ready', '!.started = TRUE', "Authority"),
        "dispatch": ('!.sent = check = "ok"', '!.sent = TRUE', "Fresh"),
    },
    "SharedPool": {
        "second_admission": (r'    /\ s.gate = 0', r'    /\ TRUE', "Roster"),
        "wrong_cleanup": ('!.files = s.live,', '!.files = {},', "Held"),
        "missed_lease": ('!.snapshot = s.live,', '!.snapshot = {},', "Exclusive"),
        "resident_model": ('THEN 1+2 ELSE', 'THEN 1 ELSE', "Capacity"),
        "omit_margin": ('Margin == 1', 'Margin == 0', "Capacity"),
        "new_limit_only": (r'<= Smallest(s.snapshot \cup {i})', '<= Budget(i)', "Capacity"),
        "ignore_new_limit": (r'<= Smallest(s.snapshot \cup {i})', '<= Smallest(s.snapshot)', "Capacity"),
        "ignore_peers": ('fits == Total(s.snapshot) + estimate', 'fits == 0 + estimate', "Capacity"),
        "unknown_headroom": ('sample = "ok"', r'sample \in {"ok","unknown"}', "Sample"),
        "low_headroom": ('sample = "ok"', r'sample \in {"ok","low"}', "Sample"),
        "task_limit": ('sample = "ok"', r'sample \in {"ok","badTask"}', "Sample"),
        "cancelled": ('sample = "ok"', r'sample \in {"ok","cancel"}', "Sample"),
        "lock_failure": ('sample = "ok"', r'sample \in {"ok","lockFailure"}', "Sample"),
        "settled_on_crash": ('!.reclaimed = s.files # s.live', '!.reclaimed = s.files # s.live, !.settled = s.uncertain', "NoSettlement"),
    },
    "Session": {
        "invalid_roster": (r'can == ok /\ permit', r'can == TRUE /\ permit', "Identity"),
        "unauthorized": (r'ok /\ permit /\ single', r'ok /\ TRUE /\ single', "Identity"),
        "two_writers": (r'permit /\ single /\ tail', r'permit /\ TRUE /\ tail', "Identity"),
        "pending": (r'tail \in {"empty","delivered"}', r'tail \in {"empty","delivered","open"}', "Parent"),
        "missing_start": ('IF durable THEN "attach"', 'IF TRUE THEN "attach"', "Barrier"),
        "incomplete_sync": ('IF good THEN "dispatch"', 'IF TRUE THEN "dispatch"', "Barrier"),
        "revocation": ('!.effect = fresh', '!.effect = TRUE', "Revocation"),
        "stale_resume": ('ready == s.attached /\\ view = "valid"', 'ready == s.attached', "FreshRead"),
        "lost_response": ('!.released = ready /\\ s.receipt = "delivered"', '!.released = ready', "Settled"),
        "restore_grants": ('!.restored = ready,', '!.restored = ready, !.copied = ready,', "Inert"),
        "retry_effect": ('!.restored = ready,', '!.restored = ready, !.replayed = s.effect,', "Inert"),
    },
    "Cleanup": {
        "active": ('Safe(t) == t \\in {"unused","stopped"}', 'Safe(t) == t \\in {"unused","stopped","active"}', "Identity"),
        "past_grant": ('ok == approval = "exact"', r'ok == approval \in {"exact","oldInvocation"}', "Explicit"),
        "absent_without_intent": (r'resume == c.intent /\ target', "resume == target", "Durable"),
        "failed_reservation": (r'IF c.intent \/ durable THEN', 'IF TRUE THEN', "Durable"),
        "restarted": ('ok == change = "none"', r'ok == change \in {"none","restart"}', "Fresh"),
        "changed_engine": ('ok == change = "none"', r'ok == change \in {"none","newEngine"}', "Fresh"),
        "revocation": ('ok == change = "none"', r'ok == change \in {"none","revoked"}', "Fresh"),
        "lost_ack": ('IF reply = "matching"', r'IF reply \in {"matching","lost"}', "Acknowledged"),
        "id_only": ('IF proof = "absent"', r'IF proof \in {"absent","labelPresent"}', "Absent"),
        "label_only": ('IF proof = "absent"', r'IF proof \in {"absent","idPresent"}', "Absent"),
        "wrong_daemon": ('IF proof = "absent"', r'IF proof \in {"absent","newEngine"}', "Absent"),
        "lost_proof": ('!.resolved = saved', '!.resolved = TRUE', "Persisted"),
        "green_after_cleanup": ('!.resolved = saved', '!.resolved = saved, !.verified = saved', "NoUpgrade"),
    },
    "Inverse": {
        "unverified": ('IF basis = "verified"', r'IF basis \in {"verified","partial"}', "Current"),
        "expired": ('IF basis = "verified"', r'IF basis \in {"verified","expired"}', "Current"),
        "wrong_postimage": ('IF src = Expected(u.mode)', 'IF src = "base"', "Bound"),
        "new_neighbor": ('IF src = Expected(u.mode)', r'IF src \in {Expected(u.mode),"neighbor"}', "Bound"),
        "ignore_mode": ('IF src = Expected(u.mode)', r'IF src \in {Expected(u.mode),"mode"}', "Bound"),
        "lose_forward": (r'IF forward /\ reverse THEN', 'IF reverse THEN', "RoundTrip"),
        "lose_inverse": (r'IF forward /\ reverse THEN', 'IF forward THEN', "RoundTrip"),
        "inside_checkout": ('IF check = "same"', r'IF check \in {"same","inside"}', "Outside"),
        "early_seal": ('count = Size(u.mode)', 'count = Size(u.mode) - 1', "Complete"),
        "ignore_corruption": ('!.sealed = barrier = "same"', r'!.sealed = barrier \in {"same","corrupt"}', "Confirmed"),
        "stale_identity": ('!.sealed = barrier = "same"', r'!.sealed = barrier \in {"same","stale"}', "Confirmed"),
        "revoked": ('!.sealed = barrier = "same"', r'!.sealed = barrier \in {"same","policy"}', "Confirmed"),
        "write_checkout": ('!.parts = count', '!.parts = count, !.writes = 1', "Inert"),
        "test_free_green": ('!.parts = count', '!.parts = count, !.verified = TRUE', "Inert"),
    },
    "Acknowledgement": {
        "release_tail": (r"known == a.eof /\ (confirmed", r"known == TRUE /\ (confirmed", "TailRequired"),
        "orphan": ('{"direct","update"} /\\ a.ack', '{"direct","update","orphan"} /\\ a.ack', "ItemOrder"),
        "signal": ('confirmed == Complete /\\ a.code = "zero"', 'confirmed == Complete /\\ a.code # "nonzero"', "ExitAgreement"),
        "no_usage": ('!.accounted = known /\\ confirmed', '!.accounted = FALSE', "Usage"),
        "dispatch_denied": ('!.action = valid /\\ allowed', '!.action = valid', "Dispatch"),
        "dispatch_incomplete": ('!.action = valid /\\ allowed', '!.action = allowed', "Dispatch"),
        "premature_action": ('!.ack = kind,', '!.ack = kind, !.action = TRUE,', "Held"),
    },
    "Guidance": {
        "force_hint": ('spare /\\ h.mode = "guided"', 'spare', "Optional"),
        "displace_evidence": ('spare /\\ h.mode = "guided"', 'h.mode = "guided"', "Fit"),
        "repeat_hint": ('repeat /\\ ~h.triggered', 'repeat', "Once"),
        "stale_hint": ('!.original = h.attempts', '!.original = 0', "NextOnly"),
        "repeat_after_success": ('stop == closed \\/ revoked', 'stop == revoked', "NoMoreCalls"),
        "ignore_revocation": ('stop == closed \\/ revoked', 'stop == closed', "NoMoreCalls"),
        "ignore_stall": ('stalled = 2 \\/ h.attempts', 'stalled = 3 \\/ h.attempts', "NoMoreCalls"),
        "one_extra": ('h.attempts = 4', 'h.attempts = 5', "NoMoreCalls"),
    },
    "Launcher": {
        "no_log": ("!.recorded = @ + 1", "!.recorded = @", "Recorded"),
        "stale_policy": ('Current(c) == c = "same"', r'Current(c) == c \in {"same","revoked"}', "Authority"),
        "ignore_stopped": (r'IF evidence /\ l.attempts', r'IF TRUE /\ l.attempts', "Restart"),
        "lose_pending": ("!.pending = ~absent", "!.pending = FALSE", "Held"),
        "pass_prefix": ('!.accepted = l.passed = 2', '!.accepted = l.passed >= 1', 'Complete'),
        "no_teardown": (r'!.accepted = l.passed = 2 /\ l.confirmed', '!.accepted = l.passed = 2', "Cleaned"),
    },
    "Quota": {
        "omit_peak": ("a.spent + Peak <= Limit", "a.spent <= Limit", "Within"),
        "no_intent_barrier": ("!.pending = TRUE", "!.pending = FALSE", "Durable"),
        "stale_account": ('IF ok THEN "send"', 'IF TRUE THEN "send"', "Fresh"),
        "lose_reservation": ("!.lost = TRUE", "!.lost = TRUE, !.reserved = 0", "LostHeld"),
        "restart_retry": (r"~a.pending /\ Fits(a)", "Fits(a)", "NoRepeat"),
        "unreported_cost": ("!.spent = q.charged", "!.spent = q.spent", "SettledOnce"),
        "deliver_after_crash": ("!.delivered = ~crash", "!.delivered = TRUE", "Deliverable"),
    },
    "ReviewGate": {
        "unsupported_matcher": ('!.token = g.operation = "known"', '!.token = TRUE', "Supported"),
        "ignore_new_site": ('Same(c) == c = "none"', r'Same(c) == c \in {"none","newSite"}', "CurrentApproval"),
        "ignore_policy": ('Same(c) == c = "none"', r'Same(c) == c \in {"none","policy"}', "CurrentApproval"),
        "startup_as_evidence": ('IF b = "reproduced"', r'IF b \in {"reproduced","startup"}', "Reproduction"),
        "install_wrong_revision": ("!.imported = same", "!.imported = TRUE", "OnlyExact"),
        "accept_missing_regression": ('Complete(c) == c = "pass"', r'Complete(c) == c \in {"pass","missing"}', "Required"),
        "ignore_stale_result": (r"!.verified = fresh /\ ~pending", "!.verified = ~pending", "CurrentResult"),
        "unsettled_delivery": (r"fresh /\ ~pending /\ saved", r"fresh /\ saved", "AllSettled"),
        "skip_final_sync": (r"~pending /\ saved", "~pending", "Persisted"),
    },
    "Retention": {
        "no_consent": (r"lease /\ consent /\ Safe(change)", r"lease /\ Safe(change)", "Permitted"),
        "no_lease": (r"lease /\ consent /\ Safe(change)", r"consent /\ Safe(change)", "Quiescent"),
        "delete_parent": ('Safe(c) == c = "none"',r'Safe(c) == c \in {"none","child"}', "Hold"),
        "delete_pending": ('Safe(c) == c = "none"',r'Safe(c) == c \in {"none","unresolved"}', "Hold"),
        "skip_replacement_sync": (r'IF h.action = "purge" \/ sync THEN', 'IF TRUE THEN', "NoLoss"),
        "leave_derivative": ("!.derived = FALSE", "!.derived = TRUE", "NoOrphan"),
        "forget_lost": ("!.derived = crash,\n              !.usable = FALSE", "!.derived = crash,\n              !.usable = crash", "Revocation"),
    },
    "Direct": {
        "wrong_client": ('Bound(c) == c = "issued"', 'Bound(c) == c \\in {"issued","wrongClient"}', "Registration"),
        "missing_issued": (r'(d.prior /\ c = "retained")','(c = "retained")',"Registration"),
        "accept_bad_nonce": ('!.installed = Valid(r)', '!.installed = Valid(r) \\/ r = "badNonce"', "VerifiedIdentity"),
        "identity_as_grant": ('!.plan = r = "granted"', '!.plan = Valid(r)', "PlanConsent"),
        "superseded_session": ('ELSE IF cur = "ready" THEN', 'ELSE IF TRUE THEN', "Selection"),
        "unsaved_intent": ('!.pending = TRUE', '!.pending = FALSE', "Reservation"),
        "discard_lost_renewal": ('!.pending = r = "unknown"', '!.pending = FALSE', "NoReplay"),
        "removed_scope": ('IF r = "rotated" THEN "use"', r'IF r \in {"rotated","scopeLoss"} THEN "use"', "NoSuperseded"),
        "stale_second": ('ok == d.uses = 1 /\\ change = "same"', 'ok == d.uses = 1', "SecondHolder"),
        "block_second": ('IF ok THEN "use"', 'IF FALSE THEN "use"', "Progress"),
    },
    "SignIn": {
        "contact_in_ci": ('Eligible(c) == c.place # "ci"', 'Eligible(c) == TRUE', "NoProfile"),
        "probe_attached": (r'NeedsProfile(c) == c.mode \notin {"attached", "check"}',
                           'NeedsProfile(c) == TRUE', "NoProfile"),
        "allow_redirect": (r'(~Interactive(c) \/ c.place = "tty")', 'TRUE', "OnlyTerminal"),
        "replace_account": (r'Interactive(c) /\ m = "signedOut"',
                            r'Interactive(c) /\ m # "chatgpt"', "Preserve"),
        "accept_exit": (r'!.signed = a.screen /\ IsChat(m)', '!.signed = a.screen', "NoFalseSignIn"),
        "retry_cancel": ('IF result = "success" THEN', 'IF result # "error" THEN', "NoRetry"),
        "late_login": (r'IF a.mode = "repair" /\ IsChat(m)', 'IF a.mode = "repair"', "BeforeGuest"),
        "skip_baseline": ('IF ok THEN "confirm"', 'IF TRUE THEN "confirm"', "AfterGuest"),
        "trust_first_probe": (r'!.ready = a.guest /\ IsChat(m)',
                              r'!.ready = a.guest /\ IsChat(a.first)', "AfterGuest"),
        "block_valid_login": (r'!.ready = a.guest /\ IsChat(m)', '!.ready = FALSE', "CanProceed"),
    },
    "ReadBarrier": {
        "cached_delivery": ('!.written = IF r.written = 3 THEN 2 ELSE r.written', '!.written = r.written', "Withdrawal"),
        "defer_provider": ('Local(a) == a.kind = "local"', 'Local(a) == a.kind # "edit"', "PureOnly"),
        "trust_prompt": ('IF Current(s) THEN "finish"', 'IF TRUE THEN "finish"', "FreshObservation"),
        "trust_old_span": ('IF Current(s) THEN "prepare"', 'IF TRUE THEN "prepare"', "FreshFinish"),
        "skip_file_sync": ('!.synced = r.written', '!.synced = IF r.written = 3 THEN 0 ELSE r.written', "Durable"),
        "skip_name_sync": ('!.named = TRUE', '!.named = r.written = 1', "Durable"),
        "ignore_late_change": ('!.announced = Current(s)', '!.announced = TRUE', "FreshAnswer"),
        "lose_delivery": ('Complete(p) == p = 3', 'Complete(p) == p >= 2', "Recovery"),
        "trust_old_answer": (r'!.usable = Complete(p) /\ fresh', '!.usable = Complete(p)', "Recovery"),
    },
    "GroupRead": {
        "expose_outside_ask": ('Allowed(a) == a.mode = "attached"', 'Allowed(a) == TRUE', "Authorized"),
        "omit_second_grant": ('Whole(a) == a.files = "both"', 'Whole(a) == a.files # "firstDenied"', "Authorized"),
        "ignore_escaping": ('Fits(a) == a.bytes = "fits"', 'Fits(a) == a.bytes # "rawOver"', "Authorized"),
        "only_one_handle": ('!.handles = 2', '!.handles = 1', "AllOrNone"),
        "borrow_control": ('a.posted - a.flushed < 2', 'a.posted - a.flushed < 3', "ControlReserve"),
        "prompt_before_flush": ('Drained(a) == a.flushed = 3', 'Drained(a) == TRUE', "Complete"),
        "ignore_unread_input": ('Current(a) == a.change = "none"', 'Current(a) == a.change # "first"', "CurrentAnswer"),
        "lose_complete_read": ('!.answered = Current(g)', '!.answered = FALSE', "NoSilentLoss"),
    },
    "Citation": {
        "skip_explicit_request": ('Allowed(a) == a.mode = "requested"', 'Allowed(a) == TRUE', "Explicit"),
        "omit_line_limit": ('Fits(s) == s # "long"', 'Fits(s) == TRUE', "Exact"),
        "omit_overlap_check": ('Unambiguous(s) == s # "overlap"', 'Unambiguous(s) == TRUE', "Exact"),
        "first_match_wins": ('c.count = 1 THEN c.choice', 'c.count >= 1 THEN c.choice', "Exact"),
        "omit_second_file": ('THEN Choose(c.two, 2)', 'THEN 0', "Available"),
        "accept_late_change": ('Current(a) == a.change = "stable"',
                                'Current(a) == a.change # "first"', "Fresh"),
    },
    "Flush": {
        "coalesce_failure": ('a.kind # "purePass"', 'a.kind = "vm"', "Protected"),
        "dispatch_before_sync": ('!.written = 2, !.pc = "syncBarrier"',
                                 '!.written = 2, !.pc = "proceed"', "DispatchAfterSync"),
        "announce_before_sync": ('!.written = 3, !.pc = "syncDelivery"',
                                 '!.written = 3, !.pc = "publish"', "DurableReceipt"),
        "ignore_journal_hole": (r'prefix = 3 /\ last', 'last', "Intact"),
    },
    "CleanBoot": {
        "trust_unpinned_state": ('Clean(a) == a.image = "clean"', 'Clean(a) == TRUE', "NoContamination"),
        "reuse_prior_instance": ("FreshId(a) == a.round", "FreshId(a) == 1", "FreshGuest"),
        "unchecked_frame": ('InputReady(a) == a.frame = "complete"', 'InputReady(a) == TRUE', "FullInput"),
        "trust_metadata": ('Current(a) == a.change = "none"',
                           'Current(a) == a.change \\in {"none", "bytesOnly"}', "FreshAuthority"),
        "omit_grade": ('IF r # "correct" THEN Reject', 'IF FALSE THEN Reject', "CompleteEvidence"),
        "skip_final_read": ("!.verified = Current(c)", "!.verified = TRUE", "FreshDelivery"),
    },
    "BoltAgent": {
        "call_before_baseline": (r'!.pc = "prepare"] \* missing or mismatched baseline',
                                 r'!.pc = "ready"] \* missing or mismatched baseline', "BaselineFirst"),
        "call_without_intent": ('!.pc = "intent", !.intents = @ + 1',
                                '!.pc = "waiting", !.pending = TRUE, !.sends = @ + 1', "IntentFirst"),
        "edit_without_inspection": (r'Fresh(a) /\ target = "writable"', 'target = "writable"', "Authorized"),
        "edit_read_only": (r'Fresh(a) /\ target = "writable"', 'Fresh(a)', "Authorized"),
        "extra_call": ("a.sends < MaxTurns", "a.sends <= MaxTurns", "WithinBudget"),
        "ignore_cancel": ('Permitted(a) == a.signal = "none"', 'Permitted(a) == TRUE', "NothingAfterStop"),
        "accept_old_check": ('a.obs = "good"', r'(a.obs = "good" \/ a.obs = "old")', "NoFalseGreen"),
        "trust_finish": ('a.obs = "good"', r'(a.obs = "good" \/ a.seen)', "NoFalseGreen"),
        "accept_uncited_answer": (r'a.mode = "ask" /\ a.seen', 'a.mode = "ask"', "Cited"),
        "drop_unresolved": (r"IF a.pending \/ a.unknown THEN", "IF FALSE THEN", "UncertainStops"),
        "forget_failed_candidate": ('a.obs = "bad" THEN "failed"', 'a.obs = "bad" THEN "partial"', "RequiredFailure"),
        "continue_after_success": (r'IF o = "good" \/ s.mode', 'IF s.mode', "FirstRetained"),
        "stale_delivery": ("AtDelivery(a) == Decision(a)", "AtDelivery(a) == a.result", "Current"),
    },
    "PrivateFork": {
        "different_scope": ('a.change = "none"', 'TRUE', "Selected"),
        "ignore_pending": ('IF f.kind = "pending" THEN "unresolved" ELSE "blocked"]\n\nBaseline',
                           '"blocked"]\n\nBaseline', "PendingBlocks"),
        "missing_baseline": ('CanImport(a) == a.base', 'CanImport(a) == TRUE', "NewBasis"),
        "carry_evidence": ('!.inherited = FALSE', '!.inherited = TRUE', "NewBasis"),
        "restore_for_free": ('!.revision = 1, !.used = @ + 1', '!.revision = 1, !.used = @', "Charged"),
        "old_handle": ('a.handle = "fresh"', 'TRUE', "FreshEdit"),
        "promote_flake": ('IF Conflicting(f) THEN', 'IF FALSE THEN', "NoRetryToGreen"),
        "revoked_delivery": ('IF f.active THEN f.result', 'IF TRUE THEN f.result', "FreshResult"),
    }
}

# A property deliberately denying a reachable state is a test for vacuity.
WITNESSES = {
    "AddonAuthority": {
        "Skill": r'a.shown /\ a.kind = "skill" /\ a.claim /\ ~a.verified',
        "Program": r'a.shown /\ a.kind = "code" /\ a.operation = "read" /\ a.verified /\ ~a.claim',
        "PriorChecks": r'a.shown /\ a.kind = "extension" /\ a.operation = "checks" /\ ~a.verified',
        "DeniedDelegate": r'a.operation = "delegate" /\ a.pc = "done" /\ ~a.ran /\ a.sends = 0',
        "LateChange": r'a.ran /\ a.review = "changed" /\ ~a.shown',
        "StorageFailure": r'a.pc = "done" /\ a.approval = "exact" /\ ~a.intent /\ a.sends = 0',
        "Restart": r'a.pc = "done" /\ a.restart /\ a.pending /\ a.sends = 0',
        "Confirmed": r'a.reply = "ack" /\ a.verified /\ a.sends = 1',
        "Lost": r'a.reply = "lost" /\ a.pending /\ a.grade /\ ~a.verified /\ a.sends = 1',
    },
    "LargeFile": {
        "New": r'f.shown /\ f.origin = "cli" /\ f.pin = "new" /\ ~f.legacy',
        "Unpinned": r'f.shown /\ f.pin = "none" /\ f.format = "new"',
        "Historical": r'f.shown /\ f.oldMatch /\ f.format = "old"',
        "Unrelated": r'f.pc = "done" /\ f.second = "same" /\ f.pin = "other" /\ ~f.shown',
        "Restored": r'f.pc = "done" /\ f.second = "restored" /\ f.oldMatch /\ ~f.shown',
        "Unavailable": r'f.pc = "done" /\ f.second = "missing" /\ f.pin = "old" /\ ~f.shown',
        "Page": r'f.shown /\ f.origin = "page" /\ ~f.legacy',
        "LateDeny": r'f.gate = "revoked" /\ f.oldMatch /\ ~f.shown',
    },
    "OrderedPages": {
        "Overlap": r'p.screened = 2 /\ p.sent = 1 /\ p.consumed = 0',
        "Recycle": r'p.screened = 2 /\ p.sent = 1 /\ p.consumed = 1 /\ p.carry = 3',
        "Interrupted": r'p.failed /\ p.sent > p.consumed',
        "DrainedAfterError": r'p.failed /\ p.joined /\ p.consumed = 2',
        "LastInFlight": r'p.sent = 3 /\ p.consumed = 2 /\ p.pc = "drain"',
        "Different": r'p.recheck = "changed" /\ ~p.released',
        "Lost": r'p.recheck = "unavailable" /\ ~p.released',
        "Answer": r'p.released /\ p.stream = 1234567',
    },
    "EnginePin": {
        "VerifiedTeardown": r'p.eligible /\ p.removed',
        "AutoRemoved": r'p.eligible /\ ~p.removed',
        "Lost": r'p.pc = "done" /\ p.create = "lost" /\ p.pending',
        "FailedSetup": r'p.pc = "done" /\ p.pre = "unavailable" /\ ~p.pending',
        "Withheld": r'p.dispatch = "other" /\ p.closed /\ ~p.eligible',
        "Unresolved": r'p.sent /\ p.proof = "foreign" /\ p.pending',
        "Recovered": r'p.mode = "recovered" /\ p.closed /\ ~p.eligible',
        "Legacy": r'p.mode = "legacy" /\ p.pc = "done" /\ p.owner = "same" /\ p.match = "id" /\ ~p.removed',
        "Logical": r'p.mode = "logical" /\ p.pc = "done" /\ p.pending /\ ~p.removed',
    },
    "GateWait": {
        "First": r'g.outcome = "reserve" /\ g.sleeps = 0',
        "Last": r'g.outcome = "reserve" /\ g.sleeps = 2',
        "Contended": r'g.outcome = "stop" /\ g.held /\ g.sleeps = 2',
        "Filled": r'g.outcome = "stop" /\ g.live = 1 /\ g.sample = "ok"',
        "Replaced": r'g.outcome = "stop" /\ ~g.linked /\ g.sample = "ok"',
        "Cancelled": r'g.outcome = "stop" /\ g.stopped',
        "Timeout": r'g.outcome = "stop" /\ g.late',
        "MissingSample": r'g.outcome = "stop" /\ g.linked /\ g.live = 0 /\ g.sample = "unknown"',
    },
    "FrameBudget": {
        "ExactFit": r'f.sent /\ f.k = 2 /\ f.room = 7',
        "Smallest": r'f.sent /\ f.k = 1 /\ f.room = 4',
        "EscapedOverflow": r'f.pc = "done" /\ f.room = 9 /\ f.k = 4 /\ f.count = 1',
        "ByteLimit": r'f.pc = "done" /\ f.room = 6 /\ f.k = 3 /\ f.body = 1',
        "SequenceLimit": r'f.pc = "done" /\ ~f.slot /\ f.room = 9',
        "ChecksumOnly": r'f.pc = "done" /\ f.slot /\ f.room = 3',
        "TornWrite": r'f.fault = "short" /\ f.disk = 6 /\ ~f.advanced',
        "UncertainSync": r'f.fault = "unsynced" /\ f.disk = 7 /\ ~f.sent',
    },
    "PatchCursor": {
        "Repeat": r'p.accepted /\ p.mode = "local" /\ p.sample = 1',
        "First": r'p.accepted /\ p.mode = "local" /\ p.sample = 2',
        "TwoHunks": r'p.accepted /\ p.mode = "external" /\ p.sample = 3',
        "Create": r'p.accepted /\ p.sample = 4',
        "Remove": r'p.accepted /\ p.sample = 5',
        "Shifted": r'p.pc = "done" /\ p.mode = "offset" /\ ~p.accepted',
        "Wrong": r'p.pc = "done" /\ p.mode = "wrong" /\ ~p.accepted',
        "Prefix": r'p.pc = "done" /\ p.mode = "truncated" /\ p.sample = 5 /\ ~p.accepted',
    },
    "LocalReset": {
        "Answer": r'p.pc = "next" /\ p.delivered /\ ~p.reset',
        "Error": r'p.pc = "next" /\ p.event = "open" /\ ~p.delivered',
        "LateText": r'p.pc = "next" /\ p.event = "disconnect" /\ p.returned = "text" /\ ~p.delivered',
        "Extra": r'p.pc = "next" /\ p.event = "extra" /\ p.reset',
        "PollFailed": r'p.pc = "next" /\ p.event = "pollError" /\ p.reset',
        "NoSync": r'p.pc = "stop" /\ ~p.synced',
        "NoClear": r'p.pc = "stop" /\ p.synced /\ ~p.cleared',
        "NoReset": r'p.pc = "stop" /\ p.cleared /\ ~p.reset',
    },
    "LocalStop": {
        "Denied": r'p.pc = "done" /\ p.grant = "noMemory" /\ ~p.sent',
        "Before": r'p.pc = "done" /\ p.closed = "closed" /\ p.started = 0',
        "Extra": r'p.pc = "done" /\ p.closed = "extra" /\ p.completed = 1',
        "Prompt": r'p.pc = "done" /\ p.closed = "interrupt" /\ p.completed = 1',
        "Token": r'p.pc = "done" /\ p.closed = "interrupt" /\ p.completed = 3',
        "Malformed": r'p.pc = "done" /\ p.message = "duplicate" /\ ~p.proposed',
        "Late": r'p.pc = "done" /\ p.message = "one" /\ p.proposed /\ ~p.dispatch',
        "Revoked": r'p.pc = "done" /\ p.message = "revoked" /\ p.finished /\ ~p.dispatch',
        "Fresh": r'p.pc = "done" /\ p.dispatch /\ p.callback = "fresh"',
    },
    "RetryOrder": {
        "Repeat": r't.seen = <<3>> /\ t.hint = 3',
        "MovedFailure": r't.seen = <<3,1>> /\ t.result = "rejected" /\ t.hint = 0',
        "DifferentHint": r't.seen = <<3,1,2>> /\ t.hint = 2',
        "Complete": r't.seen = <<3,1,2>> /\ t.approved /\ t.reported = Full',
        "Incomplete": r't.seen = <<2,1>> /\ t.last = "missing" /\ t.result = "unknown"',
        "Declined": r't.pc = "done" /\ t.left = 2 /\ t.seen = <<>>',
        "OtherTask": r't.approved /\ t.source = "otherTask" /\ t.seen = Full',
        "Off": r't.source = "disabled" /\ t.seen = <<1>> /\ t.result = "rejected"',
        "Mismatch": r't.seen = <<2>> /\ t.last = "wrongFile" /\ t.result = "unknown"',
        "Revoked": r't.seen = <<>> /\ t.last = "revoked" /\ t.result = "unknown"',
    },
    "SearchPick": {
        "Ordered": r's.focus = <<"B","A">>',
        "Repeated": r's.result = "same" /\ s.focus = <<"B">>',
        "Excluded": r's.update = "filteredOut" /\ s.focus # <<>>',
        "NoLeak": r's.result = "private" /\ s.pc = "done" /\ s.focus = <<>>',
        "Excess": r's.result = "excess" /\ s.pc = "done" /\ s.focus = <<>>',
        "Truncated": r's.result = "truncated" /\ s.pc = "done" /\ s.focus = <<>>',
        "Addition": r's.update = "membership" /\ s.result = "two" /\ s.preview = "none"',
        "Edited": r's.update = "selectedBytes" /\ s.result = "two" /\ s.preview = "none"',
        "Cancelled": r's.preview = "partial" /\ s.focus = <<>>',
    },
    "ReviewNote": {
        "Accept": r'v.announced /\ v.note = "accept" /\ v.verdict = "verified"',
        "Reject": r'v.announced /\ v.note = "reject" /\ v.verdict = "failed"',
        "Revise": r'v.announced /\ v.note = "revise"',
        "Preserved": r'v.announced /\ v.note = "accept" /\ v.verdict = "failed"',
        "Interrupted": r'v.prepared = "crash" /\ ~Visible /\ ~v.announced',
        "Unknown": r'v.finish = "lostAck" /\ Visible /\ ~v.announced',
        "Disk": r'v.finish = "disk" /\ ~Visible /\ ~v.announced',
        "Competing": r'v.prepared = "competing" /\ ~v.announced',
        "Changed": r'v.fresh = "contract" /\ ~v.announced',
    },
    "PickGroup": {
        "Both": r'p.sent /\ p.edits = {"A","B"}',
        "ReadBoth": r'p.sent /\ p.edits = {} /\ p.pins = {"A","B"}',
        "Mixed": r'p.sent /\ p.edits = {"A"} /\ p.second = "test"',
        "OnePin": r'p.sent /\ p.changed = "B" /\ p.pins = {"A"}',
        "Existing": r'p.sent /\ p.capture = "existingPin"',
        "Changed": r'p.changed = "B" /\ p.second = "code" /\ ~p.sent',
        "Denial": r'p.capture = "denied" /\ p.display = "none"',
        "Dropped": r'p.display = "prefix" /\ p.active = "tree"',
    },
    "WitnessChoice": {
        "TypedNull": r'w.verified /\ w.frozen = "null" /\ w.action = "fix"',
        "Independent": r'w.verified /\ w.frozen = "value" /\ w.action = "check"',
        "NoReplacement": r'w.draft = "complete" /\ w.pc = "done" /\ ~w.used',
        "NoModel": r'w.supplied = "model" /\ w.pc = "done" /\ ~w.used',
        "Forgot": r'w.action = "forget" /\ ~w.pending /\ ~w.used',
        "StaleFile": r'w.input = "changed" /\ w.pc = "done" /\ ~w.used',
        "StaleResult": r'w.check = "changedAnswer" /\ ~w.verified',
    },
    "SelectFile": {
        "Read": r's.sent /\ ~s.edit /\ s.tree = "read"',
        "Repair": r's.sent /\ s.edit',
        "Protected": r's.sent /\ ~s.edit /\ s.tree = "edit" /\ s.file = "protected"',
        "TreePin": r's.capture = "treePin" /\ s.pc = "done" /\ ~s.pinned',
        "Absent": r's.file = "filtered" /\ s.pc = "done" /\ ~s.sent',
        "Dropped": r's.preview = "disconnected" /\ s.scope = "original"',
        "ChangedElsewhere": r's.current = "differentLine" /\ s.pinned /\ ~s.sent',
        "LateDeny": r's.current = "revoked" /\ s.pinned /\ ~s.sent',
    },
    "ExportPrompt": {
        "Exported": r'e.shown /\ e.marker /\ e.files = 2 /\ e.uses = 1',
        "Detached": r'e.pc = "done" /\ e.marker /\ ~e.shown',
        "Conflict": r'e.pc = "done" /\ e.create = "raced" /\ e.files = 0',
        "Interrupted": r'e.pc = "done" /\ e.files = 1 /\ ~e.marker',
        "Replaced": r'e.pc = "done" /\ e.fresh = "receipt" /\ e.uses = 0',
        "Pasted": r'e.pc = "done" /\ e.answer = "pasted" /\ ~e.grant',
        "Moved": r'e.pc = "done" /\ e.readback = "moved" /\ ~e.marker',
        "Deadline": r'e.pc = "done" /\ e.fresh = "deadline" /\ ~e.grant',
    },
    "RecentLookup": {
        "File": r'v.shown /\ v.kind = "file" /\ v.reused',
        "Tree": r'v.shown /\ v.kind = "tree" /\ v.reused',
        "LaterNames": r'v.shown /\ v.kind = "names" /\ v.reused',
        "ChangedNames": r'v.kind = "names" /\ v.observation = "changed" /\ ~v.shown',
        "Rechecked": r'v.old = "tree" /\ v.kind = "tree" /\ v.observation = "changed" /\ v.shown',
        "Cli": r'v.old = "cli" /\ v.shown /\ v.walks = 2',
        "Replaced": r'v.repeat = "stale" /\ ~v.shown',
        "LateDeny": r'v.gate = "revoked" /\ v.reused /\ ~v.shown',
    },
    "GroupRejection": {
        "FirstFile": r'g.result = "failed" /\ g.stopped /\ g.count = 1',
        "Regression": r'g.result = "failed" /\ g.stopped /\ g.count = 2',
        "Required": r'g.result = "verified" /\ g.request = "fast" /\ g.count = 3',
        "FullParent": r'g.parent = "full" /\ g.request = "fast" /\ g.bad = 1 /\ g.result = "failed"',
        "RepeatFull": r'g.parent = "short" /\ g.request = "full" /\ g.result = "failed"',
        "NoSilentPass": r'g.parent = "short" /\ g.valid /\ g.bad = 0 /\ g.gate = "ok" /\ g.result = "blocked"',
        "Torn": r'g.stopped /\ g.gate = "torn" /\ g.result = "blocked"',
        "LostFile": r'~g.valid /\ g.bad = 2 /\ g.result = "blocked"',
    },
    "LivePage": {
        "TwoMore": r's.pc = "done" /\ s.shown /\ s.count = 2 /\ s.seen = 4',
        "ExternalPin": r's.pc = "done" /\ s.source = "cliPin" /\ s.action = "same" /\ ~s.accepted',
        "OtherGrant": r's.pc = "done" /\ s.count = 1 /\ s.action = "newGrant" /\ ~s.shown',
        "NewObject": r's.fresh = "identity" /\ s.pc = "done" /\ ~s.shown',
        "LateRevoke": r's.final = "revoked" /\ s.equal /\ ~s.shown',
        "Sensitive": r's.fresh = "unsafe" /\ s.pc = "done" /\ ~s.cursor',
        "LastByte": r's.count = 1 /\ s.pc = "done" /\ s.fresh = "tail" /\ ~s.shown',
    },
    "EarlyReject": {
        "Mismatch": r'a.short /\ a.recorded /\ a.stage = "base" /\ ~a.launched',
        "Rejected": r'a.short /\ a.failed /\ ~a.launched /\ a.prior = "new"',
        "Repeated": r'a.short /\ a.failed /\ a.prior = "rejected"',
        "HonorInventory": r'a.host = "fail" /\ a.launched /\ a.prior = "full" /\ a.failed',
        "Pass": r'a.accepted /\ a.prior = "full"',
        "BadBehavior": r'a.host = "pass" /\ a.failed /\ a.calls = "fail"',
        "Stale": r'a.short /\ a.pc = "done" /\ ~a.current /\ ~a.recorded',
    },
    "PathChange": {
        "SealedCreation": r'p.export /\ p.origin = "create" /\ p.restored = "absent"',
        "SealedRemoval": r'p.export /\ p.origin = "delete" /\ p.restored = "bytes"',
        "EmptyFile": r'p.export /\ p.candidate = "empty"',
        "FillEmpty": r'p.export /\ p.origin = "empty"',
        "Protected": r'p.pc = "done" /\ p.origin = "protected" /\ ~p.installed',
        "ScopeDenied": r'p.pc = "done" /\ p.origin = "scope" /\ p.requested = "delete" /\ p.batch = "ok" /\ ~p.installed',
        "BadPeer": r'p.pc = "done" /\ p.origin = "delete" /\ p.batch = "otherDenied" /\ ~p.installed',
        "StaleGrade": r'p.observed = "wrongRevision" /\ ~p.accepted',
        "Recreated": r'p.post = "recreated" /\ p.origin = "delete" /\ p.accepted /\ ~p.export',
        "RejectFailure": r'p.observed = "fresh" /\ ~p.neighbor /\ ~p.accepted',
    },
    "Principal": {
        "OfflineReview": r'a.shown /\ ~a.looked',
        "NoRight": r'a.pc = "done" /\ a.route = "bedrock" /\ ~a.permitted /\ ~a.looked',
        "SameUser": r'a.sent /\ a.identity = "renewed" /\ a.route = "chatgpt"',
        "SameKey": r'a.sent /\ a.route = "bedrock"',
        "ChangedKey": r'a.pc = "done" /\ a.route = "bedrock" /\ a.identity = "renewed" /\ a.recorded /\ a.resolved /\ ~a.restored',
        "AliasReused": r'a.pc = "done" /\ a.route = "chatgpt" /\ a.identity = "substituted" /\ a.recorded /\ a.resolved /\ ~a.restored',
        "ChangedAfterSelection": r'a.pc = "done" /\ a.restored /\ a.current = "replaced" /\ ~a.sent',
        "NoAcknowledgement": r'a.pending /\ a.lost',
    },
    "ExtendedFork": {
        "NewPatch": r'f.published /\ f.changed /\ f.saved',
        "Unchanged": r'f.published /\ ~f.changed',
        "WrongRevision": r'f.pc = "done" /\ f.pass /\ ~f.checked /\ ~f.published',
        "ChangedSeed": r'f.pc = "done" /\ f.baseline /\ ~f.seed /\ ~f.sent',
        "NoCredit": r'f.pc = "done" /\ f.fresh /\ ~f.funded /\ ~f.sent',
        "LostGrant": r'f.pc = "done" /\ f.recorded /\ ~f.current /\ ~f.published',
        "LostSync": r'f.pc = "done" /\ f.current /\ ~f.recorded /\ ~f.published',
    },
    "Regrade": {
        "FreshDelivery": r'r.ok /\ r.pc = "done"',
        "Drift": r'r.pc = "done" /\ r.base /\ ~r.oldSeen /\ r.full /\ ~r.ok',
        "Unconfirmed": r'r.pc = "done" /\ r.oldSeen /\ ~r.newSeen /\ ~r.ok',
        "Counterexample": r'r.pc = "done" /\ r.oldSeen /\ r.newSeen /\ ~r.full /\ ~r.ok',
        "Revoked": r'r.pc = "done" /\ r.late /\ r.durable /\ ~r.ok',
        "Withheld": r'r.pc = "done" /\ r.exact /\ ~r.kept /\ ~r.dispatched',
    },
    "TaskLauncher": {
        "Repair": r't.accepted',
        "TwoRisks": r't.pc = "done" /\ t.unknown /\ t.held /\ ~t.lost',
        "PaidOnly": r't.pc = "done" /\ t.unknown /\ t.closed',
        "Crashed": r't.lost /\ t.issued /\ t.paid /\ ~t.unknown',
        "Revoked": r't.pc = "remove" /\ t.started = 1 /\ ~t.current',
        "Changed": r't.pc = "remove" /\ t.current /\ ~t.clean /\ t.recorded = 2 /\ t.started = 1',
        "Failed": r't.pc = "done" /\ t.closed /\ t.started = 2 /\ t.evidence = 1 /\ ~t.accepted',
        "Unconfirmed": r't.pc = "done" /\ t.held /\ ~t.lost /\ t.evidence = 2 /\ ~t.accepted',
    },
    "ScanBinding": {
        "File": r's.sent /\ ~s.tree /\ s.change = "peer"',
        "Absence": r's.sent /\ s.tree /\ s.change = "same"',
        "FilteredOut": r's.pc = "done" /\ ~s.shown /\ s.input = "filteredOut"',
        "LostCursor": r's.pc = "done" /\ s.choice = "newFilter" /\ ~s.next /\ s.pinned = 0',
        "ChangedFilter": r's.pc = "done" /\ s.grant /\ s.tree /\ s.change = "filterSet" /\ ~s.bound',
        "PeerStale": r's.pc = "done" /\ s.tree /\ s.grant /\ ~s.started /\ s.change = "peer"',
        "Paged": r's.next /\ s.sent',
        "ReplacementDenied": r's.sent /\ s.choice = "replacement" /\ s.pinned = 1',
        "Revoked": r's.started /\ s.late = "revoked" /\ ~s.sent',
    },
    "SharedPool": {
        "FirstPair": r's.live = {1,3} /\ s.admitted',
        "LowerLimit": r's.live = {2,3} /\ s.admitted',
        "Declined": r's.live = {1} /\ s.last = 2 /\ ~s.admitted /\ s.check = "ok"',
        "ExitDuringAdmission": r's.gate # 0 /\ s.live # s.snapshot',
        "AfterCrash": r's.reclaimed /\ s.uncertain /\ s.admitted',
        "Unknown": r'~s.admitted /\ s.check = "unknown"',
        "Finish": r'Done /\ s.uncertain /\ ~s.settled',
    },
    "Session": {
        "New": r's.prior = "empty" /\ s.released',
        "Advance": r's.prior = "delivered" /\ s.released',
        "Hold": r's.pc = "done" /\ s.prior = "open" /\ ~s.effect /\ s.valid /\ s.lease /\ s.rights',
        "Lost": r's.restored /\ s.receipt = "unresolved" /\ ~s.released',
        "Torn": r's.restored /\ s.receipt = "torn" /\ ~s.released',
        "Stale": r's.pc = "done" /\ s.effect /\ ~s.restored /\ s.receipt = "delivered"',
    },
    "Cleanup": {
        "Unused": r'c.resolved /\ c.target = "unused"',
        "Stopped": r'c.resolved /\ c.target = "stopped"',
        "ResumeAbsence": r'c.resolved /\ c.target = "absent" /\ ~c.sent',
        "Lost": r'c.pc = "done" /\ c.reply = "lost" /\ c.intent /\ ~c.resolved',
        "ChangedEngine": r'c.pc = "done" /\ c.change = "newEngine" /\ c.intent /\ ~c.sent',
    },
    "Inverse": {
        "Pair": r'u.mode = "pair" /\ u.sealed',
        "Postimage": r'u.mode = "undo" /\ u.sealed',
        "Interrupted": r'u.pc = "done" /\ u.parts = 2 /\ ~u.sealed',
        "Refused": r'u.pc = "done" /\ u.source = "unexpectedCreation" /\ u.parts = 0',
        "Revoked": r'u.pc = "done" /\ u.parts = 6 /\ u.barrier = "policy" /\ ~u.sealed',
    },
    "Acknowledgement": {
        "Released": r'a.pc = "done" /\ a.action /\ a.accounted',
        "ChargeWithoutAction": r'a.pc = "done" /\ a.accounted /\ ~a.valid /\ ~a.action',
        "Refusal": r'a.pc = "done" /\ ~a.pending /\ a.ack = "failed"',
        "FailureTail": r'a.pc = "done" /\ a.pending /\ a.ack = "failed" /\ ~a.eof',
        "BadIdentity": r'a.pc = "done" /\ a.items = "wrongType" /\ a.pending',
    },
    "Guidance": {
        "Included": r'h.pc = "done" /\ h.used = 1 /\ h.closed',
        "HeldForCapacity": r'h.mode = "guided" /\ ~h.room /\ h.triggered /\ h.closed',
        "Stalled": r'h.pc = "done" /\ h.stalled = 2 /\ h.attempts = 2',
        "Revoked": r'h.pc = "done" /\ h.used = 1 /\ h.revoked',
    },
    "Launcher": {
        "CleanGroup": r'l.pc = "done" /\ l.accepted',
        "Interrupted": r'l.uncertain /\ l.attempts = 1 /\ l.pending',
        "Revoked": r'l.change = "revoked" /\ l.attempts = 1 /\ l.confirmed',
    },
    "Quota": {
        "TwoCharged": r'q.pc = "done" /\ q.sends = 2 /\ q.spent = 3',
        "LostResponse": r'q.pc = "done" /\ q.lost /\ q.sends = 1 /\ q.settled = 0',
        "HeldBeforeSend": r'q.pc = "done" /\ q.lost /\ q.sends = 0 /\ q.reserved = 2',
        "Stranded": r'q.stranded /\ q.settled = 1',
    },
    "ReviewGate": {
        "Delivered": r'g.pc = "done" /\ g.verified',
        "NewSite": r'g.token /\ g.delta = "newSite" /\ ~g.imported',
        "Skipped": r'g.pc = "done" /\ g.group = "skip" /\ ~g.eligible',
        "Unresolved": r'g.eligible /\ g.durable /\ g.unresolved /\ ~g.verified',
    },
    "Retention": {
        "ProtectedParent": r'h.pc = "done" /\ h.approved /\ h.exclusive /\ h.change = "child" /\ h.journal',
        "Reduced": r'h.summary /\ ~h.journal /\ ~h.derived',
        "TwoCopies": r'h.pc = "done" /\ h.summary /\ h.journal',
        "Revoked": r'h.revoked /\ h.derived /\ ~h.usable',
        "Purged": r'~h.journal /\ ~h.summary /\ h.forget',
    },
    "Direct": {
        "Initial": r'~d.prior /\ d.callback = "issued" /\ d.sends = 1',
        "Returning": r'd.prior /\ d.callback = "retained" /\ d.sends = 1',
        "NoConsent": r'd.installed /\ ~d.plan /\ d.pc = "done"',
        "Mismatch": r'd.result = "differentUser" /\ ~d.installed /\ d.prior',
        "SharedRenewal": r'd.rotations = 1 /\ d.sends = 2 /\ d.pc = "done"',
        "Unknown": r'd.pending /\ d.renewal = "unknown" /\ d.pc = "done"',
        "Switched": r'd.pc = "done" /\ d.sends = 1 /\ ~d.retry',
        "LostGrant": r'd.renewal = "scopeLoss" /\ d.sends = 0 /\ d.pc = "done"',
    },
    "SignIn": {
        "Browser": r'a.mode = "browser" /\ a.screen /\ a.signed',
        "Manual": r'a.mode = "manual" /\ a.screen /\ a.signed',
        "Reuse": r'a.mode = "browser" /\ ~a.screen /\ a.signed',
        "NoPlanConsent": r'a.mode = "manual" /\ a.first = "noGrant" /\ ~a.screen /\ ~a.signed',
        "Unconfirmed": r'a.login = "success" /\ a.last = "unknown" /\ ~a.signed',
        "FailFast": r'a.mode = "repair" /\ a.pc = "done" /\ a.first = "signedOut" /\ ~a.guest',
        "Revoked": r'a.guest /\ a.reproduced /\ a.last = "signedOut" /\ ~a.ready',
        "Continue": r'a.mode = "repair" /\ a.ready',
    },
    "ReadBarrier": {
        "FailedFile": r'r.pc = "done" /\ r.failure = "file" /\ r.prefix = 2 /\ r.resumed /\ ~r.usable',
        "FailedName": r'r.pc = "done" /\ r.failure = "directory" /\ r.prefix = 2 /\ r.resumed /\ ~r.usable',
        "FailedReplay": r'r.pc = "done" /\ r.failure = "validate" /\ r.prefix = 2 /\ r.resumed /\ ~r.usable',
        "OneFlush": r'r.pc = "file" /\ r.written = 3 /\ r.synced = 0 /\ ~r.named',
        "LostName": r'r.pc = "done" /\ r.synced = 3 /\ r.prefix = 0 /\ ~r.usable',
        "ChangedDuringSync": r'r.pc = "halt" /\ r.named /\ r.synced = 3 /\ r.signal = "sibling" /\ ~r.announced',
        "CurrentReceipt": r'r.pc = "done" /\ r.announced /\ r.usable',
        "OrdinaryDispatch": r'r.pc = "halt" /\ r.kind = "provider" /\ r.acted',
    },
    "GroupRead": {
        "CompleteGroup": r'g.pc = "done" /\ g.answered /\ g.flushed = 3',
        "DeniedTail": r'g.pc = "done" /\ g.files = "secondDenied" /\ g.posted = 0 /\ g.handles = 0',
        "LostWriter": r'g.pc = "done" /\ g.posted = 3 /\ g.flushed = 1 /\ g.stopped /\ ~g.prompt',
        "StaleNeighbor": r'g.pc = "done" /\ g.prompt /\ g.change = "unread" /\ ~g.answered',
    },
    "Citation": {
        "OneLine": r'c.pc = "done" /\ c.delivered = 2',
        "Overlapping": r'c.pc = "wait" /\ c.mode = "requested" /\ c.one = "overlap" /\ c.count = 1 /\ c.disclosed = 0',
        "NewPeer": r'c.pc = "done" /\ c.disclosed = 1 /\ c.change = "second" /\ c.delivered = 0',
    },
    "Flush": {
        "Deferred": r'j.pc = "syncBarrier" /\ j.durable = 0 /\ j.written = 2',
        "LostCheck": r'j.pc = "done" /\ j.lost /\ j.written = 0 /\ j.kind = "purePass" /\ ~j.complete',
        "Published": r'j.pc = "done" /\ j.announced /\ j.complete',
    },
    "CleanBoot": {
        "TwoPristineChecks": r'c.pc = "done" /\ c.verified /\ c.checked = 2',
        "Unseeded": r'c.pc = "done" /\ c.change = "none" /\ c.frame = "noReseed" /\ c.uses = 0',
        "LateChange": r'c.pc = "done" /\ c.checked = 2 /\ c.change = "bytesOnly" /\ ~c.verified',
    },
    "BoltAgent": {
        "DirectCorrection": r's.pc = "done" /\ s.mode = "fix" /\ s.rev = 2 /\ s.result = "verified" /\ s.sends = 3',
        "Repair": r's.pc = "done" /\ s.mode = "fix" /\ s.rev = 2 /\ s.result = "verified"',
        "DeniedAfterPrepare": r's.pc = "delivery" /\ s.signal = "revoked" /\ s.result = "verified"',
        "AmbiguousCharge": r's.pc = "done" /\ s.pending /\ s.result = "unresolved"',
        "Cancelled": r's.pc = "done" /\ s.signal = "cancelled" /\ s.result = "cancelled"',
        "CertifiedExternal": r's.pc = "done" /\ s.mode = "check" /\ s.result = "verified" /\ s.sends = 0',
    },
    "PrivateFork": {
        "DraftChecked": r'f.pc = "done" /\ f.kind = "draft" /\ f.result = "verified" /\ f.revision = 1',
        "RepairedChild": r'f.pc = "done" /\ f.kind = "failed" /\ f.result = "verified" /\ f.revision = 2',
        "FlakeBlocked": r'f.pc = "done" /\ f.active /\ f.kind = "failed" /\ f.result = "blocked" /\ f.checked = 1',
    }
}

def require(value, message):
    if not value:
        raise RuntimeError(message)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def engines(jar):
    version = json.loads((TS / "package.json").read_text())["version"]
    require(version == "0.0.24", "Unexpected tla-ts version. Use npm ci in formal.")
    yield "tla-ts", ["node", "--max-old-space-size=768", str(TS / "dist/cli.js")], version
    if jar is not None:
        jar = jar.resolve(strict=True)
        require(sha(jar) == TLC_SHA, "Expected TLC 1.8.0 with the pinned digest.")
        yield "tlc", ["java", "-XX:ActiveProcessorCount=1", "-XX:+UseParallelGC", "-Xmx512m",
                      "-cp", str(jar), "tlc2.TLC"], "1.8.0"

def run(command, model, text, config, violation=None, trace=None):
    with tempfile.TemporaryDirectory(prefix="bolt-spec-") as name:
        path = Path(name) / (model + ".tla")
        if trace is not None:
            (path.parent / "Recorded.tla").write_text(trace, encoding="utf-8")
            (path.parent / "BoltAgent.tla").write_bytes((HERE / "BoltAgent.tla").read_bytes())
        path.write_text(text, encoding="utf-8")
        path.with_suffix(".cfg").write_text(config, encoding="utf-8")
        p = subprocess.run([*command, "-workers", "1", "-noGenerateSpecTE", path.name],
                           cwd=name, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, encoding="utf-8", timeout=150)
    output = p.stdout
    if violation:
        require(p.returncode == 12 and f"Invariant {violation} is violated" in output and SUCCESS not in output,
                f"Expected {violation}. Got exit {p.returncode}.\n{output[-1400:]}")
        states = re.findall(r"(?m)^State (\d+): ", output)
        require(states, f"Missing counterexample for {violation}.")
        return {"violated": violation, "steps": int(states[-1])}
    require(p.returncode == 0 and SUCCESS in output and "Error:" not in output, output[-1400:])
    if "PROPERTY" in config:
        require("Finished checking temporal properties" in output, "Temporal properties were skipped.")
    size = re.search(r"([\d,]+) states generated, ([\d,]+) distinct states found, 0 states left on queue\.", output)
    depth = re.search(r"depth of the complete state graph search is (\d+)", output)
    require(size and depth, "Search did not finish.")
    return tuple(int(n.replace(",", "")) for n in [*size.groups(), depth[1]])

def schedule(cases, jobs):
    """Each case has a fresh process and directory. Only the caller writes the report."""
    if jobs == 1:
        for execute, record in cases:
            record(execute())
        return
    pool = ThreadPoolExecutor(max_workers=jobs)
    pending = {}
    cases = iter(cases)
    exhausted = False
    try:
        while True:
            while not exhausted and len(pending) < jobs:
                next_case = next(cases, None)
                if next_case is None:
                    exhausted = True
                    break
                execute, record = next_case
                pending[pool.submit(execute)] = record
            if not pending:
                break
            completed, _ = wait(pending, return_when=FIRST_COMPLETED)
            for job in completed:
                record = pending.pop(job)
                record(job.result())
    finally:
        # Never feed more checks after failure or interrupt. In-flight child
        # processes still have their own deadline and clean up their directories.
        pool.shutdown(wait=True, cancel_futures=True)


def result(target, label, message, outcome):
    target[label] = outcome
    print(message, flush=True)


def verify(engine, command, model, quick, report):
    path = HERE / (model + ".tla")
    source, cfg = path.read_bytes(), path.with_suffix(".cfg").read_bytes()
    text, config = source.decode(), cfg.decode()
    report.update(model=hashlib.sha256(source).hexdigest(), config=hashlib.sha256(cfg).hexdigest(),
                  counterexamples={}, witnesses={})

    def baseline(stats):
        require(stats == COVERAGE[model], f"Coverage drift in {model}. Got {stats}.")
        report.update(generated=stats[0], states=stats[1], depth=stats[2])
        print(f"{engine} · {model} · {stats[1]} states at depth {stats[2]}", flush=True)

    yield partial(run, command, model, text, config), baseline
    if quick:
        return
    for label, (site, value, rule) in MUTANTS[model].items():
        require(text.count(site) == 1, f"Ambiguous mutation {label}")
        yield (partial(run, command, model, text.replace(site, value), config, rule),
               partial(result, report["counterexamples"], label,
                       f"{engine} · {model} · rejected {label} · {rule}"))
    for label, state in WITNESSES[model].items():
        probe = "Unreachable" + label
        changed = text.rsplit("====", 1)[0].rstrip("=").rstrip() + f"\n{probe} == ~({state})\n====\n"
        yield (partial(run, command, model, changed, config + f"\nINVARIANT {probe}\n", probe),
               partial(result, report["witnesses"], label, f"{engine} · {model} · reached {label}"))


def replay(engine, command, quick, report):
    text = (HERE / "AgentReplay.tla").read_text()
    config = (HERE / "AgentReplay.cfg").read_text()
    trace = recorded()

    def baseline(stats):
        print(f"{engine} · replayed {len(SAMPLES)} recorded runs · {stats[1]} states", flush=True)
        report.update(files=SAMPLES, generated=stats[0], states=stats[1], depth=stats[2],
                      projection=hashlib.sha256(trace.encode()).hexdigest())

    yield partial(run, command, "AgentReplay", text, config, trace=trace), baseline
    if not quick:
        damaged = trace.replace('steps |-> <<"baseline"', 'steps |-> <<"baseline", "baseline"', 1)
        forged = trace.replace('verdict |-> "verified"', 'verdict |-> "answered"', 1)
        for label, invariant, changed in [("duplicate_baseline", "ValidStep", damaged),
                                          ("false_verdict", "MatchesRun", forged)]:
            require(changed != trace, f"Missing replay mutation {label}")
            yield (partial(run, command, "AgentReplay", text, config, invariant, changed),
                   partial(result, report, label, f"{engine} · replay · rejected {label}"))


def suite(args, reports):
    # Check the pinned tool versions before launching any subprocess.
    for engine, command, version in list(engines(args.tlc_jar)):
        if args.tier1 and engine == "tlc":
            command.insert(1, "-XX:TieredStopAtLevel=1")
        report = reports[engine] = {"version": version, "models": {}}
        if not args.model or "AgentReplay" in args.model:
            report["replay"] = {}
            yield from replay(engine, command, args.quick, report["replay"])
        for model in COVERAGE:
            if not args.model or model in args.model:
                part = report["models"][model] = {}
                yield from verify(engine, command, model, args.quick, part)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tlc-jar", type=Path)
    parser.add_argument("--quick", action="store_true", help="Skip counterexamples and coverage witnesses")
    parser.add_argument("--model", action="append", choices=[*COVERAGE, "AgentReplay"],
                        help="Check just this model. Repeat to choose several. Default checks the entire suite.")
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=1,
                        help="Maximum simultaneous checks. Each has an independent heap and timeout.")
    parser.add_argument("--tier1", action="store_true",
                        help="For small TLC runs, cap HotSpot at first-tier compilation.")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.tier1 and args.tlc_jar is None:
        parser.error("--tier1 requires --tlc-jar")
    reports = {}
    schedule(suite(args, reports), args.jobs)
    if args.out:
        args.out.write_text(json.dumps(reports, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
