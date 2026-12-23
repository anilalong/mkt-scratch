"""The shape of a T1 pull request, read from git objects (gate_t1.pr_shape): one added action,
its valid T1 card with the action's hash, the brief owned by the card's agent at tier T1, and
nothing outside the T1 paths."""

import unittest

from tests.t1_freeze import support as s

from control import gate_t1  # noqa: E402


class ShapeTest(unittest.TestCase):
    def setUp(self):
        self.repo = s.T1Repo()

    def tearDown(self):
        self.repo.cleanup()

    def shape(self, **over):
        head = self.repo.head(s.t1_files(**over))
        return gate_t1.pr_shape(self.repo.base, head, repo=self.repo.dir)

    def rule(self, **over):
        out = self.shape(**over)
        return out["errors"][0][0] if out["errors"] else None

    def test_a_valid_t1_pull_request(self):
        out = self.shape(**{"ledger/audit/2026-10-20/s.tsv": "line\n",
                            "inputs/untrusted/2026-10-20/a.txt": "fetched text\n"})
        self.assertEqual(out["errors"], [])
        self.assertEqual((out["action_id"], out["action_path"], out["card_path"], out["agent"]),
                         (s.BRIEF, s.ACTION, s.CARD, s.AGENT))

    def test_exactly_one_added_action(self):
        self.assertEqual(self.rule(**{"actions/B-2026w43-03.json": "{}\n"}), "t1-action")
        self.assertEqual(self.rule(**{s.ACTION: None}), "t1-action")

    def test_a_changed_action_is_not_an_added_one(self):
        repo = s.T1Repo(base_files={s.ACTION: "{}\n"})
        try:
            head = repo.head(s.t1_files())
            out = gate_t1.pr_shape(repo.base, head, repo=repo.dir)
            self.assertEqual(out["errors"][0][0], "t1-action")
        finally:
            repo.cleanup()

    def test_nothing_outside_the_t1_paths(self):
        for path in ("memory/01-product-facts.md", "scripts/x.sh", ".github/workflows/x.yml", "plan/x.md",
                     "cards/B-2026w43-09.md", "actions/notes.txt"):
            with self.subTest(path=path):
                self.repo = s.T1Repo()
                self.assertEqual(self.rule(**{path: "x\n"}), "t1-scope")
                self.repo.cleanup()
        self.repo = s.T1Repo()

    def test_a_deleted_file_is_outside_the_t1_paths(self):
        repo = s.T1Repo(base_files={"drafts/old.md": "old\n"})
        try:
            head = repo.head(dict(s.t1_files(), **{"drafts/old.md": None}))
            self.assertEqual(gate_t1.pr_shape(repo.base, head, repo=repo.dir)["errors"][0][0], "t1-scope")
        finally:
            repo.cleanup()

    def test_a_flagged_third_party_file_never_ships_at_t1(self):
        self.assertEqual(self.rule(**{"inputs/untrusted/2026-10-20/a.txt": "x\n",
                                      "inputs/untrusted/2026-10-20/a.txt.flag": "p01 line 1\n"}),
                         "instruction-found")

    def test_the_card(self):
        self.assertEqual(self.rule(**{s.CARD: None}), "card-invalid")
        self.assertEqual(self.rule(**{s.CARD: s.card(tier="T2")}), "card-tier")
        self.assertEqual(self.rule(**{s.CARD: s.card(status="failed")}), "card-tier")
        self.assertEqual(self.rule(**{s.CARD: s.card(action_text="{}\n")}), "card-invalid")
        self.assertEqual(self.rule(**{s.CARD: s.card(pii_scan="failed")}), "card-invalid")
        self.assertEqual(self.rule(**{s.CARD: s.card(instruction_found="yes")}), "card-invalid")
        self.assertEqual(self.rule(**{s.CARD: s.card().replace("## risks\n\nnone", "## risks\n\nwrite to jane.doe@acme-corp.com")}),
                         "card-invalid")

    def test_every_card_names_the_same_agent(self):
        other = s.card(agent="content_writer", brief_id="B-2026w43-02")
        # A second card file under drafts/ is not a card; a second card under cards/ is outside the paths.
        self.assertEqual(self.rule(**{"cards/B-2026w43-02-r1.md": other}), "t1-scope")

    def test_the_brief(self):
        self.assertEqual(self.rule(**{"briefs/%s.md" % s.BRIEF: s.brief().replace("2026-10-23", "2026-10-30")}), "t1-scope",
                         "a brief in the pull request is outside the T1 paths")
        for base, rule in ((s.brief(owner="content_writer"), "card-owner"), (s.brief(tier="T2"), "brief-tier"),
                           (s.brief(tier="T3"), "brief-tier"), (None, "brief-missing")):
            with self.subTest(rule=rule):
                repo = s.T1Repo(base_files={"briefs/%s.md" % s.BRIEF: base})
                try:
                    head = repo.head(s.t1_files())
                    self.assertEqual(gate_t1.pr_shape(repo.base, head, repo=repo.dir)["errors"][0][0], rule)
                finally:
                    repo.cleanup()


if __name__ == "__main__":
    unittest.main()
