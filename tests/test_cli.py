"""Exercise the installed interface against disposable, independent Git repositories."""

import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest


KODVERK = [sys.executable, str(Path(__file__).resolve().parents[1] / "kodverk")]


class KodverkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "sample repo"
        self.root.mkdir()
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.env["KODVERK_WORKTREE_PARENT"] = str(self.root.parent / "worktrees")
        self.git("init", "-b", "main")
        self.git("config", "user.email", "test@example.org")
        self.git("config", "user.name", "Kodverk Test")
        (self.root / "AGENTS.md").write_text("Keep me\n")
        self.run_cli("init")

    def git(self, *args, cwd=None):
        return subprocess.check_output(["git", *args], cwd=cwd or self.root, env=self.env, text=True)

    def run_cli(self, *args, cwd=None, success=True, stdin=None):
        result = subprocess.run(KODVERK + list(args), cwd=cwd or self.root, env=self.env,
                                input=stdin, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0 if success else 1, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout if success else result.stderr

    def baseline(self):
        (self.root / "src").mkdir()
        (self.root / "src/main.py").write_text("pass\n")
        self.git("add", ".")
        self.git("commit", "-m", "fixture")

    def show(self, task="KV-001", cwd=None):
        return json.loads(self.run_cli("show", task, cwd=cwd))

    def create(self, *paths):
        self.run_cli("create", "Example", "--agent", "claude", "--scope", *paths)

    def start(self, *scope):
        self.baseline()
        self.create(*scope)
        self.run_cli("start", "KV-001")
        return Path(self.show()["worktree"])

    def commit_file(self, path, name, content="changed\n"):
        (path / name).write_text(content)
        self.git("add", name, cwd=path)
        self.git("commit", "-m", name, cwd=path)

    finish = ["finish", "KV-001", "--summary", "Updated", "--tests", "Checked"]

    def sync_main(self, operation):
        path = self.start("src/")
        self.assertEqual(self.show()["base_branch"], "main")
        self.commit_file(path, "src/main.py")
        self.commit_file(self.root, "upstream.txt")
        self.git(operation, "main", cwd=path)
        self.assertNotIn("upstream.txt", self.run_cli("handoff", "KV-001"))
        self.run_cli(*self.finish)
        self.git("merge", "--ff-only", "kodverk/KV-001")
        self.run_cli("done", "KV-001")

    def test_merge_scope(self):
        self.sync_main("merge")

    def test_finish_rejects_task_already_merged_into_base(self):
        path = self.start("src/")
        self.commit_file(path, "outside.txt")
        self.git("merge", "--no-ff", "-m", "premature merge", "kodverk/KV-001")
        self.assertIn("already contains", self.run_cli(*self.finish, success=False))
        self.assertEqual(self.show()["status"], "in_progress")

    def test_rebase_scope(self):
        self.sync_main("rebase")

    def test_deleted_base_requires_valid_replacement_and_rechecks_scope(self):
        path = self.start("src/")
        self.git("branch", "-m", "main", "trunk")
        self.commit_file(path, "extra")
        self.assertIn("--base", self.run_cli(*self.finish, success=False))
        for invalid in ("trunk~0", "kodverk/KV-001", "missing"):
            self.assertIn("local base", self.run_cli(*self.finish, "--base", invalid, success=False))
        self.assertIn("Outside scope", self.run_cli(*self.finish, "--base", "trunk", success=False))
        self.assertEqual(self.show()["base_branch"], "main")
        self.run_cli("extend", "KV-001", "extra")
        self.run_cli(*self.finish, "--base", "trunk")
        self.assertEqual(self.show()["base_branch"], "trunk")
        self.run_cli("done", "KV-001")

    def test_sync_does_not_hide_own_edits(self):
        path = self.start("src/")
        self.commit_file(self.root, "upstream.txt")
        self.git("merge", "main", cwd=path)
        self.commit_file(path, "upstream.txt", "local edit")
        self.assertIn("Outside scope", self.run_cli(*self.finish, success=False))

    def test_behind_local_base_skips_only_shared_upstream_changes(self):
        path = self.start("src/")
        original = self.git("rev-parse", "main")
        self.git("remote", "add", "origin", str(self.root))
        self.git("switch", "-c", "incoming")
        self.commit_file(self.root, "upstream.txt")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("switch", "main")
        self.git("branch", "--set-upstream-to=origin/main", "main")
        self.commit_file(path, "src/main.py")
        self.git("merge", "origin/main", cwd=path)
        self.assertNotIn("upstream.txt", self.run_cli("handoff", "KV-001"))
        self.run_cli(*self.finish)
        self.assertEqual(self.git("rev-parse", "main"), original)
        self.run_cli("start", "KV-001")
        self.commit_file(path, "upstream.txt", "task edit")
        self.assertIn("Outside scope: upstream.txt", self.run_cli(*self.finish, success=False))

    def test_recovery_on_detached_and_unexpected_branch(self):
        path = self.start("src/")
        self.git("switch", "--detach", cwd=path)
        self.run_cli("checkpoint", "KV-001", "--summary", "Stopped")
        self.assertIsNone(self.show()["handoffs"][-1]["git"]["branch"])
        self.assertIn("detached HEAD", self.run_cli("prompt", "KV-001"))
        self.run_cli("pause", "KV-001")
        self.git("switch", "-c", "other", cwd=path)
        self.run_cli("transfer", "KV-001", "codex")
        self.assertIn("found other", self.run_cli("handoff", "KV-001"))
        self.assertIn("WARNING", self.run_cli("prompt", "KV-001"))
        self.assertIn("found other", self.run_cli(*self.finish, success=False))
        self.git("switch", "kodverk/KV-001", cwd=path)
        self.run_cli(*self.finish)
        self.git("switch", "--detach", cwd=path)
        self.assertIn("detached HEAD", self.run_cli("done", "KV-001", success=False))

    def test_recovery_in_conflicted_rebase(self):
        path = self.start("src/")
        self.commit_file(path, "src/main.py", "task\n")
        self.commit_file(self.root, "src/main.py", "upstream\n")
        with self.assertRaises(subprocess.CalledProcessError):
            self.git("rebase", "main", cwd=path)
        conflict = (path / "src/main.py").read_bytes()
        self.run_cli("checkpoint", "KV-001", "--summary", "Conflict")
        self.run_cli("pause", "KV-001")
        self.run_cli("transfer", "KV-001", "codex")
        self.assertTrue(self.show()["handoffs"][-1]["git"]["rebasing"])
        for command in ("prompt", "handoff"):
            self.assertIn("Rebase in progress", self.run_cli(command, "KV-001"))
        self.assertIn("Rebase in progress", self.run_cli(*self.finish, success=False))
        self.assertEqual((path / "src/main.py").read_bytes(), conflict)

    def test_init_and_failed_start(self):
        self.create("src/")
        self.run_cli("init")
        self.assertEqual((self.root / "AGENTS.md").read_text(), "Keep me\n")
        self.assertIn("initial commit", self.run_cli("start", "KV-001", success=False))
        self.assertEqual(self.show()["status"], "assigned")

    def test_older_git_has_actionable_error(self):
        shim = self.root.parent / "git"
        shim.write_text('#!/bin/sh\necho "git version 2.34.1"\n')
        shim.chmod(0o755)
        self.env["PATH"] = str(shim.parent) + os.pathsep + self.env["PATH"]
        error = self.run_cli("list", success=False)
        self.assertIn("Git 2.36 or newer", error)
        self.assertIn("2.34.1", error)

    def test_retry_start_after_failed_checkout_hook(self):
        self.baseline()
        self.create("src/")
        hook = self.root / ".git/hooks/post-checkout"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.run_cli("start", "KV-001", success=False)
        path = Path(self.show()["starting"]["worktree"])
        self.commit_file(path, "src/main.py")
        (path / "local").write_text("keep")
        hook.unlink()
        self.run_cli("start", "KV-001")
        self.assertEqual(self.show()["worktree"], str(path))
        self.assertEqual((path / "local").read_text(), "keep")
        self.assertEqual((path / "src/main.py").read_text(), "changed\n")

    def test_retry_start_preserves_partial_checkout_and_branch(self):
        self.baseline()
        self.create("src/")
        self.git("branch", "kodverk/KV-001")
        old = Path(self.env["KODVERK_WORKTREE_PARENT"]) / "KV-001" / self.root.name
        old.mkdir(parents=True)
        (old / "draft").write_text("keep")
        self.run_cli("start", "KV-001")
        self.assertNotEqual(self.show()["branch"], "kodverk/KV-001")
        self.assertEqual((old / "draft").read_text(), "keep")
        self.git("rev-parse", "--verify", "refs/heads/kodverk/KV-001")

    def test_import_is_atomic_and_plan_is_inert(self):
        self.assertIn("JSON", self.run_cli("plan", "Fix tests"))
        good = {"title": "Test", "scope": ["tests/"], "verify": ["touch unexpected"]}
        for invalid in ["../escape", "/tmp/x", ".git/config", "x/../z", "src/*"]:
            bad = {**good, "scope": [invalid]}
            self.run_cli("import", "-", stdin=json.dumps([good, bad]), success=False)
        self.assertEqual(json.loads(self.run_cli("list", "--json")), [])
        self.run_cli("import", "-", stdin=json.dumps([good]))
        self.assertEqual(self.show()["status"], "open")
        self.run_cli("assign", "KV-001", "codex")
        self.assertEqual(self.show()["agent"], "codex")
        self.assertFalse((self.root / "unexpected").exists())

    def test_concurrent_claims_and_worktree_visibility(self):
        self.baseline()
        self.create("src/")
        self.create("SRC/main.py")
        ids = ["KV-001", "KV-002"]
        workers = [subprocess.Popen(KODVERK + ["start", ident], cwd=self.root, env=self.env,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                   for ident in ids]
        outputs = [proc.communicate(timeout=20) for proc in workers]
        self.assertEqual(sorted(p.returncode for p in workers), [0, 1], outputs)
        winner = next(i for i, p in enumerate(workers) if p.returncode == 0)
        self.assertIn("Scope conflict", outputs[1-winner][1])
        path = Path(self.show(ids[winner])["worktree"])
        self.run_cli("pause", ids[winner], cwd=path)
        self.assertIn("paused", self.run_cli("start", ids[1-winner], success=False))
        self.create("src-utils/")
        self.run_cli("start", "KV-003")
        self.assertEqual(self.show("KV-003", cwd=path)["status"], "in_progress")
        self.assertIn("conflict", self.run_cli("extend", "KV-003", "src/", success=False))
        self.run_cli("cancel", ids[winner])
        self.run_cli("start", ids[1-winner])
        self.assertTrue(path.is_dir())

    def test_quota_transfer_without_checkpoint(self):
        self.baseline()
        self.create("src/")
        self.run_cli("start", "KV-001")
        task = self.show()
        path = Path(task["worktree"])
        (path / "src/main.py").write_text("staged\n")
        self.git("add", "src/main.py", cwd=path)
        (path / "src/main.py").write_text("unstaged\n")
        (path / "src/new.py").write_text("new\n")
        self.run_cli("transfer", "KV-001", "codex")
        prompt = self.run_cli("prompt", "KV-001", cwd=path)
        for expected in ("Codex", "src/main.py", "src/new.py", "Checks: Unknown", "claude → codex"):
            self.assertIn(expected, prompt)
        self.assertEqual(self.git("show", ":src/main.py", cwd=path), "staged\n")
        self.assertEqual((path / "src/main.py").read_text(), "unstaged\n")
        self.assertEqual((self.root / "src/main.py").read_text(), "pass\n")
        self.assertEqual(self.show()["worktree"], str(path))

    def test_review_handoff_and_post_review_edits(self):
        self.baseline()
        self.create("src/main.py")
        self.create("src")
        self.run_cli("start", "KV-001")
        path = Path(self.show()["worktree"])
        self.run_cli("checkpoint", "KV-001", "--summary", "Partial", "--remaining", "Run tests")
        self.run_cli("pause", "KV-001")
        self.run_cli("transfer", "KV-001", "codex")
        self.assertIn("Run tests", self.run_cli("prompt", "KV-001"))
        finish = ["finish", "KV-001", "--summary", "Updated", "--tests", "2 passed", "--allow-dirty"]
        (path / "new.txt").write_text("outside\n")
        self.assertIn("new.txt", self.run_cli(*finish, success=False))
        self.git("add", "new.txt", cwd=path)
        self.git("commit", "-m", "new", cwd=path)
        self.assertIn("new.txt", self.run_cli(*finish, success=False))
        self.run_cli("extend", "KV-001", "new.txt")
        (path / "src/main.py").write_text("version 1\n")
        self.run_cli(*finish)
        self.assertIn("review", self.run_cli("start", "KV-002", success=False))
        (path / "src/main.py").write_text("version 2\n")
        self.assertIn("Changes since", self.run_cli("done", "KV-001", "--allow-dirty", success=False))
        self.run_cli("start", "KV-001")
        self.run_cli(*finish)
        self.run_cli("done", "KV-001", "--allow-dirty")
        self.assertIn("2 passed", self.run_cli("handoff", "KV-001"))
        self.run_cli("start", "KV-002")
        self.assertEqual(self.show()["status"], "done")

    def test_dirty_submission_and_acceptance_require_separate_opt_ins(self):
        path = self.start("src/")
        (path / "src/new").touch()
        self.assertIn("--allow-dirty", self.run_cli(*self.finish, success=False))
        self.git("add", "src/new", cwd=path)
        self.assertIn("--allow-dirty", self.run_cli(*self.finish, success=False))
        self.run_cli(*self.finish, "--allow-dirty")
        self.assertIn("--allow-dirty", self.run_cli("done", "KV-001", success=False))
        self.run_cli("done", "KV-001", "--allow-dirty")

    def test_new_directory_scope_matches_only_its_descendants(self):
        path = self.start("lib")
        (path / "lib/new").mkdir(parents=True)
        self.commit_file(path, "lib/new/module.py")
        (path / "library").touch()
        self.assertIn("Outside scope: library", self.run_cli(*self.finish, success=False))
        (path / "library").unlink()
        self.run_cli(*self.finish)

    def test_read_only_review_blocks_writes(self):
        self.baseline()
        self.run_cli("create", "Review", "--agent", "claude", "--read-only")
        self.run_cli("start", "KV-001")
        path = Path(self.show()["worktree"])
        self.assertIn("Read-only", self.run_cli("prompt", "KV-001"))
        (path / "unexpected").touch()
        error = self.run_cli("finish", "KV-001", "--summary", "Review",
                             "--tests", "Not run", success=False)
        self.assertIn("Outside scope", error)

    def fake_clients(self):
        directory = self.root.parent / "clients"
        if directory.exists():
            return
        directory.mkdir()
        self.env.update(PATH=str(directory) + os.pathsep + self.env["PATH"],
                        OPENAI_API_KEY="fake", ANTHROPIC_API_KEY="fake",
                        CLAUDE_CODE_USE_BEDROCK="1", CODEX_API_KEY="fake")
        for name in ("claude", "codex"):
            client = directory / name
            client.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
assert '--setting-sources' not in sys.argv
assert not any(os.getenv(k) for k in ('OPENAI_API_KEY', 'ANTHROPIC_API_KEY',
                                      'CLAUDE_CODE_USE_BEDROCK', 'CODEX_API_KEY'))
if sys.argv[-1] in ('--json', 'status'):
    print(os.environ['FAKE_STATUS'], file=sys.stderr if sys.argv[-1] == 'status' else sys.stdout)
    sys.exit(int(os.environ.get('FAKE_EXIT', 0)))
Path('launched').write_text(json.dumps(sys.argv))
if os.getenv('LEAVE_BEHIND'):
    import subprocess
    subprocess.Popen(['sleep', '4'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=False)
if os.getenv('WAIT_FOR_INPUT'):
    import signal
    signal.signal(signal.SIGINT, lambda *_: print('interrupt', flush=True))
    print(os.getpid(), flush=True)
    sys.stdin.readline()
""")
            client.chmod(0o755)

    def live_client(self):
        self.fake_clients()
        self.env["FAKE_STATUS"] = json.dumps(dict(loggedIn=True, authMethod="claude.ai",
                                                 apiProvider="firstParty", subscriptionType="pro"))
        proc = subprocess.Popen(KODVERK + ["run", "KV-001"], cwd=self.root,
                                env=dict(self.env, WAIT_FOR_INPUT="1"), start_new_session=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)

        def cleanup():
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate(timeout=5)

        self.addCleanup(cleanup)
        self.assertTrue(select.select([proc.stdout], [], [], 10)[0])
        return proc, int(proc.stdout.readline())

    def test_live_run_is_exclusive_and_crash_releases_task(self):
        path = self.start("src/")
        self.create("docs/")
        self.run_cli("start", "KV-002")
        proc, pid = self.live_client()
        for command in (["run", "KV-001"], ["transfer", "KV-001", "codex"], ["cancel", "KV-001"]):
            self.assertIn("active kodverk run", self.run_cli(*command, cwd=path, success=False))
        self.run_cli("checkpoint", "KV-001", "--summary", "Still running")
        self.run_cli("run", "KV-002")
        os.kill(pid, signal.SIGKILL)
        proc.communicate(timeout=5)
        self.assertNotEqual(proc.returncode, 0)
        self.run_cli("run", "KV-001")
        self.run_cli("transfer", "KV-001", "codex")

    def test_ctrl_c_reaches_client_and_allows_it_to_continue(self):
        self.start("src/")
        proc, _ = self.live_client()
        os.killpg(proc.pid, signal.SIGINT)
        self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
        self.assertEqual(proc.stdout.readline().strip(), "interrupt")
        self.assertIn("active kodverk run", self.run_cli("cancel", "KV-001", success=False))
        output, error = proc.communicate(input="exit\n", timeout=5)
        self.assertEqual(proc.returncode, 0, error)
        self.assertNotIn("Traceback", error)
        self.assertNotIn("interrupt", output)

    def test_project_from_agentrelay_goes_on_in_place(self):
        path = self.start("src/")
        self.git("branch", "-m", "agentrelay/AR-001", cwd=path)
        state = (self.root / ".git/kodverk").rename(self.root / ".git/agentrelay")
        (self.root / ".kodverk").rename(self.root / ".agentrelay")
        registry = state / "tasks.json"
        registry.write_text(registry.read_text().replace("KV-001", "AR-001").replace("kodverk/", "agentrelay/")
                            .replace(str(path).replace("KV-001", "AR-001"), str(path)))
        self.assertIn("Kept .agentrelay/config.json", self.run_cli("init"))
        self.assertEqual(self.show("AR-001")["branch"], "agentrelay/AR-001")
        self.commit_file(path, "src/main.py", "changed")
        self.run_cli("finish", "AR-001", *self.finish[2:])
        self.run_cli("done", "AR-001")
        self.create("src/")
        self.run_cli("start", "KV-002")
        self.assertEqual(self.show("KV-002")["branch"], "kodverk/KV-002")
        self.assertEqual([name for name in (".kodverk", ".git/kodverk") if (self.root / name).exists()], [])

    def test_early_merge_does_not_hide_earlier_out_of_scope_edits(self):
        for merge in ("--no-ff", "--ff-only"):
            with self.subTest(merge=merge):
                if merge == "--no-ff":
                    path, task = self.start("src/"), "KV-001"
                else:
                    self.run_cli("cancel", "KV-001")
                    self.create("src/")
                    self.run_cli("start", "KV-002")
                    path, task = Path(self.show("KV-002")["worktree"]), "KV-002"
                self.commit_file(path, "outside.txt", merge)
                self.git("merge", "-m", "early", merge, "kodverk/" + task)
                self.commit_file(path, "src/main.py", merge)
                finish = ["finish", task, *self.finish[2:]]
                self.assertIn("Outside scope: outside.txt", self.run_cli(*finish, success=False))
        self.run_cli("extend", "KV-002", "outside.txt")
        self.run_cli(*finish)
        self.git("merge", "--ff-only", "kodverk/KV-002")
        self.run_cli("done", "KV-002")

    def test_read_only_task_can_sync_with_base(self):
        self.baseline()
        for number, sync in enumerate((["merge", "--ff-only"], ["rebase"]), 1):
            task = f"KV-{number:03}"
            self.run_cli("create", "Review", "--agent", "claude", "--read-only")
            self.run_cli("start", task)
            path = Path(self.show(task)["worktree"])
            self.commit_file(self.root, "src/main.py", task)
            self.git(*sync, "main", cwd=path)
            self.run_cli("finish", task, *self.finish[2:])
            self.run_cli("done", task)

    def test_claude_refuses_key_in_project_settings(self):
        path = self.start("src/")
        self.fake_clients()
        self.env["FAKE_STATUS"] = json.dumps(dict(loggedIn=True, authMethod="claude.ai",
                                                 apiProvider="firstParty", subscriptionType="pro"))
        self.env["CLAUDE_CONFIG_DIR"] = str(self.root.parent / "home")
        settings = path / ".claude/settings.json"
        settings.parent.mkdir()
        for bad in ({"env": {"ANTHROPIC_API_KEY": "x"}}, {"env": {"CLAUDE_CODE_USE_VERTEX": "1"}},
                    {"apiKeyHelper": "echo x"}):
            settings.write_text(json.dumps(bad))
            error = self.run_cli("run", "KV-001", success=False)
            self.assertIn("settings.json", error)
            self.assertFalse((path / "launched").exists())
        settings.write_text(json.dumps({"env": {"EDITOR": "vi"}, "permissions": {}}))
        self.run_cli("run", "KV-001")
        self.assertTrue((path / "launched").exists())

    def test_lock_ends_with_client_but_survives_a_killed_relay(self):
        self.start("src/")
        self.env["LEAVE_BEHIND"] = "1"
        proc, _ = self.live_client()
        proc.communicate(input="exit\n", timeout=5)
        self.run_cli("transfer", "KV-001", "codex")  # Its background process still runs.
        self.run_cli("transfer", "KV-001", "claude")
        self.env.pop("LEAVE_BEHIND")
        proc, pid = self.live_client()
        os.kill(proc.pid, signal.SIGKILL)
        proc.wait(timeout=5)
        self.assertIn("active kodverk run", self.run_cli("cancel", "KV-001", success=False))
        os.kill(pid, signal.SIGKILL)
        for _ in range(50):
            if subprocess.run(KODVERK + ["cancel", "KV-001"], cwd=self.root, env=self.env,
                              capture_output=True).returncode == 0:
                break
            time.sleep(.1)
        self.assertEqual(self.show()["status"], "cancelled")

    def test_run_uses_assigned_subscription_client_and_literal_prompt(self):
        path = self.start("src/")
        self.fake_clients()
        self.run_cli("checkpoint", "KV-001", "--summary", "$(touch unexpected)")
        self.env["FAKE_STATUS"] = json.dumps(dict(loggedIn=True, authMethod="claude.ai",
                                                 apiProvider="firstParty", subscriptionType="pro"))
        for name, option in [("claude", '{"forceLoginMethod":"claudeai"}'),
                             ("codex", 'forced_login_method="chatgpt"')]:
            if name == "codex":
                self.run_cli("transfer", "KV-001", name)
                self.env["FAKE_STATUS"] = "Logged in using ChatGPT"
            prompt = self.run_cli("prompt", "KV-001").rstrip("\n")
            self.run_cli("run", "KV-001")
            args = json.loads((path / "launched").read_text())
            self.assertEqual(Path(args[0]).name, name)
            self.assertIn(option, args)
            self.assertEqual(args[-1], prompt)
            self.assertFalse((path / "unexpected").exists())
            (path / "launched").unlink()

    def test_claude_refuses_helper_and_settings_env_key(self):
        path = self.start("src/")
        self.fake_clients()
        login = dict(loggedIn=True, authMethod="claude.ai", apiProvider="firstParty",
                     subscriptionType="pro")
        for override in ({"authMethod": "apiKeyHelper"}, {"apiKeySource": "ANTHROPIC_API_KEY"}):
            with self.subTest(override=override):
                self.env["FAKE_STATUS"] = json.dumps({**login, **override})
                self.assertIn("subscription", self.run_cli("run", "KV-001", success=False))
                self.assertFalse((path / "launched").exists())

    def test_run_refuses_api_or_unknown_login(self):
        path = self.start("src/")
        self.fake_clients()
        for status in ('{"loggedIn":true,"authMethod":"api_key"}', "invalid"):
            self.env["FAKE_STATUS"] = status
            self.assertIn("subscription", self.run_cli("run", "KV-001", success=False))
        self.run_cli("transfer", "KV-001", "codex")
        for status in ("Logged in using an API key", "unknown"):
            self.env["FAKE_STATUS"] = status
            self.assertIn("subscription", self.run_cli("run", "KV-001", success=False))
        self.env.update(FAKE_EXIT="1", FAKE_STATUS="Logged in using ChatGPT")
        self.assertIn("subscription", self.run_cli("run", "KV-001", success=False))
        self.assertFalse((path / "launched").exists())
