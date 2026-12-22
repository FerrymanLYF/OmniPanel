"""世界库备份：使用 sqlite3 在线备份 API 生成一致性快照（WAL 模式下同样安全）。

用法（在 backend 目录下执行）：
    python scripts/backup_world.py
    python scripts/backup_world.py --db data/world.db --out-dir data/backups --keep 10

输出：world-YYYYmmdd-HHMMSS.db，并打印备份文件、大小与表行数，便于留档核对。
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = BACKEND_ROOT / "data" / "world.db"
DEFAULT_OUT_DIR = BACKEND_ROOT / "data" / "backups"
DEFAULT_KEEP = 10


def _resolve(path_value: str | Path) -> Path:
    path = Path(path_value)
    return path if path.is_absolute() else BACKEND_ROOT / path


def table_counts(connection: sqlite3.Connection) -> dict[str, int]:
    """统计核心表行数，用于备份/恢复后的一致性核对。"""
    counts: dict[str, int] = {}
    for table in ("players", "npcs", "relations", "world_events", "inventory"):
        try:
            counts[table] = int(
                connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            )
        except sqlite3.Error:
            counts[table] = 0
    return counts


def backup(
    db_path: Path = DEFAULT_DB,
    out_dir: Path = DEFAULT_OUT_DIR,
    keep: int = DEFAULT_KEEP,
) -> Path:
    """把 db_path 备份到 out_dir，返回备份文件路径；源库不存在时抛 FileNotFoundError。"""
    if not db_path.exists():
        raise FileNotFoundError(f"世界库不存在：{db_path}")
    out_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = out_dir / f"world-{stamp}.db"

    source = sqlite3.connect(db_path)
    try:
        destination = sqlite3.connect(target)
        try:
            source.backup(destination)
            check = destination.execute("PRAGMA integrity_check").fetchone()[0]
            if check != "ok":
                raise RuntimeError(f"备份完整性校验失败：{check}")
            counts = table_counts(destination)
        finally:
            destination.close()
    finally:
        source.close()

    print(f"备份完成：{target}")
    print(f"大小：{target.stat().st_size} 字节")
    print("行数：" + "，".join(f"{name}={value}" for name, value in counts.items()))

    _prune(out_dir, keep)
    return target


def _prune(out_dir: Path, keep: int) -> None:
    if keep <= 0:
        return
    backups = sorted(out_dir.glob("world-*.db"), reverse=True)
    for stale in backups[keep:]:
        stale.unlink()
        print(f"清理旧备份：{stale.name}")


def main() -> int:
    parser = argparse.ArgumentParser(description="备份 SQLite 世界库")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="世界库路径（默认 data/world.db）")
    parser.add_argument(
        "--out-dir", default=str(DEFAULT_OUT_DIR), help="备份目录（默认 data/backups）"
    )
    parser.add_argument("--keep", type=int, default=DEFAULT_KEEP, help="保留最近几份备份")
    args = parser.parse_args()

    try:
        backup(_resolve(args.db), _resolve(args.out_dir), args.keep)
    except (FileNotFoundError, RuntimeError, sqlite3.Error) as error:
        print(f"备份失败：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
