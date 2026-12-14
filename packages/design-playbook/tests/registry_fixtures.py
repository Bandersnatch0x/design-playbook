"""把存档 run 复制为当前注册表的测试回放，不改写存档证据。"""
from __future__ import annotations

import re
import shutil
from pathlib import Path


ACT01_BLOCKED_ROW = (
    "| ACT-01@3 | blocked | 当前注册表测试回放：存档未采集控件命中与禁用状态证据 "
    "| - | - | - | - | - |"
)
STATE09_VERSION = 2
ACT01_VERSION = 3
_STATE09_ROW_RE = re.compile(r"^\| STATE-09@(\d+) \|")
_ACT01_ROW_RE = re.compile(r"^\| ACT-01@(\d+) \|")


def current_craft_text(text: str) -> str:
    """只补具名新增规则的缺证行，并把具名版本 pin 同步到当前注册表。"""
    lines = [
        _STATE09_ROW_RE.sub(f"| STATE-09@{STATE09_VERSION} |", line)
        for line in text.splitlines()
    ]
    lines = [
        _ACT01_ROW_RE.sub(f"| ACT-01@{ACT01_VERSION} |", line)
        for line in lines
    ]
    text = "\n".join(lines).rstrip() + "\n"
    if not any(line.startswith("| ACT-01@") for line in lines):
        text += ACT01_BLOCKED_ROW + "\n"
    return text


def copy_current_run(source: Path, destination: Path) -> Path:
    """先复制，再仅更新临时回放的规则台账。"""
    shutil.copytree(source, destination)
    craft = destination / "craft-guard.md"
    if craft.is_file():
        craft.write_text(
            current_craft_text(craft.read_text(encoding="utf-8")), encoding="utf-8",
        )
    return destination
