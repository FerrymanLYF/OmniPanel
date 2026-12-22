"""世界库恢复：把备份快照写回目标库，并做完整性与行数核对。

用法（在 backend 目录下执行）：
    python scripts/restore_world.py data/backups/world-20261222-101500.db --force

安全约定：
- 目标库已存在时必须显式 --force，避免误覆盖线上世界；
- 恢复前检查备份文件完整性；恢复后清理目标库残留的 -wal / -shm；
- 恢复过程先写临时库再替换，失败不会留下半截世界库。
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = BACKEND_ROOT / "data" / "world.db"


def _resolve(path_value: str | Path) -> Path:
    path = Path(path_value)
    return path if path.is_absolute() else BACKEND_ROOT / path


def _counts(connection: sqlite3.Connection) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in ("players", "npcs", "relations", "world_events", "inventory"):
        try:
            counts[table] = int(
                connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            )
        except sqlite3.Error:
            counts[table] = 0
    return counts


def restore(backup_path: Path, db_path: Path = DEFAULT_DB, force: bool = False) -> dict[str, int]:
    """把备份恢复到 db_path；返回恢复后的行数统计。"""
    if not backup_path.exists():
        raise FileNotFoundError(f"备份文件不存在：{backup_path}")
    if db_path.exists() and not force:
        raise FileExistsError(
            f"目标世界库已存在：{db_path}（确认覆盖请加 --force）"
        )

    db_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = db_path.with_suffix(".restore-tmp")

    source = sqlite3.connect(backup_path)
    try:
        check = source.execute("PRAGMA integrity_check").fetchone()[0]
        if check != "ok":
            raise RuntimeError(f"备份文件完整性校验失败：{check}")
        destination = sqlite3.connect(temp_path)
        try:
            source.backup(destination)
            counts = _counts(destination)
        finally:
            destination.close()
    finally:
        source.close()

    # 先移除目标与残留 WAL，再用临时库原子替换
    for stale in (db_path, db_path.with_name(db_path.name + "-wal"), db_path.with_name(db_path.name + "-shm")):
        if stale.exists():
            stale.unlink()
    temp_path.replace(db_path)
    # 临时库在 WAL 模式下会留下同名 sidecar，替换后一并清理，避免脏文件堆积
    for suffix in ("-wal", "-shm", "-journal"):
        leftover = temp_path.with_name(temp_path.name + suffix)
        if leftover.exists():
            leftover.unlink()

    print(f"恢复完成：{db_path}")
    print("行数：" + "，".join(f"{name}={value}" for name, value in counts.items()))
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description="恢复 SQLite 世界库")
    parser.add_argument("backup", help="备份文件路径")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="目标世界库路径（默认 data/world.db）")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的目标库")
    args = parser.parse_args()

    try:
        restore(_resolve(args.backup), _resolve(args.db), args.force)
    except (FileNotFoundError, FileExistsError, RuntimeError, sqlite3.Error) as error:
        print(f"恢复失败：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
