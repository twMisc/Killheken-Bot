import json

import discord
from discord.ext import commands, tasks

import utils

SPONSOR_FILE = 'sponsor.json'
BOT_STATUS_FILE = 'bot_status.json'
TITLES_FILE = 'titles.json'

SPONSOR_PRICE = 80
BOTSTATUS_PRICE = 100
TITLE_PRICE = 150

DEFAULT_BOT_STATUS = "我是帥哥誠"
BOTSTATUS_DURATION_SECONDS = 24 * 3600


def _load_json(path: str, default):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _save_json(path: str, data) -> None:
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _charge_user(user_id: int, cost: int) -> tuple[bool, int]:
    """檢查餘額並在足夠時扣款，回傳 (是否成功, 扣款後或目前餘額)。"""
    current_balance = utils.update_user_coins(user_id, 0)
    if current_balance < cost:
        return False, current_balance
    new_balance = utils.update_user_coins(user_id, -cost)
    return True, new_balance


class SocialSinksCog(commands.Cog):
    """純銷毀社交幣池：贊助下班廣播、租用機器人狀態、購買自訂稱號"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self) -> None:
        if not self.status_expiry_loop.is_running():
            self.status_expiry_loop.start()

    async def cog_unload(self) -> None:
        if self.status_expiry_loop.is_running():
            self.status_expiry_loop.cancel()

    async def _set_playing_status(self, text: str) -> None:
        await self.bot.change_presence(
            status=discord.Status.online,
            activity=discord.Activity(type=discord.ActivityType.playing, name=text),
        )

    @commands.hybrid_command(name='sponsor', description=f'花費 {SPONSOR_PRICE} 幣贊助下一次 18:00 下班廣播台詞')
    @utils.with_lock
    async def sponsor(self, ctx: commands.Context, *, text: str):
        clean_text = " ".join(text.strip().splitlines()).strip()
        if not clean_text or len(clean_text) > 100:
            await ctx.send("❌ 贊助內容不可為空，且長度上限為 100 字！", ephemeral=True)
            return

        current = _load_json(SPONSOR_FILE, {})
        if isinstance(current, dict) and current.get("user_id") and current.get("text"):
            await ctx.send(
                f"❌ 下一次 18:00 廣播已經被 <@{current['user_id']}> 搶先贊助了！請等下一次播出後再預約。",
                ephemeral=True,
            )
            return

        ok, balance = _charge_user(ctx.author.id, SPONSOR_PRICE)
        if not ok:
            await ctx.send(
                f"❌ 餘額不足！贊助廣播需要 **{SPONSOR_PRICE}** 幣，你目前只有 {balance} 幣。",
                ephemeral=True,
            )
            return

        _save_json(
            SPONSOR_FILE,
            {
                "user_id": ctx.author.id,
                "text": clean_text,
                "created_at": utils.get_now().isoformat(),
            },
        )
        await ctx.send(
            f"📢 **贊助預約成功！**（銷毀 {SPONSOR_PRICE} 幣，剩餘 {balance} 幣）\n"
            f"下一次 18:00 下班打卡/抽獎將由 {ctx.author.mention} 贊助播出：\n「{clean_text}」"
        )

    @commands.hybrid_command(name='botstatus', description=f'花費 {BOTSTATUS_PRICE} 幣租用機器人「正在玩」狀態 24 小時')
    @utils.with_lock
    async def botstatus(self, ctx: commands.Context, *, text: str):
        clean_text = " ".join(text.strip().splitlines()).strip()
        if not clean_text or len(clean_text) > 50:
            await ctx.send("❌ 狀態文字不可為空，且長度上限為 50 字！", ephemeral=True)
            return

        now_ts = utils.get_now().timestamp()
        current = _load_json(BOT_STATUS_FILE, {})
        if isinstance(current, dict) and current.get("expires_at", 0) > now_ts:
            remaining = int(current["expires_at"] - now_ts)
            hours, rem = divmod(remaining, 3600)
            minutes = rem // 60
            await ctx.send(
                f"❌ 目前狀態正在由 <@{current.get('user_id')}> 租用中（`{current.get('text')}`），"
                f"還剩 **{hours} 小時 {minutes} 分鐘**才會到期！",
                ephemeral=True,
            )
            return

        ok, balance = _charge_user(ctx.author.id, BOTSTATUS_PRICE)
        if not ok:
            await ctx.send(
                f"❌ 餘額不足！租用機器人狀態需要 **{BOTSTATUS_PRICE}** 幣，你目前只有 {balance} 幣。",
                ephemeral=True,
            )
            return

        expires_at = now_ts + BOTSTATUS_DURATION_SECONDS
        _save_json(
            BOT_STATUS_FILE,
            {
                "user_id": ctx.author.id,
                "text": clean_text,
                "expires_at": expires_at,
            },
        )
        await self._set_playing_status(clean_text)
        await ctx.send(
            f"🎮 **狀態租用成功！**（銷毀 {BOTSTATUS_PRICE} 幣，剩餘 {balance} 幣）\n"
            f"{ctx.author.mention} 已將機器人狀態改為：**正在玩 {clean_text}**（持續 24 小時）"
        )

    @commands.hybrid_command(name='title', description=f'花費 {TITLE_PRICE} 幣購買或更換個人自訂稱號')
    @utils.with_lock
    async def title(self, ctx: commands.Context, *, text: str):
        clean_text = " ".join(text.strip().splitlines()).strip()
        if not clean_text or len(clean_text) > 20:
            await ctx.send("❌ 稱號不可為空，且長度上限為 20 字！", ephemeral=True)
            return

        ok, balance = _charge_user(ctx.author.id, TITLE_PRICE)
        if not ok:
            await ctx.send(
                f"❌ 餘額不足！設定自訂稱號需要 **{TITLE_PRICE}** 幣，你目前只有 {balance} 幣。",
                ephemeral=True,
            )
            return

        titles = _load_json(TITLES_FILE, {})
        titles[str(ctx.author.id)] = clean_text
        _save_json(TITLES_FILE, titles)
        await ctx.send(
            f"🏷️ **稱號設定成功！**（銷毀 {TITLE_PRICE} 幣，剩餘 {balance} 幣）\n"
            f"{ctx.author.mention} 獲得了專屬稱號：**【{clean_text}】**"
        )

    @commands.hybrid_command(name='titles', description='查看伺服器所有人的自訂稱號')
    async def titles(self, ctx: commands.Context):
        titles = _load_json(TITLES_FILE, {})
        if not titles:
            await ctx.send("🏷️ 目前還沒有人購買自訂稱號喔！使用 `/title` 來搶頭香吧。")
            return

        lines = []
        for uid_str, custom_title in titles.items():
            user = self.bot.get_user(int(uid_str))
            name = user.display_name if user else f"User {uid_str}"
            lines.append(f"• **{name}** — 【{custom_title}】")

        embed = discord.Embed(
            title="🏷️ 伺服器稱號牆",
            description="\n".join(lines)[:4000],
            color=discord.Color.teal(),
        )
        await ctx.send(embed=embed)

    @tasks.loop(minutes=15)
    async def status_expiry_loop(self):
        now_ts = utils.get_now().timestamp()
        should_reset = False
        async with utils.data_lock:
            current = _load_json(BOT_STATUS_FILE, {})
            if isinstance(current, dict) and current.get("text") and current.get("expires_at", 0) <= now_ts:
                _save_json(BOT_STATUS_FILE, {})
                should_reset = True

        if should_reset:
            await self._set_playing_status(DEFAULT_BOT_STATUS)

    @status_expiry_loop.before_loop
    async def before_status_expiry_loop(self):
        await self.bot.wait_until_ready()
        now_ts = utils.get_now().timestamp()
        restore_text = None
        async with utils.data_lock:
            current = _load_json(BOT_STATUS_FILE, {})
            if isinstance(current, dict) and current.get("text"):
                if current.get("expires_at", 0) > now_ts:
                    restore_text = current["text"]
                else:
                    _save_json(BOT_STATUS_FILE, {})

        if restore_text:
            await self._set_playing_status(restore_text)


async def setup(bot: commands.Bot):
    await bot.add_cog(SocialSinksCog(bot))
