"""修仙领域仓储：SQLite 作为世界状态唯一权威源。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Protocol

from app.modules.xiuxian.models.xiuxian import (
    Dialogue,
    Npc,
    Player,
    Relation,
    WorldEvent,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS players (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    x INTEGER NOT NULL DEFAULT 0,
    y INTEGER NOT NULL DEFAULT 0,
    realm TEXT NOT NULL DEFAULT '炼气一层',
    stats TEXT NOT NULL DEFAULT '{}',
    conditions TEXT NOT NULL DEFAULT '[]',
    task_progress INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS npcs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT '',
    x INTEGER NOT NULL DEFAULT 0,
    y INTEGER NOT NULL DEFAULT 0,
    current_goal TEXT NOT NULL DEFAULT '',
    personality TEXT NOT NULL DEFAULT '',
    last_dialogue TEXT NOT NULL DEFAULT '{}',
    anchor_type TEXT NOT NULL DEFAULT 'free',
    last_materialized_at TEXT,
    parents TEXT,
    sect TEXT
);
CREATE TABLE IF NOT EXISTS relations (
    player_id TEXT NOT NULL,
    npc_id TEXT NOT NULL,
    value INTEGER NOT NULL DEFAULT 50,
    tags TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (player_id, npc_id)
);
CREATE TABLE IF NOT EXISTS dialogues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_id TEXT NOT NULL,
    npc_id TEXT NOT NULL,
    player_msg TEXT NOT NULL,
    npc_reply TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS world_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class XiuxianRepository(Protocol):
    """修仙领域仓储协议：后续替换 PostgreSQL 时只需实现该协议。"""

    def ensure_schema(self) -> None: ...
    def get_player(self, player_id: str) -> Player | None: ...
    def save_player(self, player: Player) -> None: ...
    def get_npc(self, npc_id: str) -> Npc | None: ...
    def list_npcs(self) -> list[Npc]: ...
    def save_npc(self, npc: Npc) -> None: ...
    def get_relation(self, player_id: str, npc_id: str) -> Relation: ...
    def save_relation(self, relation: Relation) -> None: ...
    def add_dialogue(self, dialogue: Dialogue) -> Dialogue: ...
    def list_dialogues(
        self, player_id: str, npc_id: str, limit: int = 5
    ) -> list[Dialogue]: ...
    def add_event(self, event: WorldEvent) -> WorldEvent: ...
    def list_events(self, since: int = 0) -> list[WorldEvent]: ...


class SqliteXiuxianRepository:
    """基于标准库 sqlite3 的单文件实现，MVP 阶段每次操作使用短连接。"""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def ensure_schema(self) -> None:
        with self._connect() as connection:
            connection.executescript(SCHEMA)

    def get_player(self, player_id: str) -> Player | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM players WHERE id = ?", (player_id,)
            ).fetchone()
        return self._row_to_player(row) if row else None

    def save_player(self, player: Player) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO players (id, name, x, y, realm, stats, conditions, task_progress)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    x = excluded.x,
                    y = excluded.y,
                    realm = excluded.realm,
                    stats = excluded.stats,
                    conditions = excluded.conditions,
                    task_progress = excluded.task_progress
                """,
                (
                    player.id,
                    player.name,
                    player.x,
                    player.y,
                    player.realm,
                    json.dumps(player.stats, ensure_ascii=False),
                    json.dumps(player.conditions, ensure_ascii=False),
                    player.task_progress,
                ),
            )

    def get_npc(self, npc_id: str) -> Npc | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM npcs WHERE id = ?", (npc_id,)
            ).fetchone()
        return self._row_to_npc(row) if row else None

    def list_npcs(self) -> list[Npc]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM npcs ORDER BY id").fetchall()
        return [self._row_to_npc(row) for row in rows]

    def save_npc(self, npc: Npc) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO npcs (
                    id, name, role, x, y, current_goal, personality, last_dialogue,
                    anchor_type, last_materialized_at, parents, sect
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    role = excluded.role,
                    x = excluded.x,
                    y = excluded.y,
                    current_goal = excluded.current_goal,
                    personality = excluded.personality,
                    last_dialogue = excluded.last_dialogue,
                    anchor_type = excluded.anchor_type,
                    last_materialized_at = excluded.last_materialized_at,
                    parents = excluded.parents,
                    sect = excluded.sect
                """,
                (
                    npc.id,
                    npc.name,
                    npc.role,
                    npc.x,
                    npc.y,
                    npc.current_goal,
                    npc.personality,
                    json.dumps(npc.last_dialogue, ensure_ascii=False),
                    npc.anchor_type,
                    npc.last_materialized_at,
                    npc.parents,
                    npc.sect,
                ),
            )

    def get_relation(self, player_id: str, npc_id: str) -> Relation:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM relations WHERE player_id = ? AND npc_id = ?",
                (player_id, npc_id),
            ).fetchone()
        if row is None:
            return Relation(player_id=player_id, npc_id=npc_id)
        return Relation(
            player_id=row["player_id"],
            npc_id=row["npc_id"],
            value=row["value"],
            tags=json.loads(row["tags"]),
        )

    def save_relation(self, relation: Relation) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO relations (player_id, npc_id, value, tags)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(player_id, npc_id) DO UPDATE SET
                    value = excluded.value,
                    tags = excluded.tags
                """,
                (
                    relation.player_id,
                    relation.npc_id,
                    relation.value,
                    json.dumps(relation.tags, ensure_ascii=False),
                ),
            )

    def add_dialogue(self, dialogue: Dialogue) -> Dialogue:
        created_at = dialogue.created_at or _now()
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO dialogues (player_id, npc_id, player_msg, npc_reply, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    dialogue.player_id,
                    dialogue.npc_id,
                    dialogue.player_msg,
                    dialogue.npc_reply,
                    created_at,
                ),
            )
            dialogue_id = cursor.lastrowid
        return dialogue.model_copy(
            update={"id": dialogue_id, "created_at": created_at}
        )

    def list_dialogues(
        self, player_id: str, npc_id: str, limit: int = 5
    ) -> list[Dialogue]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM dialogues
                WHERE player_id = ? AND npc_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (player_id, npc_id, limit),
            ).fetchall()
        return [
            Dialogue(
                id=row["id"],
                player_id=row["player_id"],
                npc_id=row["npc_id"],
                player_msg=row["player_msg"],
                npc_reply=row["npc_reply"],
                created_at=row["created_at"],
            )
            for row in reversed(rows)
        ]

    def add_event(self, event: WorldEvent) -> WorldEvent:
        created_at = event.created_at or _now()
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT INTO world_events (type, payload, created_at) VALUES (?, ?, ?)",
                (
                    event.type,
                    json.dumps(event.payload, ensure_ascii=False),
                    created_at,
                ),
            )
            event_id = cursor.lastrowid
        return event.model_copy(update={"id": event_id, "created_at": created_at})

    def list_events(self, since: int = 0) -> list[WorldEvent]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM world_events WHERE id > ? ORDER BY id", (since,)
            ).fetchall()
        return [
            WorldEvent(
                id=row["id"],
                type=row["type"],
                payload=json.loads(row["payload"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    @staticmethod
    def _row_to_player(row: sqlite3.Row) -> Player:
        return Player(
            id=row["id"],
            name=row["name"],
            x=row["x"],
            y=row["y"],
            realm=row["realm"],
            stats=json.loads(row["stats"]),
            conditions=json.loads(row["conditions"]),
            task_progress=row["task_progress"],
        )

    @staticmethod
    def _row_to_npc(row: sqlite3.Row) -> Npc:
        return Npc(
            id=row["id"],
            name=row["name"],
            role=row["role"],
            x=row["x"],
            y=row["y"],
            current_goal=row["current_goal"],
            personality=row["personality"],
            last_dialogue=json.loads(row["last_dialogue"]),
            anchor_type=row["anchor_type"],
            last_materialized_at=row["last_materialized_at"],
            parents=row["parents"],
            sect=row["sect"],
        )
