"""Separate processes sharing one vault, as a person and several agents do."""
from pathlib import Path
from unittest import TestCase
import os
import subprocess
import sys
import threading
import time

import brain
import test_brain as fixture
from test_brain import run, snapshot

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

    def test_readers_and_writers_never_break_the_vault(self):
        tasks = [f"work-{number}" for number in range(8)]
        stop = threading.Event()
        reads = []

        def read():
            while not stop.is_set():
                reads.append(run(self.root, "status", "--project", "demo", "--learning")[1])

        reader = threading.Thread(target=read)
        reader.start()
        try:
            writers = [self.start("--root", str(self.root), "loop", "begin", "--project", "demo",
                                  "--task", task, "--goal", "Check") for task in tasks]
            results = [(process.communicate(timeout=120)[0].decode("utf-8"), process.returncode)
                       for process in writers]
        finally:
            stop.set()
            reader.join()
        for out, code in results:
            if code:
                self.assertIn("Vault busy", out)
        self.assertEqual(sorted(p.name for p in self.root.glob(".brain-transaction*")), [])
        self.assertEqual([out for out in reads if "Errno" in out or "WinError" in out], [])
        saved = {p.stem for p in (self.root / "state/projects/demo/tasks").glob("*.json")}
        self.assertEqual(saved, {task for task, (_, code) in zip(tasks, results) if code == 0})
        code, out = run(self.root, "validate")
        self.assertEqual(code, 0, out)
