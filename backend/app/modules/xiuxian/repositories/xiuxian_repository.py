"""修仙领域仓储：SQLite 作为世界状态唯一权威源。

演进约定：
- 新表统一追加到 SCHEMA（CREATE TABLE IF NOT EXISTS 幂等建表）；
- 已有表新增列走 MIGRATIONS，用 PRAGMA table_info 判存在后 ALTER TABLE，启动时幂等执行；
- 写多表必须使用 transaction()（BEGIN IMMEDIATE），异常自动回滚；
- 单条写操作走 _cursor()，处于事务上下文时自动并入外层事务，不单独提交。
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterator, Protocol

from app.modules.xiuxian.models.xiuxian import (
    Combat,
    Dialogue,
    InventoryEntry,
    NpcWorry,
    Item,
    Npc,
    Player,
    PlayerQuest,
    Quest,
    Relation,
    ShopStock,
    WorldEvent,
)
from app.modules.xiuxian.services.event_registry import ensure_registered

# 写事务遇到锁冲突时的重试次数与退避基准（配合 busy_timeout，防止瞬时 BUSY 变成 500）
LOCK_RETRIES = 3
LOCK_BACKOFF_SECONDS = 0.05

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
    realm TEXT NOT NULL DEFAULT '炼气一层',
    profile TEXT NOT NULL DEFAULT '{}',
    last_dialogue TEXT NOT NULL DEFAULT '{}',
    anchor_type TEXT NOT NULL DEFAULT 'free',
    last_materialized_at TEXT,
    parents TEXT,
    sect TEXT
);
CREATE TABLE IF NOT EXISTS npc_worries (
    npc_id TEXT PRIMARY KEY,
    worry_key TEXT NOT NULL,
    title TEXT NOT NULL,
    hint TEXT NOT NULL DEFAULT '',
    stress TEXT NOT NULL DEFAULT '',
    stage TEXT NOT NULL DEFAULT 'active',
    urgency INTEGER NOT NULL DEFAULT 50,
    cause_event TEXT NOT NULL DEFAULT '',
    ticks_pending INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT ''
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
CREATE TABLE IF NOT EXISTS world_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS npc_observations (
    player_id TEXT NOT NULL,
    npc_id TEXT NOT NULL,
    observed_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (player_id, npc_id)
);
CREATE TABLE IF NOT EXISTS story_players (
    player_id TEXT PRIMARY KEY,
    scenario_version TEXT NOT NULL DEFAULT 'v3',
    location TEXT NOT NULL DEFAULT 'home',
    opening_seen INTEGER NOT NULL DEFAULT 0,
    soul_sync INTEGER NOT NULL DEFAULT 35,
    soul_hostility INTEGER NOT NULL DEFAULT 0,
    deviation INTEGER NOT NULL DEFAULT 0,
    known_facts TEXT NOT NULL DEFAULT '[]',
    flags TEXT NOT NULL DEFAULT '{}',
    ending TEXT,
    last_action_tick INTEGER NOT NULL DEFAULT 0,
    last_seen_event_id INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS story_npcs (
    npc_id TEXT PRIMARY KEY,
    data TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS player_ego (
    player_id TEXT PRIMARY KEY,
    ego_name TEXT NOT NULL DEFAULT '',
    past_life TEXT NOT NULL DEFAULT '',
    personality TEXT NOT NULL DEFAULT '',
    golden_finger TEXT NOT NULL DEFAULT '',
    entry_mode TEXT NOT NULL DEFAULT 'soul_possess',
    extra TEXT NOT NULL DEFAULT '',
    skipped INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS npc_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    npc_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 1,
    slot TEXT NOT NULL DEFAULT 'carry',
    concealed INTEGER NOT NULL DEFAULT 1,
    giver_player_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS npc_item_knowledge (
    player_id TEXT NOT NULL,
    npc_id TEXT NOT NULL,
    item_key TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (player_id, npc_id, item_key)
);
CREATE TABLE IF NOT EXISTS idempotency_keys (
    key TEXT PRIMARY KEY,
    scope TEXT NOT NULL,
    player_id TEXT NOT NULL,
    response TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'misc',
    description TEXT NOT NULL DEFAULT '',
    stackable INTEGER NOT NULL DEFAULT 1,
    effect TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS inventory (
    player_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (player_id, item_id)
);
CREATE TABLE IF NOT EXISTS shop_stock (
    npc_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    price INTEGER NOT NULL DEFAULT 0,
    stock INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (npc_id, item_id)
);
CREATE TABLE IF NOT EXISTS quests (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    giver_npc_id TEXT NOT NULL DEFAULT '',
    objective TEXT NOT NULL DEFAULT '{}',
    rewards TEXT NOT NULL DEFAULT '{}',
    prerequisite_quest_id TEXT,
    time_limit_ticks INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS player_quests (
    player_id TEXT NOT NULL,
    quest_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'available',
    progress INTEGER NOT NULL DEFAULT 0,
    target INTEGER NOT NULL DEFAULT 1,
    accepted_tick INTEGER NOT NULL DEFAULT 0,
    deadline_tick INTEGER NOT NULL DEFAULT 0,
    accepted_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (player_id, quest_id)
);
CREATE TABLE IF NOT EXISTS player_daily (
    player_id TEXT NOT NULL,
    day TEXT NOT NULL,
    cultivation INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (player_id, day)
);
CREATE TABLE IF NOT EXISTS golden_fingers (
    player_id TEXT NOT NULL,
    name TEXT NOT NULL,
    acquired_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (player_id, name)
);
CREATE TABLE IF NOT EXISTS breakthrough_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_id TEXT NOT NULL,
    from_realm TEXT NOT NULL,
    to_realm TEXT NOT NULL,
    success INTEGER NOT NULL DEFAULT 0,
    chance INTEGER NOT NULL DEFAULT 0,
    roll INTEGER NOT NULL DEFAULT 0,
    seed INTEGER NOT NULL DEFAULT 0,
    penalty INTEGER NOT NULL DEFAULT 0,
    golden_finger TEXT,
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS combats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_id TEXT NOT NULL,
    npc_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    player_hp INTEGER NOT NULL DEFAULT 0,
    npc_hp INTEGER NOT NULL DEFAULT 0,
    round INTEGER NOT NULL DEFAULT 1,
    log TEXT NOT NULL DEFAULT '[]',
    seed INTEGER NOT NULL DEFAULT 0,
    modifiers TEXT NOT NULL DEFAULT '{}',
    witness TEXT NOT NULL DEFAULT '{}',
    context TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS possessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_id TEXT NOT NULL,
    npc_id TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'takeover',
    lock_until_tick INTEGER NOT NULL DEFAULT 0,
    suspicion_roll INTEGER NOT NULL DEFAULT 0,
    suspicion_threshold INTEGER NOT NULL DEFAULT 0,
    seed INTEGER NOT NULL DEFAULT 0,
    ended_tick INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
"""

# 已有表新增列：(表, 列, 列定义)。仅在列不存在时 ALTER TABLE，可重复执行。
MIGRATIONS: tuple[tuple[str, str, str], ...] = (
    ("players", "hp", "INTEGER NOT NULL DEFAULT 100"),
    ("players", "max_hp", "INTEGER NOT NULL DEFAULT 100"),
    ("players", "spirit_stones", "INTEGER NOT NULL DEFAULT 100"),
    ("players", "cultivation", "INTEGER NOT NULL DEFAULT 0"),
    # 人物权威设定与境界（内容配置提供，供 prompt 与观察接口引用）
    # 挂念演化：张力（紧迫度）与来源事件
    ("npc_worries", "urgency", "INTEGER NOT NULL DEFAULT 50"),
    ("npc_worries", "cause_event", "TEXT NOT NULL DEFAULT ''"),
    ("npcs", "realm", "TEXT NOT NULL DEFAULT '炼气一层'"),
    ("npcs", "profile", "TEXT NOT NULL DEFAULT '{}'"),
    ("npcs", "hp", "INTEGER NOT NULL DEFAULT 100"),
    ("npcs", "max_hp", "INTEGER NOT NULL DEFAULT 100"),
    ("npcs", "attack", "INTEGER NOT NULL DEFAULT 10"),
    ("npcs", "defense", "INTEGER NOT NULL DEFAULT 3"),
    ("npcs", "status", "TEXT NOT NULL DEFAULT 'alive'"),
    ("npcs", "died_tick", "INTEGER NOT NULL DEFAULT 0"),
    ("npcs", "killer_type", "TEXT NOT NULL DEFAULT ''"),
    ("npcs", "killer_id", "TEXT"),
    # M5-04 事件可见性：公共事件所有玩家可见，私有事件仅归属玩家可见
    ("world_events", "scope", "TEXT NOT NULL DEFAULT 'public'"),
    ("world_events", "owner_player_id", "TEXT"),
    # V3 战斗修正与见证上下文：保留 seed 可复算，同时把修正源随战报持久化
    ("combats", "modifiers", "TEXT NOT NULL DEFAULT '{}'"),
    ("combats", "witness", "TEXT NOT NULL DEFAULT '{}'"),
    ("combats", "context", "TEXT NOT NULL DEFAULT '{}'"),
)

DEFAULT_TICK_SEQ = "0"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class XiuxianRepository(Protocol):
    """修仙领域仓储协议：后续替换 PostgreSQL 时只需实现该协议。"""

    def ensure_schema(self) -> None: ...
    def transaction(self): ...
    def get_state(self, key: str) -> str | None: ...
    def set_state(self, key: str, value: str) -> None: ...
    def next_tick_seq(self) -> int: ...
    # ------------------------------------------------------------------ 玩家
    def list_players(self) -> list[Player]: ...
    def get_player(self, player_id: str) -> Player | None: ...
    def save_player(self, player: Player) -> None: ...
    def get_npc(self, npc_id: str) -> Npc | None: ...
    def list_npcs(self) -> list[Npc]: ...
    def save_npc(self, npc: Npc) -> None: ...
    def get_npc_worry(self, npc_id: str) -> NpcWorry | None: ...
    def save_npc_worry(self, worry: NpcWorry) -> None: ...
    def list_npc_worries(self) -> list[NpcWorry]: ...
    def get_relation(self, player_id: str, npc_id: str) -> Relation: ...
    def save_relation(self, relation: Relation) -> None: ...
    def add_dialogue(self, dialogue: Dialogue) -> Dialogue: ...
    def list_dialogues(
        self, player_id: str, npc_id: str, limit: int = 5
    ) -> list[Dialogue]: ...
    def mark_npc_observed(self, player_id: str, npc_id: str) -> None: ...
    def list_observed_npc_ids(self, player_id: str) -> set[str]: ...
    def get_story_player(self, player_id: str) -> dict | None: ...
    def save_story_player(self, player_id: str, data: dict) -> None: ...
    def get_story_npc(self, npc_id: str) -> dict | None: ...
    def save_story_npc(self, npc_id: str, data: dict) -> None: ...
    def list_story_npcs(self) -> dict[str, dict]: ...
    def get_player_ego(self, player_id: str) -> dict | None: ...
    def save_player_ego(self, player_id: str, data: dict) -> None: ...
    def list_npc_items(self, npc_id: str) -> list[dict]: ...
    def add_npc_item(
        self,
        npc_id: str,
        item_id: str,
        quantity: int = 1,
        slot: str = "carry",
        concealed: bool = True,
        giver_player_id: str = "",
    ) -> int: ...
    def remove_npc_item(
        self, npc_id: str, item_id: str, quantity: int = 1, slot: str = "carry"
    ) -> bool: ...
    def set_npc_item_known(
        self, player_id: str, npc_id: str, item_key: str, source: str = "probe"
    ) -> None: ...
    def get_npc_item_knowledge(self, player_id: str, npc_id: str) -> set[str]: ...
    def delete_npc_cascade(self, npc_id: str) -> None: ...
    def add_event(self, event: WorldEvent) -> WorldEvent: ...
    def get_idempotent(self, key: str) -> dict | None: ...
    def save_idempotent(
        self, key: str, scope: str, player_id: str, response: dict
    ) -> None: ...
    def upsert_item(self, item: Item) -> None: ...
    def get_item(self, item_id: str) -> Item | None: ...
    def list_items(self) -> list[Item]: ...
    def get_inventory_entry(
        self, player_id: str, item_id: str
    ) -> InventoryEntry | None: ...
    def list_inventory(self, player_id: str) -> list[InventoryEntry]: ...
    def save_inventory_entry(self, entry: InventoryEntry) -> None: ...
    def seed_shop_stock(self, entry: ShopStock) -> None: ...
    def get_shop_stock(self, npc_id: str, item_id: str) -> ShopStock | None: ...
    def list_shop_stock(self, npc_id: str) -> list[ShopStock]: ...
    def save_shop_stock(self, entry: ShopStock) -> None: ...
    def upsert_quest(self, quest: Quest) -> None: ...
    def get_quest(self, quest_id: str) -> Quest | None: ...
    def list_quests(self) -> list[Quest]: ...
    def get_player_quest(
        self, player_id: str, quest_id: str
    ) -> PlayerQuest | None: ...
    def list_player_quests(self, player_id: str) -> list[PlayerQuest]: ...
    def save_player_quest(self, entry: PlayerQuest) -> None: ...
    def delete_quest(self, quest_id: str) -> None: ...
    def delete_player_quests(self, quest_id: str) -> None: ...
    def get_daily_cultivation(self, player_id: str, day: str) -> int: ...
    def add_daily_cultivation(self, player_id: str, day: str, amount: int) -> int: ...
    def save_golden_finger(self, player_id: str, name: str) -> None: ...
    def list_golden_fingers(self, player_id: str) -> list[str]: ...
    def add_breakthrough_record(self, record: dict) -> dict: ...
    def list_breakthrough_records(
        self, player_id: str, limit: int = 10
    ) -> list[dict]: ...
    def save_combat(self, combat: Combat) -> Combat: ...
    def get_combat(self, combat_id: int) -> Combat | None: ...
    def get_active_combat(self, player_id: str) -> Combat | None: ...
    def list_combat_history(
        self, player_id: str, limit: int = 10
    ) -> list[Combat]: ...
    def add_possession(self, record: dict) -> dict: ...
    def update_possession(self, record_id: int, fields: dict) -> dict | None: ...
    def get_possession(self, record_id: int) -> dict | None: ...
    def get_active_possession(self, player_id: str) -> dict | None: ...
    def get_active_possession_by_npc(self, npc_id: str) -> dict | None: ...
    def get_locking_possession(self, npc_id: str, tick: int) -> dict | None: ...
    def list_possession_history(
        self, player_id: str, limit: int = 10
    ) -> list[dict]: ...
    def list_events(
        self,
        since: int = 0,
        limit: int | None = None,
        before: int | None = None,
        until: int | None = None,
        player_id: str | None = None,
    ) -> list[WorldEvent]: ...
    def latest_event_id(self) -> int: ...
    def clear_world_data(self) -> None: ...
    def prune_events(
        self,
        keep_days: int = 7,
        keep_max: int = 5000,
        now: datetime | None = None,
    ) -> int: ...


class SqliteXiuxianRepository:
    """基于标准库 sqlite3 的单文件实现；写入使用显式事务，读操作使用短连接。"""

    def __init__(self, db_path: Path, busy_timeout_ms: int = 5000) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.busy_timeout_ms = busy_timeout_ms
        # 事务连接必须线程隔离：容器里是单例仓储，多线程共享实例时不能串连接
        self._local = threading.local()
        self.ensure_schema()

    @property
    def _tx(self) -> sqlite3.Connection | None:
        return getattr(self._local, "connection", None)

    @_tx.setter
    def _tx(self, connection: sqlite3.Connection | None) -> None:
        self._local.connection = connection

    def _connect(self) -> sqlite3.Connection:
        # isolation_level=None：交给显式 BEGIN/COMMIT 控制，避免隐式事务与 BEGIN IMMEDIATE 冲突
        connection = sqlite3.connect(
            self.db_path, isolation_level=None, timeout=self.busy_timeout_ms / 1000
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        # WAL 允许读不阻塞写；busy_timeout 让并发写在锁释放后自动重试而不是立刻报错
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute(f"PRAGMA busy_timeout = {self.busy_timeout_ms}")
        connection.execute("PRAGMA synchronous = NORMAL")
        return connection

    def journal_mode(self) -> str:
        """当前数据库日志模式（并发自检用，正常应为 wal）。"""
        connection = self._connect()
        try:
            row = connection.execute("PRAGMA journal_mode").fetchone()
            return str(row[0]).lower()
        finally:
            connection.close()

    @contextlib.contextmanager
    def _cursor(self) -> Iterator[sqlite3.Connection]:
        """获取连接：处于 transaction() 内时复用事务连接，否则短连接并自动提交/回滚。"""
        if self._tx is not None:
            yield self._tx
            return
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    @contextlib.contextmanager
    def transaction(self) -> Iterator[None]:
        """跨多表写入的显式事务（BEGIN IMMEDIATE），异常整体回滚。

        并发写锁冲突时按短退避重试若干次，避免瞬时 SQLITE_BUSY 直接冒泡成 500。
        """
        if self._tx is not None:
            # 已在外层事务中，直接并入，避免嵌套事务
            yield
            return
        connection = self._connect()
        for attempt in range(LOCK_RETRIES):
            try:
                connection.execute("BEGIN IMMEDIATE")
                break
            except sqlite3.OperationalError as error:
                locked = "locked" in str(error).lower() or "busy" in str(error).lower()
                if not locked or attempt == LOCK_RETRIES - 1:
                    connection.close()
                    raise
                time.sleep(LOCK_BACKOFF_SECONDS * (attempt + 1))
        self._tx = connection
        try:
            yield
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            self._tx = None
            connection.close()

    def ensure_schema(self) -> None:
        with self._cursor() as connection:
            connection.executescript(SCHEMA)
            for table, column, ddl in MIGRATIONS:
                columns = {
                    row["name"]
                    for row in connection.execute(f"PRAGMA table_info({table})")
                }
                if column not in columns:
                    connection.execute(
                        f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"
                    )

    # ------------------------------------------------------------------ 世界状态
    def get_state(self, key: str) -> str | None:
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT value FROM world_state WHERE key = ?", (key,)
            ).fetchone()
        return row["value"] if row else None

    def set_state(self, key: str, value: str) -> None:
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT INTO world_state (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, str(value)),
            )

    def next_tick_seq(self) -> int:
        """原子自增节拍序号并返回新值，保证并发 tick 不重号。"""
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT INTO world_state (key, value) VALUES ('tick_seq', '1')
                ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1
                """,
            )
            row = connection.execute(
                "SELECT value FROM world_state WHERE key = 'tick_seq'"
            ).fetchone()
        return int(row["value"])

    # ------------------------------------------------------------------ 玩家
    def list_players(self) -> list[Player]:
        with self._cursor() as connection:
            rows = connection.execute(
                "SELECT * FROM players ORDER BY rowid"
            ).fetchall()
        return [self._row_to_player(row) for row in rows]

    def get_player(self, player_id: str) -> Player | None:
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT * FROM players WHERE id = ?", (player_id,)
            ).fetchone()
        return self._row_to_player(row) if row else None

    def save_player(self, player: Player) -> None:
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT INTO players (
                    id, name, x, y, realm, stats, conditions, task_progress,
                    hp, max_hp, spirit_stones, cultivation
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    x = excluded.x,
                    y = excluded.y,
                    realm = excluded.realm,
                    stats = excluded.stats,
                    conditions = excluded.conditions,
                    task_progress = excluded.task_progress,
                    hp = excluded.hp,
                    max_hp = excluded.max_hp,
                    spirit_stones = excluded.spirit_stones,
                    cultivation = excluded.cultivation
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
                    player.hp,
                    player.max_hp,
                    player.spirit_stones,
                    player.cultivation,
                ),
            )

    # ------------------------------------------------------------------ NPC
    def get_npc(self, npc_id: str) -> Npc | None:
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT * FROM npcs WHERE id = ?", (npc_id,)
            ).fetchone()
        return self._row_to_npc(row) if row else None

    def list_npcs(self) -> list[Npc]:
        with self._cursor() as connection:
            rows = connection.execute("SELECT * FROM npcs ORDER BY id").fetchall()
        return [self._row_to_npc(row) for row in rows]

    def save_npc(self, npc: Npc) -> None:
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT INTO npcs (
                    id, name, role, x, y, current_goal, personality, realm, profile,
                    last_dialogue, anchor_type, last_materialized_at, parents, sect,
                    hp, max_hp, attack, defense, status, died_tick,
                    killer_type, killer_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    role = excluded.role,
                    x = excluded.x,
                    y = excluded.y,
                    current_goal = excluded.current_goal,
                    personality = excluded.personality,
                    realm = excluded.realm,
                    profile = excluded.profile,
                    last_dialogue = excluded.last_dialogue,
                    anchor_type = excluded.anchor_type,
                    last_materialized_at = excluded.last_materialized_at,
                    parents = excluded.parents,
                    sect = excluded.sect,
                    hp = excluded.hp,
                    max_hp = excluded.max_hp,
                    attack = excluded.attack,
                    defense = excluded.defense,
                    status = excluded.status,
                    died_tick = excluded.died_tick,
                    killer_type = excluded.killer_type,
                    killer_id = excluded.killer_id
                """,
                (
                    npc.id,
                    npc.name,
                    npc.role,
                    npc.x,
                    npc.y,
                    npc.current_goal,
                    npc.personality,
                    npc.realm,
                    json.dumps(npc.profile, ensure_ascii=False),
                    json.dumps(npc.last_dialogue, ensure_ascii=False),
                    npc.anchor_type,
                    npc.last_materialized_at,
                    npc.parents,
                    npc.sect,
                    npc.hp,
                    npc.max_hp,
                    npc.attack,
                    npc.defense,
                    npc.status,
                    npc.died_tick,
                    npc.killer_type,
                    npc.killer_id,
                ),
            )

    # ------------------------------------------------------------------ 挂念
    def get_npc_worry(self, npc_id: str) -> NpcWorry | None:
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT * FROM npc_worries WHERE npc_id = ?", (npc_id,)
            ).fetchone()
        return self._row_to_worry(row) if row else None

    def list_npc_worries(self) -> list[NpcWorry]:
        with self._cursor() as connection:
            rows = connection.execute(
                "SELECT * FROM npc_worries ORDER BY npc_id"
            ).fetchall()
        return [self._row_to_worry(row) for row in rows]

    def save_npc_worry(self, worry: NpcWorry) -> None:
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT INTO npc_worries (
                    npc_id, worry_key, title, hint, stress, stage,
                    urgency, cause_event, ticks_pending, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(npc_id) DO UPDATE SET
                    worry_key = excluded.worry_key,
                    title = excluded.title,
                    hint = excluded.hint,
                    stress = excluded.stress,
                    stage = excluded.stage,
                    urgency = excluded.urgency,
                    cause_event = excluded.cause_event,
                    ticks_pending = excluded.ticks_pending,
                    updated_at = excluded.updated_at
                """,
                (
                    worry.npc_id,
                    worry.worry_key,
                    worry.title,
                    worry.hint,
                    worry.stress,
                    worry.stage,
                    worry.urgency,
                    worry.cause_event,
                    worry.ticks_pending,
                    worry.updated_at or _now(),
                ),
            )

    @staticmethod
    def _row_to_worry(row: sqlite3.Row) -> NpcWorry:
        return NpcWorry(
            npc_id=row["npc_id"],
            worry_key=row["worry_key"],
            title=row["title"],
            hint=row["hint"],
            stress=row["stress"],
            stage=row["stage"],
            urgency=row["urgency"] if row["urgency"] is not None else 50,
            cause_event=row["cause_event"] or "",
            ticks_pending=row["ticks_pending"],
            updated_at=row["updated_at"],
        )

    # ------------------------------------------------------------------ 关系
    def get_relation(self, player_id: str, npc_id: str) -> Relation:
        with self._cursor() as connection:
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
        with self._cursor() as connection:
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

    # ------------------------------------------------------------------ 对话
    def add_dialogue(self, dialogue: Dialogue) -> Dialogue:
        created_at = dialogue.created_at or _now()
        with self._cursor() as connection:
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
        with self._cursor() as connection:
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

    # ------------------------------------------------------------------ NPC 观察记录
    def mark_npc_observed(self, player_id: str, npc_id: str) -> None:
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO npc_observations (player_id, npc_id, observed_at)
                VALUES (?, ?, ?)
                """,
                (player_id, npc_id, _now()),
            )

    def list_observed_npc_ids(self, player_id: str) -> set[str]:
        with self._cursor() as connection:
            rows = connection.execute(
                "SELECT npc_id FROM npc_observations WHERE player_id = ?",
                (player_id,),
            ).fetchall()
        return {row["npc_id"] for row in rows}

    # ------------------------------------------------------------------ V3 剧情状态
    def get_story_player(self, player_id: str) -> dict | None:
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT * FROM story_players WHERE player_id = ?", (player_id,)
            ).fetchone()
        if row is None:
            return None
        return {
            "player_id": row["player_id"],
            "scenario_version": row["scenario_version"],
            "location": row["location"],
            "opening_seen": bool(row["opening_seen"]),
            "soul_sync": row["soul_sync"],
            "soul_hostility": row["soul_hostility"],
            "deviation": row["deviation"],
            "known_facts": json.loads(row["known_facts"] or "[]"),
            "flags": json.loads(row["flags"] or "{}"),
            "ending": row["ending"],
            "last_action_tick": row["last_action_tick"],
            "last_seen_event_id": row["last_seen_event_id"],
            "updated_at": row["updated_at"],
        }

    def save_story_player(self, player_id: str, data: dict) -> None:
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT INTO story_players (
                    player_id, scenario_version, location, opening_seen,
                    soul_sync, soul_hostility, deviation, known_facts, flags,
                    ending, last_action_tick, last_seen_event_id, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(player_id) DO UPDATE SET
                    scenario_version = excluded.scenario_version,
                    location = excluded.location,
                    opening_seen = excluded.opening_seen,
                    soul_sync = excluded.soul_sync,
                    soul_hostility = excluded.soul_hostility,
                    deviation = excluded.deviation,
                    known_facts = excluded.known_facts,
                    flags = excluded.flags,
                    ending = excluded.ending,
                    last_action_tick = excluded.last_action_tick,
                    last_seen_event_id = excluded.last_seen_event_id,
                    updated_at = excluded.updated_at
                """,
                (
                    player_id,
                    str(data.get("scenario_version", "v3")),
                    str(data.get("location", "home")),
                    1 if data.get("opening_seen") else 0,
                    int(data.get("soul_sync", 35)),
                    int(data.get("soul_hostility", 0)),
                    int(data.get("deviation", 0)),
                    json.dumps(data.get("known_facts", []), ensure_ascii=False),
                    json.dumps(data.get("flags", {}), ensure_ascii=False),
                    data.get("ending"),
                    int(data.get("last_action_tick", 0)),
                    int(data.get("last_seen_event_id", 0)),
                    data.get("updated_at") or _now(),
                ),
            )

    def get_player_ego(self, player_id: str) -> dict | None:
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT * FROM player_ego WHERE player_id = ?", (player_id,)
            ).fetchone()
        if row is None:
            return None
        return {
            "player_id": row["player_id"],
            "ego_name": row["ego_name"],
            "past_life": row["past_life"],
            "personality": row["personality"],
            "golden_finger": row["golden_finger"],
            "entry_mode": row["entry_mode"],
            "extra": row["extra"],
            "skipped": bool(row["skipped"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def save_player_ego(self, player_id: str, data: dict) -> None:
        now = _now()
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT INTO player_ego (
                    player_id, ego_name, past_life, personality, golden_finger,
                    entry_mode, extra, skipped, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(player_id) DO UPDATE SET
                    ego_name = excluded.ego_name,
                    past_life = excluded.past_life,
                    personality = excluded.personality,
                    golden_finger = excluded.golden_finger,
                    entry_mode = excluded.entry_mode,
                    extra = excluded.extra,
                    skipped = excluded.skipped,
                    updated_at = excluded.updated_at
                """,
                (
                    player_id,
                    str(data.get("ego_name", "")),
                    str(data.get("past_life", "")),
                    str(data.get("personality", "")),
                    str(data.get("golden_finger", "")),
                    str(data.get("entry_mode", "soul_possess")),
                    str(data.get("extra", "")),
                    1 if data.get("skipped") else 0,
                    str(data.get("created_at") or now),
                    now,
                ),
            )

    def list_npc_items(self, npc_id: str) -> list[dict]:
        with self._cursor() as connection:
            rows = connection.execute(
                "SELECT * FROM npc_items WHERE npc_id = ? ORDER BY id ASC", (npc_id,)
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "npc_id": row["npc_id"],
                "item_id": row["item_id"],
                "quantity": int(row["quantity"]),
                "slot": row["slot"],
                "concealed": bool(row["concealed"]),
                "giver_player_id": row["giver_player_id"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def add_npc_item(
        self,
        npc_id: str,
        item_id: str,
        quantity: int = 1,
        slot: str = "carry",
        concealed: bool = True,
        giver_player_id: str = "",
    ) -> int:
        if not item_id or quantity <= 0:
            return 0
        with self._cursor() as connection:
            row = connection.execute(
                """
                SELECT id FROM npc_items
                WHERE npc_id = ? AND item_id = ? AND slot = ?
                  AND concealed = ? AND giver_player_id = ?
                """,
                (npc_id, item_id, slot, 1 if concealed else 0, giver_player_id),
            ).fetchone()
            if row is not None:
                connection.execute(
                    "UPDATE npc_items SET quantity = quantity + ? WHERE id = ?",
                    (quantity, int(row["id"])),
                )
                return int(row["id"])
            cursor = connection.execute(
                """
                INSERT INTO npc_items
                    (npc_id, item_id, quantity, slot, concealed, giver_player_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    npc_id,
                    item_id,
                    quantity,
                    slot,
                    1 if concealed else 0,
                    giver_player_id,
                    _now(),
                ),
            )
            return int(cursor.lastrowid or 0)

    def remove_npc_item(
        self, npc_id: str, item_id: str, quantity: int = 1, slot: str = "carry"
    ) -> bool:
        with self._cursor() as connection:
            row = connection.execute(
                """
                SELECT id, quantity FROM npc_items
                WHERE npc_id = ? AND item_id = ? AND slot = ?
                ORDER BY id ASC LIMIT 1
                """,
                (npc_id, item_id, slot),
            ).fetchone()
            if row is None or quantity <= 0:
                return False
            remaining = int(row["quantity"]) - quantity
            if remaining <= 0:
                connection.execute("DELETE FROM npc_items WHERE id = ?", (row["id"],))
            else:
                connection.execute(
                    "UPDATE npc_items SET quantity = ? WHERE id = ?",
                    (remaining, row["id"]),
                )
            return True

    def set_npc_item_known(
        self, player_id: str, npc_id: str, item_key: str, source: str = "probe"
    ) -> None:
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO npc_item_knowledge
                    (player_id, npc_id, item_key, source, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (player_id, npc_id, item_key, source, _now()),
            )

    def get_npc_item_knowledge(self, player_id: str, npc_id: str) -> set[str]:
        with self._cursor() as connection:
            rows = connection.execute(
                "SELECT item_key FROM npc_item_knowledge WHERE player_id = ? AND npc_id = ?",
                (player_id, npc_id),
            ).fetchall()
        return {row["item_key"] for row in rows}

    def get_story_npc(self, npc_id: str) -> dict | None:
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT * FROM story_npcs WHERE npc_id = ?", (npc_id,)
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["data"] or "{}")

    def save_story_npc(self, npc_id: str, data: dict) -> None:
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT INTO story_npcs (npc_id, data, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(npc_id) DO UPDATE SET
                    data = excluded.data,
                    updated_at = excluded.updated_at
                """,
                (npc_id, json.dumps(data, ensure_ascii=False), _now()),
            )

    def list_story_npcs(self) -> dict[str, dict]:
        with self._cursor() as connection:
            rows = connection.execute("SELECT * FROM story_npcs").fetchall()
        return {row["npc_id"]: json.loads(row["data"] or "{}") for row in rows}

    def delete_npc_cascade(self, npc_id: str) -> None:
        with self._cursor() as connection:
            for table in ("relations", "npc_worries"):
                connection.execute(f"DELETE FROM {table} WHERE npc_id = ?", (npc_id,))
            connection.execute("DELETE FROM dialogues WHERE npc_id = ?", (npc_id,))
            connection.execute("DELETE FROM npc_observations WHERE npc_id = ?", (npc_id,))
            connection.execute("DELETE FROM story_npcs WHERE npc_id = ?", (npc_id,))
            connection.execute("DELETE FROM npcs WHERE id = ?", (npc_id,))

    # ------------------------------------------------------------------ 物品与背包
    def upsert_item(self, item: Item) -> None:
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT INTO items (id, name, kind, description, stackable, effect)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    kind = excluded.kind,
                    description = excluded.description,
                    stackable = excluded.stackable,
                    effect = excluded.effect
                """,
                (
                    item.id,
                    item.name,
                    item.kind,
                    item.description,
                    1 if item.stackable else 0,
                    json.dumps(item.effect, ensure_ascii=False),
                ),
            )

    def get_item(self, item_id: str) -> Item | None:
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT * FROM items WHERE id = ?", (item_id,)
            ).fetchone()
        return self._row_to_item(row) if row else None

    def list_items(self) -> list[Item]:
        with self._cursor() as connection:
            rows = connection.execute("SELECT * FROM items ORDER BY id").fetchall()
        return [self._row_to_item(row) for row in rows]

    def get_inventory_entry(
        self, player_id: str, item_id: str
    ) -> InventoryEntry | None:
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT * FROM inventory WHERE player_id = ? AND item_id = ?",
                (player_id, item_id),
            ).fetchone()
        if row is None:
            return None
        return InventoryEntry(
            player_id=row["player_id"],
            item_id=row["item_id"],
            quantity=row["quantity"],
        )

    def list_inventory(self, player_id: str) -> list[InventoryEntry]:
        with self._cursor() as connection:
            rows = connection.execute(
                """
                SELECT * FROM inventory
                WHERE player_id = ? AND quantity > 0
                ORDER BY item_id
                """,
                (player_id,),
            ).fetchall()
        return [
            InventoryEntry(
                player_id=row["player_id"],
                item_id=row["item_id"],
                quantity=row["quantity"],
            )
            for row in rows
        ]

    def save_inventory_entry(self, entry: InventoryEntry) -> None:
        with self._cursor() as connection:
            if entry.quantity <= 0:
                connection.execute(
                    "DELETE FROM inventory WHERE player_id = ? AND item_id = ?",
                    (entry.player_id, entry.item_id),
                )
                return
            connection.execute(
                """
                INSERT INTO inventory (player_id, item_id, quantity)
                VALUES (?, ?, ?)
                ON CONFLICT(player_id, item_id) DO UPDATE SET
                    quantity = excluded.quantity
                """,
                (entry.player_id, entry.item_id, entry.quantity),
            )

    # ------------------------------------------------------------------ 商店库存
    def seed_shop_stock(self, entry: ShopStock) -> None:
        """内容初始化库存：仅首次写入库存数量，已有库存只同步价格，避免覆盖运行时状态。"""
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT INTO shop_stock (npc_id, item_id, price, stock)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(npc_id, item_id) DO UPDATE SET price = excluded.price
                """,
                (entry.npc_id, entry.item_id, entry.price, entry.stock),
            )

    def get_shop_stock(self, npc_id: str, item_id: str) -> ShopStock | None:
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT * FROM shop_stock WHERE npc_id = ? AND item_id = ?",
                (npc_id, item_id),
            ).fetchone()
        return self._row_to_shop_stock(row) if row else None

    def list_shop_stock(self, npc_id: str) -> list[ShopStock]:
        with self._cursor() as connection:
            rows = connection.execute(
                "SELECT * FROM shop_stock WHERE npc_id = ? ORDER BY item_id",
                (npc_id,),
            ).fetchall()
        return [self._row_to_shop_stock(row) for row in rows]

    def save_shop_stock(self, entry: ShopStock) -> None:
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT INTO shop_stock (npc_id, item_id, price, stock)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(npc_id, item_id) DO UPDATE SET
                    price = excluded.price,
                    stock = excluded.stock
                """,
                (entry.npc_id, entry.item_id, entry.price, entry.stock),
            )

    # ------------------------------------------------------------------ 任务
    def upsert_quest(self, quest: Quest) -> None:
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT INTO quests (
                    id, name, description, giver_npc_id, objective, rewards,
                    prerequisite_quest_id, time_limit_ticks
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description,
                    giver_npc_id = excluded.giver_npc_id,
                    objective = excluded.objective,
                    rewards = excluded.rewards,
                    prerequisite_quest_id = excluded.prerequisite_quest_id,
                    time_limit_ticks = excluded.time_limit_ticks
                """,
                (
                    quest.id,
                    quest.name,
                    quest.description,
                    quest.giver_npc_id,
                    json.dumps(quest.objective, ensure_ascii=False),
                    json.dumps(quest.rewards, ensure_ascii=False),
                    quest.prerequisite_quest_id,
                    quest.time_limit_ticks,
                ),
            )

    def get_quest(self, quest_id: str) -> Quest | None:
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT * FROM quests WHERE id = ?", (quest_id,)
            ).fetchone()
        return self._row_to_quest(row) if row else None

    def list_quests(self) -> list[Quest]:
        with self._cursor() as connection:
            rows = connection.execute("SELECT * FROM quests ORDER BY id").fetchall()
        return [self._row_to_quest(row) for row in rows]

    def get_player_quest(
        self, player_id: str, quest_id: str
    ) -> PlayerQuest | None:
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT * FROM player_quests WHERE player_id = ? AND quest_id = ?",
                (player_id, quest_id),
            ).fetchone()
        return self._row_to_player_quest(row) if row else None

    def list_player_quests(self, player_id: str) -> list[PlayerQuest]:
        with self._cursor() as connection:
            rows = connection.execute(
                "SELECT * FROM player_quests WHERE player_id = ? ORDER BY quest_id",
                (player_id,),
            ).fetchall()
        return [self._row_to_player_quest(row) for row in rows]

    def delete_quest(self, quest_id: str) -> None:
        with self._cursor() as connection:
            connection.execute("DELETE FROM quests WHERE id = ?", (quest_id,))

    def delete_player_quests(self, quest_id: str) -> None:
        with self._cursor() as connection:
            connection.execute(
                "DELETE FROM player_quests WHERE quest_id = ?", (quest_id,)
            )

    def save_player_quest(self, entry: PlayerQuest) -> None:
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT INTO player_quests (
                    player_id, quest_id, status, progress, target,
                    accepted_tick, deadline_tick, accepted_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(player_id, quest_id) DO UPDATE SET
                    status = excluded.status,
                    progress = excluded.progress,
                    target = excluded.target,
                    accepted_tick = excluded.accepted_tick,
                    deadline_tick = excluded.deadline_tick,
                    accepted_at = excluded.accepted_at,
                    updated_at = excluded.updated_at
                """,
                (
                    entry.player_id,
                    entry.quest_id,
                    entry.status,
                    entry.progress,
                    entry.target,
                    entry.accepted_tick,
                    entry.deadline_tick,
                    entry.accepted_at,
                    entry.updated_at,
                ),
            )

    # ------------------------------------------------------------------ 每日结算
    def get_daily_cultivation(self, player_id: str, day: str) -> int:
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT cultivation FROM player_daily WHERE player_id = ? AND day = ?",
                (player_id, day),
            ).fetchone()
        return int(row["cultivation"]) if row else 0

    def add_daily_cultivation(self, player_id: str, day: str, amount: int) -> int:
        """累加当日修为并返回累计值，用于每日上限判定。"""
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT INTO player_daily (player_id, day, cultivation)
                VALUES (?, ?, ?)
                ON CONFLICT(player_id, day) DO UPDATE SET
                    cultivation = cultivation + excluded.cultivation
                """,
                (player_id, day, amount),
            )
            row = connection.execute(
                "SELECT cultivation FROM player_daily WHERE player_id = ? AND day = ?",
                (player_id, day),
            ).fetchone()
        return int(row["cultivation"])

    # ------------------------------------------------------------------ 突破与金手指
    def save_golden_finger(self, player_id: str, name: str) -> None:
        """记录金手指；同一玩家同名只保留首次获得时间。"""
        with self._cursor() as connection:
            connection.execute(
                """
                INSERT INTO golden_fingers (player_id, name, acquired_at)
                VALUES (?, ?, ?)
                ON CONFLICT(player_id, name) DO NOTHING
                """,
                (player_id, name, _now()),
            )

    def list_golden_fingers(self, player_id: str) -> list[str]:
        with self._cursor() as connection:
            rows = connection.execute(
                "SELECT name FROM golden_fingers WHERE player_id = ? ORDER BY rowid",
                (player_id,),
            ).fetchall()
        return [row["name"] for row in rows]

    def add_breakthrough_record(self, record: dict) -> dict:
        """写入突破审计记录（含随机种子与掷点），返回带 id 的完整记录。"""
        created_at = record.get("created_at") or _now()
        with self._cursor() as connection:
            cursor = connection.execute(
                """
                INSERT INTO breakthrough_log (
                    player_id, from_realm, to_realm, success, chance, roll,
                    seed, penalty, golden_finger, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["player_id"],
                    record["from_realm"],
                    record["to_realm"],
                    1 if record.get("success") else 0,
                    int(record.get("chance", 0)),
                    int(record.get("roll", 0)),
                    int(record.get("seed", 0)),
                    int(record.get("penalty", 0)),
                    record.get("golden_finger"),
                    created_at,
                ),
            )
            record_id = cursor.lastrowid
        saved = dict(record)
        saved.update({"id": record_id, "created_at": created_at})
        return saved

    def list_breakthrough_records(
        self, player_id: str, limit: int = 10
    ) -> list[dict]:
        with self._cursor() as connection:
            rows = connection.execute(
                """
                SELECT * FROM breakthrough_log
                WHERE player_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (player_id, limit),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "player_id": row["player_id"],
                "from_realm": row["from_realm"],
                "to_realm": row["to_realm"],
                "success": bool(row["success"]),
                "chance": row["chance"],
                "roll": row["roll"],
                "seed": row["seed"],
                "penalty": row["penalty"],
                "golden_finger": row["golden_finger"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    # ------------------------------------------------------------------ 战斗
    def save_combat(self, combat: Combat) -> Combat:
        """新增或更新战斗实例；log 以 JSON 落库，供回放与审计。"""
        updated_at = _now()
        payload = json.dumps(combat.log, ensure_ascii=False)
        modifiers = json.dumps(combat.modifiers or {}, ensure_ascii=False)
        witness = json.dumps(combat.witness or {}, ensure_ascii=False)
        context = json.dumps(combat.context or {}, ensure_ascii=False)
        with self._cursor() as connection:
            if combat.id is None:
                cursor = connection.execute(
                    """
                    INSERT INTO combats (
                        player_id, npc_id, status, player_hp, npc_hp, round,
                        log, seed, modifiers, witness, context, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        combat.player_id,
                        combat.npc_id,
                        combat.status,
                        combat.player_hp,
                        combat.npc_hp,
                        combat.round,
                        payload,
                        combat.seed,
                        modifiers,
                        witness,
                        context,
                        combat.created_at or updated_at,
                        updated_at,
                    ),
                )
                combat_id = cursor.lastrowid
            else:
                connection.execute(
                    """
                    UPDATE combats SET
                        status = ?, player_hp = ?, npc_hp = ?, round = ?,
                        log = ?, modifiers = ?, witness = ?, context = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        combat.status,
                        combat.player_hp,
                        combat.npc_hp,
                        combat.round,
                        payload,
                        modifiers,
                        witness,
                        context,
                        updated_at,
                        combat.id,
                    ),
                )
                combat_id = combat.id
        return combat.model_copy(update={"id": combat_id, "updated_at": updated_at})

    def get_combat(self, combat_id: int) -> Combat | None:
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT * FROM combats WHERE id = ?", (combat_id,)
            ).fetchone()
        return self._row_to_combat(row) if row else None

    def get_active_combat(self, player_id: str) -> Combat | None:
        with self._cursor() as connection:
            row = connection.execute(
                """
                SELECT * FROM combats
                WHERE player_id = ? AND status = 'active'
                ORDER BY id DESC LIMIT 1
                """,
                (player_id,),
            ).fetchone()
        return self._row_to_combat(row) if row else None

    def list_combat_history(self, player_id: str, limit: int = 10) -> list[Combat]:
        with self._cursor() as connection:
            rows = connection.execute(
                """
                SELECT * FROM combats
                WHERE player_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (player_id, limit),
            ).fetchall()
        return [self._row_to_combat(row) for row in rows]

    # ------------------------------------------------------------------ 魂穿
    def add_possession(self, record: dict) -> dict:
        created_at = record.get("created_at") or _now()
        with self._cursor() as connection:
            cursor = connection.execute(
                """
                INSERT INTO possessions (
                    player_id, npc_id, state, lock_until_tick,
                    suspicion_roll, suspicion_threshold, seed,
                    ended_tick, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["player_id"],
                    record["npc_id"],
                    record.get("state", "takeover"),
                    int(record.get("lock_until_tick", 0)),
                    int(record.get("suspicion_roll", 0)),
                    int(record.get("suspicion_threshold", 0)),
                    int(record.get("seed", 0)),
                    int(record.get("ended_tick", 0)),
                    created_at,
                    created_at,
                ),
            )
            record_id = cursor.lastrowid
        saved = dict(record)
        saved.update(
            {
                "id": record_id,
                "created_at": created_at,
                "updated_at": created_at,
                "ended_tick": int(record.get("ended_tick", 0)),
            }
        )
        return saved

    def update_possession(self, record_id: int, fields: dict) -> dict | None:
        """更新魂穿记录；无该记录返回 None。"""
        allowed = {
            "state",
            "lock_until_tick",
            "suspicion_roll",
            "suspicion_threshold",
            "seed",
            "ended_tick",
        }
        updates = {key: value for key, value in fields.items() if key in allowed}
        if not updates:
            return self.get_possession(record_id)
        updates["updated_at"] = _now()
        assignments = ", ".join(f"{key} = ?" for key in updates)
        with self._cursor() as connection:
            connection.execute(
                f"UPDATE possessions SET {assignments} WHERE id = ?",
                (*updates.values(), record_id),
            )
        return self.get_possession(record_id)

    def get_possession(self, record_id: int) -> dict | None:
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT * FROM possessions WHERE id = ?", (record_id,)
            ).fetchone()
        return self._row_to_possession(row) if row else None

    def get_active_possession(self, player_id: str) -> dict | None:
        with self._cursor() as connection:
            row = connection.execute(
                """
                SELECT * FROM possessions
                WHERE player_id = ? AND ended_tick = 0
                ORDER BY id DESC LIMIT 1
                """,
                (player_id,),
            ).fetchone()
        return self._row_to_possession(row) if row else None

    def get_active_possession_by_npc(self, npc_id: str) -> dict | None:
        with self._cursor() as connection:
            row = connection.execute(
                """
                SELECT * FROM possessions
                WHERE npc_id = ? AND ended_tick = 0
                ORDER BY id DESC LIMIT 1
                """,
                (npc_id,),
            ).fetchone()
        return self._row_to_possession(row) if row else None

    def list_possession_history(
        self, player_id: str, limit: int = 10
    ) -> list[dict]:
        with self._cursor() as connection:
            rows = connection.execute(
                """
                SELECT * FROM possessions
                WHERE player_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (player_id, limit),
            ).fetchall()
        return [self._row_to_possession(row) for row in rows]

    def get_locking_possession(self, npc_id: str, tick: int) -> dict | None:
        """返回仍处于短锁窗口内的魂穿记录（用于先到先得判定）。"""
        with self._cursor() as connection:
            row = connection.execute(
                """
                SELECT * FROM possessions
                WHERE npc_id = ? AND lock_until_tick > ?
                ORDER BY id DESC LIMIT 1
                """,
                (npc_id, tick),
            ).fetchone()
        return self._row_to_possession(row) if row else None

    # ------------------------------------------------------------------ 事件
    def add_event(self, event: WorldEvent) -> WorldEvent:
        ensure_registered(event.type)
        created_at = event.created_at or _now()
        payload = dict(event.payload)
        # 所有事件都带 tick_seq，便于按节拍回放与审计
        payload.setdefault("tick_seq", self._current_tick_seq())
        with self._cursor() as connection:
            cursor = connection.execute(
                "INSERT INTO world_events"
                " (type, payload, created_at, scope, owner_player_id)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    event.type,
                    json.dumps(payload, ensure_ascii=False),
                    created_at,
                    event.scope,
                    event.owner_player_id,
                ),
            )
            event_id = cursor.lastrowid
        return event.model_copy(
            update={"id": event_id, "payload": payload, "created_at": created_at}
        )

    def _current_tick_seq(self) -> int:
        raw = self.get_state("tick_seq")
        if raw is None:
            return 0
        try:
            return int(raw)
        except ValueError:
            return 0

    def list_events(
        self,
        since: int = 0,
        limit: int | None = None,
        before: int | None = None,
        until: int | None = None,
        player_id: str | None = None,
    ) -> list[WorldEvent]:
        """按 id 游标读取事件：since 之后的增量，或 before 之前的最近 limit 条（用于加载更多）。

        player_id 非空时只返回「公共事件 + 该玩家自己的私有事件」，用于多玩家可见性隔离；
        审计与回放不传该参数即可拿到全量。
        """
        sql = "SELECT * FROM world_events WHERE id > ?"
        params: list[object] = [since]
        if until is not None:
            sql += " AND id <= ?"
            params.append(until)
        if before is not None:
            sql += " AND id < ?"
            params.append(before)
        if player_id is not None:
            sql += " AND (scope = 'public' OR owner_player_id = ?)"
            params.append(player_id)
        if before is not None and limit is not None:
            sql += " ORDER BY id DESC LIMIT ?"
            params.append(limit)
        else:
            sql += " ORDER BY id"
            if limit is not None:
                sql += " LIMIT ?"
                params.append(limit)
        with self._cursor() as connection:
            rows = connection.execute(sql, params).fetchall()
        events = [
            WorldEvent(
                id=row["id"],
                type=row["type"],
                payload=json.loads(row["payload"]),
                created_at=row["created_at"],
                scope=row["scope"],
                owner_player_id=row["owner_player_id"],
            )
            for row in rows
        ]
        if before is not None and limit is not None:
            events.reverse()
        return events

    def latest_event_id(self) -> int:
        """当前最大事件 id；0 表示事件表为空。"""
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT COALESCE(MAX(id), 0) AS max_id FROM world_events"
            ).fetchone()
        return int(row["max_id"])

    def clear_world_data(self) -> None:
        """清空修仙世界库全部业务表与自增序列（不含面板 JSON 数据）。"""
        tables = (
            "players",
            "npcs",
            "npc_worries",
            "relations",
            "dialogues",
            "world_events",
            "world_state",
            "npc_observations",
            "story_players",
            "story_npcs",
            "player_ego",
            "npc_items",
            "npc_item_knowledge",
            "idempotency_keys",
            "items",
            "inventory",
            "shop_stock",
            "quests",
            "player_quests",
            "player_daily",
            "golden_fingers",
            "breakthrough_log",
            "combats",
            "possessions",
        )
        with self._cursor() as connection:
            for table in tables:
                connection.execute(f"DELETE FROM {table}")
            try:
                connection.execute("DELETE FROM sqlite_sequence")
            except sqlite3.OperationalError:
                pass

    # ------------------------------------------------------------------ 幂等
    def get_idempotent(self, key: str) -> dict | None:
        with self._cursor() as connection:
            row = connection.execute(
                "SELECT scope, player_id, response FROM idempotency_keys"
                " WHERE key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        return {
            "scope": row["scope"],
            "player_id": row["player_id"],
            "response": json.loads(row["response"]),
        }

    def save_idempotent(
        self, key: str, scope: str, player_id: str, response: dict
    ) -> None:
        """首次写入生效；并发重复提交保留先到者的结果，不覆盖。"""
        with self._cursor() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO idempotency_keys"
                " (key, scope, player_id, response, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    key,
                    scope,
                    player_id,
                    json.dumps(response, ensure_ascii=False),
                    _now(),
                ),
            )

    def prune_events(
        self,
        keep_days: int = 7,
        keep_max: int = 5000,
        now: datetime | None = None,
    ) -> int:
        """清理过期事件：超过保留天数的删除，并只保留最近 keep_max 条。返回删除条数。"""
        removed = 0
        with self._cursor() as connection:
            if keep_days > 0:
                cutoff = (
                    (now or datetime.now()) - timedelta(days=keep_days)
                ).isoformat(timespec="seconds")
                cursor = connection.execute(
                    "DELETE FROM world_events WHERE created_at < ?", (cutoff,)
                )
                removed += cursor.rowcount or 0
            if keep_max > 0:
                cursor = connection.execute(
                    """
                    DELETE FROM world_events WHERE id NOT IN (
                        SELECT id FROM world_events ORDER BY id DESC LIMIT ?
                    )
                    """,
                    (keep_max,),
                )
                removed += cursor.rowcount or 0
        return removed

    # ------------------------------------------------------------------ 行映射
    @staticmethod
    def _row_to_item(row: sqlite3.Row) -> Item:
        return Item(
            id=row["id"],
            name=row["name"],
            kind=row["kind"],
            description=row["description"],
            stackable=bool(row["stackable"]),
            effect=json.loads(row["effect"]),
        )

    @staticmethod
    def _row_to_shop_stock(row: sqlite3.Row) -> ShopStock:
        return ShopStock(
            npc_id=row["npc_id"],
            item_id=row["item_id"],
            price=row["price"],
            stock=row["stock"],
        )

    @staticmethod
    def _row_to_possession(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "player_id": row["player_id"],
            "npc_id": row["npc_id"],
            "state": row["state"],
            "lock_until_tick": row["lock_until_tick"],
            "suspicion_roll": row["suspicion_roll"],
            "suspicion_threshold": row["suspicion_threshold"],
            "seed": row["seed"],
            "ended_tick": row["ended_tick"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _row_to_combat(row: sqlite3.Row) -> Combat:
        return Combat(
            id=row["id"],
            player_id=row["player_id"],
            npc_id=row["npc_id"],
            status=row["status"],
            player_hp=row["player_hp"],
            npc_hp=row["npc_hp"],
            round=row["round"],
            log=json.loads(row["log"]),
            seed=row["seed"],
            modifiers=json.loads(row["modifiers"] or "{}"),
            witness=json.loads(row["witness"] or "{}"),
            context=json.loads(row["context"] or "{}"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_quest(row: sqlite3.Row) -> Quest:
        return Quest(
            id=row["id"],
            name=row["name"],
            description=row["description"],
            giver_npc_id=row["giver_npc_id"],
            objective=json.loads(row["objective"]),
            rewards=json.loads(row["rewards"]),
            prerequisite_quest_id=row["prerequisite_quest_id"],
            time_limit_ticks=row["time_limit_ticks"],
        )

    @staticmethod
    def _row_to_player_quest(row: sqlite3.Row) -> PlayerQuest:
        return PlayerQuest(
            player_id=row["player_id"],
            quest_id=row["quest_id"],
            status=row["status"],
            progress=row["progress"],
            target=row["target"],
            accepted_tick=row["accepted_tick"],
            deadline_tick=row["deadline_tick"],
            accepted_at=row["accepted_at"],
            updated_at=row["updated_at"],
        )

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
            hp=row["hp"],
            max_hp=row["max_hp"],
            spirit_stones=row["spirit_stones"],
            cultivation=row["cultivation"],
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
            realm=row["realm"] or "炼气一层",
            profile=json.loads(row["profile"] or "{}"),
            last_dialogue=json.loads(row["last_dialogue"]),
            anchor_type=row["anchor_type"],
            last_materialized_at=row["last_materialized_at"],
            parents=row["parents"],
            sect=row["sect"],
            hp=row["hp"],
            max_hp=row["max_hp"],
            attack=row["attack"],
            defense=row["defense"],
            status=row["status"],
            died_tick=row["died_tick"],
            killer_type=row["killer_type"],
            killer_id=row["killer_id"],
        )
