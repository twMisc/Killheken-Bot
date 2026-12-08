import json

import discord
from discord import app_commands
from discord.ext import commands

import utils

JAPAN_LINKS_FILE = 'japan_links.json'
MAX_NAME_LEN = 50
MAX_CAT_LEN = 30
MAX_URL_LEN = 500
EMBED_FIELD_LIMIT = 1024


def _load_links() -> dict:
    try:
        with open(JAPAN_LINKS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_links(data: dict) -> None:
    with open(JAPAN_LINKS_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _chunk_lines(lines: list[str], limit: int = EMBED_FIELD_LIMIT) -> list[str]:
    """將多行文字安全切分為不超過 Embed 單一欄位上限的區塊。"""
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for line in lines:
        line_len = len(line) + (1 if current else 0)
        if current and current_len + line_len > limit:
            chunks.append("\n".join(current))
            current = [line]
            current_len = len(line)
        else:
            current.append(line)
            current_len += line_len

    if current:
        chunks.append("\n".join(current))
    return chunks


class JapanLinksCog(commands.Cog):
    """日本行實用連結：所有成員皆可新增、更新與移除（資料存於本機 JSON）"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def link_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        links = _load_links()
        choices: list[app_commands.Choice[str]] = []
        for name, info in links.items():
            cat = (info or {}).get("category", "其他")
            label = f"[{cat}] {name}"
            if current.lower() in label.lower():
                choices.append(app_commands.Choice(name=label[:100], value=name[:100]))
        return choices[:25]

    @commands.hybrid_group(name='japan', fallback='links', description='日本行實用連結整理')
    async def japan(self, ctx: commands.Context):
        links = _load_links()
        if not links:
            await ctx.send("🇯🇵 目前還沒有日本行連結喔！使用 `/japan add` 來新增第一個吧。")
            return

        grouped: dict[str, list[str]] = {}
        for name, info in links.items():
            cat = (info or {}).get("category", "其他")
            url = (info or {}).get("url", "")
            safe_name = name.replace("[", "［").replace("]", "］")
            grouped.setdefault(cat, []).append(f"• [{safe_name}]({url})")

        embed = discord.Embed(
            title="🇯🇵 日本行實用連結",
            description=f"共收錄 **{len(links)}** 個連結（可使用 `/japan add` 新增或更新）",
            color=discord.Color.red(),
        )
        field_count = 0
        for cat, lines in grouped.items():
            for idx, chunk in enumerate(_chunk_lines(lines)):
                if field_count >= 25:
                    break
                field_name = cat if idx == 0 else f"{cat} (續)"
                embed.add_field(name=field_name, value=chunk, inline=False)
                field_count += 1

        await ctx.send(embed=embed)

    @japan.command(name='add', description='新增或更新一個日本行實用連結')
    @utils.with_lock
    async def japan_add(
        self,
        ctx: commands.Context,
        name: str,
        url: str,
        category: str = "其他",
    ):
        clean_name = " ".join(name.strip().splitlines()).strip()
        clean_url = url.strip()
        clean_cat = " ".join(category.strip().splitlines()).strip() or "其他"

        if not clean_name or len(clean_name) > MAX_NAME_LEN:
            await ctx.send(f"❌ 名稱不可為空，且上限為 {MAX_NAME_LEN} 字！", ephemeral=True)
            return

        if len(clean_cat) > MAX_CAT_LEN:
            await ctx.send(f"❌ 分類名稱上限為 {MAX_CAT_LEN} 字！", ephemeral=True)
            return

        if (
            not clean_url.startswith(("http://", "https://"))
            or any(ch.isspace() for ch in clean_url)
            or len(clean_url) > MAX_URL_LEN
        ):
            await ctx.send(
                f"❌ 網址必須以 `http://` 或 `https://` 開頭、不可含空白，且上限為 {MAX_URL_LEN} 字元！",
                ephemeral=True,
            )
            return

        links = _load_links()
        is_update = clean_name in links
        links[clean_name] = {
            "url": clean_url,
            "category": clean_cat,
            "added_by": ctx.author.id,
        }
        _save_links(links)

        action = "更新" if is_update else "新增"
        await ctx.send(f"✅ 已{action}日本行連結：**[{clean_cat}] {clean_name}** → <{clean_url}>")

    @japan.command(name='remove', description='移除一個日本行實用連結')
    @app_commands.autocomplete(name=link_autocomplete)
    @utils.with_lock
    async def japan_remove(self, ctx: commands.Context, name: str):
        clean_name = name.strip()
        links = _load_links()

        if clean_name not in links:
            await ctx.send(f"❌ 找不到名為 `{clean_name}` 的連結。", ephemeral=True)
            return

        removed = links.pop(clean_name)
        _save_links(links)
        cat = (removed or {}).get("category", "其他")
        await ctx.send(f"🗑️ 已移除連結：**[{cat}] {clean_name}**")


async def setup(bot: commands.Bot):
    await bot.add_cog(JapanLinksCog(bot))
