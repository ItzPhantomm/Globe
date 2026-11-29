"""
Globe Smart AI Auto-Replier & Style Cloner (core/ai_replier.py)
- Multi-provider OpenAI-compatible client (OpenRouter, OpenAI, Groq, Custom, Google OAuth / Gemini)
- Scans top 3 active servers + top 10 recent DMs (up to 300 msgs each) to clone user's exact voice
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from pathlib import Path
from typing import Any, Callable

import discord
import httpx

from config import settings
from ui import log_info, log_warn

SCRAPED_DIR = Path(__file__).parent.parent / "data" / "scraped_styles"

_DEFAULT_SYSTEM_PROMPT = (
    "You are replying as the Discord user themselves — NOT as an AI assistant. "
    "Match their exact casing, slang, humor, sarcasm, and short message length. "
    "Never offer help, never say 'How can I help you?', and never reveal you are an AI."
)


def _get_tracker():
    from data.tracker import tracker
    return tracker


def load_ai_config() -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "enabled": False,
        "afk_only": False,
        "scope": "both",
        "cooldown_s": 45,
        "min_delay": 1.8,
        "max_delay": 4.5,
        "max_tokens": 120,
        "age": "",
        "choices": "",
        "bio": "",
        "system_prompt": _DEFAULT_SYSTEM_PROMPT,
        "ignore_ids": [],
        "active_provider_id": "openrouter",
    }
    try:
        raw = _get_tracker().get_state("ai_replier_config")
        if raw:
            loaded = json.loads(raw)
            if isinstance(loaded, dict):
                cfg.update(loaded)
    except Exception:
        pass
    return cfg


def save_ai_config(patch: dict[str, Any]) -> dict[str, Any]:
    cfg = load_ai_config()
    for k in (
        "enabled", "afk_only", "scope", "cooldown_s", "min_delay", "max_delay",
        "max_tokens", "age", "choices", "bio", "system_prompt", "ignore_ids", "active_provider_id",
    ):
        if k in patch:
            cfg[k] = patch[k]
    cfg["cooldown_s"] = max(5, min(int(cfg.get("cooldown_s", 45) or 45), 3600))
    cfg["min_delay"] = max(0.5, min(float(cfg.get("min_delay", 1.8) or 1.8), 20.0))
    cfg["max_delay"] = max(cfg["min_delay"], min(float(cfg.get("max_delay", 4.5) or 4.5), 30.0))
    cfg["max_tokens"] = max(30, min(int(cfg.get("max_tokens", 120) or 120), 600))
    if isinstance(cfg.get("ignore_ids"), str):
        cfg["ignore_ids"] = [x.strip() for x in cfg["ignore_ids"].replace("\n", ",").split(",") if x.strip()]
    _get_tracker().set_state("ai_replier_config", json.dumps(cfg))
    return cfg


def load_providers() -> list[dict[str, Any]]:
    default_or = {
        "id": "openrouter",
        "name": "OpenRouter",
        "type": "openrouter",
        "base_url": "https://openrouter.ai/api/v1",
        "api_key": settings.openrouter_api_key or "",
        "model": "meta-llama/llama-3.3-70b-instruct:free",
    }
    try:
        raw = _get_tracker().get_state("ai_providers")
        if raw:
            provs = json.loads(raw)
            if isinstance(provs, list) and provs:
                return provs
    except Exception:
        pass
    return [default_or]


def save_providers(provs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    _get_tracker().set_state("ai_providers", json.dumps(provs))
    return provs


def get_active_provider(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = cfg or load_ai_config()
    provs = load_providers()
    pid = cfg.get("active_provider_id", "openrouter")
    for p in provs:
        if p.get("id") == pid:
            return p
    return provs[0]


async def _ensure_google_token(prov: dict[str, Any]) -> str:
    """Refresh Google OAuth access_token if expired and return valid bearer token."""
    tok = str(prov.get("api_key", "")).strip()
    exp = float(prov.get("expires_at", 0) or 0)
    rtok = str(prov.get("refresh_token", "")).strip()
    cid = str(prov.get("client_id", "")).strip()
    csec = str(prov.get("client_secret", "")).strip()
    if tok and (not exp or time.time() < exp - 60):
        return tok
    if rtok and cid and csec:
        try:
            async with httpx.AsyncClient(timeout=15.0) as hc:
                r = await hc.post(
                    "https://oauth2.googleapis.com/token",
                    data={
                        "client_id": cid,
                        "client_secret": csec,
                        "refresh_token": rtok,
                        "grant_type": "refresh_token",
                    },
                )
                if r.status_code == 200:
                    d = r.json()
                    new_tok = d.get("access_token", "")
                    if new_tok:
                        prov["api_key"] = new_tok
                        prov["expires_at"] = time.time() + int(d.get("expires_in", 3600))
                        provs = load_providers()
                        for i, p in enumerate(provs):
                            if p.get("id") == prov.get("id"):
                                provs[i] = prov
                        save_providers(provs)
                        return new_tok
        except Exception as exc:
            log_warn(f"Google OAuth refresh failed: {exc}")
    return tok


async def fetch_provider_models(base_url: str, api_key: str, prov_type: str = "openai") -> list[str]:
    base = base_url.rstrip("/")
    if prov_type == "google_oauth" or "generativelanguage.googleapis.com" in base:
        curated = [
            "gemini-2.5-flash",
            "gemini-2.5-pro",
            "gemini-2.0-flash",
            "gemini-2.0-flash-lite",
            "gemini-1.5-flash",
        ]
        try:
            async with httpx.AsyncClient(timeout=12.0) as hc:
                hdrs = {"Authorization": f"Bearer {api_key}"} if api_key else {}
                r = await hc.get(f"{base}/models", headers=hdrs)
                if r.status_code == 200:
                    data = r.json().get("data") or []
                    ids = [str(m["id"]).replace("models/", "") for m in data if m.get("id")]
                    if ids:
                        return sorted(set(ids))
        except Exception:
            pass
        return curated

    hdrs = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    async with httpx.AsyncClient(timeout=15.0) as hc:
        r = await hc.get(f"{base}/models", headers=hdrs)
        if r.status_code != 200:
            raise ValueError(f"HTTP {r.status_code}: {r.text[:140]}")
        data = r.json().get("data") or []
        ids = [str(m["id"]) for m in data if m.get("id")]
        # Put free models first if OpenRouter
        ids.sort(key=lambda x: (0 if ":free" in x else 1, x))
        return ids


async def ai_chat(
    messages: list[dict[str, str]],
    provider: dict[str, Any] | None = None,
    max_tokens: int = 180,
    temperature: float = 0.85,
) -> str:
    prov = provider or get_active_provider()
    base = str(prov.get("base_url") or "https://openrouter.ai/api/v1").rstrip("/")
    model = str(prov.get("model") or "meta-llama/llama-3.3-70b-instruct:free")
    api_key = await _ensure_google_token(prov) if prov.get("type") == "google_oauth" else str(prov.get("api_key", "")).strip()
    if not api_key:
        raise ValueError(f"No API key / OAuth token configured for provider '{prov.get('name', 'AI')}'")

    hdrs = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if "openrouter.ai" in base:
        hdrs["HTTP-Referer"] = "https://globe.local"
        hdrs["X-Title"] = "Globe AI Replier"

    # Thinking/reasoning models (Gemini 2.5/3/4, o-series, R1) consume max_tokens for internal reasoning
    # before emitting visible text; ensure enough headroom so content isn't empty.
    eff_tokens = max(int(max_tokens or 180), 900)
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": eff_tokens,
        "temperature": temperature,
    }
    if "generativelanguage.googleapis.com" in base and ("gemini-2.5" in model or "gemini-3" in model or "gemini-4" in model):
        payload["reasoning_effort"] = "low"

    async with httpx.AsyncClient(timeout=45.0) as hc:
        r = await hc.post(f"{base}/chat/completions", headers=hdrs, json=payload)
        if r.status_code != 200 and "reasoning_effort" in payload:
            payload.pop("reasoning_effort", None)
            r = await hc.post(f"{base}/chat/completions", headers=hdrs, json=payload)
        if r.status_code != 200:
            raise ValueError(f"AI HTTP {r.status_code}: {r.text[:180]}")
        data = r.json()
        msg_obj = (data.get("choices") or [{}])[0].get("message") or {}
        raw_content = msg_obj.get("content")
        if isinstance(raw_content, list):
            text = "".join(
                str(b.get("text", "")) for b in raw_content if isinstance(b, dict)
            ).strip()
        else:
            text = str(raw_content or "").strip()
        return text


def build_full_system_prompt(cfg: dict[str, Any]) -> str:
    parts = [cfg.get("system_prompt") or _DEFAULT_SYSTEM_PROMPT]
    extras = []
    if cfg.get("age"):
        extras.append(f"Your age: {cfg['age']}")
    if cfg.get("choices"):
        extras.append(f"Your interests/preferences/choices: {cfg['choices']}")
    if cfg.get("bio"):
        extras.append(f"Personal context & rules: {cfg['bio']}")
    if extras:
        parts.append("\n[PERSONAL CONTEXT]\n" + "\n".join(extras))
    parts.append(
        "\n[STRICT STYLE RULES]\n"
        "- Reply directly in 1-2 short casual messages max, matching the user's exact vibe, slang, lowercase/casing, and humor.\n"
        "- NEVER sound like an AI assistant. Never say 'How can I assist', 'As an AI', or be overly polite."
    )
    return "\n".join(parts)


async def run_style_setup(
    bot: Any,
    broadcast: Callable[[dict[str, Any]], Any] | None,
    age: str = "",
    choices: str = "",
    bio: str = "",
) -> dict[str, Any]:
    """Scan top 10 DMs (up to 300 msgs each) + top 3 servers (up to 300 msgs each) and build persona prompt."""
    async def _emit(stage: str, msgs_collected: int, done: bool = False, delta_msgs: int = 0, **extra: Any) -> None:
        if broadcast:
            try:
                await broadcast({
                    "type": "job",
                    "data": {
                        "job": "ai_setup",
                        "stage": stage,
                        "msgs_collected": msgs_collected,
                        "delta_msgs": delta_msgs,
                        "done": done,
                        **extra,
                    },
                })
            except Exception:
                pass

    my_id = bot.user.id if getattr(bot, "user", None) else 0
    if not my_id:
        await _emit("Bot not ready", 0, done=True, error="Bot not connected")
        return {"error": "Bot not connected"}

    samples: list[str] = []
    total_scanned = 0
    lock = asyncio.Lock()

    # 1. Top 10 most recent human DMs (exclude bot DMs, up to 300 msgs each, concurrent)
    dms = [
        ch for ch in (getattr(bot, "private_channels", []) or [])
        if isinstance(ch, discord.DMChannel) and not getattr(getattr(ch, "recipient", None), "bot", False)
    ]
    dms.sort(key=lambda c: int(getattr(c, "last_message_id", 0) or 0), reverse=True)
    top_dms = dms[:10]
    dm_sem = asyncio.Semaphore(4)

    async def _scan_dm(idx: int, dm: discord.DMChannel) -> None:
        nonlocal total_scanned
        name = getattr(getattr(dm, "recipient", None), "name", str(dm.id))
        local_samples: list[str] = []
        local_scanned = 0
        async with dm_sem:
            prev_other = ""
            dm_msgs: list[Any] = []
            try:
                async for m in dm.history(limit=300, oldest_first=False):
                    dm_msgs.append(m)
                dm_msgs.reverse()
                for m in dm_msgs:
                    local_scanned += 1
                    if getattr(m.author, "bot", False) or getattr(m, "webhook_id", None) is not None:
                        continue
                    if getattr(m, "type", discord.MessageType.default) not in (discord.MessageType.default, discord.MessageType.reply):
                        continue
                    txt = (m.content or "").strip()
                    if not txt or txt.startswith(("!", "?", "/", ".", settings.prefix)):
                        continue
                    if m.author.id == my_id:
                        if prev_other:
                            local_samples.append(f"[Them]: {prev_other[:100]} -> [Me]: {txt[:160]}")
                            prev_other = ""
                        else:
                            local_samples.append(f"[Me]: {txt[:160]}")
                    else:
                        prev_other = txt
            except Exception:
                pass
        async with lock:
            samples.extend(local_samples)
            total_scanned += local_scanned
            tot_now = len(samples)
        await _emit(f"DM {idx}/{len(top_dms)} (@{name}): +{len(local_samples)} msgs", tot_now, delta_msgs=len(local_samples))

    if top_dms:
        await asyncio.gather(*[_scan_dm(i, dm) for i, dm in enumerate(top_dms, 1)])

    # 2. Top 3 servers you talk in MOST (ranked by your actual message count via Discord search)
    await _emit("Ranking servers by your message count…", len(samples))
    tok = getattr(getattr(bot, "http", None), "token", "") or ""
    candidate_guilds: list[tuple[int, discord.Guild, list[discord.TextChannel]]] = []
    for g in getattr(bot, "guilds", []) or []:
        me = getattr(g, "me", None) or (g.get_member(my_id) if hasattr(g, "get_member") else None)
        readable = []
        for ch in getattr(g, "text_channels", []) or []:
            try:
                perms = ch.permissions_for(me) if me else None
                if perms and perms.read_message_history and perms.send_messages:
                    readable.append(ch)
            except Exception:
                pass
        if readable:
            recent_sf = max((int(getattr(c, "last_message_id", 0) or 0) for c in readable), default=0)
            candidate_guilds.append((recent_sf, g, readable))

    guild_scores: list[tuple[int, int, discord.Guild, list[discord.TextChannel]]] = []
    sem = asyncio.Semaphore(5)

    async def _count_my_msgs(recent_sf: int, g: discord.Guild, readable: list[discord.TextChannel]) -> tuple[int, int, discord.Guild, list[discord.TextChannel]]:
        my_count = 0
        if tok:
            async with sem:
                try:
                    async with httpx.AsyncClient(timeout=8.0) as hc:
                        sr = await hc.get(
                            f"https://discord.com/api/v9/guilds/{g.id}/messages/search?author_id={my_id}",
                            headers={"Authorization": tok},
                        )
                        if sr.status_code == 200:
                            my_count = int((sr.json() or {}).get("total_results") or 0)
                except Exception:
                    pass
        return (my_count, recent_sf, g, readable)

    if candidate_guilds:
        guild_scores = list(await asyncio.gather(*[_count_my_msgs(rsf, g, rchs) for rsf, g, rchs in candidate_guilds]))
        guild_scores.sort(key=lambda x: (x[0], x[1]), reverse=True)

    top_guilds = guild_scores[:3]

    async def _scan_guild(idx: int, my_cnt: int, g: discord.Guild, chs: list[discord.TextChannel]) -> None:
        nonlocal total_scanned
        chs.sort(key=lambda c: int(getattr(c, "last_message_id", 0) or 0), reverse=True)
        # Rank top 6 active channels by YOUR message count so we scrape the channel where you talk most first
        ch_ranked: list[tuple[int, discord.TextChannel]] = []
        if tok:
            async def _rank_ch(ch: discord.TextChannel) -> tuple[int, discord.TextChannel]:
                cnt = 0
                async with sem:
                    try:
                        async with httpx.AsyncClient(timeout=6.0) as hc:
                            cr = await hc.get(
                                f"https://discord.com/api/v9/guilds/{g.id}/messages/search?author_id={my_id}&channel_id={ch.id}",
                                headers={"Authorization": tok},
                            )
                            if cr.status_code == 200:
                                cnt = int((cr.json() or {}).get("total_results") or 0)
                    except Exception:
                        pass
                return (cnt, ch)

            ch_ranked = list(await asyncio.gather(*[_rank_ch(c) for c in chs[:6]]))
            ch_ranked.sort(key=lambda x: x[0], reverse=True)
        else:
            ch_ranked = [(0, c) for c in chs[:5]]

        local_samples: list[str] = []
        local_scanned = 0
        g_collected = 0
        best_ch_name = ch_ranked[0][1].name if ch_ranked else "ch"
        for _, ch in ch_ranked:
            if g_collected >= 300:
                break
            try:
                prev_other = ""
                ch_msgs: list[Any] = []
                async for m in ch.history(limit=min(150, 300 - g_collected), oldest_first=False):
                    ch_msgs.append(m)
                ch_msgs.reverse()
                for m in ch_msgs:
                    g_collected += 1
                    local_scanned += 1
                    if getattr(m.author, "bot", False) or getattr(m, "webhook_id", None) is not None:
                        continue
                    if getattr(m, "type", discord.MessageType.default) not in (discord.MessageType.default, discord.MessageType.reply):
                        continue
                    txt = (m.content or "").strip()
                    if not txt or txt.startswith(("!", "?", "/", ".", settings.prefix)):
                        continue
                    if m.author.id == my_id:
                        if prev_other:
                            local_samples.append(f"[{g.name} #{ch.name} Them]: {prev_other[:100]} -> [Me]: {txt[:160]}")
                            prev_other = ""
                        else:
                            local_samples.append(f"[{g.name} #{ch.name} Me]: {txt[:160]}")
                    else:
                        prev_other = txt
            except Exception:
                pass
        async with lock:
            samples.extend(local_samples)
            total_scanned += local_scanned
            tot_now = len(samples)
        await _emit(
            f"Server {idx}/{len(top_guilds)} ({g.name} · #{best_ch_name} · {my_cnt} yours): +{len(local_samples)} msgs",
            tot_now,
            delta_msgs=len(local_samples),
        )

    if top_guilds:
        await asyncio.gather(*[_scan_guild(i, mc, g, chs) for i, (mc, _, g, chs) in enumerate(top_guilds, 1)])

    # Persist all scraped samples to data/scraped_styles/ before AI analysis (survives AI spikes)
    try:
        SCRAPED_DIR.mkdir(parents=True, exist_ok=True)
        meta_obj = {
            "user": str(bot.user),
            "user_id": str(my_id),
            "saved_at": int(time.time()),
            "dms_scanned": len(top_dms),
            "servers_scanned": [g.name for _, _, g, _ in top_guilds],
            "total_scanned": total_scanned,
            "samples_count": len(samples),
            "samples": samples,
        }
        (SCRAPED_DIR / "latest_scrape.json").write_text(json.dumps(meta_obj, indent=2, ensure_ascii=False), encoding="utf-8")
        (SCRAPED_DIR / "latest_scrape.txt").write_text("\n".join(samples), encoding="utf-8")
    except Exception as save_exc:
        log_warn(f"Could not save scraped_styles: {save_exc}")

    return await analyze_saved_scrape(
        broadcast=broadcast,
        age=age,
        choices=choices,
        bio=bio,
        samples=samples,
        total_scanned=total_scanned,
        dm_count=len(top_dms),
        guild_count=len(top_guilds),
    )


async def analyze_saved_scrape(
    broadcast: Callable[[dict[str, Any]], Any] | None = None,
    age: str = "",
    choices: str = "",
    bio: str = "",
    samples: list[str] | None = None,
    total_scanned: int = 0,
    dm_count: int = 0,
    guild_count: int = 0,
) -> dict[str, Any]:
    """Run AI persona analysis on scraped samples (or load from data/scraped_styles/latest_scrape.json)."""
    async def _emit(stage: str, msgs_collected: int, done: bool = False, **extra: Any) -> None:
        if broadcast:
            try:
                await broadcast({
                    "type": "job",
                    "data": {"job": "ai_setup", "stage": stage, "msgs_collected": msgs_collected, "done": done, **extra},
                })
            except Exception:
                pass

    if samples is None:
        json_path = SCRAPED_DIR / "latest_scrape.json"
        if not json_path.exists():
            await _emit("No saved scrape found. Run Setup first.", 0, done=True, error="No saved scrape")
            return {"error": "No saved scrape found"}
        loaded = json.loads(json_path.read_text(encoding="utf-8"))
        samples = loaded.get("samples") or []
        total_scanned = int(loaded.get("total_scanned") or len(samples))
        dm_count = int(loaded.get("dms_scanned") or 0)
        guild_count = len(loaded.get("servers_scanned") or [])

    await _emit(f"Analyzing {len(samples)} of your messages with AI…", len(samples))

    step = max(1, len(samples) // 140)
    sampled = samples[::step][:140]
    sample_block = "\n".join(sampled) if sampled else "(No message history found — use personal context below.)"

    analyzer_prompt = (
        "You are an expert linguistic & persona profiler. Analyze the Discord user's real messages below "
        "and produce a concise, high-precision SYSTEM PROMPT that makes an LLM talk 100% identically to this person.\n\n"
        f"Personal Info Provided:\n- Age: {age or 'unspecified'}\n- Choices/Interests: {choices or 'unspecified'}\n- Extra Bio/Rules: {bio or 'none'}\n\n"
        f"Real Message Samples (from {dm_count} DMs & {guild_count} servers):\n{sample_block}\n\n"
        "Output ONLY the final System Prompt (no preamble, no markdown fences). It MUST capture:\n"
        "1. Exact casing, punctuation, typo/slang habits, and average message length.\n"
        "2. Humor style, sarcasm level, teasing/roasting patterns, and favorite phrases/emojis.\n"
        "3. Personal facts, age, tastes, and boundaries.\n"
        "4. Explicit rule: NEVER act like a helpful AI assistant, NEVER be formal, NEVER offer help unprompted."
    )

    try:
        generated = await ai_chat(
            [{"role": "user", "content": analyzer_prompt}],
            max_tokens=900,
            temperature=0.6,
        )
        cfg = save_ai_config({
            "age": age,
            "choices": choices,
            "bio": bio,
            "system_prompt": generated or _DEFAULT_SYSTEM_PROMPT,
        })
        await _emit(
            f"Setup complete · analyzed {len(samples)} msgs ({total_scanned} scanned) · saved to data/scraped_styles/",
            len(samples),
            done=True,
            system_prompt=cfg["system_prompt"],
            has_saved_scrape=True,
        )
        log_info(f"AI Replier style setup finished ({len(samples)} samples from {total_scanned} messages)")
        return {"ok": True, "system_prompt": cfg["system_prompt"], "samples": len(samples), "scanned": total_scanned}
    except Exception as exc:
        await _emit(f"AI analysis failed (scrape saved! Use Download or Re-Analyze): {exc}", len(samples), done=True, error=str(exc), has_saved_scrape=True)
        return {"error": str(exc)}
