#!/usr/bin/env python3
"""Build the FST installation and upgrade ZIP in ../_pack/."""

import re
import subprocess
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
PATHS = (".claude/CLAUDE.md", ".claude/settings.json", ".claude/agents", ".claude/commands",
         ".workflow/VERSION", ".workflow/README.md", ".workflow/.gitignore",
         ".workflow/config", ".workflow/scripts", ".workflow/modules/README.md",
         ".workflow/modules/_template", "INTEGRATION_GUIDE.md",
         "docs/fst-test-workflow-v1.0.0.pdf")


def git(*args):
    return subprocess.check_output(["git"] + list(args), cwd=str(ROOT))


def main():
    commit = git("rev-parse", "HEAD").decode().strip()
    if git("status", "--porcelain", "--untracked-files=all", "--", *PATHS):
        raise SystemExit("工作流文件有未提交的修改，请核对后再打包。")
    version = git("show", commit + ":.workflow/VERSION").decode().strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit(".workflow/VERSION 应为 主版本.次版本.修订号")
    folder = ROOT.parent / "_pack"
    folder.mkdir(exist_ok=True)
    target = folder / "fst_test_workflow_v{}_{}.zip".format(version, date.today().strftime("%Y%m%d"))
    # Export the tree without Git's commit-ID comment. Pin mtimes for repeat builds.
    timestamp = git("show", "-s", "--format=%cI", commit).decode().strip()
    data = git("archive", "--format=zip", "--prefix=fst_test_workflow/",
               "--mtime=" + timestamp, commit + "^{tree}", "--", *PATHS)
    if target.exists():
        if target.read_bytes() != data:
            raise SystemExit("同名包已存在且内容不同，未覆盖。请核对版本号。")
    else:
        with target.open("xb") as handle:
            handle.write(data)
    print("{}  {}".format(commit[:7], target))


if __name__ == "__main__":
    main()
