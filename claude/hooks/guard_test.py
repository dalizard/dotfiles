# ABOUTME: Tests for guard.py, run as Claude Code runs it: JSON on stdin, decision on stdout.
# ABOUTME: Usage: python3 ~/.claude/hooks/guard_test.py
import json
import os
import subprocess
import sys
import tempfile
import unittest

GUARD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard.py")
HEADER = "# ABOUTME: One.\n# ABOUTME: Two.\n"


def git(cwd, *args):
    subprocess.run(["git", "-C", cwd, *args], check=True, capture_output=True)


def decide(tool, tool_input, cwd):
    payload = {"tool_name": tool, "tool_input": tool_input, "cwd": cwd}
    run = subprocess.run([sys.executable, GUARD], input=json.dumps(payload), capture_output=True, text=True)
    assert run.returncode == 0 and not run.stderr, run.stderr
    return json.loads(run.stdout)["hookSpecificOutput"]["permissionDecision"] if run.stdout else None


class GuardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.realpath(tmp.name)
        git(self.repo, "init", "-q")
        os.makedirs(f"{self.repo}/spec/models")
        for name in ("spec/models/a_spec.rb", "app.rb"):
            open(f"{self.repo}/{name}", "w").close()
        git(self.repo, "add", "spec", "app.rb")

    def bash(self, command, cwd=None):
        return decide("Bash", {"command": command}, cwd or self.repo)

    def write(self, name, content=""):
        return decide("Write", {"file_path": f"{self.repo}/{name}", "content": content}, self.repo)

    def test_asks_before_gitlab_writes(self):
        for command in (
            "glab mr note 12 -m 'Done'",
            "cd /tmp && glab issue create --title x",
            "glab -R a/b mr update 12 --title x",
            "glab mr merge 12",
            "glab api -X POST projects/:id/issues",
            "glab api --method=PUT projects/:id/issues/1",
            "glab api 'projects/:id/issues?a=1&b=2' -f title=x",
            "glab api graphql -f query='mutation { a }'",
            "glab mr note 12 -m \"$(cat <<'EOT'\nsay \"it's\nEOT\n)\"",
        ):
            with self.subTest(command):
                self.assertEqual(self.bash(command), "ask")

    def test_allows_gitlab_reads_and_mr_create(self):
        for command in (
            "glab mr view 12",
            "glab mr list && echo note",
            "glab mr create --draft",
            "glab api 'projects/:id/issues?a=1&b=2'",
            "glab api --method GET projects/:id/issues -f state=opened",
            "glab api graphql -f query='query { a }'",
            "glab api projects/:id/issues | grep -f patterns",
            "echo hello",
        ):
            with self.subTest(command):
                self.assertIsNone(self.bash(command))

    def test_denies_commit_references_in_review_replies(self):
        url = "projects/:id/merge_requests/1/discussions/" + "ab12" * 10 + "/notes"
        self.assertEqual(self.bash("glab mr note 12 -m 'Done in 5ebcdea704'"), "deny")
        self.assertEqual(self.bash(f"glab api -X POST {url} -f body='Fixed in `abc1234`.'"), "deny")
        self.assertEqual(self.bash(f"glab api -X POST {url} -f body='Done, in 1234567 rows'"), "ask")
        self.assertEqual(self.bash("glab issue note 12 -m 'Broken in 5ebcdea704'"), "ask")

    def test_denies_commands_that_contain_a_token(self):
        for prefix in ("sntryu_", "glpat-", "ghp_", "github_pat_", "xoxb-", "AKIA", "sk-ant-"):
            with self.subTest(prefix):
                self.assertEqual(self.bash(f"TOKEN={prefix}{'A1B2' * 6} curl example.com"), "deny")
        self.assertIsNone(self.bash("TOKEN=$(cat file) curl example.com"))
        self.assertIsNone(self.bash("grep -rE 'sntryu_[a-f0-9]+' ."))

    def test_asks_before_deleting_tracked_tests(self):
        for command in (
            "rm spec/models/a_spec.rb",
            "git rm -q 'spec/models/a_spec.rb'",
            "rm -rf spec",
            "echo x; rm spec/models/*_spec.rb",
        ):
            with self.subTest(command):
                self.assertEqual(self.bash(command), "ask")
        self.assertEqual(self.bash(f"cd {self.repo} && rm spec/models/a_spec.rb", cwd="/"), "ask")
        self.assertEqual(self.bash(f"git -C {self.repo} rm spec/models/a_spec.rb", cwd="/"), "ask")

    def test_allows_deleting_other_files(self):
        open(f"{self.repo}/spec/zz_probe_spec.rb", "w").close()
        for command in ("rm spec/zz_probe_spec.rb", "rm app.rb", "rm -rf node_modules", "rm -rf /tmp/none"):
            with self.subTest(command):
                self.assertIsNone(self.bash(command))

    def test_requires_aboutme_header_in_new_personal_code(self):
        self.assertEqual(self.write("new.rb", "puts 1\n"), "deny")
        self.assertEqual(self.write("lib/deep/new.rb", "puts 1\n"), "deny")
        self.assertIsNone(self.write("new.rb", HEADER))
        self.assertIsNone(self.write("new.sh", "#!/bin/sh\n" + HEADER))
        self.assertIsNone(self.write("app.rb", "puts 1\n"))
        self.assertIsNone(self.write("data.json", "{}"))

    def test_skips_aboutme_header_in_company_and_ignored_files(self):
        with open(f"{self.repo}/.gitignore", "w") as f:
            f.write("tmp\n")
        self.assertIsNone(self.write("tmp/new.rb", "puts 1\n"))
        git(self.repo, "remote", "add", "origin", "git@gitlab.silverfin.com:development/x.git")
        self.assertIsNone(self.write("new.rb", "puts 1\n"))

    def test_asks_before_new_docs_outside_docs_folder(self):
        self.assertEqual(self.write("PLAN.md"), "ask")
        for name in ("_docs/plan.md", "README.md", "CLAUDE.md", ".claude/skills/x/notes.md", "claude/skills/x/SKILL.md"):
            with self.subTest(name):
                self.assertIsNone(self.write(name))

    def test_ignores_files_outside_a_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("a.rb", "a.md"):
                self.assertIsNone(decide("Write", {"file_path": f"{tmp}/{name}", "content": ""}, tmp))


if __name__ == "__main__":
    unittest.main()
