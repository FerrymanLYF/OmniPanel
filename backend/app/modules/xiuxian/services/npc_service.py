"""修仙领域服务：新手村玩家与 NPC 种子、附近查询（M1 对话闭环的数据基础）。

种子数据全部来自 content/{player,npcs}.json，调整内容无需改服务代码；
加载与校验由 content_loader 负责，配置错误在启动阶段即失败。
"""

from __future__ import annotations

from app.modules.xiuxian.models.xiuxian import Npc, Player
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.content_loader import load_npcs, load_player


class NpcService:
    """只依赖仓储协议；后续接入 LLM 叙事时通过控制器/接口组合，不在本服务内调用 LLM。"""

    def __init__(self, repository: XiuxianRepository) -> None:
        self.repository = repository

    def ensure_seed(self) -> None:
        """幂等种子：写入配置 NPC/玩家，并清理不在当前剧情内容中的旧 NPC。"""
        self.ensure_player_seed()
        for entry in load_npcs():
            existing = self.repository.get_npc(entry["id"])
            if existing is None:
                self.repository.save_npc(Npc(**entry))
        self.sync_cast()

    def sync_cast(self) -> int:
        """删除不在当前内容配置中的旧 NPC（连带关系/对话/挂念/观察记录），返回清理数量。"""
        valid_ids = {entry["id"] for entry in load_npcs()}
        removed = 0
        for npc in self.repository.list_npcs():
            if npc.id not in valid_ids:
                self.repository.delete_npc_cascade(npc.id)
                removed += 1
        return removed

    def ensure_player_seed(self) -> None:
        """幂等玩家种子：仅当玩家不存在时写入配置玩家，不覆盖已有玩家。"""
        seed = Player(**load_player())
        if self.repository.get_player(seed.id) is None:
            self.repository.save_player(seed)
        else:
            # V3 内容迁移：默认主角同步为陈平的身份与体弱初始状态（保留进度字段）
            existing = self.repository.get_player(seed.id)
            if existing is not None and existing.name != seed.name:
                existing.name = seed.name
                self.repository.save_player(existing)

    def sync_stats(self) -> int:
        """把内容里的生命/战斗属性与静态设定同步到已存在 NPC。

        覆盖 max_hp/attack/defense/realm/profile，保留运行时 hp、位置、目标与死亡状态，
        避免内容调整把已死亡 NPC 复活或把残血 NPC 补满。
        """
        updated = 0
        for entry in load_npcs():
            npc = self.repository.get_npc(entry["id"])
            if npc is None:
                continue
            max_hp = int(entry.get("max_hp", npc.max_hp))
            npc.max_hp = max_hp
            npc.hp = min(npc.hp, max_hp)
            npc.attack = int(entry.get("attack", npc.attack))
            npc.defense = int(entry.get("defense", npc.defense))
            if entry.get("realm"):
                npc.realm = str(entry["realm"])
            if isinstance(entry.get("profile"), dict):
                npc.profile = dict(entry["profile"])
            self.repository.save_npc(npc)
            updated += 1
        return updated

    def list_npcs(self) -> list[Npc]:
        return self.repository.list_npcs()

    def get_npc(self, npc_id: str) -> Npc | None:
        return self.repository.get_npc(npc_id)

    def nearby(self, player: Player, radius: int = 2) -> list[Npc]:
        """按切比雪夫距离返回玩家附近 NPC，供后续地图/列表交互使用。"""
        return [
            npc
            for npc in self.repository.list_npcs()
            if max(abs(npc.x - player.x), abs(npc.y - player.y)) <= radius
        ]
