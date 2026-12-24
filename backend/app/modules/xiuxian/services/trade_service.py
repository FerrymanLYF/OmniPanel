"""交易服务：买卖与赠送在单个事务内完成，余额、库存与背包不会出现负数或半成品。

规则（docs/项目整体排期表.md M3-05）：
- 读写全部在 repository.transaction()（BEGIN IMMEDIATE）内完成，异常整体回滚；
- 买入校验灵石余额与库存，卖出/赠送校验背包数量，违规抛 TradeError（接口转 400）；
- 买卖价格来自 content/shops.json，卖出按半价回收（最低 1 灵石）；
- 每笔交易写一条 trade 事件，payload 含方向、数量与结算后余额。
"""

from __future__ import annotations

from app.modules.xiuxian.models.xiuxian import InventoryEntry, ShopStock
from app.modules.xiuxian.repositories.xiuxian_repository import XiuxianRepository
from app.modules.xiuxian.services.content_loader import load_shops
from app.modules.xiuxian.services.inventory_service import InventoryService
from app.modules.xiuxian.services.relation_service import RelationService

DIRECTIONS = ("buy", "sell", "gift")
GIFT_RELATION_DELTA = 2
SELL_RATIO = 2


class TradeError(ValueError):
    """交易规则违规（余额不足、库存不足、背包不足、方向非法等）。"""


class TradeService:
    """交易领域服务：所有数值结算都在服务端完成。"""

    def __init__(
        self,
        repository: XiuxianRepository,
        inventory_service: InventoryService,
        events=None,
    ) -> None:
        self.repository = repository
        self.inventory_service = inventory_service
        self.relation_service = RelationService(repository)
        if events is None:
            from app.modules.xiuxian.services.event_service import EventService

            events = EventService(repository)
        self.events = events

    # ------------------------------------------------------------------ 内容
    def sync_content(self) -> int:
        """把 content/shops.json 同步到 shop_stock 表，返回同步的商店数。"""
        entries = load_shops()
        for shop in entries:
            for row in shop["stock"]:
                self.repository.seed_shop_stock(
                    ShopStock(
                        npc_id=shop["npc_id"],
                        item_id=row["item_id"],
                        price=int(row["price"]),
                        stock=int(row["stock"]),
                    )
                )
        return len(entries)

    # ------------------------------------------------------------------ 查询
    def shop_view(self, npc_id: str) -> dict | None:
        """商店视图：NPC 不存在返回 None。"""
        npc = self.repository.get_npc(npc_id)
        if npc is None:
            return None
        items = []
        for entry in self.repository.list_shop_stock(npc_id):
            item = self.repository.get_item(entry.item_id)
            if item is None:
                continue
            items.append(
                {
                    "item_id": item.id,
                    "name": item.name,
                    "kind": item.kind,
                    "description": item.description,
                    "price": entry.price,
                    "stock": entry.stock,
                }
            )
        return {"npc_id": npc.id, "name": npc.name, "items": items}

    # ------------------------------------------------------------------ 交易
    def trade(
        self,
        player_id: str,
        npc_id: str,
        item_id: str,
        quantity: int,
        direction: str,
    ) -> dict | None:
        """执行一笔交易；玩家不存在返回 None，规则违规抛 TradeError。"""
        if direction not in DIRECTIONS:
            raise TradeError(f"不支持的交易方向：{direction}")
        if quantity <= 0:
            raise TradeError("数量必须为正整数")

        with self.repository.transaction():
            player = self.repository.get_player(player_id)
            if player is None:
                return None
            npc = self.repository.get_npc(npc_id)
            if npc is None:
                raise TradeError("NPC 不存在")
            if npc.status != "alive":
                raise TradeError("对方已经不在了")
            item = self.repository.get_item(item_id)
            if item is None:
                raise TradeError(f"物品不存在：{item_id}")

            if direction == "buy":
                return self._buy(player, npc_id, item, quantity)
            if direction == "sell":
                return self._sell(player, npc_id, item, quantity)
            return self._gift(player, npc_id, item, quantity)

    def _buy(self, player, npc_id: str, item, quantity: int) -> dict:
        stock = self.repository.get_shop_stock(npc_id, item.id)
        if stock is None:
            raise TradeError(f"{item.name} 本店不出售")
        if stock.stock < quantity:
            raise TradeError(f"{item.name} 库存不足")
        cost = stock.price * quantity
        if player.spirit_stones < cost:
            raise TradeError("灵石不足")

        player.spirit_stones -= cost
        stock.stock -= quantity
        self.repository.save_player(player)
        self.repository.save_shop_stock(stock)
        entry = self.inventory_service.grant(
            player.id, item.id, quantity, silent=True
        )
        self.events.emit(
            "trade",
            {
                "player_id": player.id,
                "npc_id": npc_id,
                "item_id": item.id,
                "direction": "buy",
                "quantity": quantity,
                "spirit_stones": player.spirit_stones,
                "stock": stock.stock,
            },
            player_id=player.id,
        )
        return {
            "ok": True,
            "direction": "buy",
            "spirit_stones": player.spirit_stones,
            "stock": stock.stock,
            "inventory_quantity": entry.quantity,
            "message": f"买入 {item.name} ×{quantity}，花费 {cost} 灵石",
        }

    def _sell(self, player, npc_id: str, item, quantity: int) -> dict:
        entry = self._require_inventory(player.id, item, quantity)
        stock = self.repository.get_shop_stock(npc_id, item.id) or ShopStock(
            npc_id=npc_id, item_id=item.id, price=1, stock=0
        )
        payout = max(1, stock.price // SELL_RATIO) * quantity

        remaining = entry.quantity - quantity
        self.repository.save_inventory_entry(
            InventoryEntry(
                player_id=player.id, item_id=item.id, quantity=remaining
            )
        )
        stock.stock += quantity
        self.repository.save_shop_stock(stock)
        player.spirit_stones += payout
        self.repository.save_player(player)
        self.events.emit(
            "trade",
            {
                "player_id": player.id,
                "npc_id": npc_id,
                "item_id": item.id,
                "direction": "sell",
                "quantity": quantity,
                "spirit_stones": player.spirit_stones,
                "stock": stock.stock,
            },
            player_id=player.id,
        )
        return {
            "ok": True,
            "direction": "sell",
            "spirit_stones": player.spirit_stones,
            "stock": stock.stock,
            "inventory_quantity": remaining,
            "message": f"卖出 {item.name} ×{quantity}，获得 {payout} 灵石",
        }

    def _gift(self, player, npc_id: str, item, quantity: int) -> dict:
        entry = self._require_inventory(player.id, item, quantity)
        remaining = entry.quantity - quantity
        self.repository.save_inventory_entry(
            InventoryEntry(
                player_id=player.id, item_id=item.id, quantity=remaining
            )
        )
        self.repository.add_npc_item(
            npc_id,
            item.id,
            quantity=quantity,
            slot="carry",
            concealed=True,
            giver_player_id=player.id,
        )
        relation = self.relation_service.apply_delta(
            player.id, npc_id, GIFT_RELATION_DELTA
        )
        self.events.emit(
            "trade",
            {
                "player_id": player.id,
                "npc_id": npc_id,
                "item_id": item.id,
                "direction": "gift",
                "quantity": quantity,
                "relation_value": relation.value,
            },
            player_id=player.id,
        )
        return {
            "ok": True,
            "direction": "gift",
            "spirit_stones": player.spirit_stones,
            "stock": 0,
            "inventory_quantity": remaining,
            "message": f"把 {item.name} ×{quantity} 赠予对方，关系提升",
        }

    def _require_inventory(self, player_id: str, item, quantity: int):
        entry = self.repository.get_inventory_entry(player_id, item.id)
        if entry is None or entry.quantity < quantity:
            raise TradeError("背包数量不足")
        return entry
