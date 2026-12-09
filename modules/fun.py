"""
Globe — Fun Module
Commands: 8ball, roast, compliment, rate, ship, coinflip, dice, would, pp
"""

from __future__ import annotations

import hashlib
import random

from discord.ext import commands

from config import settings

P = settings.prefix

_8BALL = [
    "It is certain.", "It is decidedly so.", "Without a doubt.",
    "Yes, definitely.", "You may rely on it.", "As I see it, yes.",
    "Most likely.", "Outlook good.", "Yes.", "Signs point to yes.",
    "Reply hazy, try again.", "Ask again later.", "Better not tell you now.",
    "Cannot predict now.", "Concentrate and ask again.",
    "Don't count on it.", "My reply is no.", "My sources say no.",
    "Outlook not so good.", "Very doubtful.",
]

_ROASTS = [
    "You're the human equivalent of a participation trophy.",
    "I'd roast you, but my mom said I'm not allowed to burn trash.",
    "You're the reason the gene pool needs a lifeguard.",
    "If brains were dynamite, you couldn't blow your nose.",
    "You have the charisma of a damp sock.",
    "I've seen better heads on a pimple.",
    "You're proof that evolution can go in reverse.",
    "Your birth certificate is an apology letter from the condom factory.",
    "If ignorance is bliss, you must be the happiest person alive.",
    "I'd agree with you but then we'd both be wrong.",
]

_COMPLIMENTS = [
    "You have an amazing smile that lights up the room! 😊",
    "You're incredibly thoughtful and kind-hearted. 💙",
    "Your creativity never ceases to amaze me! ✨",
    "You make everyone around you feel comfortable and valued. 🌟",
    "You're one of those people who makes the world better just by existing. 💫",
    "Your determination is truly inspiring! 🔥",
    "You have a heart of gold and a mind to match. 💛",
    "You're the kind of person everyone wants in their corner. 🤝",
]


class Fun(commands.Cog):
    """Fun and entertaining commands."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ── g.8ball ───────────────────────────────────────────────────────────────

    @commands.command(name="8ball", aliases=["8b", "eightball"])
    async def eightball(self, ctx: commands.Context, *, question: str) -> None:
        """Ask the magic 8-ball."""
        await ctx.message.delete()
        answer = random.choice(_8BALL)
        msg = await ctx.send(f"🎱 **Q:** {question}\n**A:** {answer}")
        if settings.auto_delete_delay:
            await msg.delete(delay=settings.auto_delete_delay)

    # ── g.roast ───────────────────────────────────────────────────────────────

    @commands.command(name="roast", aliases=["burn"])
    async def roast(self, ctx: commands.Context, *, user: str = "someone") -> None:
        """Roast someone (or yourself)."""
        await ctx.message.delete()
        roast_text = random.choice(_ROASTS)
        msg = await ctx.send(f"🔥 **{user}:** {roast_text}")
        if settings.auto_delete_delay:
            await msg.delete(delay=settings.auto_delete_delay)

    # ── g.compliment ──────────────────────────────────────────────────────────

    @commands.command(name="compliment", aliases=["comp", "nice"])
    async def compliment(self, ctx: commands.Context, *, user: str = "you") -> None:
        """Give someone a compliment."""
        await ctx.message.delete()
        comp = random.choice(_COMPLIMENTS)
        msg = await ctx.send(f"💙 **{user}:** {comp}")
        if settings.auto_delete_delay:
            await msg.delete(delay=settings.auto_delete_delay)

    # ── g.rate ────────────────────────────────────────────────────────────────

    @commands.command(name="rate")
    async def rate(self, ctx: commands.Context, *, thing: str) -> None:
        """Rate something out of 10 (deterministic per input)."""
        await ctx.message.delete()
        # Deterministic rating so it stays consistent
        h = int(hashlib.md5(thing.lower().encode()).hexdigest(), 16)
        score = h % 11  # 0-10
        bar = "█" * score + "░" * (10 - score)
        emoji = "🔥" if score >= 8 else ("😐" if score >= 5 else "💀")
        msg = await ctx.send(f"{emoji} **{thing}:** `[{bar}]` **{score}/10**")
        if settings.auto_delete_delay:
            await msg.delete(delay=settings.auto_delete_delay)

    # ── g.ship ────────────────────────────────────────────────────────────────

    @commands.command(name="ship")
    async def ship(self, ctx: commands.Context, person1: str, *, person2: str) -> None:
        """Ship two people together."""
        await ctx.message.delete()
        combined = person1.lower() + person2.lower()
        h = int(hashlib.md5(combined.encode()).hexdigest(), 16)
        pct = h % 101  # 0-100
        bar = "💗" * (pct // 10) + "🖤" * (10 - pct // 10)
        grade = "💞 soulmates!" if pct >= 90 else ("❤️ a match!" if pct >= 70 else ("🤷 meh" if pct >= 40 else "💔 nope"))
        msg = await ctx.send(
            f"💘 **{person1}** + **{person2}**\n`[{bar}]` **{pct}%** — {grade}"
        )
        if settings.auto_delete_delay:
            await msg.delete(delay=settings.auto_delete_delay)

    # ── g.coinflip ────────────────────────────────────────────────────────────

    @commands.command(name="coinflip", aliases=["coin", "flip"])
    async def coinflip(self, ctx: commands.Context) -> None:
        """Flip a coin."""
        await ctx.message.delete()
        result = random.choice(["🪙 **Heads!**", "🪙 **Tails!**"])
        msg = await ctx.send(result)
        if settings.auto_delete_delay:
            await msg.delete(delay=settings.auto_delete_delay)

    # ── g.dice ────────────────────────────────────────────────────────────────

    @commands.command(name="dice", aliases=["roll", "d"])
    async def dice(self, ctx: commands.Context, sides: int = 6) -> None:
        """Roll an N-sided dice (default: d6)."""
        await ctx.message.delete()
        if sides < 2 or sides > 1000:
            await ctx.send("❌ Sides must be between 2 and 1000.")
            return
        result = random.randint(1, sides)
        msg = await ctx.send(f"🎲 **d{sides}:** rolled `{result}`")
        if settings.auto_delete_delay:
            await msg.delete(delay=settings.auto_delete_delay)

    # ── g.pp ──────────────────────────────────────────────────────────────────

    @commands.command(name="pp", aliases=["ppsize"])
    async def pp(self, ctx: commands.Context, *, user: str | None = None) -> None:
        """Check the pp size of someone."""
        await ctx.message.delete()
        target = user or ctx.author.display_name
        h = int(hashlib.md5(target.lower().encode()).hexdigest(), 16)
        size = h % 16
        shaft = "=" * size
        msg = await ctx.send(f"🍆 **{target}:** 8{shaft}D  ({size} inches)")
        if settings.auto_delete_delay:
            await msg.delete(delay=settings.auto_delete_delay)

    # ── g.image ───────────────────────────────────────────────────────────────

    @commands.command(name="image", aliases=["img", "i"])
    async def image_search(self, ctx: commands.Context, *, query: str) -> None:
        """Search for an image by query (NotSoBot-style)."""
        import re as _re
        import httpx

        try:
            await ctx.message.delete()
        except Exception:
            pass

        urls: list[str] = []
        hdrs = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        }
        try:
            async with httpx.AsyncClient(headers=hdrs, timeout=12.0, follow_redirects=True) as hc:
                # 1. DuckDuckGo image search
                r1 = await hc.get("https://duckduckgo.com/", params={"q": query})
                m = _re.search(r'vqd=([\d-]+)', r1.text)
                if m:
                    r2 = await hc.get(
                        "https://duckduckgo.com/i.js",
                        params={"l": "us-en", "o": "json", "q": query, "vqd": m.group(1), "f": ",,,", "p": "1"},
                        headers={**hdrs, "Referer": "https://duckduckgo.com/"},
                    )
                    if r2.status_code == 200:
                        for item in (r2.json().get("results") or [])[:15]:
                            u = item.get("image")
                            if u:
                                urls.append(u)
                # 2. Bing fallback if DDG returned nothing
                if not urls:
                    rb = await hc.get(
                        "https://www.bing.com/images/async",
                        params={"q": query, "async": "content", "first": "1", "count": "15"},
                    )
                    for raw_u in _re.findall(r'murl&quot;:&quot;(https?://[^&]+)&quot;', rb.text):
                        urls.append(raw_u)
        except Exception as exc:
            await ctx.send(f"❌ Image search failed: `{exc}`")
            return

        if not urls:
            await ctx.send(f"❌ No images found for `{query}`.")
            return

        # Try downloading the first reachable image so Discord always renders it cleanly
        async with httpx.AsyncClient(headers=hdrs, timeout=10.0, follow_redirects=True) as hc:
            for idx, u in enumerate(urls[:6], 1):
                try:
                    ir = await hc.get(u)
                    ctype = ir.headers.get("content-type", "")
                    if ir.status_code == 200 and len(ir.content) < 8 * 1024 * 1024 and ("image" in ctype or u.lower().split("?")[0].endswith((".png", ".jpg", ".jpeg", ".gif", ".webp"))):
                        import io
                        ext = "gif" if "gif" in ctype else ("png" if "png" in ctype else "jpg")
                        await ctx.send(
                            content=f"🖼️ **{query}** *(Result {idx}/{len(urls)})*",
                            file=discord.File(io.BytesIO(ir.content), filename=f"image.{ext}"),
                        )
                        return
                except Exception:
                    continue

        await ctx.send(f"🖼️ **{query}**\n{urls[0]}")

    # ── g.caption ─────────────────────────────────────────────────────────────

    @commands.command(name="caption", aliases=["cap", "meme"])
    async def caption_image(self, ctx: commands.Context, *, text: str) -> None:
        """Add a classic white top caption banner to the replied/recent image (supports GIFs)."""
        import io
        import re as _re
        import textwrap
        import httpx
        from PIL import Image, ImageDraw, ImageFont, ImageSequence

        try:
            await ctx.message.delete()
        except Exception:
            pass

        def _extract_img_url(msg: discord.Message) -> str | None:
            for a in getattr(msg, "attachments", []) or []:
                ct = str(getattr(a, "content_type", "") or "")
                u = str(a.url)
                if ct.startswith("image/") or u.lower().split("?")[0].endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
                    return u
            for e in getattr(msg, "embeds", []) or []:
                if getattr(e, "image", None) and getattr(e.image, "url", None):
                    return str(e.image.url)
                if getattr(e, "thumbnail", None) and getattr(e.thumbnail, "url", None):
                    return str(e.thumbnail.url)
            m_url = _re.search(r"https?://\S+\.(?:png|jpe?g|gif|webp)(?:\?\S*)?", msg.content or "", _re.IGNORECASE)
            return m_url.group(0) if m_url else None

        target_url = _extract_img_url(ctx.message)
        if not target_url and ctx.message.reference and ctx.message.reference.message_id:
            try:
                ref_msg = ctx.message.reference.resolved
                if not isinstance(ref_msg, discord.Message):
                    ref_msg = await ctx.channel.fetch_message(ctx.message.reference.message_id)
                target_url = _extract_img_url(ref_msg)
            except Exception:
                pass
        if not target_url:
            try:
                async for hist_msg in ctx.channel.history(limit=15):
                    u = _extract_img_url(hist_msg)
                    if u:
                        target_url = u
                        break
            except Exception:
                pass

        if not target_url:
            await ctx.send("❌ No recent image found to caption. Reply to or send an image first.")
            return

        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as hc:
                resp = await hc.get(target_url)
                if resp.status_code != 200:
                    await ctx.send(f"❌ Could not download image (HTTP {resp.status_code}).")
                    return
                raw_bytes = resp.content
        except Exception as exc:
            await ctx.send(f"❌ Image download failed: `{exc}`")
            return

        def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
            for path in (
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
                "/system/fonts/Roboto-Bold.ttf",
            ):
                try:
                    return ImageFont.truetype(path, size)
                except Exception:
                    continue
            return ImageFont.load_default()

        def _render_caption(img_bytes: bytes, cap_text: str) -> tuple[bytes, str]:
            im = Image.open(io.BytesIO(img_bytes))
            w, h = im.size
            # Scale up very small images so caption text stays crisp
            scale = 1.0
            if w < 360:
                scale = 360.0 / w
                w = 360
                h = max(1, int(h * scale))

            font_size = max(20, int(w / 11))
            font = _load_font(font_size)
            max_chars = max(12, int(w / (font_size * 0.56)))
            lines = textwrap.wrap(cap_text, width=max_chars) or [cap_text]
            if len(lines) > 4:
                font_size = max(16, int(font_size * 0.78))
                font = _load_font(font_size)
                max_chars = max(14, int(w / (font_size * 0.56)))
                lines = textwrap.wrap(cap_text, width=max_chars) or [cap_text]

            line_h = int(font_size * 1.28)
            pad_y = max(16, int(font_size * 0.65))
            banner_h = pad_y * 2 + line_h * len(lines)

            def _apply_banner(frame: Image.Image) -> Image.Image:
                fr = frame.convert("RGBA")
                if scale != 1.0:
                    fr = fr.resize((w, h), Image.Resampling.LANCZOS)
                canvas = Image.new("RGBA", (w, h + banner_h), (255, 255, 255, 255))
                canvas.paste(fr, (0, banner_h), fr)
                draw = ImageDraw.Draw(canvas)
                y = pad_y
                for ln in lines:
                    bbox = draw.textbbox((0, 0), ln, font=font)
                    tw = bbox[2] - bbox[0]
                    tx = max(8, (w - tw) // 2)
                    draw.text((tx, y), ln, fill=(0, 0, 0, 255), font=font)
                    y += line_h
                return canvas

            is_gif = getattr(im, "is_animated", False) and getattr(im, "n_frames", 1) > 1
            out_buf = io.BytesIO()
            if is_gif:
                frames = [_apply_banner(f).convert("P", palette=Image.Palette.ADAPTIVE) for f in ImageSequence.Iterator(im)]
                dur = im.info.get("duration", 80)
                frames[0].save(
                    out_buf, format="GIF", save_all=True, append_images=frames[1:],
                    duration=dur, loop=im.info.get("loop", 0),
                )
                out_buf.seek(0)
                return out_buf.getvalue(), "caption.gif"
            else:
                res_img = _apply_banner(im).convert("RGB")
                res_img.save(out_buf, format="PNG")
                out_buf.seek(0)
                return out_buf.getvalue(), "caption.png"

        try:
            out_bytes, fname = await asyncio.to_thread(_render_caption, raw_bytes, text)
            await ctx.send(file=discord.File(io.BytesIO(out_bytes), filename=fname))
        except Exception as exc:
            await ctx.send(f"❌ Caption render failed: `{exc}`")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Fun(bot))
