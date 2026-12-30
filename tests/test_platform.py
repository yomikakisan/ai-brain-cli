"""Separate processes sharing one vault, as a person and several agents do."""
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch
import os
import re
import stat
import subprocess
import sys
import threading
import time

import brain
from brain import commands, transaction
import test_brain as fixture
from test_brain import LESSON, run, snapshot

SCRIPTS = str(Path(brain.__file__).resolve().parent.parent)


class PlatformTest(TestCase):
    setUp = fixture.BrainTest.setUp
    tearDown = fixture.BrainTest.tearDown

    def start(self, *args, **env):
        environment = {key: value for key, value in os.environ.items()
                       if key not in ("PYTHONUTF8", "PYTHONIOENCODING")}
        environment.update(PYTHONPATH=SCRIPTS, **env)
        return subprocess.Popen([sys.executable, "-m", "brain", *args], env=environment,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def cli(self, *args, **env):
        process = self.start(*args, **env)
        data, _ = process.communicate(timeout=60)
        out = data.decode("utf-8")
        self.assertEqual(process.returncode, 0, out)
        return out

    def test_japanese_paths_arguments_and_piped_output(self):
        root = str(self.tmp / "作業 フォルダ" / ".brain")
        self.cli("init", BRAIN_ROOT=root)
        self.cli("loop", "begin", "--project", "demo", "--task", "menu",
                 "--goal", "メニューの表示崩れ〜を直す", "--to", "codex", BRAIN_ROOT=root)
        out = self.cli("status", "--project", "demo", "--learning", BRAIN_ROOT=root)
        self.assertIn("メニューの表示崩れ〜を直す", out)
        self.cli("validate", BRAIN_ROOT=root)

    def test_write_waits_for_a_short_read_by_another_process(self):
        self.assertEqual(run(self.root, "loop", "begin", "--project", "demo", "--task", "work",
                             "--goal", "Check")[0], 0)
        task = self.root / "state/projects/demo/tasks/work.json"
        # Windows refuses to replace a file while another process has it open.
        with task.open("rb"):
            writer = self.start("--root", str(self.root), "loop", "begin", "--project", "demo",
                                "--task", "work", "--goal", "Check", "--to", "codex")
            time.sleep(1.5)
        out = writer.communicate(timeout=60)[0].decode("utf-8")
        self.assertEqual(writer.returncode, 0, out)
        self.assertEqual(sorted(p.name for p in self.root.glob(".brain-transaction*")), [])
        self.assertIn("codex", task.read_text(encoding="utf-8"))

    def test_overlapping_writers_and_a_reader_all_finish(self):
        """Four agents save while a person keeps the shared page open."""
        begin = ("loop", "begin", "--project", "demo", "--goal", "Check", "--task")
        self.assertEqual(run(self.root, *begin, "shared")[0], 0)
        stop = threading.Event()
        reads = []

        def read():
            while not stop.is_set():
                reads.append(run(self.root, "status", "--project", "demo", "--learning"))

        reader = threading.Thread(target=read)
        reader.start()
        try:
            for turn in range(5):
                writers = [self.start("--root", str(self.root), *begin, f"work-{turn}-{number}")
                           for number in range(2)]
                writers += [self.start("--root", str(self.root), *begin, "shared", "--to", agent)
                            for agent in ("codex", "claude-code")]
                for process in writers:
                    out = process.communicate(timeout=60)[0].decode("utf-8")
                    self.assertEqual(process.returncode, 0, out)
        finally:
            stop.set()
            reader.join()
        self.assertTrue(reads)
        self.assertEqual([out for code, out in reads
                          if code or "Errno" in out or "WinError" in out], [])
        self.assertEqual(sorted(p.name for p in self.root.glob(".brain-transaction*")), [])
        self.assertEqual(len(list((self.root / "state/projects/demo/tasks").glob("*.json"))), 11)
        code, out = run(self.root, "validate")
        self.assertEqual(code, 0, out)

    def test_a_lock_left_behind_is_still_reported_and_kept(self):
        lock = self.root / ".brain-transaction.lock"
        lock.write_text("123", encoding="ascii")
        before = snapshot(self.root)
        with patch("brain.transaction.WAIT", 0.1):
            code, out = run(self.root, "status", "--project", "demo")
        self.assertEqual(code, 1)
        self.assertIn("Vault busy or interrupted", out)
        self.assertEqual(before, snapshot(self.root))

    def draft(self, name, ident):
        text = LESSON.format(title=name, point=name * 20, evidence="tested")
        text = text.replace("type: lesson\noutcome: success", f"id: {ident}\nagent: dots\ntype: knowledge")
        path = self.tmp / f"{name}.md"
        path.write_text(text, encoding="utf-8")
        return path

    def test_parallel_adds_with_one_id_keep_the_one_reported_as_saved(self):
        for turn in range(6):
            ident = f"knowledge-20261206-dots-{turn:06d}"
            names = [f"first{turn}", f"second{turn}"]
            drafts = [self.draft(name, ident) for name in names]
            processes = [self.start("--root", str(self.root), "add", "--from", str(path)) for path in drafts]
            results = [(process.communicate(timeout=60)[0].decode("utf-8"), process.returncode)
                       for process in processes]
            self.assertEqual(sorted(code for _, code in results), [0, 1], results)
            [saved] = [name for name, (_, code) in zip(names, results) if code == 0]
            [refused] = [out for out, code in results if code]
            self.assertIn("同じ id の知見がすでにあります", refused)
            self.assertIn(f"title: {saved}\n", (self.root / "inbox" / f"{ident}.md").read_text(encoding="utf-8"))

    def test_add_never_overwrites_an_unreadable_record(self):
        ident = "knowledge-20261206-dots-broken"
        path = self.root / "inbox" / f"{ident}.md"
        path.write_text("half written", encoding="utf-8")
        code, out = run(self.root, "add", "--from", str(self.draft("New", ident)))
        self.assertEqual(code, 1, out)
        self.assertEqual(path.read_text(encoding="utf-8"), "half written")

    def test_files_are_written_only_while_holding_the_lock(self):
        lock = self.root / ".brain-transaction.lock"
        seen = []
        atomic, plain = transaction._atomic_write, commands._write

        def watched(original):
            def write(path, data):
                seen.append((path.name, lock.exists()))
                return original(path, data)
            return write

        (self.root / "INDEX.md").unlink()
        (self.root / "AGENTS.md").unlink()
        with patch.object(transaction, "_atomic_write", watched(atomic)), \
                patch.object(commands, "_write", watched(plain)):
            self.assertEqual(run(self.root, "init")[0], 0)
            self.assertEqual(run(self.root, "add", "--from",
                                 str(self.draft("One", "knowledge-20261206-dots-aaaaaa")))[0], 0)
            self.assertEqual(run(self.root, "promote", "knowledge-20261206-dots-aaaaaa")[0], 0)
            self.assertEqual(run(self.root, "index")[0], 0)
            self.assertEqual(run(self.root, "mistake", "--project", "demo", "--agent", "codex", "--title", "T",
                                 "--symptom", "S", "--cause", "C", "--fix", "F", "--prevent", "P",
                                 "--checks", "K")[0], 0)
        self.assertGreaterEqual(len(seen), 6)
        self.assertEqual([name for name, held in seen if not held], [])
        self.assertFalse(lock.exists())

    def test_a_writer_starting_between_the_two_checks_is_not_an_interruption(self):
        note = self.root / "inbox/knowledge-20261206-dots-aaaaaa.md"
        writing, finish = threading.Event(), threading.Event()
        original_set, original_exists = transaction._set, Path.exists
        checks = []

        def paused(path, data):
            writing.set()
            finish.wait(10)
            original_set(path, data)

        def write():
            with transaction.locked(self.root):
                transaction.apply(self.root, {note: b"saved"}, False, lambda *_: None)

        writer = threading.Thread(target=write)

        def exists(path, *args, **kwargs):
            result = original_exists(path, *args, **kwargs)
            if path.name == transaction.LOCK and threading.current_thread() is threading.main_thread():
                checks.append(path)
                if len(checks) == 2:  # _safe() looks once before the real check.
                    writer.start()
                    writing.wait(10)
                    threading.Timer(0.3, finish.set).start()
            return result

        with patch.object(transaction, "_set", paused), patch.object(Path, "exists", exists):
            transaction.check_idle(self.root)
        writer.join()
        self.assertEqual(note.read_bytes(), b"saved")

    def stop_at(self, step, *args):
        """Kill the command without any cleanup, as a forced stop does."""
        code = ("import os, sys\nfrom brain import transaction as t\nfrom brain.cli import main\n"
                "real, calls = t._atomic_write, []\n"
                "def write(path, data):\n"
                "    calls.append(path)\n"
                f"    if len(calls) == {step}: os._exit(9)\n"
                "    real(path, data)\n"
                "t._atomic_write = write\n"
                "main(sys.argv[1:])\n")
        environment = dict(os.environ, PYTHONPATH=SCRIPTS)
        process = subprocess.run([sys.executable, "-c", code, "--root", str(self.root), *args],
                                 env=environment, capture_output=True, timeout=60)
        self.assertEqual(process.returncode, 9, process.stdout)

    def interrupt_generated_write(self, root, name, *args):
        # Simulate a forced stop at the destination write boundary. Direct
        # writes have already truncated the file; atomic writes have not.
        code = """import builtins, os, sys
from pathlib import Path
from brain.cli import main
target = Path(sys.argv.pop(1))
real_open, real_replace = builtins.open, Path.replace
def opened(path, mode="r", *args, **kwargs):
    result = real_open(path, mode, *args, **kwargs)
    if isinstance(path, (str, Path)) and Path(path) == target and "w" in mode:
        os._exit(9)
    return result
def replaced(path, destination):
    if Path(destination) == target:
        os._exit(9)
    return real_replace(path, destination)
builtins.open, Path.replace = opened, replaced
main(sys.argv[1:])
"""
        process = subprocess.run([sys.executable, "-c", code, str(root / name),
                                  "--root", str(root), *args],
                                 env=dict(os.environ, PYTHONPATH=SCRIPTS),
                                 capture_output=True, timeout=60)
        self.assertEqual(process.returncode, 9, process.stdout)
        self.assertTrue((root / transaction.LOCK).exists())
        self.assertFalse((root / transaction.JOURNAL).exists())
        (root / transaction.LOCK).unlink()
        self.assertIn("No interrupted transaction", run(root, "recover", "--rollback")[1])

    def test_interrupted_init_can_be_repeated_without_empty_instructions(self):
        root = self.tmp / "new-vault"
        self.interrupt_generated_write(root, "AGENTS.md", "init")
        self.assertEqual(run(root, "init")[0], 0)
        self.assertEqual((root / "AGENTS.md").read_bytes(),
                         (commands.DEFAULTS / "AGENTS.md").read_text(encoding="utf-8").encode("utf-8"))
        self.assertEqual(run(root, "validate")[0], 0)

    def test_interrupted_index_preserves_previous_contents(self):
        index = self.root / "INDEX.md"
        source = self.draft("New criterion", "knowledge-20261206-dots-aaaaaa")
        self.assertEqual(run(self.root, "add", "--from", str(source))[0], 0)
        self.assertEqual(run(self.root, "promote", "knowledge-20261206-dots-aaaaaa")[0], 0)
        original = b"edited by hand"
        index.write_bytes(original)
        self.interrupt_generated_write(self.root, "INDEX.md", "index")
        self.assertEqual(index.read_bytes(), original)
        self.assertEqual(run(self.root, "index")[0], 0)
        self.assertIn("New criterion", index.read_text(encoding="utf-8"))

    def test_forced_stop_then_documented_recovery(self):
        source = str(self.draft("One", "knowledge-20261206-dots-aaaaaa"))
        before = snapshot(self.root)
        lock, journal = self.root / transaction.LOCK, self.root / transaction.JOURNAL
        with patch("brain.transaction.WAIT", 0.1):
            for step, journaled in ((1, False), (2, True)):
                self.stop_at(step, "add", "--from", source)
                self.assertTrue(re.fullmatch(r"\d+", lock.read_text(encoding="ascii")))
                self.assertEqual(journal.exists(), journaled)
                for command in (("status", "--project", "demo"), ("add", "--from", source),
                                ("recover", "--rollback")):
                    self.assertIn("Vault busy or interrupted", run(self.root, *command)[1])
                lock.unlink()
                code, out = run(self.root, "recover", "--rollback")
                if journaled:
                    self.assertEqual(code, 0, out)
                else:  # Nothing had been changed yet, so there is nothing to undo.
                    self.assertIn("No interrupted transaction", out)
                self.assertEqual(run(self.root, "validate")[0], 0)
                self.assertEqual({k: v for k, v in snapshot(self.root).items()}, before)
        self.assertEqual(run(self.root, "add", "--from", source)[0], 0)


@skipUnless(os.name == "nt", "Windows sharing and permission rules")
class WindowsErrorTest(TestCase):
    setUp = fixture.BrainTest.setUp
    tearDown = fixture.BrainTest.tearDown
    start = PlatformTest.start
    draft = PlatformTest.draft

    def deny(self, folder, rights):
        subprocess.run(["icacls", str(folder), "/deny", f"*S-1-1-0:({rights})"], check=True, capture_output=True)
        self.addCleanup(subprocess.run, ["icacls", str(folder), "/remove:d", "*S-1-1-0"], capture_output=True)

    def refused_quickly(self, *args):
        before = snapshot(self.root)
        started = time.monotonic()
        process = self.start("--root", str(self.root), *args)
        try:
            out = process.communicate(timeout=30)[0].decode("utf-8")
        finally:
            process.kill()
        self.assertEqual(process.returncode, 1, out)
        self.assertRegex(out, "denied|Permission")
        self.assertLess(time.monotonic() - started, transaction.WAIT, "a permanent error must not be retried")
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(list(self.root.glob(".brain-transaction*")), [])

    begin = ("loop", "begin", "--project", "demo", "--task", "work", "--goal", "Check")

    def test_read_only_record_is_reported_at_once(self):
        self.assertEqual(run(self.root, *self.begin)[0], 0)
        task = self.root / "state/projects/demo/tasks/work.json"
        task.chmod(stat.S_IREAD)
        self.addCleanup(task.chmod, stat.S_IWRITE)
        self.refused_quickly(*self.begin, "--to", "codex")

    def test_vault_without_write_permission_is_reported_at_once(self):
        self.deny(self.root, "WD")
        self.refused_quickly(*self.begin)

    def test_folder_without_write_permission_is_reported_at_once(self):
        self.assertEqual(run(self.root, *self.begin)[0], 0)
        self.deny(self.root / "state/projects/demo/tasks", "WD")
        self.refused_quickly(*self.begin, "--to", "codex")

    def test_removal_waits_for_a_short_read(self):
        ident = "knowledge-20261206-dots-aaaaaa"
        self.assertEqual(run(self.root, "add", "--from", str(self.draft("One", ident)))[0], 0)
        with (self.root / "inbox" / f"{ident}.md").open("rb"):
            process = self.start("--root", str(self.root), "promote", ident)
            time.sleep(1.5)
        out = process.communicate(timeout=60)[0].decode("utf-8")
        self.assertEqual(process.returncode, 0, out)
        self.assertEqual(run(self.root, "validate")[0], 0)
