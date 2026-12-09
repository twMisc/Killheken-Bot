import json
import os
import random
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import utils

GACHA_STATE_FILE = 'gacha_state.json'
GACHA_PRICE = 100
GACHA_DAILY_PAID_CAP = 2

RARITY_RATES = (
    ("SSR", 0.08),
    ("SR", 0.25),
    ("R", 0.67),
)

RARITY_COLORS = {
    "SSR": discord.Color.gold(),
    "SR": discord.Color.purple(),
    "R": discord.Color.blue(),
}

P_CARDS = {
    "SSR": ["p_101", "p_102"],
    "SR": ["p_201", "p_202"],
    "R": ["p_301", "p_302", "p_303"],
}

ALL_P_CARDS: list[tuple[str, str]] = [
    (code, rarity)
    for rarity in ("SSR", "SR", "R")
    for code in P_CARDS[rarity]
]
P_CARD_RARITY = {code: rarity for code, rarity in ALL_P_CARDS}
P_CARD_SET = set(P_CARD_RARITY.keys())

ITEM_NAMES: dict[str, str] = {}
try:
    with open('p_cards.json', 'r', encoding='utf-8') as f:
        p_card_names = json.load(f)
        ITEM_NAMES.update(p_card_names)
except (FileNotFoundError, json.JSONDecodeError) as e:
    print(f"Warning: failed to load p_cards.json ({e}). P-cards will show default names.")


def _load_gacha_states() -> dict:
    try:
        with open(GACHA_STATE_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_gacha_states(data: dict) -> None:
    with open(GACHA_STATE_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _get_user_state(data: dict, user_id: int, today_str: str) -> dict:
    uid_str = str(user_id)
    state = data.setdefault(uid_str, {"tickets": 0, "paid_date": today_str, "paid_today": 0})
    state.setdefault("tickets", 0)
    if state.get("paid_date") != today_str:
        state["paid_date"] = today_str
        state["paid_today"] = 0
    return state


def _display_name(card_code: str) -> str:
    return ITEM_NAMES.get(card_code, f"🔒 [{card_code}]")


def _get_user_balance(user_id: int) -> int:
    try:
        with open(utils.COIN_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return int(data.get(str(user_id), 0))
    except (FileNotFoundError, json.JSONDecodeError, ValueError, TypeError):
        return 0


class GachaCog(commands.Cog):
    """P 卡梗圖轉蛋機：靠 18:00 免費抽卡券與每日限額抽卡收集"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    def roll_p_card(self) -> tuple[str, str]:
        """抽取一張 P 卡，回傳 (卡片代碼, 稀有度)。"""
        roll = random.random()
        cumulative = 0.0
        rarity = "R"
        for r_name, prob in RARITY_RATES:
            cumulative += prob
            if roll < cumulative:
                rarity = r_name
                break
        item = random.choice(P_CARDS[rarity])
        return item, rarity

    @commands.Cog.listener("on_daily_win")
    async def handle_daily_win(self, user_id: int, event_type: str, reason: str, channel_id: int):
        today_str = utils.get_now().strftime('%Y-%m-%d')
        async with utils.data_lock:
            states = _load_gacha_states()
            user_state = _get_user_state(states, user_id, today_str)
            user_state["tickets"] += 1
            total_tickets = user_state["tickets"]
            _save_gacha_states(states)

        channel = self.bot.get_channel(channel_id)
        if channel is not None:
            await channel.send(f"🎟️ <@{user_id}> 額外獲得 **1** 張免費抽卡券！(目前持有: {total_tickets} 張)")

    @commands.hybrid_command(name='gacha', description=f'進行梗圖轉蛋單抽！(優先使用免費抽卡券，或花費 {GACHA_PRICE} 幣，每日付費上限 {GACHA_DAILY_PAID_CAP} 次)')
    @utils.with_lock
    async def gacha(self, ctx: commands.Context, use_ticket: bool = True):
        user_id = ctx.author.id
        today_str = utils.get_now().strftime('%Y-%m-%d')
        states = _load_gacha_states()
        user_state = _get_user_state(states, user_id, today_str)

        paid_cost = 0
        used_ticket = False

        if use_ticket and user_state["tickets"] > 0:
            user_state["tickets"] -= 1
            used_ticket = True
        else:
            if user_state["paid_today"] >= GACHA_DAILY_PAID_CAP:
                hint = f"（你身上還有 {user_state['tickets']} 張免費抽卡券可使用）" if user_state["tickets"] > 0 else ""
                await ctx.send(
                    f"❌ 今天付費抽卡已達上限 ({GACHA_DAILY_PAID_CAP} 次)！請明天再來或透過 18:00 活動賺取免費抽卡券。{hint}",
                    ephemeral=True,
                )
                return

            current_balance = _get_user_balance(user_id)
            if current_balance < GACHA_PRICE:
                await ctx.send(
                    f"❌ 餘額不足！單抽需要 {GACHA_PRICE} 新折成幣（目前餘額: {current_balance} 幣，免費抽卡券: {user_state['tickets']} 張）。",
                    ephemeral=True,
                )
                return

            utils.update_user_coins(user_id, -GACHA_PRICE)
            user_state["paid_today"] += 1
            paid_cost = GACHA_PRICE

        _save_gacha_states(states)

        item, rarity = self.roll_p_card()
        inventory = utils.get_inventory(user_id)
        prev_count = inventory["passives"].get(item, 0)
        is_new = prev_count == 0
        inventory["passives"][item] = prev_count + 1
        utils.save_inventory(user_id, inventory)

        rarity_icon = {"SSR": "✨", "SR": "⭐", "R": "⚪"}[rarity]
        new_badge = " 🆕 **NEW!**" if is_new else f" (累計 x{prev_count + 1})"
        cost_text = "🎟️ 免費抽卡券 x1" if used_ticket else f"💰 {paid_cost} 新折成幣"
        color = RARITY_COLORS[rarity]

        embed = discord.Embed(
            title="🎰 折成梗圖轉蛋機",
            description=f"消耗: **{cost_text}**",
            color=color,
        )
        embed.add_field(
            name="抽中結果",
            value=f"{rarity_icon} **{rarity}** [P卡] {_display_name(item)}{new_badge}",
            inline=False,
        )
        embed.set_footer(
            text=f"剩餘免費抽卡券: {user_state['tickets']} 張 | 今日付費抽卡: {user_state['paid_today']}/{GACHA_DAILY_PAID_CAP}"
        )

        image_path = f"images/{item}.webp"
        if os.path.exists(image_path):
            file = discord.File(image_path, filename=f"{item}.webp")
            embed.set_image(url=f"attachment://{item}.webp")
            await ctx.send(embed=embed, file=file)
        else:
            await ctx.send(embed=embed)

    async def album_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        inventory = utils.get_inventory(interaction.user.id)
        passives = inventory.get("passives", {})
        choices: list[app_commands.Choice[str]] = []
        for code, rarity in ALL_P_CARDS:
            count = passives.get(code, 0)
            if count <= 0:
                continue
            label = f"[{rarity}] {_display_name(code)} (x{count})"
            if current.lower() in label.lower() or current.lower() in code.lower():
                choices.append(app_commands.Choice(name=label[:100], value=code))
        return choices[:25]

    @commands.hybrid_command(name='album', description='查看梗圖收集圖鑑，或指定已解鎖卡片在頻道公開炫耀！')
    @app_commands.autocomplete(card=album_autocomplete)
    @utils.with_lock
    async def album(self, ctx: commands.Context, *, card: Optional[str] = None):
        user_id = ctx.author.id
        inventory = utils.get_inventory(user_id)
        passives = inventory.get("passives", {})

        if card is not None:
            query = card.strip()
            matched_code = None
            for code, _ in ALL_P_CARDS:
                if query == code or query == _display_name(code):
                    matched_code = code
                    break

            if not matched_code or passives.get(matched_code, 0) <= 0:
                await ctx.send("❌ 找不到該卡片，或你尚未解鎖這張梗圖卡片！", ephemeral=True)
                return

            rarity = P_CARD_RARITY[matched_code]
            count = passives[matched_code]
            embed = discord.Embed(
                title=f"🖼️ {_display_name(matched_code)}",
                description=f"擁有者: {ctx.author.mention} | 稀有度: **{rarity}** | 累計抽中: **x{count}**",
                color=RARITY_COLORS[rarity],
            )
            image_path = f"images/{matched_code}.webp"
            if os.path.exists(image_path):
                file = discord.File(image_path, filename=f"{matched_code}.webp")
                embed.set_image(url=f"attachment://{matched_code}.webp")
                await ctx.send(embed=embed, file=file)
            else:
                await ctx.send(embed=embed)
            return

        today_str = utils.get_now().strftime('%Y-%m-%d')
        states = _load_gacha_states()
        user_state = _get_user_state(states, user_id, today_str)

        unlocked_count = sum(1 for code, _ in ALL_P_CARDS if passives.get(code, 0) > 0)
        lines: list[str] = []
        for code, rarity in ALL_P_CARDS:
            count = passives.get(code, 0)
            if count > 0:
                lines.append(f"🏆 **[{rarity}]** {_display_name(code)} (x{count})")
            else:
                lines.append(f"🔒 **[{rarity}]** ???")

        embed = discord.Embed(
            title=f"📖 {ctx.author.display_name} 的梗圖圖鑑",
            description=f"收集進度：**{unlocked_count} / {len(ALL_P_CARDS)}** 張\n🎟️ 免費抽卡券：**{user_state['tickets']}** 張",
            color=discord.Color.green(),
        )
        embed.add_field(name="卡片清單", value="\n".join(lines), inline=False)
        embed.set_footer(text="提示：輸入 /album card:<卡片> 可將已解鎖梗圖貼到頻道公開分享！")
        await ctx.send(embed=embed, ephemeral=True)

    @commands.hybrid_command(name='inventory', description='查看你的免費抽卡券與 P 卡成就收藏')
    @utils.with_lock
    async def inventory(self, ctx: commands.Context):
        user_id = ctx.author.id
        today_str = utils.get_now().strftime('%Y-%m-%d')
        states = _load_gacha_states()
        user_state = _get_user_state(states, user_id, today_str)
        inventory = utils.get_inventory(user_id)
        passives = inventory.get("passives", {})

        unlocked_lines = [
            f"🏆 **[{rarity}]** {_display_name(code)} (x{passives[code]})"
            for code, rarity in ALL_P_CARDS
            if passives.get(code, 0) > 0
        ]

        embed = discord.Embed(
            title=f"🎒 {ctx.author.display_name} 的轉蛋背包",
            color=discord.Color.green(),
        )
        embed.add_field(
            name="🎟️ 抽卡券與額度",
            value=(
                f"免費抽卡券：**{user_state['tickets']}** 張\n"
                f"今日付費抽卡：**{user_state['paid_today']} / {GACHA_DAILY_PAID_CAP}** 次"
            ),
            inline=False,
        )
        embed.add_field(
            name=f"🏆 已收集梗圖卡 ({len(unlocked_lines)}/{len(ALL_P_CARDS)})",
            value="\n".join(unlocked_lines) if unlocked_lines else "尚未解鎖任何梗圖卡...",
            inline=False,
        )
        await ctx.send(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(GachaCog(bot))
