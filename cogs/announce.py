from pathlib import Path
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

ANNOUNCE_DIR = Path("announcements")
DEFAULT_CHANNEL_ID = 461180385972322306
ALLOWED_SUFFIXES = {".txt", ".md"}
DISCORD_MSG_LIMIT = 2000


def _resolve_file(filename: str, base_dir: Optional[Path] = None) -> Optional[Path]:
    """安全解析 announcements/ 目錄內的 .txt/.md 檔案，阻擋路徑穿越。"""
    name = filename.strip()
    if not name or name.startswith(("/", "\\")) or Path(name).is_absolute():
        return None

    root = (base_dir or ANNOUNCE_DIR).resolve()
    raw_path = Path(name)

    if raw_path.suffix:
        if raw_path.suffix.lower() not in ALLOWED_SUFFIXES:
            return None
        candidates = [raw_path]
    else:
        candidates = [Path(f"{name}{ext}") for ext in (".txt", ".md")]

    for rel in candidates:
        try:
            resolved = (root / rel).resolve()
        except (ValueError, OSError):
            return None
        if resolved.is_relative_to(root) and resolved.is_file():
            return resolved
    return None


def _list_announcement_files(base_dir: Optional[Path] = None) -> list[Path]:
    target_dir = base_dir or ANNOUNCE_DIR
    if not target_dir.is_dir():
        return []
    files = [
        p
        for p in sorted(target_dir.iterdir())
        if p.is_file() and p.suffix.lower() in ALLOWED_SUFFIXES
    ]
    return files


def _parse_channel_id(raw: Optional[str]) -> Optional[int]:
    """解析頻道 ID 字串（支援純數字或 <#id> 提及格式），無效時回傳 None。"""
    if raw is None or not raw.strip():
        return DEFAULT_CHANNEL_ID
    cleaned = raw.strip()
    if cleaned.startswith("<#") and cleaned.endswith(">"):
        cleaned = cleaned[2:-1].strip()
    if cleaned.isdigit():
        val = int(cleaned)
        if val > 0:
            return val
    return None


class AnnounceCog(commands.Cog):
    """管理員 DM 秘密公告系統：讀取 gitignored 的 announcements/ 本地文字檔"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def file_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        if interaction.guild is not None:
            return []
        if not await self.bot.is_owner(interaction.user):
            return []
        choices = []
        for path in _list_announcement_files():
            if len(path.name) > 100:
                continue
            if current.lower() in path.name.lower():
                choices.append(app_commands.Choice(name=path.name, value=path.name))
        return choices[:25]

    @commands.hybrid_command(name='announce_list', description='[管理員] 列出 announcements/ 目錄下的公告檔案')
    @commands.is_owner()
    @commands.dm_only()
    async def announce_list(self, ctx: commands.Context):
        files = _list_announcement_files()
        if not files:
            await ctx.send(
                f"📂 `{ANNOUNCE_DIR}/` 目錄不存在或沒有 `.txt`/`.md` 公告檔案。"
            )
            return

        lines = []
        for path in files:
            try:
                text = path.read_text(encoding='utf-8').strip()
            except (OSError, UnicodeDecodeError) as e:
                lines.append(f"• `{path.name}` (讀取失敗: {e})")
                continue
            first_line = text.splitlines()[0] if text else "(空檔案)"
            if len(first_line) > 50:
                first_line = first_line[:47] + "..."
            lines.append(f"• `{path.name}` ({len(text)} 字元) — {first_line}")

        embed = discord.Embed(
            title="📂 可用秘密公告列表",
            description="\n".join(lines)[:4000],
            color=discord.Color.blurple(),
        )
        await ctx.send(embed=embed)

    @commands.hybrid_command(name='announce_preview', description='[管理員] 在私訊預覽 announcements/ 中的公告內容')
    @app_commands.autocomplete(filename=file_autocomplete)
    @commands.is_owner()
    @commands.dm_only()
    async def announce_preview(self, ctx: commands.Context, filename: str):
        target = _resolve_file(filename)
        if target is None:
            await ctx.send(f"❌ 找不到合法的公告檔案 `{filename}`（僅支援 `{ANNOUNCE_DIR}/` 內的 `.txt`/`.md`）。")
            return

        try:
            content = target.read_text(encoding='utf-8').strip()
        except (OSError, UnicodeDecodeError) as e:
            await ctx.send(f"❌ 讀取檔案 `{target.name}` 失敗：{e}")
            return

        if not content:
            await ctx.send(f"⚠️ 檔案 `{target.name}` 內容為空。")
            return

        header = f"📄 **預覽 `{target.name}`**（共 {len(content)} 字元）："
        if len(content) > DISCORD_MSG_LIMIT:
            await ctx.send(
                f"{header}\n⚠️ **超過 Discord 單則訊息上限 ({DISCORD_MSG_LIMIT} 字元)，無法直接發送，以下顯示節錄：**"
            )
            await ctx.send(content[:1990] + "\n...")
            return

        await ctx.send(header)
        await ctx.send(content)

    @commands.hybrid_command(name='announce_send', description='[管理員] 將 announcements/ 中的公告發送到伺服器頻道')
    @app_commands.autocomplete(filename=file_autocomplete)
    @commands.is_owner()
    @commands.dm_only()
    async def announce_send(
        self,
        ctx: commands.Context,
        filename: str,
        channel_id: Optional[str] = None,
    ):
        target = _resolve_file(filename)
        if target is None:
            await ctx.send(f"❌ 找不到合法的公告檔案 `{filename}`（僅支援 `{ANNOUNCE_DIR}/` 內的 `.txt`/`.md`）。")
            return

        try:
            content = target.read_text(encoding='utf-8').strip()
        except (OSError, UnicodeDecodeError) as e:
            await ctx.send(f"❌ 讀取檔案 `{target.name}` 失敗：{e}")
            return

        if not content:
            await ctx.send(f"❌ 檔案 `{target.name}` 內容為空，已取消發送。")
            return

        if len(content) > DISCORD_MSG_LIMIT:
            await ctx.send(
                f"❌ `{target.name}` 長度為 {len(content)} 字元，超過 Discord 上限 ({DISCORD_MSG_LIMIT} 字元)，請精簡後再試。"
            )
            return

        dest_id = _parse_channel_id(channel_id)
        if dest_id is None:
            await ctx.send(f"❌ 無效的頻道 ID：`{channel_id}`，請輸入純數字頻道 ID。")
            return

        await ctx.defer()

        channel = self.bot.get_channel(dest_id)
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(dest_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException) as e:
                await ctx.send(f"❌ 找不到或無法存取目標頻道 `{dest_id}`：{e}")
                return

        if not isinstance(channel, discord.abc.Messageable):
            await ctx.send(f"❌ 目標頻道 `{dest_id}` 無法發送文字訊息。")
            return

        try:
            sent_msg = await channel.send(content)
        except (discord.Forbidden, discord.HTTPException) as e:
            await ctx.send(f"❌ 發送至 <#{dest_id}> 失敗：{e}")
            return

        await ctx.send(f"✅ 已將 `{target.name}` 發送至 <#{dest_id}>！\n連結：{sent_msg.jump_url}")


async def setup(bot: commands.Bot):
    await bot.add_cog(AnnounceCog(bot))
