"""Stop hook: 每轮 Agent 停止响应时提醒主 Agent 委派 decision-log-updater。"""

import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path


def main() -> int:
    raw = sys.stdin.read().strip()
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        data = {}

    # 已经在本次提醒触发的延续轮次中，直接放行，避免死循环
    if data.get("stop_hook_active"):
        return 0

    project_dir = Path(
        data.get("cwd")
        or os.environ.get("CODEBUDDY_PROJECT_DIR")
        or os.environ.get("CLAUDE_PROJECT_DIR")
        or Path(__file__).resolve().parents[2]
    )
    now = datetime.now()
    doc = (
        project_dir
        / "和Trae的协作方式"
        / "每日决策点"
        / f"{now.year}年{now.month}月{now.day}日对话记录和决策点.md"
    )

    last_round = None
    if doc.exists():
        matches = re.findall(r"^## 第\s*(\d+)\s*轮", doc.read_text(encoding="utf-8"), re.MULTILINE)
        if matches:
            last_round = int(matches[-1])

    next_round = last_round + 1 if last_round is not None else 1
    msg = (
        "[决策点自动提醒] 本轮结束前请点名委派 decision-log-updater 子代理，"
        f"向 {doc} 追加第 {next_round} 轮决策记录；若文件不存在请先创建。"
        "交接用户原话、AI 动作、决策点、验证结果证据与后续待办，"
        "由子代理读取文末确认轮次与决策编号。完成后再向用户给出最终答复。"
    )
    sys.stderr.write(msg + "\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
