"""修仙领域服务：新手村玩家与 NPC 种子、附近查询（M1 对话闭环的数据基础）。"""

from __future__ import annotations

from app.modules.xiuxian.models.xiuxian import Npc, Player
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository

DEFAULT_PLAYER = Player(
    id="player_default",
    name="林越",
    x=1,
    y=1,
    realm="炼气一层",
    stats={"str": 50, "agi": 50, "spi": 50, "luk": 50},
    conditions=[],
    task_progress=0,
)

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
        """幂等种子：NPC 表为空时写入默认 NPC，玩家不存在时写入默认玩家。"""
        self.ensure_player_seed()
        already_seeded = bool(self.repository.list_npcs())
        if already_seeded:
            return
        for npc in DEFAULT_NPCS:
            self.repository.save_npc(npc)

    def ensure_player_seed(self) -> None:
        """幂等玩家种子：仅当玩家不存在时写入默认玩家，不覆盖已有玩家。"""
        if self.repository.get_player(DEFAULT_PLAYER.id) is None:
            self.repository.save_player(DEFAULT_PLAYER)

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
