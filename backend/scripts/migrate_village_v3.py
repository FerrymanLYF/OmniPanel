"""V3 新手村迁移脚本：先备份旧世界库，再重建为 V3 新世界。

用法（在 backend 目录下执行）：
    python scripts/migrate_village_v3.py
    python scripts/migrate_village_v3.py --db data/world.db --out-dir data/backups
    python scripts/migrate_village_v3.py --dry-run

安全约束：
- 只允许操作 backend 数据目录或系统临时目录下的 .db 文件；
- 旧库存在时先用 sqlite3 在线备份 API 生成 world-YYYYmmdd-HHMMSS.db，不覆盖历史备份；
- 备份成功后删除旧库（含 -wal/-shm）并重建 V3 种子：陈平 + 苏晚/赵屠/石伯/赵大/赵二 + 空背包；
- 不触碰面板 JSON 数据。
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
from app.modules.xiuxian.services.event_service import EventService  # noqa: E402
from app.modules.xiuxian.services.inventory_service import InventoryService  # noqa: E402
from app.modules.xiuxian.services.npc_service import NpcService  # noqa: E402
from app.modules.xiuxian.services.story_service import StoryService  # noqa: E402
from scripts.backup_world import backup  # noqa: E402


def _allowed_roots() -> list[Path]:
    roots = [BACKEND_ROOT.resolve(), Path(tempfile.gettempdir()).resolve()]
    try:
        roots.append(load_settings().data_dir.resolve())
    except Exception:  # noqa: BLE001 - 配置损坏时退回默认允许目录
        pass
    return roots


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


def _remove_db_files(db_path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            candidate.unlink()


def migrate(db_path: Path, out_dir: Path, dry_run: bool = False) -> Path | None:
    """备份旧库后重建 V3 世界；返回备份文件路径（旧库不存在时返回 None）。"""
    backup_path: Path | None = None
    if db_path.exists():
        if not dry_run:
            backup_path = backup(db_path, out_dir, keep=10)
            _remove_db_files(db_path)
        else:
            print(f"[dry-run] 将备份并重建：{db_path}")
            return None

    if dry_run:
        print(f"[dry-run] 将初始化 V3 世界：{db_path}")
        return None

    repository = SqliteXiuxianRepository(db_path)
    npc_service = NpcService(repository)
    npc_service.ensure_seed()
    npc_service.sync_stats()
    events = EventService(repository)
    inventory = InventoryService(repository, events)
    inventory.sync_content()
    inventory.ensure_seed()
    story = StoryService(repository, events)
    story.sync_content()

    player = repository.get_player("player_default")
    npcs = repository.list_npcs()
    print(f"V3 世界已初始化：{db_path}")
    if player is not None:
        print(
            f"  默认玩家：{player.id}（{player.name}）"
            f" 气血 {player.hp}/{player.max_hp} 灵石 {player.spirit_stones}"
        )
    for npc in npcs:
        print(f"  NPC：{npc.id}（{npc.name}·{npc.role}）坐标 ({npc.x}, {npc.y})")
    print(f"NPC 合计 {len(npcs)} 位；剧情状态已写入 story_players/story_npcs。")
    if backup_path is not None:
        print(f"旧库备份：{backup_path}")
    return backup_path


def main() -> int:
    settings = load_settings()
    parser = argparse.ArgumentParser(description="迁移新手村世界到 V3")
    parser.add_argument(
        "--db",
        type=Path,
        default=settings.world_db_path,
        help=f"世界库路径（默认 {settings.world_db_path}）",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=BACKEND_ROOT / "data" / "backups",
        help="备份输出目录（默认 data/backups）",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="只打印将执行的动作，不改动任何文件"
    )
    args = parser.parse_args()
    db_path = _validate_db_path(args.db)
    out_dir = args.out_dir if args.out_dir.is_absolute() else BACKEND_ROOT / args.out_dir
    migrate(db_path, out_dir, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
