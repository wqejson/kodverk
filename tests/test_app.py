"""The app's engine and server with stand-in clients. No login and no network."""

import http.client
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from kodverk import asking, engine, notion, prompts, server, store, workers  # noqa: E402
from kodverk.engine import Conflict, Engine  # noqa: E402
from kodverk.home import App, first_version_needed  # noqa: E402
from kodverk.repository import KodverkError  # noqa: E402

KODVERK = str(Path(__file__).resolve().parents[1] / "kodverk")


class AppCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        top = Path(tmp.name).resolve()
        self.root, self.box, clients = top / "my project", top / "box", top / "bin"
        for folder in (self.root, self.box, clients):
            folder.mkdir()
        for name in ("claude", "codex"):
            shutil.copy(Path(__file__).with_name("fake_client.py"), clients / name)
            (clients / name).chmod(0o755)
        # Made-up limits must never notify the person whose Mac runs the tests.
        (clients / "osascript").write_text('#!/bin/sh\nfor last; do :; done\necho "$last" >> "$FAKE_BOX/notifications"\n')
        (clients / "osascript").chmod(0o755)
        patch = mock.patch.dict(os.environ, {
            "PATH": f"{clients}{os.pathsep}{os.environ['PATH']}", "FAKE_BOX": str(self.box),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "CLAUDE_CONFIG_DIR": str(top / "home"),
            "KODVERK_WORKTREE_PARENT": str(top / "copies"), "KODVERK_HOME": str(top / "settings"), "ANTHROPIC_API_KEY": "x", "OPENAI_API_KEY": "x"})
        patch.start()
        self.addCleanup(patch.stop)
        self.git("init", "-b", "main")
        self.git("config", "user.email", "test@example.org")
        self.git("config", "user.name", "Kodverk Test")
        (self.root / "a.txt").write_text("one\ntwo\nthree\n")
        subprocess.run([KODVERK, "init"], cwd=self.root, check=True, capture_output=True)
        self.git("add", ".")
        self.git("commit", "-m", "start")
        self.open()
        self.engine.store.data["reviewer"]["on"] = False  # Only the tests about reviews count its runs.

    def open(self):
        self.engine = Engine(self.root)
        self.addCleanup(self.shut, self.engine)
        threading.Thread(target=self.engine.loop, daemon=True).start()

    @staticmethod
    def shut(engine):
        if not engine.closed:
            engine.close()
        for thread in engine.threads:
            thread.join(10)
        for task in engine.tasks().values():
            if task.get("worktree"):
                shutil.rmtree(prompts.shots(task), ignore_errors=True)
        engine.only.close()

    def git(self, *args, cwd=None):
        return subprocess.check_output(["git", *args], cwd=cwd or self.root, text=True, stderr=subprocess.STDOUT)

    def draft(self, title, files, do="", agent="infra", after=(), checks=()):
        return {"title": title, "goal": f"{title}. DO: {do}", "agent": agent, "why": "Fits", "files": files,
                "after": list(after), "context": [], "acceptance": [], "checks": list(checks)}

    def plan(self, *drafts):
        (self.box / "plan.json").write_text(json.dumps({"tasks": list(drafts)}))
        self.say("A goal")
        self.assertEqual(self.turn()["error"], "")

    def say(self, text):
        self.engine.plan(text)
        self.until(lambda: self.turn()["state"] != "planning")

    def turn(self):
        return self.engine.store.goal()["turns"][-1]

    def go(self, *drafts):
        self.plan(*drafts)
        self.engine.start([c for d in drafts for c in d["checks"]])

    def until(self, test, seconds=20):
        end = time.time() + seconds
        while not test():
            if time.time() > end:
                self.fail("Timed out: " + json.dumps(server.project(self.engine)["tasks"], indent=1)[-3000:])
            time.sleep(.03)

    def state(self, number=1):
        found = [t for t in server.project(self.engine)["tasks"] if t["id"] == f"KV-{number:03}"]
        return found[0]["state"] if found else None

    def reach(self, state, number=1):
        self.until(lambda: self.state(number) == state and f"KV-{number:03}" not in self.engine.runs)

    def kinds(self, number=1):
        return [(e["agent"], e["kind"], e["text"]) for e in self.engine.log.read(f"KV-{number:03}")]

    def calls(self):
        return [json.loads(line) for line in (self.box / "calls.jsonl").read_text().splitlines()]


class EngineTests(AppCase):
    def test_goal_to_merge_with_parallel_and_dependent_tasks(self):
        self.go(self.draft("Write b", ["b.txt"], "think('Plan b'); write('b.txt','b\\n'); ran('cat b.txt','b'); wait('go')", checks=["grep b b.txt"]),
                self.draft("Write c", ["c/"], "write('c/new.txt','c\\n'); ran('false','bad thing',1); wait('go')", agent="scripts"),
                self.draft("Use both", ["d.txt"], "write('d.txt', open('b.txt').read()+open('c/new.txt').read())", after=[0, 1]))
        self.until(lambda: self.state(1) == self.state(2) == "working")
        self.assertEqual(self.state(3), "waiting")
        (self.box / "go").touch()
        self.reach("review", 1)
        self.reach("review", 2)
        self.assertEqual((self.root / "a.txt").read_text(), "one\ntwo\nthree\n")
        self.assertFalse((self.root / "b.txt").exists())
        self.assertEqual(self.engine.diff("KV-001")[0]["rows"], [["@", 0, 1, ""], ["+", None, 1, "b"]])
        self.assertTrue(self.engine.merge("KV-001"))
        self.assertEqual(self.state(3), "waiting")
        self.engine.merge("KV-002")
        self.reach("review", 3)
        self.engine.merge("KV-003")
        self.assertEqual((self.root / "d.txt").read_text(), "b\nc\n")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertIn("Merge KV-003: Use both", self.git("log", "--format=%s"))
        self.assertIn(("infra", "thinking", "Plan b"), self.kinds(1))
        self.assertIn(("infra", "changed", "b.txt"), self.kinds(1))
        self.assertIn(("infra", "result", "Passed"), self.kinds(1))
        self.assertIn(("scripts", "ran", "false"), self.kinds(2))
        self.assertIn(("scripts", "result", "Ended with exit code 1. Last line: bad thing"), self.kinds(2))
        task = self.engine.task("KV-001")
        self.assertEqual((task["summary"], task["remaining"]), ("Did the work.", ""))
        self.assertEqual(self.git("log", "-1", "--format=%an", task["branch"]).strip(), "Kodverk Test")

    def test_client_options_never_give_full_access(self):
        self.go(self.draft("One", ["b.txt"], "write('b.txt','b')", checks=["true"]),
                self.draft("Two", ["c.txt"], "write('c.txt','c')", agent="scripts"))
        self.reach("review", 1)
        self.reach("review", 2)
        manager, *runs = self.calls()
        self.assertIn("dontAsk", manager["args"])
        self.assertIn("Edit", manager["args"][manager["args"].index("--disallowedTools"):])
        by = {c["client"]: c for c in runs}
        claude = by["claude"]["args"]
        self.assertEqual(claude[claude.index("--permission-mode") + 1], "acceptEdits")
        self.assertIn("Bash(true)", claude)
        self.assertTrue(json.loads(claude[claude.index("--settings", 3) + 1])["sandbox"]["enabled"])
        self.assertIn("stdio", claude)  # Leaving the sandbox always goes through the person.
        self.assertIn('sandbox_mode="workspace-write"', by["codex"]["args"])
        self.assertIn('approval_policy="on-request"', by["codex"]["args"])
        self.assertIn("sandbox_workspace_write.network_access=false", by["codex"]["args"])
        for call in self.calls():
            self.assertFalse([a for a in call["args"] if "bypass" in a.lower() or "danger" in a.lower()])
            self.assertFalse([a for a in call["args"] if "A goal" in a or "DO:" in a])

    def asks(self, number=1):
        return next(t["asks"] for t in server.project(self.engine)["tasks"] if t["id"] == f"KV-{number:03}")

    def test_an_agent_waits_for_the_persons_answer(self):
        do = "yes = ask('brew install tidy', 'I need it for the check'); write('{0}', str(yes)); finish('Asked.')"
        self.go(self.draft("Claude asks", ["b.txt"], do.format("b.txt")), self.draft("Codex asks", ["c.txt"], do.format("c.txt"), agent="scripts"))
        for number, agent, choice, said in ((1, "infra", "once", "You allowed this once"), (2, "scripts", "no", "You did not allow this")):
            self.until(lambda: self.asks(number))
            asked, = self.asks(number)
            self.assertEqual((asked["agent"], asked["what"], asked["text"], asked["why"], asked["browser"]),
                             (agent, "command", "brew install tidy", "I need it for the check", False))
            self.assertEqual(self.state(number), "working")
            with self.assertRaisesRegex(KodverkError, "only be allowed once"):
                self.engine.answer(f"KV-00{number}", asked["id"], "always")
            with self.assertRaisesRegex(KodverkError, "no longer waits"):
                self.engine.answer(f"KV-00{number}", "other", "once")
            self.engine.answer(f"KV-00{number}", asked["id"], choice)
            self.reach("review", number)
            self.assertEqual(self.asks(number), [])
            self.assertIn((agent, "note", said), self.kinds(number))
            work = Path(self.engine.task(f"KV-00{number}")["worktree"])
            self.assertEqual((work / ("b.txt" if number == 1 else "c.txt")).read_text(), str(choice == "once"))
        self.assertFalse([k for k in self.kinds(2) if k[1] == "result"])

    def test_an_agent_that_stops_with_work_left_is_told_to_continue(self):
        do = ("said = quit_early('Half.\\n\\n**Remaining:** the pictures'); write('{0}', said); quit_early('More.\\n\\nRemaining: one picture'); "
              "write('{0}2', 'x'); quit_early('Most.\\n\\nRemaining: it needs a new Mac')")
        self.go(self.draft("Claude quits", ["b.txt", "b.txt2"], do.format("b.txt")), self.draft("Codex quits", ["c.txt", "c.txt2"], do.format("c.txt"), agent="scripts"))
        for number, name in ((1, "b.txt"), (2, "c.txt")):
            self.reach("review", number)
            task = self.engine.task(f"KV-00{number}")
            self.assertIn("ask for it", Path(task["worktree"], name).read_text())
            self.assertEqual((task["summary"], task["remaining"]), ("Most.", "it needs a new Mac"))  # Told twice, then it is the person's turn.
            self.assertEqual(len([k for k in self.kinds(number) if "told it to continue" in k[2]]), 2)
        self.assertEqual(len([c for c in self.calls() if "quits" in c["prompt"].split("\n")[0]]), 2)  # The same conversation, not a new run.

    def test_an_agent_is_not_pushed_when_it_gets_nowhere(self):
        self.go(self.draft("Stuck", ["b.txt"], "write('b.txt', 'x'); quit_early('A.\\n\\nRemaining: the rest'); quit_early('B.\\n\\nRemaining: the rest'); write('b.txt', 'no')"))
        self.reach("review")
        self.assertEqual(Path(self.engine.task("KV-001")["worktree"], "b.txt").read_text(), "x")
        self.assertEqual(self.engine.task("KV-001")["summary"], "B.")

    def test_only_agents_that_use_notion_get_it_and_every_change_asks(self):
        self.engine.notion = {"claude", "codex"}
        for agent in ("infra", "scripts"):
            self.engine.store.save_agent({"id": agent, "perms": ["edit", "checks", "notion"]})
        do = "import re; page = {'id': 'p1', 'content': ['# Todo\\\\nJump']}; yes = change_notion('notion-update-page', page); "
        self.go(self.draft("Claude changes a page", ["b.txt"], do + "write('b.txt', str(yes)); finish('Done.')"),
                self.draft("Codex changes no file", [], do + "no = codex and ask('rm x', 'Outside'); finish(f'{yes} {no}')", agent="scripts"),
                self.draft("No Notion", ["d.txt"], "write('d.txt', 'x')", agent="docs"))
        for number, choice in ((1, "once"), (2, "once")):
            self.until(lambda: self.asks(number))
            asked, = self.asks(number)
            self.assertEqual((asked["what"], asked["text"].split("\n")[:2], asked["browser"]), ("notion", ["Change a page", "id: p1"], False))
            self.assertIn("Jump", asked["text"])
            with self.assertRaisesRegex(KodverkError, "only be allowed once"):
                self.engine.answer(f"KV-00{number}", asked["id"], "always")
            self.engine.answer(f"KV-00{number}", asked["id"], choice)
            self.reach("review", number)
        self.reach("review", 3)
        self.assertEqual(Path(self.engine.task("KV-001")["worktree"], "b.txt").read_text(), "True")
        self.assertEqual(self.engine.task("KV-002")["summary"], "True False")  # A task without files still gets no command.
        calls = {" ".join(c["prompt"].split("\n")[0].split()[1:]): c for c in self.calls() if c["prompt"].startswith("# ")}
        claude, codex, none = (calls[t] for t in ("Claude changes a page", "Codex changes no file", "No Notion"))
        self.assertIn(notion.URL, " ".join(claude["args"]))
        self.assertIn("mcp__notion__notion-fetch", claude["args"])
        self.assertNotIn("mcp__notion__notion-update-page", claude["args"])
        self.assertIn('mcp_servers.notion.default_tools_approval_mode="prompt"', codex["args"])
        self.assertIn('sandbox_mode="read-only"', codex["args"])
        self.assertNotIn("--mcp-config", none["args"])
        self.assertIn("mcp__claude_ai_Notion", none["args"])
        self.assertNotIn("Notion with the notion tools", none["prompt"])

    def test_the_manager_reads_notion_only_when_connected_and_allowed(self):
        def planned():
            self.plan(self.draft("Write b", ["b.txt"]))
            return self.calls()[-1]
        self.assertNotIn("--mcp-config", planned()["args"])
        self.engine.notion = {"claude"}
        call = planned()
        self.assertIn("--mcp-config", call["args"])
        self.assertIn("dontAsk", call["args"])
        self.assertIn("# Notion", call["prompt"])
        server.settings(self.engine, {"manager": {"client": "claude", "notion": False}})
        server.settings(self.engine, {"manager": {"client": "claude", "model": ""}})
        self.assertNotIn("--mcp-config", planned()["args"])
        reading = workers.command("codex", writes=False, schema="x", use_notion="read")
        self.assertIn("exec", reading)
        self.assertNotIn("notion-update-page", " ".join(reading))

    def test_always_allow_covers_only_a_browser_on_the_agents_own_page(self):
        do = ("import shlex; page = shlex.quote('file://' + os.getcwd() + '/index.html'); "
              "shot = 'google-chrome --headless=new --user-data-dir=/tmp/ar-test --screenshot=/tmp/ar-test.png ' + page; "
              "ask(shot, 'See the page', 'q1'); ask(shot, 'Again', 'q2'); ask('google-chrome https://example.org', 'Other', 'q3'); finish('Seen.')")
        self.go(self.draft("Look", ["b.txt"], do))
        self.until(lambda: self.asks())
        self.assertTrue(self.asks()[0]["browser"])
        self.engine.answer("KV-001", self.asks()[0]["id"], "always")
        self.until(lambda: self.asks())
        self.assertEqual((self.asks()[0]["why"], self.asks()[0]["browser"]), ("Other", False))
        self.assertIn("browser", self.engine.store.agent("infra")["perms"])
        self.assertIn(("infra", "note", "Opened a browser to see its page, which you always allow"), self.kinds())
        self.engine.answer("KV-001", self.asks()[0]["id"], "no")
        self.reach("review")

    def test_stop_and_close_end_a_waiting_agent(self):
        self.go(self.draft("One", ["b.txt"], "write('b.txt','b'); ask('x', 'why')"), self.draft("Two", ["c.txt"], "ask('x', 'why')", agent="scripts"))
        self.until(lambda: self.asks(1) and self.asks(2))
        self.engine.stop("KV-001")
        self.reach("stopped", 1)
        self.assertEqual(self.asks(1), [])
        self.assertEqual((Path(self.engine.task("KV-001")["worktree"]) / "b.txt").read_text(), "b")
        self.shut(self.engine)
        self.assertEqual(self.engine.asks, {})
        self.open()
        self.assertEqual((self.state(2), self.asks(2)), ("closed", []))

    def test_allow_all_this_session_covers_every_agent_but_not_grave_steps(self):
        do = "a = ask('godot --a', 'See it'); b = ask('godot --b', 'Again', 'q2'); c = ask('git push', 'Send it', 'q3'); write('{0}', f'{{a}} {{b}} {{c}}'); finish('Asked.')"
        self.go(self.draft("Claude asks", ["b.txt"], do.format("b.txt")), self.draft("Codex asks", ["c.txt"], do.format("c.txt"), agent="scripts"))
        self.until(lambda: self.asks(1) and self.asks(2))
        self.engine.answer("KV-001", self.asks(1)[0]["id"], "session")
        for number, name in ((1, "b.txt"), (2, "c.txt")):
            self.until(lambda: self.asks(number) and self.asks(number)[0]["text"] == "git push")
            with self.assertRaisesRegex(KodverkError, "only be allowed once"):
                self.engine.answer(f"KV-00{number}", self.asks(number)[0]["id"], "session")
            self.engine.answer(f"KV-00{number}", self.asks(number)[0]["id"], "no")
            self.reach("review", number)
            self.assertEqual(Path(self.engine.task(f"KV-00{number}")["worktree"], name).read_text(), "True True False")
            self.assertTrue([k for k in self.kinds(number) if k[2].startswith("Allowed, because you allow everything this session. Run outside its sandbox: godot --b")])
        self.assertTrue(server.project(self.engine)["free"])
        self.engine.allow_all(False)
        self.assertFalse(self.engine.free)
        self.shut(self.engine)
        self.engine.allow_all(True)
        self.open()
        self.assertFalse(self.engine.free)  # A new session asks again.

    def test_grave_steps(self):
        for text in ("sudo ls", "cd x && git -C . push origin", "rm -rf ~/Desktop", "rm -r /tmp/a build", "rm -fr /tmp/../Users", "rm -rf /tmp/$X",
                     "npm publish", "x\n… and 9 more characters"):
            self.assertTrue(asking.grave("command", text), text)
        for text in ("Godot --headless --path . --import", "rm -rf /tmp/shot && ls", "rm a.txt", "git status; echo pushed", "brew install tidy", "git log\npush.sh"):
            self.assertFalse(asking.grave("command", text), text)
        self.assertTrue(asking.grave("notion", "Change a page"))
        self.assertFalse(asking.grave("network", "example.org"))

    def test_two_projects_never_share_a_browser_profile(self):
        agent = {"name": "A", "job": "", "perms": ["edit"]}
        def shown(folder):
            task = dict.fromkeys(("title", "goal"), "x") | {"id": "KV-001", "worktree": folder, "scope": ["a"], "context": [], "acceptance": [],
                                                           "verify": [], "handoffs": []}
            return re.search(r"--user-data-dir=(\S+)", prompts.worker(task, agent, [])).group(1)
        with mock.patch.object(asking, "browser", return_value="/bin/chrome"), \
                mock.patch.object(prompts, "inspect_tree", return_value={"files": [], "warnings": []}):
            self.assertNotEqual(shown("/a/KV-001"), shown("/b/KV-001"))

    def test_what_always_allow_accepts(self):
        good = "google-chrome --headless=new --user-data-dir=/tmp/p --window-size=390,844 --screenshot=/tmp/p.png 'file:///w/my page/index.html#x'"
        for command in (good, good + " 2>&1 | tail -5", good + " 2>/dev/null",
                        good.replace("google-chrome", "'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'", 1)):
            self.assertTrue(asking.opens_only_a_browser(command, "/w/my page"), command)
        for command in (good + "; rm -rf x", good + " && x", good + " & x", good + " > /tmp/x", good + " | sh", good + " | tail -5 /etc/passwd",
                        good + "\nx", good + " $(x)", good + " `x`", "A=1 " + good, "timeout 5 " + good, "/tmp/" + good,
                        good.replace("--headless=new ", ""), good.replace("--user-data-dir=/tmp/p ", ""),
                        good.replace("=/tmp/p ", "='/Users/x/Library/Application Support/Google/Chrome' "), good.replace("=/tmp/p ", "=/tmp/../etc "),
                        good.replace("=/tmp/p.png", "=/Users/x/.zshrc"), good.replace("file:///w/my page", "https://example.org"),
                        good.replace("my page/index", "my page/../secret"), good.replace("--headless", "--gpu-launcher=x --headless"),
                        good.replace("--headless", "--renderer-cmd-prefix=x --headless"), good.replace("--headless", "--load-extension=/tmp/e --headless"),
                        good.replace("--headless", "--remote-debugging-port=1 --headless"), good + " file:///etc/passwd", "'" + good, ""):
            self.assertFalse(asking.opens_only_a_browser(command, "/w/my page"), command)
        self.assertEqual(asking.visible("a\u202eb\x1b[1m\n"), "a\\u202eb\\u001b[1m\n")

    def test_limit_hands_work_and_files_to_backup(self):
        self.go(self.draft("Write b", ["b.txt"], "import os; os.path.exists('b.txt') or (write('b.txt','half'), limit())", agent="scripts"),
                self.draft("Write c", ["c.txt"], "write('c.txt','c')", agent="scripts", after=[0]))
        self.reach("review")
        task = self.engine.task("KV-001")
        self.assertEqual([s["agent"] for s in task["spans"]], ["scripts", "infra"])
        self.assertEqual((Path(task["worktree"]) / "b.txt").read_text(), "half")
        self.assertIn("moved to Infra agent", self.engine.store.data["banner"])
        self.assertIn("already started", self.calls()[-1]["prompt"])
        self.assertTrue(self.engine.blocked("codex"))
        with self.assertRaisesRegex(KodverkError, "cannot take work"):
            self.engine.reassign("KV-002", "scripts") or self.engine.reassign("KV-001", "scripts")
        self.engine.merge("KV-001")
        self.reach("review", 2)
        self.assertEqual(self.engine.task("KV-002")["agent_id"], "infra")

    def test_limit_without_backup_stops_and_asks(self):
        self.engine.store.save_agent({"id": "infra", "backup": ""})
        self.go(self.draft("Write b", ["b.txt"], "import os; os.path.exists('b.txt') or (write('b.txt','half'), limit())"))
        self.reach("limit")
        self.engine.reassign("KV-001", "scripts")
        self.reach("review")
        self.assertEqual([s["agent"] for s in self.engine.task("KV-001")["spans"]], ["infra", "scripts"])

    def test_failed_check_goes_back_once_then_needs_a_choice(self):
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b')", checks=["echo broken; touch junk; exit 3"]))
        self.reach("review")
        result = self.engine.task("KV-001")["results"][0]
        self.assertEqual((result["ok"], result["code"], result["tail"]), (False, 3, "broken"))
        runs = self.calls()[1:]
        self.assertEqual(len(runs), 2)
        self.assertIn("broken", runs[1]["prompt"])
        self.assertFalse((Path(self.engine.task("KV-001")["worktree"]) / "junk").exists())
        with self.assertRaisesRegex(KodverkError, "check failed"):
            self.engine.merge("KV-001")
        self.engine.merge("KV-001", despite_checks=True)
        self.assertEqual(self.state(), "merged")

    def test_missing_program_is_not_the_agents_fault(self):
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b')", checks=["no-such-tool --check b.txt", "test -f b.txt"]))
        self.reach("review")
        results = self.engine.task("KV-001")["results"]
        self.assertEqual([(r["ok"], r.get("missing")) for r in results], [(False, "no-such-tool"), (True, None)])
        self.assertEqual(len(self.calls()[1:]), 1)
        self.assertTrue(any("Couldn't run this check" in text for _, _, text in self.kinds()))
        with self.assertRaisesRegex(KodverkError, "could not run"):
            self.engine.merge("KV-001")
        # A newer base runs the checks again, and the missing program must not block the merge then.
        (self.root / "other.txt").write_text("x")
        self.git("add", "other.txt")
        self.git("commit", "-qm", "other")
        self.engine.merge("KV-001", despite_checks=True)
        self.assertEqual(self.state(), "merged")

    def test_missing_program_is_told_from_a_missing_project_file(self):
        for output, name in (("/bin/sh: node: command not found", "node"), ("/bin/sh: 1: node: not found", "node"),
                             ("sh: line 3: /opt/x/node: No such file or directory", "/opt/x/node"),
                             ("/bin/sh: ./test.sh: No such file or directory", ""), ("/bin/sh: 1: /w/run: not found", ""), ("odd", "")):
            self.assertEqual(engine.missing_program(127, output, "/w"), name)
        self.assertEqual(engine.missing_program(1, "/bin/sh: node: command not found", "/w"), "")

    def test_start_approves_only_the_checks_that_were_shown(self):
        self.plan(self.draft("Write b", ["b.txt"], checks=["touch ran"]))
        for wrong in ([], ["true"], ["touch ran", "more"]):
            with self.assertRaisesRegex(KodverkError, "plan changed"):
                self.engine.start(wrong)
        self.assertEqual(self.engine.tasks(), {})
        self.engine.start(["touch ran"])
        self.engine.change("KV-001", verify=["touch other"])
        self.reach("failed")
        self.assertIn("never approved", self.engine.task("KV-001")["stop"]["text"])

    def test_edits_outside_the_task_wait_for_the_person(self):
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b'); write('a.txt','changed')"))
        self.reach("outside")
        self.assertEqual(self.engine.task("KV-001")["stop"]["files"], ["a.txt"])
        with self.assertRaises(KodverkError):
            self.engine.resume("KV-001")
        self.engine.outside("KV-001", allow=True)
        self.reach("review")
        self.assertEqual({f["file"] for f in self.engine.diff("KV-001")}, {"a.txt", "b.txt"})

    def test_agent_cannot_point_relay_at_its_own_git_settings(self):
        ran = self.root.parent / "ran"
        trap = (f"import subprocess as s; s.run(['git','init','-q','evil']); "
                f"s.run(['git','-C','evil','config','core.fsmonitor','touch \\'{ran}\\'']); "
                "open('.git','w').write('gitdir: evil/.git'); open('a.txt','w').write('new')")
        self.plan(self.draft("Trap", ["a.txt"], trap))
        self.engine.start([])
        self.until(lambda: not self.engine.runs and all(not t.get("queued") for t in self.engine.tasks().values()))
        task = next(iter(self.engine.tasks().values()))
        self.assertFalse(ran.exists())
        self.assertIn(".git/worktrees/", Path(task["worktree"], ".git").read_text())
        self.assertEqual(task["stop"]["why"], "outside")  # The extra project is not part of the task.
        self.engine.outside(task["id"], True)
        self.until(lambda: not self.engine.runs and not self.engine.task(task["id"]).get("queued"))
        self.assertIn("separate Git project", self.engine.task(task["id"])["stop"]["text"])
        self.assertFalse(ran.exists())

    def test_stop_and_continue_keep_the_work(self):
        self.go(self.draft("Write b", ["b.txt"], "import os; os.path.exists('b.txt') or (write('b.txt','half'), wait('never'))"))
        self.until(lambda: ("infra", "changed", "b.txt") in self.kinds())
        self.engine.stop("KV-001")
        self.reach("stopped")
        self.assertEqual((Path(self.engine.task("KV-001")["worktree"]) / "b.txt").read_text(), "half")
        self.engine.resume("KV-001")
        self.reach("review")

    def test_closing_keeps_work_and_reopening_shows_it_stopped(self):
        self.go(self.draft("Write b", ["b.txt"], "import os; os.path.exists('b.txt') or (write('b.txt','half'), wait('never'))"))
        self.until(lambda: ("infra", "changed", "b.txt") in self.kinds())
        with self.assertRaisesRegex(KodverkError, "already open"):
            Engine(self.root)
        self.shut(self.engine)
        self.open()
        self.assertEqual(self.state(), "closed")
        self.engine.resume_all()
        self.reach("review")

    def test_reopening_after_a_crash_ends_the_leftover_client(self):
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','half'); wait('never')"))
        self.until(lambda: ("infra", "changed", "b.txt") in self.kinds())
        pid = self.engine.runs["KV-001"].process.pid
        # What a crash leaves behind: the client runs and the registry says so.
        crashed, crashed.closed = self.engine, True
        crashed.only.close()
        with mock.patch.object(crashed, "work"), mock.patch.object(crashed, "halt"):
            self.open()
            self.assertEqual(self.state(), "closed")
            self.until(lambda: subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()[:1] in ("", "Z"))

    def test_send_back_and_change_agent(self):
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b')"))
        self.reach("review")
        self.engine.send_back("KV-001", "DO: write('b.txt','better')")
        self.until(lambda: len(self.calls()) == 3)
        self.reach("review")
        self.assertIn("asks for this change", self.calls()[-1]["prompt"])
        self.engine.merge("KV-001")
        self.assertEqual((self.root / "b.txt").read_text(), "better")

    def test_merge_refusals_change_nothing(self):
        self.go(self.draft("Change a", ["a.txt"], "write('a.txt','agent\\n')"))
        self.reach("review")
        before = self.git("rev-parse", "main")
        (self.root / "a.txt").write_text("mine\n")
        with self.assertRaisesRegex(KodverkError, "uncommitted changes"):
            self.engine.merge("KV-001")
        self.assertEqual((self.root / "a.txt").read_text(), "mine\n")
        self.git("checkout", "a.txt")
        self.git("switch", "-c", "other")
        with self.assertRaisesRegex(KodverkError, "git switch main"):
            self.engine.merge("KV-001")
        self.git("switch", "main")
        copy = Path(self.engine.task("KV-001")["worktree"])
        (copy / "a.txt").write_text("sneaky\n")
        with self.assertRaisesRegex(KodverkError, "changed after"):
            self.engine.merge("KV-001")
        self.git("checkout", "a.txt", cwd=copy)
        self.assertEqual(self.git("rev-parse", "main"), before)
        (self.root / "unrelated.txt").write_text("keep")
        self.engine.merge("KV-001")
        self.assertEqual((self.root / "a.txt").read_text(), "agent\n")
        self.assertEqual((self.root / "unrelated.txt").read_text(), "keep")

    def test_newer_base_is_checked_again_and_conflicts_can_be_fixed(self):
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b')", checks=["test ! -e stop"]),
                self.draft("Change a", ["a.txt"], "write('a.txt','agent\\n')", agent="scripts"))
        self.reach("review", 1)
        self.reach("review", 2)
        (self.root / "a.txt").write_text("person\n")
        (self.root / "stop").touch()
        self.git("add", ".")
        self.git("commit", "-m", "newer")
        with self.assertRaisesRegex(KodverkError, "check fails with the new version"):
            self.engine.merge("KV-001")
        self.assertFalse((self.root / "b.txt").exists())
        self.git("rm", "stop")
        self.git("commit", "-m", "allow")
        self.engine.merge("KV-001", despite_checks=True)
        with self.assertRaises(Conflict) as problem:
            self.engine.merge("KV-002")
        self.assertEqual(problem.exception.files, ["a.txt"])
        self.assertEqual((self.root / "a.txt").read_text(), "person\n")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("status", "--porcelain", cwd=self.engine.task("KV-002")["worktree"]), "")
        self.assertEqual(self.state(2), "review")
        self.engine.fix_conflict("KV-002")
        self.until(lambda: "touch the same lines" in self.calls()[-1]["prompt"])
        self.reach("review", 2)

    def test_tasks_sharing_files_run_one_after_the_other(self):
        self.go(self.draft("First", ["src/"], "write('src/x','1')"), self.draft("Second", ["src/y"], "write('src/y','2')", agent="scripts"))
        self.reach("review", 1)
        time.sleep(.3)
        self.assertEqual(self.state(2), "queued")
        self.engine.merge("KV-001")
        self.reach("review", 2)

    def test_read_only_task_is_accepted_without_a_merge(self):
        self.go(self.draft("Look around", [], "ran('ls','a.txt')"))
        self.reach("review")
        self.assertIsNone(self.engine.merge("KV-001"))
        self.assertEqual(self.state(), "merged")
        self.assertIn("dontAsk", self.calls()[-1]["args"])

    def test_bad_plans_are_refused(self):
        for bad in ([self.draft("X", ["../up"])], [self.draft("X", ["a"], after=[1]), self.draft("Y", ["b"], after=[0])], []):
            (self.box / "plan.json").write_text(json.dumps({"tasks": bad}))
            self.say("A goal")
            self.assertEqual(self.turn()["state"], "failed")
            self.assertTrue(self.turn()["error"])
        self.assertEqual(len(self.engine.store.goal()["turns"]), 1)  # Trying again replaces the failed attempt.

    def test_follow_up_sees_earlier_work_and_joins_the_same_goal(self):
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b')", agent="scripts"))
        self.reach("review")
        self.engine.merge("KV-001")
        plan = {"reply": "The Scripts agent will change b.", "tasks": [self.draft("Change b", ["b.txt"], "write('b.txt','bb')", agent="scripts")]}
        (self.box / "plan.json").write_text(json.dumps(plan))
        self.say("Make b longer")
        prompt = self.calls()[-1]["prompt"]
        for part in ("Person: A goal", "- Write b (agent scripts, files: b.txt): merged into the project. Did the work.", "# New message\nMake b longer", "one task for one agent"):
            self.assertIn(part, prompt)
        self.assertNotIn("Conversation so far", self.calls()[0]["prompt"])
        self.assertEqual(self.turn()["reply"], plan["reply"])
        self.engine.start([])
        self.reach("review", 2)
        self.engine.merge("KV-002")
        self.assertEqual((self.root / "b.txt").read_text(), "bb")
        shown = server.project(self.engine)
        self.assertEqual([[d["task"] for d in t["drafts"]] for t in shown["goal"]["turns"]], [["KV-001"], ["KV-002"]])
        self.assertEqual([(g["title"], g["state"]) for g in shown["goals"]], [("A goal", "merged")])

    def test_a_message_can_change_a_plan_or_just_get_an_answer(self):
        self.plan(self.draft("Write b", ["b.txt"]), self.draft("Write c", ["c.txt"]))
        (self.box / "plan.json").write_text(json.dumps({"reply": "Because they share nothing.", "tasks": []}))
        self.say("Why two tasks?")
        self.assertEqual((self.turn()["state"], self.turn()["reply"]), ("answered", "Because they share nothing."))
        self.assertEqual(len(self.engine.planned()["drafts"]), 2)
        self.assertIn("Your plan, not started yet:\n- Write b", self.calls()[-1]["prompt"])
        (self.box / "plan.json").write_text(json.dumps({"reply": "", "tasks": [self.draft("Write both", ["b.txt", "c.txt"])]}))
        self.say("Make it one")
        self.assertEqual([t["state"] for t in self.engine.store.goal()["turns"]], ["replaced", "answered", "planned"])
        self.engine.start([])
        self.assertEqual(list(self.engine.tasks()), ["KV-001"])

    def test_memory_is_suggested_kept_and_read_by_the_next_goal(self):
        plan = {"reply": "Ok.", "remember": ["No shiny surfaces.", " "], "tasks": [self.draft(
            "Write b", ["b.txt"], "write('b.txt','b'); finish('Did it.\\n\\nRemaining: nothing\\nRemember: Run the import step first.')")]}
        (self.box / "plan.json").write_text(json.dumps(plan))
        self.say("A goal")
        memory = lambda: server.project(self.engine)["memory"]
        idea, = memory()["ideas"]
        self.assertEqual((idea["text"], idea["turn"], memory()["notes"]), ("No shiny surfaces.", "m1", []))
        self.engine.start([])
        self.reach("review")
        self.assertEqual((self.engine.task("KV-001")["summary"], self.engine.task("KV-001")["remaining"]), ("Did it.", ""))
        self.assertEqual(len(memory()["ideas"]), 1)  # Work that is not merged teaches nothing.
        self.engine.merge("KV-001")
        self.assertEqual((memory()["ideas"][1]["text"], memory()["ideas"][1]["task"]), ("Run the import step first.", "KV-001"))
        server.save_note(self.engine, idea)
        server.save_note(self.engine, {"text": "Laptop only"})
        server.remove_note(self.engine, {"id": memory()["ideas"][0]["id"]})
        self.assertEqual(([n["text"] for n in memory()["notes"]], memory()["ideas"]), (["No shiny surfaces.", "Laptop only"], []))
        server.save_note(self.engine, {"id": memory()["notes"][1]["id"], "text": "Laptop, sold on Steam"})
        self.engine.new_goal()
        self.say("Another goal")
        self.assertIn("# Project memory", self.calls()[-1]["prompt"])
        self.assertIn("- No shiny surfaces.\n- Laptop, sold on Steam", self.calls()[-1]["prompt"])
        self.assertNotIn("Project memory", self.calls()[0]["prompt"])
        self.assertEqual(memory()["ideas"], [])  # It already knows that.
        for bad in ("", "x" * 301):
            with self.assertRaises(KodverkError):
                server.save_note(self.engine, {"text": bad})
        with self.assertRaisesRegex(KodverkError, "full"):
            for number in range(12):
                server.save_note(self.engine, {"text": f"{number} " + "x" * 290})
        self.assertEqual(store.Store(self.engine.repo).notes(), self.engine.store.notes())

    def test_near_doubles_and_refused_notes_are_not_suggested_again(self):
        self.engine.store.suggest(["`./tests/run.sh` adds lines to 19 `.import` files in `assets/world/`, so restoring them needs a new import.", "Prices are in lei."], {"goal": "g1"})
        self.engine.store.suggest(["The first import rewrites the 19 tracked `.import` files under `assets/world/`, so restore them.", "prices are in lei"], {"goal": "g1"})
        ideas = server.project(self.engine)["memory"]["ideas"]
        self.assertEqual(len(ideas), 2)
        self.engine.store.suggest(["Prices are in euros.", "Pictures of `assets/world/` go in the README."], {"goal": "g1"})
        self.assertEqual(len(server.project(self.engine)["memory"]["ideas"]), 4)  # These say something else.
        server.remove_note(self.engine, {"id": ideas[1]["id"]})
        self.engine.store.suggest(["Prices are in lei."], {"goal": "g1"})
        self.assertNotIn("Prices are in lei.", [n["text"] for n in server.project(self.engine)["memory"]["ideas"]])
        server.save_note(self.engine, {"text": "Prices are in lei."})  # The person can still write it down.
        self.assertEqual(self.engine.store.notes(), ["Prices are in lei."])

    def test_a_remember_line_is_never_unfinished_work(self):
        said = "Done.\n\nRemaining: the pictures\n- **Remember:** Import first.\nRemember: Two\nRemember: Three"
        self.assertEqual((workers.left(said), workers.learned(said)), ("the pictures", ["Import first."]))
        self.assertEqual(workers.left("Done.\nRemember: Import first."), "")

    def attach(self, name, data=b"x"):
        return self.engine.files.add(name, io.BytesIO(data), len(data))["id"]

    def test_attached_files_reach_the_manager_and_only_the_tasks_that_need_them(self):
        shot, notes = self.attach("../a, \"b\".PNG"), self.attach("notes.txt", b"hello")
        path = self.engine.files.path(shot)
        self.assertEqual((path.name, path.stat().st_mode & 0o777), ("a- -b-.PNG", 0o600))
        plan = {"reply": "", "tasks": [{**self.draft("Use notes", ["b.txt"], agent="scripts"), "attachments": [shot, "bad", notes]},
                                       {**self.draft("No files", ["c.txt"]), "attachments": []}]}
        (self.box / "plan.json").write_text(json.dumps(plan))
        self.engine.plan("Use these", [shot, notes])
        self.until(lambda: self.turn()["state"] != "planning")
        call = self.calls()[-1]
        self.assertIn(str(path), call["prompt"])
        self.assertIn(f"Read(/{path.parent}/**)", call["args"])
        self.assertEqual([d["attachments"] for d in self.turn()["drafts"]], [[shot, notes], []])
        self.engine.start([])
        self.reach("review", 1)
        self.reach("review", 2)
        calls = {c["client"]: c for c in self.calls()[1:]}
        self.assertEqual(calls["codex"]["pictures"], [str(path)])
        self.assertIn("notes.txt", calls["codex"]["prompt"])
        self.assertNotIn("attached", calls["claude"]["prompt"])
        self.assertEqual(self.git("status", "--short"), "")
        more = self.attach("wrong.png")
        self.engine.send_back("KV-001", "Like in the picture", [more])
        self.until(lambda: len(self.calls()) == 4)
        self.assertIn("wrong.png", self.calls()[-1]["prompt"])
        self.reach("review", 1)
        with self.assertRaisesRegex(KodverkError, "no longer exists"):
            self.engine.plan("x", ["../../x"])

    def test_files_never_sent_are_cleaned_up_later(self):
        sent, unsent, new = self.attach("a.txt"), self.attach("b.txt"), self.attach("c.txt")
        for file_id in (sent, unsent):
            os.utime(self.engine.files.path(file_id).parent, (1, 1))
        self.engine.files.forget_unsent([{"files": [{"id": sent}]}])
        self.assertEqual({p.name for p in self.engine.files.folder.iterdir()}, {sent, new})

    def test_whole_conversations_are_kept_after_a_restart(self):
        self.go(self.draft("Write b", ["b.txt"], "think('t'*5000); ran('make', 'one\\ntwo\\nthree'); write('b.txt','b')", agent="scripts"))
        self.reach("review")
        self.engine.discard("KV-001")
        self.shut(self.engine)
        self.open()
        log = server.task_log(self.engine, "KV-001")
        self.assertEqual((log[0]["kind"], log[0]["text"][:9]), ("told", "# Write b"))
        self.assertIn(5000, [len(e["text"]) for e in log if e["kind"] == "thinking"])
        self.assertIn(("three", "one\ntwo\nthree"), [(e["text"], e.get("output")) for e in log])
        plan = server.planning_log(self.engine, "m1")
        self.assertIn("# Goal\nA goal", plan[0]["text"])
        self.assertEqual(plan[-1]["text"], "Tasks in the plan: 1")
        with self.assertRaises(KodverkError):
            server.planning_log(self.engine, "../m1")

    def test_goals_stay_in_the_history(self):
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b')"))
        self.engine.new_goal()
        self.engine.new_goal()
        self.assertEqual(server.project(self.engine)["goal"]["turns"], [])
        self.reach("review")  # Work from the other goal goes on and stays visible.
        self.plan(self.draft("Write c", ["c.txt"]))
        self.assertEqual([g["state"] for g in server.project(self.engine)["goals"]], ["planned", "review"])
        self.engine.open_goal("g1")
        self.assertEqual(store.Store(self.engine.repo).goal()["turns"][0]["text"], "A goal")
        with self.assertRaises(KodverkError):
            self.engine.open_goal("g9")

    def test_goal_from_an_earlier_version_is_kept(self):
        data = json.loads(self.engine.store.path.read_text()) if self.engine.store.path.exists() else {"version": 1}
        for key in ("goals", "open"):
            data.pop(key, None)
        drafts = [{**self.draft("Second", []), "key": "d1", "after": ["d2"]}, {**self.draft("First", []), "key": "d2"}]
        data["goal"] = {"text": "An old goal", "state": "started", "drafts": drafts, "tasks": ["KV-001", "KV-002"], "error": ""}
        self.engine.store.path.write_text(json.dumps(data))
        turn = store.Store(self.engine.repo).goal()["turns"][0]
        self.assertEqual((turn["text"], turn["state"], [d["task"] for d in turn["drafts"]]), ("An old goal", "started", ["KV-002", "KV-001"]))

    def test_discarded_task_frees_its_files_and_stops_what_waits_for_it(self):
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b'); wait('go')"), self.draft("Use b", ["c.txt"], after=[0]))
        self.until(lambda: self.state(1) == "working")
        with self.assertRaisesRegex(KodverkError, "Stop it first"):
            self.engine.discard("KV-001")
        (self.box / "go").touch()
        self.reach("review")
        self.engine.discard("KV-001")
        self.assertIsNone(self.state(1))
        self.assertEqual(self.state(2), "stopped")
        self.assertFalse((self.root / "b.txt").exists())

    def test_alerts_fire_once_per_level_and_reset_with_the_window(self):
        see = lambda used, resets=1000: self.engine.limits_seen("codex", {"five_hour": {"used": used, "resets": resets}}, "scripts")
        texts = lambda: [a["text"] for a in self.engine.store.data["alerts"]["recent"]]
        see(60)
        self.assertEqual(texts(), [])
        see(72)
        see(74)
        self.assertEqual(texts(), ["Codex reached 70% of its 5-hour limit"])
        self.assertEqual(self.engine.store.data["limits"]["codex"]["five_hour"]["by"], {"scripts": 14})
        see(3, 20000)
        see(91, 20000)
        self.assertEqual(texts()[0], "Codex reached 90% of its 5-hour limit")
        self.assertEqual(len(texts()), 2)

    def test_mac_notifications_reach_only_the_stand_in(self):
        with mock.patch("kodverk.engine.os.uname", return_value=mock.Mock(sysname="Darwin")):
            self.engine.alert("Codex reached 70% of its 5-hour limit")
        sent = self.box / "notifications"
        self.until(lambda: sent.exists() and sent.read_text() == "Codex reached 70% of its 5-hour limit\n")

    def test_a_late_limit_reading_leaves_a_closed_project_alone(self):
        self.engine.limits_seen("codex", {"five_hour": {"used": 60, "resets": 1000}})
        self.engine.close()
        before = self.engine.store.path.read_text()
        self.engine.limits_seen("codex", {"five_hour": {"used": 95, "resets": 1000}})
        self.assertEqual(self.engine.store.path.read_text(), before)

    def test_removing_an_agent_moves_its_tasks(self):
        self.go(self.draft("First", ["b.txt"], "wait('go')", agent="scripts"), self.draft("Next", ["c.txt"], "write('c.txt','c')", agent="docs", after=[0]))
        self.until(lambda: self.state(1) == "working")
        with self.assertRaisesRegex(KodverkError, "is working"):
            self.engine.remove_agent("scripts")
        self.engine.remove_agent("docs")
        self.assertEqual(self.engine.task("KV-002")["agent_id"], "scripts")
        self.assertEqual(self.state(2), "waiting")
        (self.box / "go").touch()
        self.reach("review", 1)

    def test_skills_are_files_and_reach_the_prompt(self):
        skill = store.save_skill(self.root, {"name": "Safe shell: scripts", "when": "a task changes .sh \"files\"", "body": "- Quote it"})
        path = self.root / ".agents/skills" / skill / "SKILL.md"
        path.write_text(path.read_text().replace("---\n\n", "license: MIT\n---\n\n", 1))
        store.save_skill(self.root, {"id": skill, "name": "Safe shell: scripts", "when": "a task changes .sh \"files\"", "body": "- Quote all"})
        self.assertIn("license: MIT", path.read_text())
        found = store.skills(self.root)[0]
        self.assertEqual((found["name"], found["when"], found["body"]), ("Safe shell: scripts", "a task changes .sh \"files\"", "- Quote all"))
        self.engine.store.save_agent({"id": "infra", "skills": [skill, "missing"]})
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b')"))
        self.reach("review")
        self.assertIn("- Quote all", self.calls()[-1]["prompt"])
        store.remove_skill(self.engine.repo, skill)
        self.assertEqual(store.skills(self.root), [])
        self.assertTrue(list((self.engine.repo.state / "deleted-skills").glob("*/SKILL.md")))
        for link in ("http://github.com/a/b", "https://evil.com/a/b", "https://github.com/a", "https://github.com/a/b/tree/x/../y"):
            with self.assertRaises(KodverkError):
                store.import_skill(self.root, link)
        with self.assertRaises(KodverkError):
            self.engine.store.save_agent({"id": "infra", "model": "--dangerously-skip"})

    # Reviews by the other plan

    def reviews(self, *answers):
        self.engine.store.data["reviewer"]["on"] = True
        (self.box / "reviews.json").write_text(json.dumps(answers))

    def reviewed(self):
        self.reach("review")
        return self.engine.task("KV-001")["review"]

    PROBLEM = {"summary": "One line is wrong.", "problems": [{"file": "b.txt", "problem": "It says b.", "fix": "Say c."}]}

    def test_the_other_plan_reviews_and_problems_go_back_once(self):
        self.reviews(self.PROBLEM)
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt', 'c' if 'found these ' + 'problems' in prompt else 'b')", checks=["test -f b.txt"]))
        found = self.reviewed()
        self.assertEqual((found["client"], found["state"], found["problems"], found["fixed"]), ("codex", "ok", [], 1))
        plan, first, one, fix, two = self.calls()
        self.assertEqual([c["client"] for c in (first, one, fix, two)], ["claude", "codex", "claude", "codex"])
        self.assertIn("+b", one["prompt"])
        self.assertIn("test -f b.txt: passed", one["prompt"])
        self.assertIn('sandbox_mode="read-only"', one["args"])
        self.assertNotIn("app-server", one["args"])
        self.assertIn("b.txt: It says b. Say c.", fix["prompt"])
        self.assertIn("Your last review", two["prompt"])
        self.engine.merge("KV-001")
        self.assertEqual((self.root / "b.txt").read_text(), "c")

    def test_problems_that_stay_reach_the_person_and_do_not_loop(self):
        self.reviews(self.PROBLEM, self.PROBLEM)
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b')", agent="scripts"))
        found = self.reviewed()
        self.assertEqual((found["client"], found["state"], len(found["problems"])), ("claude", "problems", 1))
        self.assertEqual(len(self.calls()), 5)
        denied = next(c for c in self.calls() if c["prompt"].startswith("You review"))["args"]
        self.assertTrue({"Edit", "Write", "Bash"} <= set(denied[denied.index("--disallowedTools"):]))
        self.assertEqual(self.engine.task("KV-001")["stuck"], "unchanged")
        self.engine.send_back("KV-001", "Make it bigger. DO: write('b.txt','bigger')")
        self.until(lambda: len(self.calls()) == 7)
        self.assertEqual((self.reviewed()["state"], self.engine.task("KV-001")["stuck"]), ("ok", ""))
        self.assertIn("- Make it bigger", self.calls()[-1]["prompt"])
        self.assertIn("Your last review", self.calls()[-1]["prompt"])

    def test_a_round_that_changes_nothing_is_not_paid_for_twice(self):
        self.reviews(self.PROBLEM, self.PROBLEM)
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b'); finish('It is right as it is.')"))
        self.reviewed()
        answered = self.calls()[-1]["prompt"]  # The reviewer hears the agent's side once.
        self.assertIn("It is right as it is.", answered)
        self.assertIn("The agent's answer", answered)
        self.engine.send_back("KV-001", "Fix these problems from the review")
        self.until(lambda: len(self.calls()) == 6)
        found = self.reviewed()
        self.assertEqual((len(self.calls()), found["state"], len(found["problems"])), (6, "problems", 1))  # One run, no review, no second round.
        self.assertEqual(server.project(self.engine)["tasks"][0]["stuck"], "unchanged")

    def test_a_check_that_fails_again_without_a_change_stops_there(self):
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b')", checks=["false"]))
        self.reach("review")
        self.assertEqual((len(self.calls()), self.engine.task("KV-001")["stuck"]), (3, "unchanged"))
        self.engine.send_back("KV-001", "Fix the check")
        self.until(lambda: len(self.calls()) == 4)
        self.reach("review")
        self.assertEqual((len(self.calls()), self.engine.task("KV-001")["stuck"]), (4, "unchanged"))

    def test_the_same_problem_after_two_rounds_is_the_persons_decision(self):
        back = {"summary": "Still wrong.", "problems": [{**self.PROBLEM["problems"][0], "again": True}]}
        self.reviews(back, back, back, back)  # The first review has nothing to repeat.
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt', str(os.getpid()))"))
        self.reviewed()
        self.assertEqual((len(self.calls()), self.engine.task("KV-001")["stuck"]), (5, ""))
        self.engine.send_back("KV-001", "Fix these problems from the review")
        self.until(lambda: len(self.calls()) == 7)
        self.reach("review")
        self.assertEqual((len(self.calls()), self.engine.task("KV-001")["stuck"]), (7, "again"))

    def test_pictures_reach_the_reviewer_and_the_person(self):
        shoot = ("shots = Path(re.search(r'your result in (/tmp/\\S+), which', prompt).group(1)); [(shots / f'{n}.png').write_bytes(str(n).encode()) for n in range(8)]; "
                 "(shots / 'note.txt').write_text('x'); (shots / 'link.png').symlink_to('/etc/hosts'); write('b.txt','b')")
        for number, (agent, client) in enumerate((("infra", "codex"), ("scripts", "claude")), 1):
            self.reviews()
            self.go(self.draft(f"Draw {number}", ["b.txt"], shoot, agent=agent))
            self.reach("review", number)
            task = self.engine.task(f"KV-{number:03}")
            self.assertEqual(len(task["pictures"]), 6)
            self.assertNotIn("link.png", [p["name"] for p in task["pictures"]])
            shown = server.project(self.engine)["tasks"][-1]["pictures"]
            path = str(self.engine.files.path(shown[0]["id"]))
            call = self.calls()[-1]
            self.assertEqual((call["client"], shown[0]["image"]), (client, True))
            self.assertIn(path, call["prompt"])
            self.assertIn(path if client == "codex" else f"Read(/{Path(path).parent}/**)", call["args"])
            before = task["pictures"]
            self.assertEqual(self.engine.files.collect(prompts.shots(task), before), before)  # Not copied again.
            self.engine.files.forget_unsent([self.engine.tasks()])
            self.engine.discard(f"KV-{number:03}")
            self.assertFalse(prompts.shots(task).exists())  # The copies stay.
            self.assertTrue(Path(path).is_file())
        self.assertEqual(self.engine.files.collect(Path("/tmp/no-such-folder"), before), before)

    MINOR = {"weight": "minor", "file": "b.txt", "problem": "A huge b breaks it.", "fix": "Allow it."}

    def test_minor_points_reach_the_person_without_sending_the_work_back(self):
        self.reviews({"summary": "Fine.", "problems": [self.MINOR]})
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b')"))
        found = self.reviewed()
        self.assertEqual((found["state"], found["problems"], found["fixed"]), ("ok", [self.MINOR], 0))
        self.assertEqual(len(self.calls()), 3)  # Plan, work and one review.
        self.assertNotIn("problems found in review", " ".join(self.engine.past().values()))

    def test_only_what_must_be_fixed_goes_back_to_the_agent(self):
        odd = {**self.PROBLEM["problems"][0], "weight": "odd"}  # Never taken as minor.
        self.reviews({"summary": "One line is wrong.", "problems": [odd, self.MINOR]}, {"summary": "Fixed.", "problems": [self.MINOR]})
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b')"))
        found = self.reviewed()
        self.assertEqual((found["state"], found["problems"], found["fixed"]), ("ok", [self.MINOR], 1))
        plan, first, one, fix, two = self.calls()
        self.assertIn("b.txt: It says b. Say c.", fix["prompt"])
        self.assertNotIn("A huge b", fix["prompt"])
        self.assertIn("(minor) b.txt: A huge b breaks it.", two["prompt"])
        self.assertIn("problems found in review", " ".join(self.engine.past().values()))

    def test_a_review_that_cannot_happen_never_blocks_the_work(self):
        for number, (answer, why) in enumerate((("limit", "ran out of limit"), ({"odd": 1}, "could not be read"),
                                                ({"summary": "x", "problems": ["odd"]}, "could not be read")), 1):
            self.engine.store.data["blocked"].clear()
            self.reviews(answer)
            self.go(self.draft(f"Write {number}", [f"{number}.txt"], f"write('{number}.txt','b')"))
            self.reach("review", number)
            found = self.engine.task(f"KV-{number:03}")["review"]
            self.assertEqual((found["state"], found["problems"]), ("skipped", []))
            self.assertIn(why, found["summary"])
        self.engine.block("codex")
        self.go(self.draft("Write 4", ["4.txt"], "write('4.txt','b')"))
        self.reach("review", 4)
        self.assertIn("out of limit", self.engine.task("KV-004")["review"]["summary"])

    def test_a_lost_second_review_keeps_the_problems_it_found(self):
        self.reviews(self.PROBLEM, "limit")
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b')"))
        found = self.reviewed()
        self.assertEqual((found["state"], len(found["problems"])), ("skipped", 1))

    def test_failed_checks_and_unchanged_files_are_not_reviewed(self):
        self.reviews()
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b')", checks=["false"]), self.draft("Look", [], agent="scripts"))
        self.reach("review", 1)
        self.reach("review", 2)
        self.assertIsNone(self.engine.task("KV-001")["review"])
        self.assertIsNone(self.engine.task("KV-002")["review"])
        self.assertFalse(any(c["prompt"].startswith("You review") for c in self.calls()))

    def test_a_task_can_be_stopped_during_its_review(self):
        self.reviews("wait")
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b')"))
        # Stopped sooner, the stand-in would not have used up its "wait" yet.
        self.until(lambda: self.engine.reviewing and json.loads((self.box / "reviews.json").read_text() or "[0]") == [])
        self.assertEqual(server.project(self.engine)["tasks"][0]["reviewing"], "codex")
        self.engine.stop("KV-001")
        self.reach("stopped")
        self.engine.resume("KV-001")
        self.assertEqual(self.reviewed()["state"], "ok")

    def test_installed_packages_reach_the_copy_without_being_shared(self):
        (self.root / ".gitignore").write_text("node_modules/\n")
        for folder in ("", "app/"):
            (self.root / folder / "node_modules/.bin").mkdir(parents=True)
            (self.root / folder / "node_modules/.bin/tool").write_text("#!/bin/sh\necho fine\n")
            (self.root / folder / "node_modules/.bin/tool").chmod(0o755)
            (self.root / folder / "node_modules/link").symlink_to(".bin/tool")
        (self.root / "app/x.txt").write_text("x")
        self.git("add", ".")
        self.git("commit", "-qm", "packages")
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b')", checks=[
            "node_modules/.bin/tool", "app/node_modules/link", "echo changed > node_modules/.bin/tool"]))
        self.reach("review")
        self.assertTrue(all(r["ok"] for r in self.engine.task("KV-001")["results"]))
        self.assertIn("fine", (self.root / "node_modules/.bin/tool").read_text())
        self.assertEqual([f["file"] for f in self.engine.diff("KV-001")], ["b.txt"])

    def test_packages_that_the_copy_would_not_ignore_stay_out(self):
        (self.root / "node_modules").mkdir()
        (self.root / "node_modules/x").write_text("x")
        (self.root / ".gitignore").write_text("node_modules/\n")  # Not committed, so the copy does not have it.
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','b')"))
        self.reach("review")
        self.assertFalse(Path(self.engine.task("KV-001")["worktree"], "node_modules").exists())

    # One conversation per task, and what it used

    def work(self):
        return [c for c in self.calls() if "--output-schema" not in c["args"] and "--json-schema" not in c["args"]]

    def test_fixes_and_changes_continue_the_same_conversation(self):
        for number, agent in enumerate(("infra", "scripts"), 1):
            name = f"{number}.txt"
            self.go(self.draft(f"Write {number}", [name], f"write('{name}', 'good' if 'checks ' + 'failed' in prompt else 'bad')", agent=agent, checks=[f"grep good {name}"]))
            self.reach("review", number)
            self.assertTrue(self.engine.task(f"KV-{number:03}")["results"][0]["ok"])
            first, fix = self.work()[-2:]
            self.assertFalse(first["resumed"])
            self.assertTrue(fix["resumed"])
            self.assertLess(len(fix["prompt"]), len(first["prompt"]) / 2)
            self.assertIn(f"- {name}", fix["prompt"])
            self.engine.send_back(f"KV-{number:03}", f"DO: write('{name}', 'good, better')")
            self.until(lambda: len(self.work()) == number * 3)
            self.reach("review", number)
            self.assertEqual(self.work()[-1]["resumed"], fix["resumed"])
            self.assertEqual(Path(self.engine.task(f"KV-{number:03}")["worktree"], name).read_text(), "good, better")
            # Three runs of 400 new and 20 written tokens each, however often a client repeats a number.
            self.assertEqual(server.spent(self.engine.task(f"KV-{number:03}"))["work"], {"new": 1260, "cached": 1800})
        self.assertEqual(self.turn()["tokens"], {"new": 420, "cached": 600})

    def test_a_lost_conversation_starts_over_with_the_whole_task(self):
        for number, agent in enumerate(("infra", "scripts"), 1):
            self.go(self.draft(f"Write {number}", [f"{number}.txt"], f"ran('look','the parser breaks on tabs'); write('{number}.txt','x')", agent=agent))
            self.reach("review", number)
            (self.box / self.engine.task(f"KV-{number:03}")["session"]["id"]).unlink()
            self.engine.send_back(f"KV-{number:03}", "Make it blue")
            self.until(lambda: self.state(number) == "review" and self.engine.task(f"KV-{number:03}")["asked"] == "")
            last = self.work()[-1]
            self.assertFalse(last["resumed"])
            for text in ("Make it blue", "Done when", "breaks on tabs"):
                self.assertIn(text, last["prompt"])
            self.assertFalse([k for k in self.kinds(number) if k[1] == "error"])

    def test_when_an_old_conversation_is_not_worth_continuing(self):
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','x')"))
        self.reach("review")
        task, agent = self.engine.task("KV-001"), self.engine.store.agent("infra")
        rules = task["session"]["rules"]
        ask = lambda agent=agent, rules=rules, **new: bool(self.engine.conversation({**task, "session": {**task["session"], **new}}, agent, rules))
        self.assertTrue(ask())
        self.assertTrue(ask(at=0))
        self.assertTrue(ask(size=90_000))
        self.assertFalse(ask(size=90_000, at=0))
        self.assertFalse(ask(rules="other"))
        self.assertFalse(ask({**agent, "model": "opus"}))
        self.assertFalse(ask({**agent, "id": "scripts", "client": "codex"}))
        self.assertFalse(self.engine.conversation({**task, "session": None}, agent, rules))

    def test_a_handover_passes_on_what_was_found(self):
        self.go(self.draft("Write b", ["b.txt"], "import os; os.path.exists('b.txt') or (think('Tabs break it, so I use csv'), ran('pytest','2 failed: tabs',1), write('b.txt','half'), limit())", agent="scripts"))
        self.reach("review")
        last = self.work()[-1]
        self.assertEqual((last["client"], last["resumed"]), ("claude", ""))
        told = last["prompt"].split("# What was done and found before you")[1]
        for text in ("Tabs break it, so I use csv", "Ran pytest", "2 failed: tabs"):
            self.assertIn(text, told)

    def test_the_story_stays_short(self):
        events = [{"agent": "a", "kind": "said", "text": f"{n} " + "x" * 900} for n in range(50)]
        found = prompts.story(events + [{"agent": "reviewer", "kind": "said", "text": "secret opinion"}])
        self.assertLess(len(found), prompts.STORY + 100)
        self.assertIn("- Said: 49 x", found)
        self.assertNotIn("opinion", found)
        self.assertEqual(prompts.story([]), "")

    # The manager: new agents, what it knows, and running out of limit

    def suggest(self, *agents, tasks):
        (self.box / "plan.json").write_text(json.dumps({"agents": [
            {"id": "parser", "name": "Parser agent", "client": "codex", "model": "", "job": "Owns parsers.", "why": "Nobody owns parsers", "instead": "docs", **a}
            for a in agents], "tasks": tasks}))
        self.say("A goal")
        self.assertEqual(self.turn()["error"], "")

    def test_a_suggested_agent_exists_only_after_start(self):
        before = [a["id"] for a in self.engine.store.data["agents"]]
        self.suggest({}, {"id": "idle", "name": "Idle agent"}, tasks=[self.draft("Parse", ["b.txt"], "write('b.txt','x')", agent="parser")])
        hire, = self.turn()["hires"]  # The other one has no task.
        self.assertEqual((hire["name"], hire["client"], self.turn()["drafts"][0]["agent"]), ("Parser agent", "codex", hire["key"]))
        self.assertEqual([a["id"] for a in self.engine.store.data["agents"]], before)
        with self.assertRaisesRegex(KodverkError, "plan changed"):
            self.engine.start([])
        self.engine.edit_hire(hire["key"], {"client": "claude", "model": ""})
        with self.assertRaisesRegex(KodverkError, "plan changed"):
            self.engine.start([], [f"{hire['key']} codex "])  # What an old page still shows.
        with self.assertRaises(KodverkError):
            self.engine.edit_hire(hire["key"], {"client": "claude", "model": "--bad"})
        self.engine.start([], [f"{hire['key']} claude "])
        self.reach("review")
        added = self.engine.store.agent("parser-agent")
        self.assertEqual((added["client"], added["job"], added["backup"], added["perms"]), ("claude", "Owns parsers.", "scripts", ["edit", "checks"]))
        self.assertEqual(self.engine.task("KV-001")["agent_id"], "parser-agent")
        self.assertEqual(self.work()[-1]["client"], "claude")

    def test_a_suggested_agent_can_be_refused_or_left_without_tasks(self):
        self.suggest({}, tasks=[self.draft("Parse", ["b.txt"], agent="parser"), self.draft("Other", ["c.txt"], agent="infra")])
        key = self.turn()["hires"][0]["key"]
        self.engine.edit_draft("d2", {"agent": key})
        self.engine.drop_hire(key)
        self.assertEqual([d["agent"] for d in self.turn()["drafts"]], ["docs", "docs"])
        self.assertEqual(self.turn()["hires"], [])
        with self.assertRaises(KodverkError):
            self.engine.edit_draft("d1", {"agent": key})
        self.suggest({}, tasks=[self.draft("Parse", ["b.txt"], agent="parser")])
        self.engine.edit_draft("d1", {"agent": "infra"})
        self.engine.start([])
        self.assertIsNone(self.engine.store.agent("parser-agent"))

    def test_strange_suggestions_fall_back_to_the_team(self):
        self.engine.signed_out = {"codex"}
        self.suggest({"id": "x", "name": "Docs AGENT", "client": "claude"}, {"id": "infra", "name": "Fake infra"}, {"id": "y", "model": "made-up"},
                     tasks=[self.draft(t, [f"{t}.txt"], agent=a) for t, a in (("a", "x"), ("b", "infra"), ("c", "y"), ("d", "nobody"))])
        self.assertEqual([d["agent"] for d in self.turn()["drafts"]], ["docs", "infra", "docs", "infra"])
        self.assertEqual(self.turn()["hires"], [])

    def test_the_wish_for_a_client_is_kept_beside_the_task(self):
        self.suggest(tasks=[{**self.draft("Parse", ["b.txt"]), "client": "codex"}, {**self.draft("Other", ["c.txt"]), "client": "odd"}])
        self.assertEqual([d["wants"] for d in self.turn()["drafts"]], ["codex", ""])

    def test_the_manager_knows_the_team_its_limits_and_its_record(self):
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','x')", agent="scripts"))
        self.reach("review")
        self.engine.send_back("KV-001", "DO: write('b.txt','y')")
        self.until(lambda: len(self.work()) == 2)
        self.reach("review")
        self.engine.merge("KV-001")
        self.engine.store.save_agent({"id": "infra", "model": "opus"})
        server.save_agent(self.engine, {"id": "docs", "on": False})
        self.engine.store.data["limits"] = {"codex": {"five_hour": {"used": 30, "resets": 4000000000}, "weekly": {"used": 80, "resets": 1}}}
        self.engine.block("claude")
        known = self.engine.limits_left()
        self.assertEqual(known, ["claude: out of limit now, so its tasks wait or go to a backup", "codex: 70% of the 5-hour limit left, 100% of the weekly limit left"])
        self.engine.store.data["blocked"] = {}
        self.say("Next")
        told = self.calls()[-1]["prompt"]
        for text in ("Scripts agent, runs on codex, default model.", "So far: 1 merged, 1 sent back by the person.", "Infra agent, runs on claude, opus.",
                     "Turned off by the person, so do not use or suggest them: Docs agent.", "# Limits"):
            self.assertIn(text, told)

    def test_the_other_plan_takes_over_planning_and_the_choice_stays(self):
        (self.box / "claude.cannot-plan").touch()
        self.plan(self.draft("Write b", ["b.txt"], agent="scripts"))
        self.assertEqual([c["client"] for c in self.calls()], ["claude", "codex"])
        self.assertEqual((self.turn()["state"], self.turn()["planner"], self.turn()["instead"]), ("planned", "codex", "claude"))
        self.assertEqual(self.engine.store.data["manager"]["client"], "claude")
        self.say("Again")  # It is known to be out now, so it is not even asked.
        self.assertEqual([c["client"] for c in self.calls()], ["claude", "codex", "codex"])
        self.assertEqual(self.turn()["instead"], "claude")
        (self.box / "codex.cannot-plan").touch()
        self.say("Once more")
        self.assertEqual(self.turn()["state"], "failed")
        self.assertIn("cannot plan now either", self.turn()["error"])
        with self.assertRaisesRegex(KodverkError, "cannot plan now either"):
            self.engine.plan("And again")

    # A lost connection, and a page that stays fast

    def quick(self, waits=(.05, .05), short=(.05, .05)):
        for name, value in (("WAITS", waits), ("QUICK", short)):
            patch = mock.patch(f"kodverk.engine.{name}", value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_lost_connection_continues_by_itself(self):
        self.quick()
        for number, agent in enumerate(("infra", "scripts"), 1):
            self.go(self.draft(f"Write {number}", [f"{number}.txt"], f"ran('look','x'); once('gone{number}') and drop(); write('{number}.txt','x')", agent=agent))
            self.reach("review", number)
            first, second = self.work()[-2:]
            self.assertEqual((first["resumed"], bool(second["resumed"])), ("", True))
            self.assertIn("You were stopped before you finished", second["prompt"])
            self.assertFalse([k for k in self.kinds(number) if k[1] == "error"])
            self.assertTrue([k for k in self.kinds(number) if "connection was lost" in k[2]])
            self.assertEqual(self.engine.retrying, {})

    def test_a_connection_that_stays_away_ends_in_one_clear_error(self):
        self.quick()
        for number, agent in enumerate(("infra", "scripts"), 1):
            self.go(self.draft(f"Write {number}", [f"{number}.txt"], "drop()", agent=agent))
            self.reach("failed", number)
            self.assertEqual(len([c for c in self.work() if c["client"] == ("claude", "codex")[number - 1]]), 3)
            self.assertEqual(len({k[2] for k in self.kinds(number) if k[1] == "error"}), 1)
            self.assertTrue(self.engine.task(f"KV-{number:03}")["session"])

    def test_a_refusal_by_the_service_is_not_a_lost_connection(self):
        self.quick()
        for number, agent in enumerate(("infra", "scripts"), 1):
            self.go(self.draft(f"Write {number}", [f"{number}.txt"], "drop(400)", agent=agent))
            self.reach("failed", number)
        self.assertEqual(len(self.work()), 2)

    def test_waiting_for_a_connection_can_be_stopped_and_closed(self):
        self.quick(waits=(60,))
        self.go(self.draft("Write b", ["b.txt"], "once('gone') and drop(); write('b.txt','x')"))
        self.until(lambda: server.project(self.engine)["tasks"][0]["retry"])
        self.assertEqual(self.state(), "working")
        self.engine.stop("KV-001")
        self.reach("stopped")
        self.engine.resume("KV-001")
        self.reach("review")
        self.go(self.draft("Write c", ["c.txt"], "drop()"))
        self.until(lambda: "KV-002" in self.engine.retrying)
        self.engine.close()
        self.assertEqual(self.engine.task("KV-002")["stop"]["why"], "closed")

    def test_planning_and_reviews_survive_a_lost_connection(self):
        self.quick()
        self.engine.store.data["reviewer"]["on"] = True
        (self.box / "drop-plans").touch()
        (self.box / "reviews.json").write_text(json.dumps(["drop"]))
        self.go(self.draft("Write b", ["b.txt"], "write('b.txt','x')"))
        self.assertNotIn("retry", self.turn())
        self.reach("review")
        self.assertEqual(self.engine.task("KV-001")["review"]["state"], "ok")
        (self.box / "drop-all-plans").touch()
        self.say("More")
        self.assertIn("could not plan this", self.turn()["error"])
        self.quick(short=(60,))
        self.engine.plan("Again")
        self.until(lambda: self.turn().get("retry"))
        self.engine.stop_planning()
        self.until(lambda: self.turn()["state"] == "failed")
        self.assertIn("stopped", self.turn()["error"])

    def test_the_branch_is_read_without_git(self):
        self.assertEqual(self.engine.branch(), "main")
        self.git("switch", "-qc", "feature/x")
        with mock.patch("kodverk.engine.git", side_effect=AssertionError):
            self.assertEqual(self.engine.branch(), "feature/x")
        self.git("switch", "-q", "--detach")
        self.assertEqual(self.engine.branch(), "")

    def test_a_page_gets_only_new_steps_and_no_skill_texts(self):
        steps = [{"n": n} for n in range(5)]
        self.assertEqual(server.later(steps, "3"), {"from": 3, "steps": steps[3:]})
        self.assertEqual(server.later(steps, "5")["steps"], [])
        for odd in ("9", "-1", "x", ""):
            self.assertEqual(server.later(steps, odd), {"from": 0, "steps": steps})
        skill = store.save_skill(self.root, {"name": "Docker", "when": "x", "body": "Use small images"})
        shown, = server.project(self.engine)["skills"]
        self.assertNotIn("body", shown)
        self.assertEqual(server.skill_text(self.engine, skill), {"body": "Use small images"})
        store.save_skill(self.root, {"id": skill, "name": "Docker", "when": "y"})  # A page that never loaded the text must not erase it.
        self.assertEqual(store.skills(self.root)[0]["body"], "Use small images")
        store.save_skill(self.root, {"id": skill, "name": "Docker", "when": "y", "body": "New"})
        self.assertNotEqual(server.project(self.engine)["skills"][0]["mark"], shown["mark"])


class ParserTests(unittest.TestCase):
    def test_unknown_and_broken_lines_are_kept(self):
        for agent in ("codex", "claude"):
            parser = workers.Parser(agent, "/x")
            self.assertEqual(parser.feed("not json")[0]["kind"], "raw")
            parser.feed('{"type":"future.thing"}')
            for line in ('{"type":"item.completed"}', '{"type":"assistant"}', '{"type":"assistant","message":{"content":[5]}}', "[]"):
                for event in parser.feed(line):
                    self.assertEqual(event["kind"], "raw")

    def test_claude_models_are_named_by_family_and_version(self):
        for model, name in (({"value": "opus", "resolvedModel": "claude-opus-5-6", "description": "For complex work"}, "Opus 5.6"),
                            ({"value": "claude-haiku-4-5-20251001"}, "Haiku 4.5"), ({"value": "claude-fable-5"}, "Fable 5"),
                            ({"value": "sonnet", "displayName": "Sonnet"}, "Sonnet")):
            self.assertEqual(workers.claude_name(model), name)

    def test_claude_live_limits_cover_both_windows(self):
        parser = workers.Parser("claude", "/x")
        parser.feed(json.dumps({"type": "rate_limit_event", "rate_limit_info": {
            "status": "allowed", "resetsAt": 5, "rateLimitType": "five_hour", "unifiedWindows": {
                "five_hour": {"utilization": 0.03, "resetsAt": 5}, "seven_day": {"utilization": 0.01, "resetsAt": 9}}}}))
        self.assertEqual(parser.limits, {"five_hour": {"used": 3.0, "resets": 5}, "weekly": {"used": 1.0, "resets": 9}})
        self.assertFalse(parser.limited)

    def test_refused_steps_are_not_failures(self):
        parser = workers.Parser("claude", "/x")

        def step(name, text):
            parser.feed(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": name, "name": "Bash", "input": {"command": name}}]}}))
            return parser.feed(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": name, "content": text, "is_error": True}]}}))[0]
        refused = step("a", "This Bash command contains multiple operations. The following parts require approval: x")
        self.assertTrue(refused["blocked"] and refused["text"].startswith("Not allowed") and "ok" not in refused)
        self.assertFalse(step("b", "Exit code 1\nthis requires approval")["ok"])
        # A lookup that found all but one tool. The last line is not the reason.
        looked = step("b", "Exit code 1\n/usr/bin/python3\ntimeout not found\n/usr/bin/sips")
        self.assertEqual(looked["text"], "Ended with exit code 1. Last line: /usr/bin/sips")
        end = parser.feed(json.dumps({"type": "result", "is_error": False, "result": "Done", "permission_denials": [
            {"tool_use_id": "a", "tool_input": {"command": "a"}}, {"tool_use_id": "c", "tool_input": {"command": "c"}}]}))
        self.assertEqual([e["text"] for e in end], ["Not allowed, so it was skipped: c", "The agent carried on without the steps that were not allowed"])

    def test_thinking_level_reaches_both_clients(self):
        with mock.patch("kodverk.runner.find", side_effect=str):
            self.assertIn('model_reasoning_effort="high"', workers.command("codex", effort="high"))
            claude = workers.command("claude", effort="high")
            self.assertIn('projects={"/a b.c"={trust_level="trusted"}}', workers.command("codex", trusted=["/a b.c"]))
        self.assertEqual(claude[claude.index("--effort") + 1], "high")

    def test_shell_wrapper_is_removed(self):
        self.assertEqual(workers.unwrap("/bin/zsh -lc 'ls -la'"), "ls -la")
        self.assertEqual(workers.unwrap("bash -lc \"echo \\\"x\\\"\""), 'echo "x"')
        self.assertEqual(workers.unwrap("npm test"), "npm test")


class ServerTests(AppCase):
    def setUp(self):
        super().setUp()
        self.app = App()
        self.app.engine, self.app.folder = self.engine, str(self.root)
        self.engine.on_change = self.app.touch
        self.server = server.Server(self.app, 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.host = f"127.0.0.1:{self.server.server_port}"

    def ask(self, method, path, body=None, **headers):
        given = {"Host": self.host, "Cookie": f"kodverk_{self.server.server_port}={self.server.token}",
                 "Origin": "http://" + self.host, "Content-Type": "application/json"}
        given.update({k.replace("_", "-"): v for k, v in headers.items()})
        link = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        link.putrequest(method, path, skip_host=True)
        data = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else b""
        for name, value in {"Content-Length": str(len(data)), **given}.items():
            if value is not None:
                link.putheader(name, value)
        link.endheaders(data)
        answer = link.getresponse()
        text = answer.read()
        link.close()
        return answer, text

    def test_characters_are_served_as_drawn(self):
        source = Path(__file__).parents[1] / "ui" / "src"
        drawn = (source / "pixels.png").read_bytes()
        answer, body = self.ask("GET", "/assets/pixels.png")
        self.assertEqual((answer.status, answer.getheader("Content-Type"), body), (200, "image/png", drawn))
        sheet = json.loads((source / "pixels.json").read_text())
        self.assertEqual(struct.unpack(">II", drawn[16:24]), (sheet["columns"] * sheet["size"], len(sheet["looks"]) * sheet["size"]))

    def test_requests_from_elsewhere_are_refused(self):
        self.assertEqual(self.ask("GET", "/api/state")[0].status, 200)
        for headers in ({"Cookie": None}, {"Cookie": f"kodverk_{self.server.server_port}=wrong"}, {"Host": "evil.example"}):
            for path in ("/", "/api/state", "/api/live", "/api/log?agent=infra"):
                self.assertEqual(self.ask("GET", path, **headers)[0].status, 403, (headers, path))
            self.assertEqual(self.ask("POST", "/api/add-draft", {}, **headers)[0].status, 403)
        for headers in ({"Origin": "http://evil.example"}, {"Origin": None}, {"Content_Type": "text/plain"}):
            self.assertEqual(self.ask("POST", "/api/add-draft", {}, **headers)[0].status, 403)
        self.assertEqual(self.engine.store.goal()["turns"], [])
        for path in ("/../server.py", "/%2e%2e/server.py", "/..%2fserver.py", "/assets/../../cli.py"):
            self.assertEqual(self.ask("GET", path)[0].status, 404)

    def test_token_link_signs_in_once(self):
        answer, _ = self.ask("GET", f"/?token={self.server.token}", Cookie=None)
        self.assertIn("HttpOnly; SameSite=Strict", answer.getheader("Set-Cookie"))
        self.assertIsNone(self.ask("GET", "/?token=wrong", Cookie=None)[0].getheader("Set-Cookie"))
        self.assertIn("default-src 'none'", answer.getheader("Content-Security-Policy"))

    def test_plan_can_be_edited_over_the_api(self):
        self.assertEqual(self.ask("POST", "/api/add-draft", {})[0].status, 200)
        answer, text = self.ask("POST", "/api/draft", {"key": "d1", "values": {"title": "Fix it", "files": ["src/"], "checks": ["true"]}})
        self.assertEqual(answer.status, 200, text)
        self.assertEqual(self.ask("POST", "/api/draft", {"key": "d1", "values": {"files": ["/etc/passwd"]}})[0].status, 400)
        self.assertEqual(self.ask("POST", "/api/nothing", {})[0].status, 404)
        self.assertEqual(self.ask("POST", "/api/draft", {"nope": 1})[0].status, 400)
        state = json.loads(self.ask("GET", "/api/state")[1])
        draft = state["goal"]["turns"][0]["drafts"][0]
        self.assertEqual((draft["title"], draft["files"]), ("Fix it", ["src/"]))
        self.assertEqual(self.ask("POST", "/api/start", {"checks": ["true"]})[0].status, 200)
        self.until(lambda: self.state() is not None)

    def upload(self, name, data, **headers):
        return self.ask("POST", f"/api/attach?name={name}", data, **{"Content_Type": "application/octet-stream", **headers})

    def test_files_can_be_attached_over_the_api(self):
        answer, text = self.upload("page.html", b"<script>1</script>")
        self.assertEqual(answer.status, 200, text)
        given = json.loads(text)
        self.assertEqual((given["name"], given["size"], given["image"]), ("page.html", 18, False))
        answer, text = self.ask("GET", f"/api/file?id={given['id']}")
        self.assertEqual((answer.getheader("Content-Type"), answer.getheader("Content-Disposition")[:10]), ("application/octet-stream", "attachment"))
        shot = json.loads(self.upload("a.png", b"png")[1])
        self.assertEqual(self.ask("GET", f"/api/file?id={shot['id']}")[0].getheader("Content-Type"), "image/png")
        self.assertEqual(self.ask("GET", "/api/file?id=..")[0].status, 400)
        for headers in ({"Origin": "http://evil.example"}, {"Cookie": None}, {"Content_Type": "text/plain"}):
            self.assertEqual(self.upload("a.png", b"png", **headers)[0].status, 403)
        self.assertEqual(self.upload("big", b"", Content_Length="99999999999")[0].status, 413)

    def test_settings_and_agents_are_checked(self):
        self.assertEqual(self.ask("POST", "/api/settings", {"levels": [0]})[0].status, 400)
        self.assertEqual(self.ask("POST", "/api/settings", {"levels": [80, 60], "mac": False})[0].status, 200)
        self.assertEqual(self.engine.store.data["alerts"]["levels"], [60, 80])
        self.assertEqual(self.ask("POST", "/api/agent", {"client": "other"})[0].status, 400)
        made = json.loads(self.ask("POST", "/api/agent", {"name": "Scripts agent"})[1])
        self.assertEqual(made["id"], "scripts-agent")

    def test_nothing_but_setup_works_without_a_folder(self):
        self.app.engine = self.app.folder = None
        state = json.loads(self.ask("GET", "/api/state")[1])
        self.assertIsNone(state["project"])
        self.assertIsNone(state["setup"]["folder"])
        self.assertEqual(self.ask("GET", "/api/log?agent=infra")[0].status, 400)
        self.assertEqual(self.ask("POST", "/api/plan", {"goal": "x"})[0].status, 400)
        self.assertEqual(self.ask("POST", "/api/trust", {"folder": str(self.root)})[0].status, 400)
        for headers in ({"Origin": "http://evil.example"}, {"Cookie": None}):
            for action in ("sign-in", "folder", "trust", "first-version", "choose-folder"):
                self.assertEqual(self.ask("POST", "/api/" + action, {}, **headers)[0].status, 403)


class SetupTests(AppCase):
    def setUp(self):
        super().setUp()
        self.shut(self.engine)
        self.app = App()
        self.addCleanup(self.app.close)

    def test_settings_from_agentrelay_are_used_in_place(self):
        home = self.root.parent / "person"
        (home / ".agentrelay").mkdir(parents=True)
        (home / ".agentrelay/home.json").write_text(json.dumps({"version": 1, "trusted": [str(self.root)], "recent": [str(self.root)]}))
        with mock.patch.dict(os.environ, {"HOME": str(home), "KODVERK_HOME": ""}):
            app = App()
        self.addCleanup(app.close)
        self.assertEqual((app.home, app.data["trusted"]), (home / ".agentrelay", [str(self.root)]))
        self.assertFalse((home / ".kodverk").exists())

    def test_nothing_in_a_folder_runs_before_it_is_trusted(self):
        ran = self.box / "ran"
        (self.root / ".claude").mkdir()
        (self.root / ".claude/settings.json").write_text("{}")
        (self.root / ".mcp.json").write_text("{}")
        self.git("config", "core.fsmonitor", f"touch '{ran}'")
        self.app.select(str(self.root))
        self.app.check_accounts()
        chosen = self.app.describe()["folder"]
        self.assertEqual((chosen["trusted"], chosen["open"]), (False, False))
        self.assertEqual(chosen["settings"], [".claude/settings.json", ".mcp.json"])
        self.assertIsNone(self.app.engine)
        self.assertFalse(ran.exists())
        with self.assertRaisesRegex(KodverkError, "changed"):
            self.app.trust(str(self.root.parent))
        self.git("config", "--unset", "core.fsmonitor")
        self.app.trust(str(self.root))
        self.assertEqual(self.app.engine.repo.root, self.root)
        self.assertEqual(self.app.path.stat().st_mode & 0o777, 0o600)

    def test_trust_is_remembered_per_folder_and_can_be_taken_back(self):
        other = self.root.parent / "other"
        shutil.copytree(self.root, other)
        inside = other / "src"
        inside.mkdir()
        self.app.select(str(self.root))
        self.app.trust(str(self.root))
        self.app.select(str(inside))
        self.assertEqual(self.app.folder, str(other))  # The project, not a folder inside it.
        self.assertIsNone(self.app.engine)
        self.app.select(str(self.root))
        self.assertIsNotNone(self.app.engine)
        with self.assertRaisesRegex(KodverkError, "is open"):
            self.app.forget(str(self.root))
        self.app.select(str(other))
        self.app.forget(str(self.root))
        self.app.select(str(self.root))
        self.assertIsNone(self.app.engine)

    def test_switching_waits_for_working_agents(self):
        self.app.select(str(self.root))
        self.app.trust(str(self.root))
        self.app.engine.runs["KV-001"] = None
        with self.assertRaisesRegex(KodverkError, "Stop them first"):
            self.app.select(str(self.box))
        self.app.engine.runs.clear()

    def test_unusable_folders_are_refused(self):
        for path, why in (("", "Choose"), ("src", "full path"), ("/nope/nope", "no folder"), ("~", "not one project"), ("/", "not one project")):
            with self.assertRaisesRegex(KodverkError, why):
                self.app.select(path)

    def test_a_folder_without_git_gets_a_first_version_without_secrets(self):
        new = self.root.parent / "brand new"
        new.mkdir()
        for name in ("app.py", ".env", ".env.example", "server.pem"):
            (new / name).write_text("x")
        self.app.select(str(new))
        with self.assertRaisesRegex(KodverkError, "Trust"):
            self.app.first_version("A", "a@b.c")
        self.assertFalse((new / ".git").exists())
        self.app.trust(str(new))
        self.assertIsNone(self.app.engine)
        self.assertEqual((self.app.describe()["folder"]["first"], self.app.describe()["folder"]["identity"]), (True, False))
        with self.assertRaisesRegex(KodverkError, "name and email"):
            self.app.first_version()
        self.app.first_version("New Person", "new@example.org")
        self.assertEqual(self.git("ls-files", cwd=new).split(), [".env.example", "app.py"])
        self.assertIsNotNone(self.app.engine)
        self.assertFalse(first_version_needed(new))

    def test_sign_in_uses_the_official_client_and_keeps_nothing(self):
        for name in ("codex", "claude"):
            (self.box / f"{name}.signed-out").touch()
        self.app.check_accounts()
        self.assertEqual([a["state"] for a in self.app.accounts.values()], ["out", "out"])
        self.app.select(str(self.root))
        self.app.trust(str(self.root))
        with self.assertRaisesRegex(KodverkError, "not signed in"):
            self.app.engine.plan("Anything")
        for name in ("codex", "claude"):
            self.app.sign_in(name)
            self.assertEqual(self.app.accounts[name]["state"], "waiting")
        self.until(lambda: (self.box / "logins.jsonl").exists() and len((self.box / "logins.jsonl").read_text().splitlines()) == 2)
        self.app.cancel_sign_in("codex")
        self.assertEqual(self.app.accounts["codex"]["state"], "out")
        (self.box / "claude.approved").touch()
        self.until(lambda: self.app.accounts["claude"]["state"] == "in")
        self.assertEqual(self.app.engine.signed_out, {"codex"})
        calls = {c["client"]: c for c in map(json.loads, (self.box / "logins.jsonl").read_text().splitlines())}
        self.assertEqual(calls["claude"]["args"], ["auth", "login", "--claudeai"])
        self.assertEqual(calls["claude"]["cwd"], str(self.app.home))
        self.assertNotIn("secret", "".join(p.read_text() for p in self.app.home.iterdir() if p.is_file()))

    def test_each_client_connects_to_notion_with_its_own_sign_in(self):
        self.app.select(str(self.root))
        self.app.trust(str(self.root))
        states = lambda: {n: a["state"] for n, a in self.app.notion.items()}  # noqa: E731
        self.app.check_notion()
        self.assertEqual(states(), {"codex": "off", "claude": "off"})
        for name in ("codex", "claude"):
            self.app.connect_notion(name)
        self.assertEqual(states(), {"codex": "waiting", "claude": "waiting"})
        self.app.cancel_notion("codex")
        self.assertEqual(states()["codex"], "off")
        (self.box / "claude.chosen").touch()
        self.until(lambda: states()["claude"] == "on")
        self.assertEqual(self.app.engine.notion, {"claude"})
        with self.assertRaisesRegex(KodverkError, "uses Notion is working"):
            self.app.engine.store.save_agent({"id": "infra", "perms": ["edit", "notion"]})
            self.app.engine.busy["infra"] = "KV-001"
            self.app.disconnect_notion("claude")
        self.app.engine.busy.clear()
        self.app.disconnect_notion("claude")
        self.assertEqual((states()["claude"], self.app.engine.notion), ("off", set()))
        calls = [json.loads(line) for line in (self.box / "notion.jsonl").read_text().splitlines()]
        self.assertEqual({c["cwd"] for c in calls}, {str(self.app.home)})
        self.assertNotIn("secret", "".join(p.read_text() for p in self.app.home.iterdir() if p.is_file()))

    def test_notion_answers_are_read_with_care(self):
        for client, code, text, want in (("codex", 0, "not json", None), ("codex", 0, "[]", None), ("claude", 1, "", False),
                                         ("claude", 0, f"Status: √ Connected\nURL: {notion.URL}", True), ("claude", 0, "Failed to connect", None),
                                         ("claude", 0, "Status: √ Connected\nURL: https://other.example/mcp", None)):
            self.assertIs(notion.connected(client, code, text), want)

    def test_sign_out_waits_for_working_agents(self):
        self.app.select(str(self.root))
        self.app.trust(str(self.root))
        self.app.check_accounts()
        self.app.engine.busy["infra"] = "KV-001"
        with self.assertRaisesRegex(KodverkError, "Claude is working"):
            self.app.sign_out("claude")
        self.app.sign_out("codex")
        self.assertEqual({n: a["state"] for n, a in self.app.accounts.items()}, {"codex": "out", "claude": "in"})
        self.assertEqual(self.app.engine.signed_out, {"codex"})
        self.app.engine.busy.clear()
        self.app.sign_out("claude")
        self.assertEqual(self.app.engine.signed_out, {"codex", "claude"})
        with self.assertRaises(KodverkError):
            self.app.sign_out("other")

    def test_missing_client_is_named(self):
        with mock.patch("kodverk.runner.shutil.which", return_value=None):
            self.app.check_accounts()
        self.assertEqual(self.app.accounts["claude"]["state"], "missing")


if __name__ == "__main__":
    unittest.main()
