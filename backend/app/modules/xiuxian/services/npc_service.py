"""NPC 程序层领域服务：新手村 NPC 种子与附近查询（M1 对话闭环的数据基础）。"""

from __future__ import annotations

from app.modules.xiuxian.models.xiuxian import Npc, Player
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository

DEFAULT_NPCS = [
    Npc(
        id="npc_qinghe",
        name="青禾",
        role="丹房学徒",
        x=4,
        y=3,
        current_goal="守着丹炉等开炉",
        personality="话少，做事专注，不喜欢被打扰",
    ),
    Npc(
        id="npc_shibo",
        name="石伯",
        role="守村武师",
        x=2,
        y=5,
        current_goal="沿村口巡逻",
        personality="嗓门大，讲规矩，对陌生人警惕",
    ),
    Npc(
        id="npc_liuniang",
        name="柳娘",
        role="药田管事",
        x=6,
        y=6,
        current_goal="清点今日采药收成",
        personality="温和健谈，喜欢打听消息",
    ),
]


class NpcService:
    """只依赖仓储协议；后续接入 LLM 叙事时通过控制器/接口组合，不在本服务内调用 LLM。"""

    def __init__(self, repository: XiuxianRepository) -> None:
        self.repository = repository

    def ensure_seed(self) -> None:
        """幂等种子：仅当 NPC 表为空时写入新手村默认 NPC。"""
        already_seeded = bool(self.repository.list_npcs())
        if already_seeded:
            return
        for npc in DEFAULT_NPCS:
            self.repository.save_npc(npc)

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
