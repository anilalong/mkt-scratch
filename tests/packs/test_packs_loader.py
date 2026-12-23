"""The pack loader, lib/pack.py (docs/CONTRACTS.md section 26): the marketing pack equals today's
constants, the eng pack's values, the checks that refuse a bad pack, and how the core finds its pack."""

import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.packs import support

from lib import bash_policy, cards, ghapi_policy, killswitch, pack, paths  # noqa: E402

ROOT = support.ROOT


def load_hooks():
    import importlib.util
    spec = importlib.util.spec_from_file_location("mkt_hooks_for_packs", os.path.join(ROOT, ".claude", "hooks", "hooks.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class MarketingPackTest(unittest.TestCase):
    """The marketing pack at the root holds exactly the values that were constants (the defaults)."""

    def test_root_pack_file_is_the_defaults(self):
        with open(os.path.join(ROOT, "pack.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), pack.DEFAULTS)
        self.assertEqual(pack.load(ROOT).to_json(), pack.DEFAULTS)

    def test_the_active_pack_of_this_template_is_marketing(self):
        pk = pack.active()
        self.assertEqual((pk.id, pk.root, pk.core, pk.branch_prefix), ("marketing", "", "scripts", "claude/"))
        self.assertEqual(os.path.realpath(pack.repo_root()), os.path.realpath(ROOT))
        self.assertEqual(pk.source, "pack.json")

    def test_values_equal_the_constants(self):
        pk = pack.active()
        hooks = load_hooks()
        self.assertEqual(pk.scripts, bash_policy.DOER_SCRIPTS)
        self.assertEqual(pk.kill_roles, killswitch.MAIN_SESSION_ROLES)
        self.assertEqual(pk.doer_labels, ghapi_policy.DOER_LABELS)
        self.assertEqual((pk.budget_calls, pk.budget_seconds), (hooks.BUDGET_MAX_CALLS, hooks.BUDGET_MAX_SECONDS))
        self.assertEqual(pk.control_files, hooks.CONTROL_VERDICT_FILES)
        self.assertEqual(pk.brief_id_re.pattern, cards.BRIEF_ID_RE.pattern)
        self.assertEqual(pk.card_id_re.pattern, cards.CARD_ID_RE.pattern)
        self.assertEqual(pk.rerun_card_id_re.pattern, cards.RERUN_CARD_ID_RE.pattern)
        self.assertEqual(pk.routine_names, ("sense", "make", "plan", "review", "retro", "talk-office", "talk-marketing",
                                            "smoke"))
        self.assertEqual(pk.lock_routines, ("sense", "make", "plan", "review", "retro", "smoke"))
        # The talk routines (docs/CONTRACTS.md section 27.4): each head, no lock, no card id, the mode variable.
        self.assertEqual(pk.talk_routines, {"talk-office": "chief_of_staff", "talk-marketing": "cmo"})
        self.assertEqual(pk.mode_variable, "MKT_MODE")
        self.assertEqual(paths.TALK_MODE, pack.TALK_ENVIRONMENT)
        for name in pk.talk_routines:
            self.assertEqual((pk.routine(name)["schedule"], pk.routine(name)["lock"],
                              pk.routine(name)["environment"]), ("", False, "talk"))
            self.assertIsNone(pk.card_id_re.match("%s-2026-12-28" % name))
        self.assertEqual(pk.card_keys, {})
        self.assertIsNone(pk.path_policy())
        self.assertEqual(paths.agent_rename_re(pk), paths.AGENT_RENAME_RE)
        self.assertEqual(hooks.PACK_FILES, pack.PACK_FILES)
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        from control import merge_audit, switch
        self.assertEqual((merge_audit.BOT_VARIABLE, merge_audit.OWNER_VARIABLE, merge_audit.MACHINE_BRANCH_PREFIX),
                         (switch.BOT_VARIABLE, "MKT_OWNER_LOGIN", "claude/"))
        self.assertEqual(merge_audit.WORKFLOW_FILE, ".github/workflows/merge-audit.yml")

    def test_the_pack_files_are_owner_only(self):
        with open(os.path.join(ROOT, ".claude", "settings.json"), encoding="utf-8") as f:
            deny = json.load(f)["permissions"]["deny"]
        for rule in ("Edit(/pack.json)", "Edit(/packs/**)"):
            self.assertIn(rule, deny)
        for p in ("pack.json", "packs/eng/pack.json", "packs/eng/policy/paths.json"):
            self.assertEqual(paths.classify(p), "owner")
            self.assertFalse(paths.is_doer_writable(p))

    def test_labels_are_the_contract_list(self):
        contracts = support.read("docs/CONTRACTS.md")
        line = re.search(r"^Labels: (.*)\.$", contracts, re.M).group(1)
        self.assertEqual(list(pack.active().labels), re.findall(r"`([^`]+)`", line))

    def test_open_pr_and_lock_read_the_pack(self):
        for rel in ("scripts/lock.sh", "scripts/open_pr.sh"):
            text = support.read(rel)
            with self.subTest(script=rel):
                self.assertIn('pack_get() { python3 -I "$here/lib/pack.py" get "$1"; }', text)
                self.assertIn('prefix="$(pack_get branch_prefix)"', text)
        self.assertIn('routines="$(pack_get lock_routines)"', support.read("scripts/lock.sh"))
        self.assertIn('pack_labels="$(pack_get doer_labels)"', support.read("scripts/open_pr.sh"))

    def test_cli_get(self):
        def get(key):
            p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "lib", "pack.py"), "get", key],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            return p.stdout.strip()
        self.assertEqual(get("branch_prefix"), "claude/")
        self.assertEqual(get("lock_routines"), "sense make plan review retro smoke")
        self.assertEqual(get("doer_labels"), "T2 T3 friday-batch memory plan duplicate report directive")
        self.assertEqual(get("talk_routines"), "talk-marketing talk-office")
        self.assertEqual(get("mode_variable"), "MKT_MODE")
        self.assertEqual(os.path.realpath(get("repo_root")), os.path.realpath(ROOT))
        p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "lib", "pack.py"), "get", "nope"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(p.returncode, 2)


class EngPackTest(unittest.TestCase):
    def setUp(self):
        self.pk = support.eng_pack()

    def test_values(self):
        pk = self.pk
        self.assertEqual((pk.id, pk.root, pk.core, pk.branch_prefix), ("eng", "eng/", "eng/core", "eng/"))
        self.assertEqual((pk.budget_calls, pk.budget_minutes), (600, 120))
        self.assertEqual(pk.routine_names, ("plan", "make", "fix", "verify"))
        self.assertEqual(pk.main_roles, ("eng_lead",))
        self.assertEqual(pk.kill_roles, ("eng_lead",))
        self.assertEqual((pk.owner_variable, pk.bot_variable), ("ENG_OWNER_LOGIN", "ENG_BOT_LOGIN"))
        self.assertEqual(pk.card_keys, {"deploy": ("none", "site", "api-then-site")})
        self.assertEqual(pk.brief_prefix, "E")
        self.assertFalse(pk.reruns)
        self.assertEqual(pk.path("cards"), "eng/cards")
        self.assertEqual(pk.spec_path, "eng/design/spec.json")
        self.assertEqual(pk.dormant_dir, "eng/agents-dormant")
        self.assertEqual(pk.mode_variable, "ENG_MODE")
        self.assertEqual(pk.routine("verify")["environment"], "verify")
        self.assertIn("api-deploy-first", pk.doer_labels)
        for label in ("owner-ok", "eng-overturned", "eng-request", "page", "cross-browser"):
            self.assertNotIn(label, pk.doer_labels, "only the owner or workflows set %s" % label)
        self.assertEqual(pk.path_policy().classify("apps/web/api/index.ts"), "owner")

    def test_ids(self):
        pk = self.pk
        for good in ("E-2026w45-01", "plan-2026-11-02", "make-2026-11-03", "fix-2026-11-04", "verify-2026-11-05"):
            self.assertTrue(pk.card_id_re.match(good), good)
        for bad in ("B-2026w45-01", "E-2026w45-01-r1", "sense-2026-11-02", "E-2026w45-1", "eng-2026-11-02"):
            self.assertFalse(pk.card_id_re.match(bad), bad)
        self.assertTrue(pk.brief_id_re.match("E-2026w45-01"))
        self.assertFalse(pk.brief_id_re.match("B-2026w45-01"))
        self.assertIsNone(cards.split_rerun_card_id("E-2026w45-01-r1", pk))
        self.assertTrue(pk.card_path_re.match("eng/cards/E-2026w45-01.md"))
        self.assertFalse(pk.card_path_re.match("cards/E-2026w45-01.md"))

    def test_card_validation_needs_the_deploy_key(self):
        with tempfile.TemporaryDirectory() as d:
            support.write_eng_spec(d)
            text = support.ENG_CARD
            self.assertEqual(cards.validate_card_text(text, card_id="E-2026w45-01", root=d, pack=self.pk), [])
            no_key = text.replace("deploy: site\n", "")
            self.assertIn("front matter key 'deploy' is missing or empty",
                          cards.validate_card_text(no_key, card_id="E-2026w45-01", root=d, pack=self.pk))
            bad = text.replace("deploy: site", "deploy: api")
            self.assertIn("deploy must be none, site or api-then-site",
                          cards.validate_card_text(bad, card_id="E-2026w45-01", root=d, pack=self.pk))
            # The marketing pack does not know the key: the same card is refused there.
            errors = cards.validate_card_text(text, card_id="E-2026w45-01", root=d, pack=pack.defaults())
            self.assertIn(cards.UNKNOWN_KEYS_ERROR, errors)
            # A marketing brief id is not an eng card.
            wrong = text.replace("E-2026w45-01", "B-2026w45-01")
            self.assertTrue(cards.validate_card_text(wrong, card_id="B-2026w45-01", root=d, pack=self.pk))

    def test_kill_roles(self):
        rows = killswitch.parse("rows:\n  - scope: agent\n    target: eng_lead\n    reason: stop\n")
        self.assertIsNotNone(killswitch.first_match(rows, None, lambda a: None, roles=self.pk.kill_roles))
        rows = killswitch.parse("rows:\n  - scope: agent\n    target: chief_of_staff\n    reason: stop\n")
        self.assertIsNone(killswitch.first_match(rows, None, lambda a: None, roles=self.pk.kill_roles))
        self.assertIsNotNone(killswitch.first_match(rows, None, lambda a: None))  # the marketing roles

    def test_cli_check(self):
        p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "lib", "pack.py"), "check",
                            support.ENG_PACK_FILE], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("pack eng: ok", p.stdout)


class ValidationTest(unittest.TestCase):
    """A pack that is wrong is refused (PackError), so every caller fails closed."""

    def base(self):
        with open(support.ENG_PACK_FILE, encoding="utf-8") as f:
            return json.load(f)

    def refused(self, data, needle):
        with self.assertRaises(pack.PackError) as cm:
            pack.parse(data)
        self.assertIn(needle, str(cm.exception))

    def test_keys(self):
        d = self.base()
        d["extra"] = 1
        self.refused(d, "unknown keys: extra")
        d = self.base()
        del d["budget"]
        self.refused(d, "missing keys: budget")
        d = self.base()
        d["schema"] = 2
        self.refused(d, "schema must be 1")

    def test_kill_roles_hold_every_main_role(self):
        d = self.base()
        d["kill_roles"] = ["frontend_engineer"]
        self.refused(d, "kill_roles must hold every routine's main_role")

    def test_layout(self):
        d = self.base()
        d["core"] = "scripts"
        self.refused(d, "core must be a folder directly under root")
        d = self.base()
        d["root"] = "eng"
        self.refused(d, "root is missing or not valid")
        d = copy.deepcopy(pack.DEFAULTS)
        d["root"] = "mkt/"
        d["core"] = "mkt/core"
        self.refused(d, "paths builtin holds the marketing classes")
        d = self.base()
        d["branch_prefix"] = "eng"
        self.refused(d, "branch_prefix")
        d = self.base()
        d["paths"] = "../paths.json"
        self.refused(d, "paths must be a relative path")

    def test_pnpm_never_permits_dependencies_or_deploys(self):
        for words in (["add", "left-pad"], ["remove", "x"], ["update"], ["up"], ["dlx", "x"], ["exec", "vitest"],
                      ["cf:deploy"], ["cf:dry"], ["run", "cf:deploy:api"], ["install"],
                      ["install", "--no-frozen-lockfile"], ["--filter", "web", "build"], ["deploy"],
                      ["run", "deploy-site"], ["wrangler"], ["node"], ["npx"], ["run", "a", "b"]):
            d = self.base()
            d["pnpm"]["commands"].append({"words": words})
            with self.subTest(words=words):
                with self.assertRaises(pack.PackError):
                    pack.parse(d)
        d = self.base()
        d["pnpm"]["e2e"]["words"] = ["exec", "playwright"]
        self.refused(d, "never permitted")
        d = self.base()
        d["pnpm"]["commands"].append({"words": ["lint"]})
        self.refused(d, "listed twice")

    def test_labels_budget_routines(self):
        d = self.base()
        d["labels"]["doer"].append("owner-ok-2")
        self.refused(d, "labels.doer names labels that labels.all lacks")
        d = self.base()
        d["budget"]["calls"] = 0
        self.refused(d, "budget.calls")
        d = self.base()
        d["budget"]["minutes"] = True
        self.refused(d, "budget.minutes")
        d = self.base()
        d["routines"][0]["schedule"] = "every monday"
        self.refused(d, "schedule")
        d = self.base()
        d["routines"].append(dict(d["routines"][0]))
        self.refused(d, "named twice")
        d = self.base()
        d["routines"][0]["prompt"] = "Run /eng plan\nand more"
        self.refused(d, "one-line prompt")
        d = self.base()
        d["logins"]["bot"] = d["logins"]["owner"]
        self.refused(d, "must differ")
        d = self.base()
        d["card_ids"]["brief_prefix"] = "EN"
        self.refused(d, "brief_prefix")
        d = self.base()
        d["card_keys"] = {"deploy": ["Site"]}
        self.refused(d, "card_keys.deploy")

    def test_install_map(self):
        d = self.base()
        d["install"]["map"].append({"from": "scripts/lib/", "to": ""})
        self.refused(d, "only a folder of the pack itself may map to the root")
        d = self.base()
        d["install"]["map"].append({"from": "scripts/x/", "to": "eng/x.py"})
        self.refused(d, "a folder (ending in /) maps to a folder")
        d = self.base()
        d["install"]["map"].append({"from": "scripts/lib/../x.py", "to": "x.py"})
        self.refused(d, "from must be a template path")
        d = self.base()
        d["install"]["map"].append({"from": "packs/eng/x.md", "to": "eng/x.md", "class": "compat"})
        self.refused(d, "class compat maps one COMPAT.md file")

    def test_duplicate_json_keys(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "pack.json")
            text = support.read("pack.json").replace('"id": "marketing",', '"id": "marketing", "id": "eng",', 1)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            with self.assertRaises(pack.PackError):
                pack.load_file(path)


class LocateTest(unittest.TestCase):
    """How a core finds its pack: the pack file above the core folder, else the defaults."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-packs-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def run_get(self, core, key):
        p = subprocess.run([sys.executable, "-I", os.path.join(self.tmp, *core.split("/"), "lib", "pack.py"), "get", key],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        return p.returncode, p.stdout.strip(), p.stderr

    def copy_lib(self, core):
        dst = os.path.join(self.tmp, *core.split("/"), "lib")
        os.makedirs(dst)
        shutil.copy2(os.path.join(ROOT, "scripts", "lib", "pack.py"), dst)

    def test_no_pack_file_is_marketing(self):
        self.copy_lib("scripts")
        self.assertEqual(self.run_get("scripts", "id")[:2], (0, "marketing"))
        self.assertIsNone(pack.locate(self.tmp))
        self.assertEqual(pack.load(self.tmp).id, "marketing")

    def test_eng_layout(self):
        self.copy_lib("eng/core")
        shutil.copy2(support.ENG_PACK_FILE, os.path.join(self.tmp, "eng", "pack.json"))
        self.assertEqual(self.run_get("eng/core", "branch_prefix")[:2], (0, "eng/"))
        code, out, _err = self.run_get("eng/core", "repo_root")
        self.assertEqual(os.path.realpath(out), os.path.realpath(self.tmp))
        self.assertEqual(pack.locate(self.tmp), "eng/pack.json")
        self.assertEqual(pack.load(self.tmp).id, "eng")

    def test_a_core_that_is_not_the_packs_is_refused(self):
        self.copy_lib("eng/tools")
        shutil.copy2(support.ENG_PACK_FILE, os.path.join(self.tmp, "eng", "pack.json"))
        code, _out, err = self.run_get("eng/tools", "id")
        self.assertEqual(code, 1)
        self.assertIn("names core eng/core", err)

    def test_two_pack_files_are_refused(self):
        shutil.copy2(os.path.join(ROOT, "pack.json"), os.path.join(self.tmp, "pack.json"))
        os.makedirs(os.path.join(self.tmp, "eng"))
        shutil.copy2(support.ENG_PACK_FILE, os.path.join(self.tmp, "eng", "pack.json"))
        with self.assertRaises(pack.PackError):
            pack.locate(self.tmp)

    def test_a_pack_file_in_the_wrong_folder_is_refused(self):
        shutil.copy2(support.ENG_PACK_FILE, os.path.join(self.tmp, "pack.json"))
        with self.assertRaises(pack.PackError):
            pack.load(self.tmp)

    def test_a_broken_pack_file_fails_closed(self):
        self.copy_lib("scripts")
        with open(os.path.join(self.tmp, "pack.json"), "w") as f:
            f.write("{not json")
        code, _out, err = self.run_get("scripts", "branch_prefix")
        self.assertEqual(code, 1)
        self.assertIn("not valid JSON", err)


if __name__ == "__main__":
    unittest.main()
