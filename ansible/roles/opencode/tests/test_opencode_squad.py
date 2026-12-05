"""Unit tests for opencode_squad / opencode_squad_model_data.  Run from ansible/roles/opencode:  python3 -I -m unittest discover -s tests"""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "filter_plugins"))

from opencode_squad import AnsibleFilterError, opencode_squad, opencode_squad_model_data, squad_agent_name

ENDPOINTS = [{
    "provider": "m5",
    "models": {
        "big.1": {"name": "Big", "variants": [{"id": "high", "body": {}}, {"id": "low", "body": {}}, {"id": "max", "body": {}}]},
        "big-1": {"name": "Big dash", "variants": []},
    },
}]
LOCAL = [
    {"id": "fast.8", "name": "Fast", "opencode_variants": [{"id": "xhigh", "body": {}}]},
    {"id": "other", "name": "Other"},
]
LEAD = "desktop/fast.8"
ROSTER = {
    "grunts": [{"model": "desktop/fast.8", "variant": "xhigh", "info": "default   work"},
               {"model": "m5/big.1", "variant": "high", "info": "hard work"}],
    "drills": [{"model": "m5/big.1", "variant": "high", "info": "review only"}],
}


def squad(roster=None, **kw):
    args = dict(roster=copy.deepcopy(ROSTER if roster is None else roster), endpoints=copy.deepcopy(ENDPOINTS),
                local_models=copy.deepcopy(LOCAL), lead_model=LEAD)
    args.update(kw)
    return opencode_squad(**args)


def with_entry(role, entry):
    r = copy.deepcopy(ROSTER)
    r[role].append(entry)
    return r


class RosterTests(unittest.TestCase):
    def test_roster_keyed_by_model_with_one_variant_per_role(self):
        r = squad()["roster"]
        self.assertEqual(r["version"], 1)
        self.assertEqual(r["grunts"], {"desktop/fast.8": {"variant": "xhigh"}, "m5/big.1": {"variant": "high"}})
        self.assertEqual(r["drills"], {"m5/big.1": {"variant": "high"}})

    def test_entry_without_variant_has_no_variant_key(self):
        r = squad({"grunts": [{"model": "desktop/fast.8"}]})["roster"]
        self.assertEqual(r["grunts"], {"desktop/fast.8": {}})
        self.assertEqual(r["drills"], {})

    def test_agent_names_follow_the_plugin_slug(self):
        self.assertEqual(squad_agent_name("m5/deepseek-v4.1-flash-tp2", "grunt"), "grunt-m5-deepseek-v4-1-flash-tp2")
        self.assertEqual(squad_agent_name("desktop/qwen3.8-27b-swift-text", "drill"), "drill-desktop-qwen3-8-27b-swift-text")
        self.assertEqual(squad()["agent_names"], ["grunt-desktop-fast-8", "grunt-m5-big-1", "drill-m5-big-1"])

    def test_max_is_refused_for_grunt_and_drill(self):
        for role in ("grunts", "drills"):
            with self.assertRaisesRegex(AnsibleFilterError, "not allowed"):
                squad(with_entry(role, {"model": "m5/big.1", "variant": "max"}) if role == "grunts" else
                      {"grunts": ROSTER["grunts"], "drills": [{"model": "m5/big.1", "variant": "max"}]})

    def test_max_is_only_refused_by_denied_variants(self):
        r = squad({"grunts": [{"model": "desktop/fast.8"}], "drills": [{"model": "m5/big.1", "variant": "max"}]}, denied_variants=())
        self.assertEqual(r["roster"]["drills"]["m5/big.1"], {"variant": "max"})

    def test_unknown_variant_and_unknown_model_fail(self):
        with self.assertRaisesRegex(AnsibleFilterError, "not defined"):
            squad({"grunts": [{"model": "m5/big.1", "variant": "xhigh"}]})
        with self.assertRaisesRegex(AnsibleFilterError, "not in the m5 catalog"):
            squad({"grunts": [{"model": "m5/nope"}]})
        with self.assertRaisesRegex(AnsibleFilterError, "provider/model-id"):
            squad({"grunts": [{"model": "nope"}]})

    def test_worker_on_the_leads_provider_must_be_the_lead(self):
        with self.assertRaisesRegex(AnsibleFilterError, "would unload the lead"):
            squad(with_entry("grunts", {"model": "desktop/other"}))
        with self.assertRaisesRegex(AnsibleFilterError, "would unload the lead"):
            squad(with_entry("drills", {"model": "desktop/other"}))

    def test_duplicates_and_empty_roster_fail(self):
        with self.assertRaisesRegex(AnsibleFilterError, "listed twice"):
            squad(with_entry("grunts", {"model": "m5/big.1", "variant": "low"}))
        with self.assertRaisesRegex(AnsibleFilterError, "no grunts"):
            squad({"grunts": [], "drills": ROSTER["drills"]})
        with self.assertRaisesRegex(AnsibleFilterError, "no grunts"):
            squad({})

    def test_two_models_with_the_same_slug_fail(self):
        # big.1 and big-1 both become grunt-m5-big-1: the plugin would let one replace the other
        with self.assertRaisesRegex(AnsibleFilterError, "same agent id"):
            squad({"grunts": [{"model": "m5/big.1"}, {"model": "m5/big-1"}]})

    def test_lead_must_be_in_the_catalog(self):
        with self.assertRaisesRegex(AnsibleFilterError, "not in the desktop catalog"):
            squad(lead_model="desktop/nope")


class NoLeadRestrictionTests(unittest.TestCase):
    def test_nothing_is_rendered_for_the_lead(self):
        # the lead (`build`) keeps its default permissions: the filter returns the roster, the rules and the names only
        self.assertEqual(sorted(squad()), ["agent_names", "model_data", "roster"])


class ModelDataTests(unittest.TestCase):
    def test_info_has_exact_agent_names_and_the_rules(self):
        m = squad(provider_notes={"m5": "local"})["model_data"]
        self.assertEqual(m["providers"], {"m5": "local"})
        self.assertEqual(m["models"]["desktop/fast.8"]["info"],
                         "Agent names, copy them exactly: grunt-desktop-fast-8. default work")
        self.assertEqual(m["models"]["m5/big.1"]["info"],
                         "Agent names, copy them exactly: grunt-m5-big-1, drill-m5-big-1. hard work review only")

    def test_merge_keeps_what_the_plugin_and_the_user_wrote(self):
        existing = {"_meta": {"generated": "x"}, "providers": {"google": "api", "m5": "old"},
                    "models": {"m5/big.1": {"info": "stale", "billing": "subscription", "cache_ttl_seconds": 300},
                               "other/x": {"info": "kept"}}}
        desired = squad(provider_notes={"m5": "local"})["model_data"]
        merged = opencode_squad_model_data(copy.deepcopy(existing), desired)
        self.assertEqual(merged["_meta"], {"generated": "x"})
        self.assertEqual(merged["providers"], {"google": "api", "m5": "local"})
        self.assertEqual(merged["models"]["m5/big.1"]["billing"], "subscription")
        self.assertEqual(merged["models"]["m5/big.1"]["cache_ttl_seconds"], 300)
        self.assertEqual(merged["models"]["m5/big.1"]["info"], desired["models"]["m5/big.1"]["info"])
        self.assertEqual(merged["models"]["other/x"], {"info": "kept"})

    def test_merge_is_idempotent_and_handles_a_missing_file(self):
        desired = squad(provider_notes={"m5": "local"})["model_data"]
        once = opencode_squad_model_data({}, desired)
        self.assertEqual(opencode_squad_model_data(copy.deepcopy(once), desired), once)
        self.assertEqual(once["models"].keys(), desired["models"].keys())


if __name__ == "__main__":
    unittest.main()
