"""Metadata about zero provider requests must not conceal work or billing."""
from copy import deepcopy
from unittest import TestCase

import check_standalone


class StandaloneUsage(TestCase):
    usage = dict(api_key_calls=0, chatgpt_requests=0, billed_microusd=None,
                 codex_invocations=0, decisions=0, edits=0, input_tokens=None,
                 cache=dict(reporting_turns=0, coverage=None),
                 token_coverage=dict(attempts=0, complete=True, source="provider",
                                     scope="reported turns only"),
                 transport=dict(request_bodies=0, request_body_bytes=None,
                                scope="serialized bodies on measured attempts, excludes headers and framing"))

    def test_metadata_and_zero_counts(self):
        self.assertTrue(check_standalone.idle(self.usage))
        self.assertTrue(check_standalone.idle(dict(self.usage, billed_microusd=0)))

    def test_charges_actions_and_transport(self):
        for key in ("billed_microusd", "api_key_calls", "chatgpt_requests", "input_tokens",
                    "edits", "new_counter", "codex_invocations", "decisions"):
            with self.subTest(key=key):
                self.assertFalse(check_standalone.idle(dict(self.usage, **{key: 1})))
        for group, key in (("cache", "reporting_turns"), ("token_coverage", "attempts"),
                           ("transport", "request_bodies"), ("transport", "request_body_bytes"),
                           ("token_coverage", "complete"), ("transport", "scope")):
            with self.subTest(group=group, key=key):
                attempted = deepcopy(self.usage)
                attempted[group][key] = 1
                self.assertFalse(check_standalone.idle(attempted))

    def test_missing_and_invalid_counters(self):
        for malformed in (None, {}, dict(self.usage, cache=None), dict(self.usage, token_coverage={}),
                          dict(self.usage, transport=0), dict(self.usage, billed_microusd={}),
                          dict(self.usage, decisions=False)):
            with self.subTest(value=malformed):
                self.assertFalse(check_standalone.idle(malformed))
