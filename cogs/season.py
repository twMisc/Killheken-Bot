import datetime
import json
import random

import discord
from discord.ext import commands, tasks

import utils


def _load_json(path: str, default):
    return utils._load_json(path, default)


def _save_json(path: str, data) -> None:
    utils._save_json(path, data)


class SeasonCog(commands.Cog):
    """Season 2 貨幣改革、名人堂與樂透便利功能"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self) -> None:
        if not self.auto_buy_lotto_task.is_running():
            self.auto_buy_lotto_task.start()

    async def cog_unload(self) -> None:
        if self.auto_buy_lotto_task.is_running():
            self.auto_buy_lotto_task.cancel()

    def _compute_s1_migration(self) -> tuple[list[dict], int]:
        """計算 Season 1 總資產排行與對應的 Season 2 起始獎勵。"""
        coins = _load_json(utils.COIN_FILE, {})
        bank = _load_json(utils.FIXED_DEPOSIT_FILE, {})

        all_uids = set(coins.keys()) | set(bank.keys())
        combined: list[tuple[str, int, int, int]] = []
        for uid in all_uids:
            wallet = int(coins.get(uid, 0))
            principal = int((bank.get(uid) or {}).get("principal", 0))
            total = wallet + principal
            combined.append((uid, total, wallet, principal))

        combined.sort(key=lambda item: (item[1], item[2]), reverse=True)

        entries: list[dict] = []
        s1_total_supply = 0
        for idx, (uid, total, wallet, principal) in enumerate(combined):
            s1_total_supply += total
            if total <= 0:
                s2_bonus = 0
            elif idx < len(utils.SEASON2_RANK_BONUSES):
                s2_bonus = utils.SEASON2_RANK_BONUSES[idx]
            else:
                s2_bonus = utils.SEASON2_DEFAULT_BONUS

            entries.append(
                {
                    "user_id": uid,
                    "rank": idx + 1,
                    "s1_total": total,
                    "s1_wallet": wallet,
                    "s1_bank": principal,
                    "s2_bonus": s2_bonus,
                }
            )
        return entries, s1_total_supply

    def _buy_random_tickets(self, user_id: int, target_total: int) -> tuple[list[int], int, int, int]:
        """替玩家補齊隨機樂透號碼至 target_total 張。

        Returns:
            (chosen_numbers, new_balance, current_pot, existing_count)
        """
        uid_str = str(user_id)
        coins = _load_json(utils.COIN_FILE, {})
        current_balance = int(coins.get(uid_str, 0))
        lotto_data = utils.get_lotto_data()
        existing = lotto_data["tickets"].setdefault(uid_str, [])

        capped_target = min(target_total, utils.LOTTO_MAX_TICKETS)
        needed = max(0, capped_target - len(existing))
        if needed == 0:
            return [], current_balance, lotto_data["pot"], len(existing)

        affordable = current_balance // utils.LOTTO_PRICE
        available = [n for n in range(1, utils.LOTTO_MAX_NUM + 1) if n not in existing]
        buy_count = min(needed, affordable, len(available))
        if buy_count <= 0:
            return [], current_balance, lotto_data["pot"], len(existing)

        chosen = sorted(random.sample(available, buy_count))
        existing.extend(chosen)
        new_balance = utils.update_user_coins(user_id, -(buy_count * utils.LOTTO_PRICE))
        lotto_data["pot"] += buy_count * utils.LOTTO_TO_POT
        utils.save_lotto_data(lotto_data)
        return chosen, new_balance, lotto_data["pot"], len(existing)

    def _format_user_name(self, uid_str: str) -> str:
        user = self.bot.get_user(int(uid_str))
        return user.display_name if user else f"User {uid_str}"

    @commands.hybrid_command(name='start_season2', description='[管理員] 封存 S1 名人堂並發放 S2 起始新折成幣')
    @commands.is_owner()
    @commands.dm_only()
    @utils.with_lock
    async def start_season2(self, ctx: commands.Context, confirm: bool = False):
        hof = utils.get_hall_of_fame()
        s1 = hof.get("season_1")
        is_resuming = isinstance(s1, dict) and s1.get("completed") is False and bool(s1.get("rankings"))
        already_done = isinstance(s1, dict) and not is_resuming

        if confirm and already_done:
            await ctx.send("❌ `hall_of_fame.json` 已存在 `season_1` 紀錄，禁止重複執行貨幣改革！")
            return

        if is_resuming:
            entries = s1["rankings"]
            s1_total_supply = s1.get("total_supply", sum(e["s1_total"] for e in entries))
        else:
            entries, s1_total_supply = self._compute_s1_migration()

        if not entries:
            await ctx.send("❌ 目前沒有任何玩家金幣紀錄，無法執行改革。")
            return

        if not confirm:
            lines = []
            for entry in entries:
                name = self._format_user_name(entry["user_id"])
                lines.append(
                    f"**#{entry['rank']} {name}** (`{entry['user_id']}`): "
                    f"S1 總資產 **{entry['s1_total']:,}** 舊幣 → S2 起始 **{entry['s2_bonus']}** 新幣"
                )
            embed = discord.Embed(
                title="🧪 Season 2 貨幣改革預覽 (Dry Run)",
                description="\n".join(lines)[:4000],
                color=discord.Color.orange(),
            )
            embed.add_field(name="S1 總流通量", value=f"{s1_total_supply:,} 舊折成幣", inline=True)
            embed.add_field(
                name="S2 總起始發行",
                value=f"{sum(e['s2_bonus'] for e in entries):,} 新折成幣",
                inline=True,
            )
            if already_done:
                footer = "⚠️ 注意：season_1 已存在於名人堂中。"
            elif is_resuming:
                footer = "⚠️ 偵測到上次中斷的遷移快照，執行 /start_season2 confirm:True 將從快照安全續跑完成。"
            else:
                footer = "確認無誤後請執行 /start_season2 confirm:True"
            embed.set_footer(text=footer)
            await ctx.send(embed=embed)
            return

        if not is_resuming:
            backup_snapshot = {
                "backed_up_at": utils.get_now().isoformat(),
                "files": {
                    utils.COIN_FILE: _load_json(utils.COIN_FILE, {}),
                    utils.FIXED_DEPOSIT_FILE: _load_json(utils.FIXED_DEPOSIT_FILE, {}),
                    utils.LOTTO_FILE: utils.get_lotto_data(),
                    utils.GAMBLE_STATS_FILE: _load_json(utils.GAMBLE_STATS_FILE, {}),
                    utils.BUFFS_FILE: _load_json(utils.BUFFS_FILE, {}),
                },
            }
            _save_json(utils.SEASON1_BACKUP_FILE, backup_snapshot)

            hof["season_1"] = {
                "archived_at": utils.get_now().isoformat(),
                "total_supply": s1_total_supply,
                "rankings": entries,
                "completed": False,
            }
            utils.save_hall_of_fame(hof)

        new_coins = {entry["user_id"]: entry["s2_bonus"] for entry in entries}
        _save_json(utils.COIN_FILE, new_coins)
        _save_json(utils.FIXED_DEPOSIT_FILE, {})
        utils.save_lotto_data({"pot": 0, "tickets": {}})
        _save_json(utils.GAMBLE_STATS_FILE, {})
        _save_json(utils.BUFFS_FILE, {})

        hof["season_1"]["completed"] = True
        hof["season_1"]["completed_at"] = utils.get_now().isoformat()
        utils.save_hall_of_fame(hof)

        resume_note = "（從上次中斷的快照續跑完成）" if is_resuming else ""
        await ctx.send(
            f"✅ **Season 2「新折成幣」貨幣改革已完成！**{resume_note}\n"
            f"• 已備份原始 S1 資料至 `{utils.SEASON1_BACKUP_FILE}`，並封存名人堂（總計 `{s1_total_supply:,}` 舊幣）至 `{utils.HALL_OF_FAME_FILE}`。\n"
            f"• 已重設 `{utils.COIN_FILE}` 並發放共 `{sum(new_coins.values()):,}` 新折成幣。\n"
            f"• 已清空定存、樂透獎池、賭博統計與舊版 Buff 狀態。"
        )

    @commands.hybrid_command(name='halloffame', description='查看 Season 1 舊折成幣名人堂')
    async def halloffame(self, ctx: commands.Context):
        hof = utils.get_hall_of_fame()
        s1 = hof.get("season_1")
        if not s1 or not s1.get("rankings"):
            await ctx.send("🏛️ Season 1 名人堂尚未封存（等待新折成幣改革啟動）。")
            return

        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        lines = []
        for entry in s1["rankings"]:
            rank = entry["rank"]
            prefix = medals.get(rank, f"`#{rank}`")
            name = self._format_user_name(entry["user_id"])
            lines.append(f"{prefix} **{name}** — **{entry['s1_total']:,}** 舊折成幣")

        embed = discord.Embed(
            title="🏛️ Season 1 舊折成幣名人堂",
            description="\n".join(lines)[:4000],
            color=discord.Color.gold(),
        )
        embed.add_field(
            name="S1 伺服器總流通量",
            value=f"**{s1.get('total_supply', 0):,}** 舊折成幣",
            inline=False,
        )
        await ctx.send(embed=embed)

    @commands.hybrid_command(name='lotto_max', description='一鍵隨機買滿今日大樂透張數')
    @utils.with_lock
    async def lotto_max(self, ctx: commands.Context):
        chosen, new_balance, current_pot, total_count = self._buy_random_tickets(
            ctx.author.id, utils.LOTTO_MAX_TICKETS
        )
        if not chosen:
            if total_count >= utils.LOTTO_MAX_TICKETS:
                await ctx.send(
                    f"❌ 你今天已經買滿 {utils.LOTTO_MAX_TICKETS} 張彩券囉！",
                    ephemeral=True,
                )
            else:
                await ctx.send(
                    f"❌ 餘額不足！每張彩券需要 {utils.LOTTO_PRICE} 幣。",
                    ephemeral=True,
                )
            return

        nums_str = ", ".join(f"**{n}**" for n in chosen)
        cost = len(chosen) * utils.LOTTO_PRICE
        await ctx.send(
            f"🎟️ 隨機買了 **{len(chosen)}** 張彩券（花費 {cost} 幣）：{nums_str}\n"
            f"目前獎金池累積 **{current_pot}** 幣！(剩餘餘額: {new_balance} 幣)"
        )

    @commands.hybrid_command(name='lotto_auto', description='設定每日 20:55 自動買大樂透張數 (0 = 關閉)')
    @utils.with_lock
    async def lotto_auto(self, ctx: commands.Context, tickets: int = utils.LOTTO_MAX_TICKETS):
        if tickets < 0 or tickets > utils.LOTTO_MAX_TICKETS:
            await ctx.send(
                f"❌ 張數必須介於 0 到 {utils.LOTTO_MAX_TICKETS} 之間（0 代表關閉自動購買）。",
                ephemeral=True,
            )
            return

        auto_data = utils.get_lotto_auto()
        uid_str = str(ctx.author.id)
        if tickets == 0:
            auto_data.pop(uid_str, None)
            utils.save_lotto_auto(auto_data)
            await ctx.send("🔕 已關閉每日自動購買大樂透。", ephemeral=True)
            return

        auto_data[uid_str] = tickets
        utils.save_lotto_auto(auto_data)
        await ctx.send(
            f"🤖 已設定每日 **20:55** 自動補齊大樂透至 **{tickets}** 張（每張 {utils.LOTTO_PRICE} 幣，餘額不足時自動跳過）。",
            ephemeral=True,
        )

    @tasks.loop(time=datetime.time(hour=20, minute=55, tzinfo=utils.TAIPEI_TZ))
    @utils.with_lock
    async def auto_buy_lotto_task(self):
        auto_data = utils.get_lotto_auto()
        if not auto_data:
            return
        for uid_str, target in auto_data.items():
            try:
                target_count = int(target)
                if target_count > 0:
                    self._buy_random_tickets(int(uid_str), target_count)
            except (ValueError, TypeError):
                continue

    @auto_buy_lotto_task.before_loop
    async def before_auto_buy(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(SeasonCog(bot))
