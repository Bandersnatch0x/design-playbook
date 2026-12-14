"""把存档 run 复制为当前注册表的测试回放，不改写存档证据。"""
from __future__ import annotations

import shutil
from pathlib import Path


ACT01_BLOCKED_ROW = (
    "| ACT-01@1 | blocked | 当前注册表测试回放：存档未采集控件命中与禁用状态证据 "
    "| - | - | - | - | - |"
)


def current_craft_text(text: str) -> str:
    """只补具名新增规则的缺证行；不把未取证的存档改为通过。"""
    if any(line.startswith("| ACT-01@") for line in text.splitlines()):
        return text
    return text.rstrip() + "\n" + ACT01_BLOCKED_ROW + "\n"


def copy_current_run(source: Path, destination: Path) -> Path:
    """先复制，再仅更新临时回放的规则台账。"""
    shutil.copytree(source, destination)
    craft = destination / "craft-guard.md"
    if craft.is_file():
        craft.write_text(
            current_craft_text(craft.read_text(encoding="utf-8")), encoding="utf-8",
        )
    return destination
