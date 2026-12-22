"""M6-03 备份与恢复：脚本可执行、快照一致、恢复后世界回到备份时刻。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from app.modules.xiuxian.repositories.xiuxian_repository import SqliteXiuxianRepository
from app.modules.xiuxian.services.move_service import MoveService
from app.modules.xiuxian.services.npc_service import NpcService

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _run(script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(BACKEND_ROOT / "scripts" / script), *args],
        cwd=BACKEND_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _seed(db_path: Path) -> SqliteXiuxianRepository:
    repository = SqliteXiuxianRepository(db_path)
    NpcService(repository).ensure_seed()
    return repository


def test_backup_then_restore_rolls_world_back(tmp_path: Path) -> None:
    db_path = tmp_path / "world.db"
    out_dir = tmp_path / "backups"
    _seed(db_path)

    backup = _run("backup_world.py", "--db", str(db_path), "--out-dir", str(out_dir))
    assert backup.returncode == 0, backup.stderr
    assert "备份完成" in backup.stdout
    files = list(out_dir.glob("world-*.db"))
    assert len(files) == 1

    # 备份后世界继续演进：玩家移动产生事件
    repository = SqliteXiuxianRepository(db_path)
    assert MoveService(repository).move("player_default", 1, 0)[0] is True
    assert repository.get_player("player_default").x == 2
    assert repository.list_events()

    restore = _run(
        "restore_world.py", str(files[0]), "--db", str(db_path), "--force"
    )
    assert restore.returncode == 0, restore.stderr
    assert "恢复完成" in restore.stdout

    restored = SqliteXiuxianRepository(db_path)
    player = restored.get_player("player_default")
    assert player is not None and (player.x, player.y) == (1, 1)
    assert restored.list_events() == []
    assert len(restored.list_npcs()) == 3


def test_restore_requires_force(tmp_path: Path) -> None:
    db_path = tmp_path / "world.db"
    out_dir = tmp_path / "backups"
    _seed(db_path)
    backup = _run("backup_world.py", "--db", str(db_path), "--out-dir", str(out_dir))
    assert backup.returncode == 0, backup.stderr
    snapshot = next(out_dir.glob("world-*.db"))

    blocked = _run("restore_world.py", str(snapshot), "--db", str(db_path))
    assert blocked.returncode == 1
    assert "--force" in blocked.stderr


def test_backup_missing_db_fails_cleanly(tmp_path: Path) -> None:
    missing = tmp_path / "no-such.db"
    result = _run("backup_world.py", "--db", str(missing), "--out-dir", str(tmp_path))
    assert result.returncode == 1
    assert "世界库不存在" in result.stderr
