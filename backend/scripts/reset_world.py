"""新手村世界重置脚本：一条命令干净初始化默认玩家与 3 位 NPC。

用法（在 backend 目录下执行）：
    python scripts/reset_world.py                # 库不存在时初始化，存在时提示并退出
    python scripts/reset_world.py --force        # 删除并重建世界库
    python scripts/reset_world.py --db /tmp/test_world.db --force

安全约束：只允许操作 backend 数据目录或系统临时目录下的 .db 文件，
拒绝指向仓库其他位置或非 .db 后缀的路径；不触碰面板 JSON 数据。
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import load_settings  # noqa: E402
from app.modules.xiuxian.repositories.xiuxian_repository import (  # noqa: E402
    SqliteXiuxianRepository,
)
from app.modules.xiuxian.services.npc_service import NpcService  # noqa: E402


def _allowed_roots() -> list[Path]:
    return [BACKEND_ROOT.resolve(), Path(tempfile.gettempdir()).resolve()]


def _validate_db_path(db_path: Path) -> Path:
    resolved = db_path.expanduser().resolve()
    if resolved.suffix != ".db":
        raise SystemExit(f"拒绝执行：目标必须是 .db 文件，收到 {resolved}")
    if not any(
        resolved == root or root in resolved.parents for root in _allowed_roots()
    ):
        raise SystemExit(
            f"拒绝执行：仅允许 backend 数据目录或系统临时目录，收到 {resolved}"
        )
    return resolved


def main() -> int:
    settings = load_settings()
    parser = argparse.ArgumentParser(description="重置新手村世界状态")
    parser.add_argument(
        "--db",
        type=Path,
        default=settings.world_db_path,
        help=f"世界库路径（默认 {settings.world_db_path}）",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="删除已有世界库后重建（默认在库已存在时提示退出）",
    )
    args = parser.parse_args()

    db_path = _validate_db_path(args.db)

    if db_path.exists():
        if not args.force:
            print(f"世界库已存在，未做任何改动：{db_path}")
            print("如需重建，请加 --force 参数。")
            return 1
        db_path.unlink()
        print(f"已删除旧世界库：{db_path}")

    repository = SqliteXiuxianRepository(db_path)
    service = NpcService(repository)
    service.ensure_seed()

    player = repository.get_player("player_default")
    npcs = repository.list_npcs()

    print(f"世界库已初始化：{db_path}")
    if player is not None:
        print(f"  默认玩家：{player.id}（{player.name}）坐标 ({player.x}, {player.y})")
    for npc in npcs:
        print(f"  NPC：{npc.id}（{npc.name}·{npc.role}）坐标 ({npc.x}, {npc.y})")
    print(f"NPC 合计 {len(npcs)} 位；面板 JSON 数据未受影响。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
