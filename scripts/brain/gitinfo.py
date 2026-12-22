"""Optional checkout metadata in v0.2-compatible tags."""
import re
import subprocess
from pathlib import Path

from .checks import SECRET_PATTERNS


def snapshot(root):
    def git(*args):
        return subprocess.run(
            ["git", "--no-optional-locks", *args], check=True, capture_output=True,
            timeout=2, stdin=subprocess.DEVNULL
        ).stdout.rstrip(b"\n")

    try:
        top = Path(git("rev-parse", "--show-toplevel").decode()).resolve()
        if Path.cwd().resolve().is_relative_to(root) or top.is_relative_to(root):
            return []
        sha = git("rev-parse", "--verify", "HEAD").decode("ascii")
        if not re.fullmatch("[0-9a-f]{40}([0-9a-f]{24})?", sha):
            return []
        branch = git("branch", "--show-current").decode()
        if any(pattern.search(branch) for _, pattern in SECRET_PATTERNS):
            return []
        paths = ["--", ":/"]
        if root.is_relative_to(top):
            paths.append(":(top,exclude,literal)" + root.relative_to(top).as_posix())
        dirty = bool(git("status", "--porcelain", "--untracked-files=normal", *paths))
        return ["git-commit=" + sha, "git-branch=" + branch,
                "git-dirty=" + str(dirty).lower()]
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return []


def display(tags):
    fields = dict(tag.split("=", 1) for tag in tags if tag.startswith("git-") and "=" in tag)
    sha = fields.get("git-commit", "")
    branch = fields.get("git-branch", "")
    dirty = fields.get("git-dirty")
    if (not re.fullmatch("[0-9a-f]{40}([0-9a-f]{24})?", sha)
            or dirty not in ("true", "false") or not branch.isprintable()):
        return ""
    return f"\nGit: {sha[:12]} ({branch or 'detached HEAD'}, dirty={dirty})"
