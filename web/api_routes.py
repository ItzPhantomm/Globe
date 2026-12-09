"""
Globe Web Control Plane — Modular REST API Handlers.
Provides direct, authenticated JSON control over every cog and runtime subsystem.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import random
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import discord
from aiohttp import web

from auth_handlers import auth as global_auth
from config import settings
from ui import log_err, log_info
from web.auth import COOKIE_NAME, DashboardAuth


def _json(data: Any, status: int = 200) -> web.Response:
    return web.Response(
        text=json.dumps(data, default=str),
        status=status,
        content_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


async def _body(request: web.Request) -> dict[str, Any]:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _snapshot_overview(bot: Any, logs_fn: Callable[[], list[dict[str, str]]]) -> dict[str, Any]:
    tools = bot.get_cog("Tools")
    status = bot.get_cog("Status")
    voice = bot.get_cog("Voice")
    mod = bot.get_cog("Moderation")
    troll = bot.get_cog("Troll")

    user = getattr(bot, "user", None)
    avatar_url = str(user.display_avatar.url) if user and getattr(user, "display_avatar", None) else ""
    lat_raw = getattr(bot, "latency", 0.0) or 0.0
    lat_ms = round(lat_raw * 1000, 1) if lat_raw == lat_raw else 0.0

    from data.tracker import tracker
    uid = user.id if user else 0
    stats = tracker.get_stats(uid, None) if uid else {}
    db_size_kb = round(tracker.db_path.stat().st_size / 1024, 1) if tracker.db_path.exists() else 0.0

    active_vc = None
    for vc in getattr(bot, "voice_clients", []) or []:
        ch = getattr(vc, "channel", None)
        if ch:
            active_vc = {"id": str(ch.id), "name": ch.name, "guild": ch.guild.name}
            break

    # Gather live Discord member presence + saved Status cog config for frontend hydration
    live_me = None
    for g in getattr(bot, "guilds", []) or []:
        m = getattr(g, "me", None)
        if m is not None:
            live_me = m
            break
    raw_live_st = str(getattr(live_me, "status", "") or "").lower()
    if raw_live_st == "offline":
        raw_live_st = "invisible"
    live_activities = []
    for a in (getattr(live_me, "activities", []) or []):
        aname = getattr(a, "name", "") or ""
        if aname:
            atype = getattr(getattr(a, "type", None), "name", "activity")
            adet = getattr(a, "details", None) or getattr(a, "state", None) or ""
            live_activities.append({"type": str(atype), "name": str(aname), "detail": str(adet)})

    presence_config = {}
    if status:
        cfg_st = getattr(status, "_online_status", "") or ""
        effective_st = cfg_st if cfg_st in ("online", "idle", "dnd", "invisible") else (
            raw_live_st if raw_live_st in ("online", "idle", "dnd", "invisible") else "online"
        )
        cfg_kind = getattr(status, "_activity_kind", "globe") or "globe"
        cfg_title = getattr(status, "_activity_title", "") or ("Globe" if cfg_kind == "globe" else "")
        presence_config = {
            "online_status": effective_st,
            "activity_kind": cfg_kind,
            "activity_title": cfg_title,
            "activity_extra": getattr(status, "_activity_extra", ""),
            "custom_status_text": getattr(status, "_custom_status_text", ""),
            "hypesquad_house": getattr(status, "_hypesquad_house", "leave"),
            "bio_text": getattr(status, "_bio_text", ""),
            "rotate_interval": getattr(status, "_rotate_interval", 15.0),
            "rotate_slides": getattr(status, "_rotate_slides", []),
            "live_activities": live_activities,
        }

    # Gather spoofer live stats
    spoofer_stats = {
        "running": bool(getattr(status, "_spoofer_running", False)) if status else False,
        "current": getattr(status, "_spoofer_current", 0) if status else 0,
        "total": getattr(status, "_spoofer_total", 0) if status else 0,
        "game": getattr(status, "_spoofer_game", "") if status else "",
        "app_id": getattr(status, "_spoofer_app_id", "") if status else "",
        "interval": getattr(status, "_spoofer_interval", 6.0) if status else 6.0,
        "elapsed_s": int(time.time() - status._spoofer_started_at) if status and getattr(status, "_spoofer_running", False) and getattr(status, "_spoofer_started_at", 0) else 0,
        "completed_total": getattr(status, "_spoofer_completed_total", 0) if status else 0,
    }

    return {
        "account": {
            "id": str(user.id) if user else "0",
            "username": str(user) if user else "Offline",
            "global_name": getattr(user, "global_name", None) or (user.name if user else "Globe"),
            "avatar": avatar_url,
            "token_masked": global_auth.masked(),
            "prefix": settings.prefix,
        },
        "presence_config": presence_config,
        "spoofer": spoofer_stats,
        "runtime": {
            "uptime_s": int(getattr(bot, "uptime_seconds", 0.0)),
            "latency_ms": lat_ms,
            "modules": list(getattr(bot, "_loaded_modules", [])),
            "guilds_count": len(getattr(bot, "guilds", []) or []),
            "friends_count": len(getattr(bot, "friends", []) or []),
            "dms_count": len(getattr(bot, "private_channels", []) or []),
            "db_size_kb": db_size_kb,
            "stats": stats,
        },
        "toggles": {
            "no_prefix": bool(getattr(bot, "_no_prefix_enabled", False)),
            "afk": bool(getattr(bot, "_afk_active", False)),
            "afk_reason": getattr(bot, "_afk_reason", "") or "",
            "privacy": bool(getattr(tools, "_privacy_enabled", False)) if tools else False,
            "gsniper": bool(getattr(tools, "_gsniper_enabled", False)) if tools else False,
            "nitro_sniper": bool(getattr(tools, "_nitro_enabled", False)) if tools else False,
            "startup_rpc": bool(getattr(status, "_startup_rpc_enabled", True)) if status else True,
            "startup_custom_status": bool(getattr(status, "_custom_status_enabled", False)) if status else False,
            "spoofer_running": bool(getattr(status, "_spoofer_running", False)) if status else False,
            "status_rotating": bool(status and status._rotate_task and not status._rotate_task.done()),
            "vanity_target": getattr(tools, "_vanity_target", None) if tools else None,
            "vc_stay_id": str(voice._stay_channel_id) if voice and voice._stay_channel_id else None,
            "vc_follow_id": str(voice._follow_target_id) if voice and voice._follow_target_id else None,
            "active_vc": active_vc,
            "lockdown_guilds": [str(gid) for gid in getattr(mod, "_lockdown_saved", {}).keys()] if mod else [],
            "mimic_count": len(getattr(troll, "_mimic_targets", {})) if troll else 0,
        },
        "logs": logs_fn()[-40:],
    }


def register_routes(
    app: web.Application,
    bot: Any,
    auth: DashboardAuth,
    broadcast: Callable[[dict[str, Any]], Any],
    logs_fn: Callable[[], list[dict[str, str]]],
) -> None:
    """Attach all REST routes to the aiohttp application."""

    # ── Auth ──────────────────────────────────────────────────────────────────

    def _sync_active_account_vault() -> None:
        user = getattr(bot, "user", None)
        tok = auth._token_provider() or getattr(getattr(bot, "http", None), "token", "") or ""
        if user and tok:
            avatar = str(user.display_avatar.url) if getattr(user, "display_avatar", None) else ""
            gname = getattr(user, "global_name", None) or getattr(user, "name", None) or str(user)
            auth.register_account(str(user.id), str(user), gname, avatar, tok)

    async def auth_me(request: web.Request) -> web.Response:
        session = auth.verify_cookie(request.cookies.get(COOKIE_NAME))
        if not session:
            return _json({"authenticated": False})
        _sync_active_account_vault()
        user = getattr(bot, "user", None)
        return _json({
            "authenticated": True,
            "csrf": session["csrf"],
            "expires_at": session["exp"],
            "account": {
                "id": str(user.id) if user else "0",
                "username": str(user) if user else "Globe",
                "global_name": getattr(user, "global_name", None) or (user.name if user else "Globe"),
                "avatar": str(user.display_avatar.url) if user and getattr(user, "display_avatar", None) else "",
                "token_masked": global_auth.masked(),
            },
        })

    async def auth_login(request: web.Request) -> web.Response:
        ip = auth.client_ip(request)
        rem = auth.check_rate_limit(ip)
        if rem is not None:
            return _json({"error": f"Too many attempts. Retry in {int(rem)}s.", "retry_after": rem}, status=429)

        data = await _body(request)
        submitted = str(data.get("token", ""))
        remember = bool(data.get("remember", False))

        if not auth.verify_account_token(submitted):
            lock = auth.record_failure(ip)
            if lock:
                return _json({"error": f"Account token rejected. Locked for {int(lock)}s.", "retry_after": lock}, status=429)
            return _json({"error": "Invalid Discord account token."}, status=401)

        auth.clear_failures(ip)
        _sync_active_account_vault()
        ttl = 86400 * 7 if remember else 86400
        cookie_val, csrf = auth.create_session(ttl_seconds=ttl)
        resp = _json({"authenticated": True, "csrf": csrf})
        resp.set_cookie(
            COOKIE_NAME,
            cookie_val,
            max_age=ttl,
            httponly=True,
            samesite="Lax",
            path="/",
        )
        log_info(f"Dashboard authenticated session from {ip}")
        return resp

    async def auth_logout(request: web.Request) -> web.Response:
        resp = _json({"ok": True})
        resp.del_cookie(COOKIE_NAME, path="/")
        return resp

    async def auth_revoke(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        auth.revoke_all_sessions()
        resp = _json({"ok": True, "message": "All sessions invalidated."})
        resp.del_cookie(COOKIE_NAME, path="/")
        return resp

    # ── View-Account & Multi-Instance Pool ──────────────────────────────────
    _view_cache: dict[str, tuple[float, dict[str, Any]]] = {}
    _bot_pool: dict[str, tuple[Any, asyncio.Task]] = {}

    def _active_bot(request: web.Request) -> Any:
        """Return the live GlobeBot instance for the viewed account if running, else primary bot."""
        aid = (request.headers.get("X-Globe-View-Account", "") or request.query.get("view_account", "")).strip()
        if aid and aid in _bot_pool:
            inst, task = _bot_pool[aid]
            if not task.done() and not inst.is_closed():
                return inst
        return bot

    def _get_view_ctx(request: web.Request) -> tuple[str | None, dict[str, Any] | None]:
        if _active_bot(request) is not bot:
            return None, None
        aid = (request.headers.get("X-Globe-View-Account", "") or request.query.get("view_account", "")).strip()
        if not aid:
            return None, None
        active_uid = str(bot.user.id) if getattr(bot, "user", None) else ""
        if active_uid and aid == active_uid:
            return None, None
        tok = auth.get_account_token(aid)
        if not tok:
            return None, None
        meta = next((a for a in auth.list_accounts(active_uid) if a.get("id") == aid), None)
        return tok, meta or {"id": aid, "username": aid, "global_name": aid, "avatar": ""}

    async def _view_rest(method: str, path: str, view_token: str, **kwargs: Any) -> Any:
        import httpx as _httpx
        tools = bot.get_cog("Tools")
        hdrs = {
            "Authorization": view_token,
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            **kwargs.pop("headers", {}),
        }
        url = f"https://discord.com/api/v9{path}"
        if tools and hasattr(tools, "_get_http_client"):
            cli = tools._get_http_client()
            return await cli.request(method, url, headers=hdrs, **kwargs)
        async with _httpx.AsyncClient(timeout=12.0) as cli:
            return await cli.request(method, url, headers=hdrs, **kwargs)

    def _serialize_rest_msg(m: dict[str, Any]) -> dict[str, Any]:
        author = m.get("author") or {}
        aid = str(author.get("id", ""))
        av = author.get("avatar")
        av_url = f"https://cdn.discordapp.com/avatars/{aid}/{av}.png?size=64" if av and aid else ""
        uname = author.get("username") or "user"
        disc = author.get("discriminator")
        full_uname = f"{uname}#{disc}" if disc and disc != "0" else uname
        ref = m.get("referenced_message")
        ref_out = None
        if isinstance(ref, dict):
            ra = ref.get("author") or {}
            ref_out = {
                "id": str(ref.get("id", "")),
                "author": ra.get("global_name") or ra.get("username") or "user",
                "content": (ref.get("content") or "")[:90],
            }
        atts = [
            {"filename": a.get("filename", "file"), "url": a.get("url", ""), "size": a.get("size", 0)}
            for a in (m.get("attachments") or [])
        ]
        reacts = []
        for r in (m.get("reactions") or []):
            em = r.get("emoji") or {}
            reacts.append({"emoji": em.get("name") or "", "count": r.get("count", 1), "me": bool(r.get("me"))})
        return {
            "id": str(m.get("id", "")),
            "author": author.get("global_name") or uname,
            "author_id": aid,
            "username": full_uname,
            "avatar": av_url,
            "content": m.get("content") or "",
            "timestamp": m.get("timestamp") or "",
            "edited": bool(m.get("edited_timestamp")),
            "attachments": atts,
            "embeds": len(m.get("embeds") or []),
            "referenced_message": ref_out,
            "reactions": reacts,
        }

    # ── Overview & Switchboard ────────────────────────────────────────────────

    async def get_overview(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        b = _active_bot(request)
        snap = _snapshot_overview(b, logs_fn)
        if b is not bot:
            u = getattr(b, "user", None)
            snap["viewing_account"] = {
                "id": str(u.id) if u else "",
                "username": str(u) if u else "",
                "global_name": getattr(u, "global_name", None) or (u.name if u else ""),
                "active_bot": str(bot.user) if getattr(bot, "user", None) else "",
                "live_instance": True,
            }
            return _json(snap)
        vtok, vmeta = _get_view_ctx(request)
        if vtok and vmeta:
            vid = str(vmeta.get("id", ""))
            now = time.time()
            cached = _view_cache.get(vid)
            if cached and (now - cached[0]) < 15.0:
                vdata = cached[1]
            else:
                vdata = {"user": vmeta, "guilds_count": None}
                try:
                    ur = await _view_rest("GET", "/users/@me", vtok)
                    if ur.status_code == 200:
                        u = ur.json()
                        uid_v = str(u.get("id", vid))
                        av = u.get("avatar")
                        vdata["user"] = {
                            "id": uid_v,
                            "username": f"{u.get('username', 'user')}#{u.get('discriminator', '0')}",
                            "global_name": u.get("global_name") or u.get("username") or vid,
                            "avatar": f"https://cdn.discordapp.com/avatars/{uid_v}/{av}.png?size=128" if av else "",
                            "status": "online",
                        }
                    gr = await _view_rest("GET", "/users/@me/guilds", vtok)
                    if gr.status_code == 200:
                        vdata["guilds_count"] = len(gr.json() or [])
                except Exception:
                    pass
                _view_cache[vid] = (now, vdata)
            snap["account"] = {**snap.get("account", {}), **vdata["user"]}
            if vdata["guilds_count"] is not None:
                snap["runtime"]["guilds_count"] = vdata["guilds_count"]
            snap["viewing_account"] = {
                "id": vid,
                "username": vdata["user"].get("username", ""),
                "global_name": vdata["user"].get("global_name", ""),
                "active_bot": str(bot.user) if getattr(bot, "user", None) else "",
            }
        return _json(snap)

    async def update_toggles(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        b = _active_bot(request)
        data = await _body(request)
        key = str(data.get("key", ""))
        val = data.get("value")
        tools = b.get_cog("Tools")
        status = b.get_cog("Status")

        if key == "no_prefix":
            b._no_prefix_enabled = bool(val)
            b._no_prefix_until = None
        elif key == "afk":
            b._afk_active = bool(val)
            if not b._afk_active:
                b._afk_cooldowns.clear()
            elif "reason" in data:
                b._afk_reason = str(data.get("reason") or "")
        elif key == "privacy" and tools:
            tools._privacy_enabled = bool(val)
            tools._privacy_until = None
            tools._save_state()
        elif key == "gsniper" and tools:
            tools._gsniper_enabled = bool(val)
            tools._save_state()
        elif key == "nitro_sniper" and tools:
            tools._nitro_enabled = bool(val)
        elif key == "startup_rpc" and status:
            status._startup_rpc_enabled = bool(val)
            status._save_rpc_flag("startup_rpc", status._startup_rpc_enabled)
            if status._startup_rpc_enabled:
                await status.apply_default_rpc()
            else:
                await b.change_presence(activities=[])
        elif key == "startup_custom_status" and status:
            status._custom_status_enabled = bool(val)
            status._save_rpc_flag("startup_custom_status", status._custom_status_enabled)
            if status._startup_rpc_enabled:
                await status.apply_default_rpc()
        elif key == "prefix" and isinstance(val, str) and val.strip():
            from dotenv import set_key
            clean_p = val.strip()[:8]
            settings.prefix = clean_p  # type: ignore[misc]
            bot.command_prefix = clean_p
            try:
                set_key(".env", "PREFIX", clean_p)
            except Exception:
                pass
        else:
            return _json({"error": f"Unknown toggle '{key}'"}, status=400)

        snap = _snapshot_overview(bot, logs_fn)
        asyncio.create_task(broadcast({"type": "toggles", "data": snap["toggles"]}))
        return _json({"ok": True, "toggles": snap["toggles"]})

    # ── Presence, Profile & Spoofer ───────────────────────────────────────────

    async def set_custom_status(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        text = str(data.get("text", "")).strip()
        vtok, _ = _get_view_ctx(request)
        if vtok:
            r = await _view_rest("PATCH", "/users/@me/settings", vtok, json={"custom_status": {"text": text[:128]} if text else None})
            return _json({"ok": r.status_code in (200, 204), "state": text[:128] if text else "cleared"})
        b = _active_bot(request)
        status = b.get_cog("Status")
        if not text:
            await b.change_presence(activities=[])
            if status:
                status._custom_status_text = ""
                status._save_str("custom_status_text", "")
            return _json({"ok": True, "state": "cleared"})
        act = discord.CustomActivity(name="Custom Status", state=text[:128])
        await b.change_presence(activities=[act])
        if status:
            status._custom_status_text = text[:128]
            status._save_str("custom_status_text", text[:128])
        return _json({"ok": True, "state": text[:128]})

    async def set_online_status(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        mode = str(data.get("status", "online")).lower().strip()
        mapping = {
            "online": discord.Status.online,
            "idle": discord.Status.idle,
            "dnd": discord.Status.dnd,
            "invisible": discord.Status.invisible,
        }
        st = mapping.get(mode)
        if not st:
            return _json({"error": "Use online, idle, dnd, or invisible"}, status=400)
        vtok, _ = _get_view_ctx(request)
        if vtok:
            r = await _view_rest("PATCH", "/users/@me/settings", vtok, json={"status": mode})
            return _json({"ok": r.status_code in (200, 204), "status": mode})
        b = _active_bot(request)
        await b.change_presence(status=st)
        status = b.get_cog("Status")
        if status:
            status._online_status = mode
            status._save_str("online_status", mode)
        return _json({"ok": True, "status": mode})

    async def set_rich_activity(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        kind = str(data.get("kind", "playing")).lower().strip()
        title = str(data.get("title", "")).strip()[:128]
        url = str(data.get("url", "")).strip()
        elapsed = str(data.get("elapsed", "")).strip()

        status = bot.get_cog("Status")
        if kind == "clear":
            await bot.change_presence(activity=None)
            if status:
                status._activity_kind = "clear"
                status._activity_title = ""
                status._activity_extra = ""
                status._save_str("activity_kind", "clear")
                status._save_str("activity_title", "")
                status._save_str("activity_extra", "")
            return _json({"ok": True, "kind": "clear"})

        if kind == "globe":
            from modules.status import get_default_globe_activities
            from modules.tools import _parse_duration
            offset = 0.0
            if elapsed:
                if ":" in elapsed:
                    parts = elapsed.split(":")
                    try:
                        nums = [float(p) for p in parts]
                        offset = (nums[0] * 3600 + nums[1] * 60 + nums[2]) if len(nums) == 3 else (nums[0] * 60 + nums[1])
                    except ValueError:
                        return _json({"error": "Invalid HH:MM:SS timer"}, status=400)
                else:
                    parsed = _parse_duration(elapsed)
                    if parsed is None:
                        return _json({"error": "Invalid duration (use HH:MM:SS or 45m)"}, status=400)
                    offset = float(parsed)
            start_epoch = time.time() - max(0.0, offset)
            bot._start_epoch = start_epoch
            uid = bot.user.id if bot.user else 0
            st_enum = status._discord_status_enum() if status else None
            if st_enum is not None:
                await bot.change_presence(activities=get_default_globe_activities(uid, start_epoch), status=st_enum)
            else:
                await bot.change_presence(activities=get_default_globe_activities(uid, start_epoch))
            if status:
                status._activity_kind = "globe"
                status._activity_title = "Globe"
                status._activity_extra = elapsed
                status._save_str("activity_kind", "globe")
                status._save_str("activity_title", "Globe")
                status._save_str("activity_extra", elapsed)
            return _json({"ok": True, "kind": "globe", "offset_s": int(offset)})

        if not title:
            return _json({"error": "Activity title is required"}, status=400)

        if kind == "streaming":
            act = discord.Streaming(name=title, url=url or "https://twitch.tv/twitch")
        elif kind == "listening":
            act = discord.Activity(type=discord.ActivityType.listening, name=title)
        elif kind == "watching":
            act = discord.Activity(type=discord.ActivityType.watching, name=title)
        else:
            act = discord.Game(name=title)
        await bot.change_presence(activity=act)
        status = bot.get_cog("Status")
        if status:
            status._activity_kind = kind
            status._activity_title = title
            status._activity_extra = url or elapsed
            status._save_str("activity_kind", kind)
            status._save_str("activity_title", title)
            status._save_str("activity_extra", url or elapsed)
        return _json({"ok": True, "kind": kind, "title": title})

    async def set_bio(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        text = str(data.get("text", ""))[:190]
        tools = bot.get_cog("Tools")
        token_val = getattr(bot.http, "token", "") or ""
        if not tools or not token_val:
            return _json({"error": "Unavailable"}, status=503)
        resp = await tools._get_http_client().patch(
            "https://discord.com/api/v9/users/@me/profile",
            headers={"Authorization": token_val},
            json={"bio": text},
        )
        if resp.status_code != 200:
            return _json({"error": f"Discord HTTP {resp.status_code}"}, status=resp.status_code)
        status = bot.get_cog("Status")
        if status:
            status._bio_text = text
            status._save_str("bio_text", text)
        return _json({"ok": True, "bio": text})

    async def set_hypesquad(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        house = str(data.get("house", "")).lower().strip()
        house_map = {"bravery": 1, "brilliance": 2, "balance": 3}
        tools = bot.get_cog("Tools")
        token_val = getattr(bot.http, "token", "") or ""
        if not tools or not token_val:
            return _json({"error": "Unavailable"}, status=503)
        client = tools._get_http_client()
        if house == "leave":
            resp = await client.delete("https://discord.com/api/v9/hypesquad/online", headers={"Authorization": token_val})
        elif house in house_map:
            resp = await client.post("https://discord.com/api/v9/hypesquad/online", headers={"Authorization": token_val}, json={"house_id": house_map[house]})
        else:
            return _json({"error": "Choose bravery, brilliance, balance, or leave"}, status=400)
        status = bot.get_cog("Status")
        if status and resp.status_code in (200, 204):
            status._hypesquad_house = house
            status._save_str("hypesquad_house", house)
        return _json({"ok": resp.status_code in (200, 204), "status_code": resp.status_code})

    async def set_status_rotate(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        status = bot.get_cog("Status")
        if not status:
            return _json({"error": "Status module missing"}, status=503)
        data = await _body(request)
        enabled = bool(data.get("enabled", True))
        if not enabled:
            if status._rotate_task and not status._rotate_task.done():
                status._rotate_task.cancel()
                status._rotate_task = None
            return _json({"ok": True, "rotating": False})

        delay = max(5.0, float(data.get("interval", 15)))
        items = [str(s).strip() for s in (data.get("slides") or []) if str(s).strip()]
        if len(items) < 2:
            return _json({"error": "Provide at least 2 slides"}, status=400)
        if status._rotate_task and not status._rotate_task.done():
            status._rotate_task.cancel()

        async def _rotator() -> None:
            idx = 0
            try:
                while True:
                    txt = items[idx % len(items)][:128]
                    try:
                        await bot.change_presence(activities=[discord.CustomActivity(name="Custom Status", state=txt)])
                    except Exception:
                        pass
                    idx += 1
                    await asyncio.sleep(delay)
            except asyncio.CancelledError:
                pass

        status._rotate_interval = delay
        status._rotate_slides = items
        status._save_str("rotate_interval", str(delay))
        status._save_str("rotate_slides", "\n".join(items))
        status._rotate_task = asyncio.create_task(_rotator())
        return _json({"ok": True, "rotating": True, "slides": len(items), "interval": delay})

    async def control_spoofer(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        status = bot.get_cog("Status")
        tools = bot.get_cog("Tools")
        if not status or not tools:
            return _json({"error": "Modules missing"}, status=503)
        data = await _body(request)
        action = str(data.get("action", "start"))

        if action == "stop":
            status._spoofer_cancel = True
            return _json({"ok": True, "running": False})

        if status._spoofer_running:
            return _json({"error": "Spoofer already running"}, status=409)

        count = max(1, min(int(data.get("count", 15)), 50))
        interval = max(3.0, min(float(data.get("interval", 6.0)), 30.0))

        async def _run_spoofer() -> None:
            status._spoofer_running = True
            status._spoofer_cancel = False
            batch_start = time.time()
            status._spoofer_started_at = batch_start
            status._spoofer_total = count
            status._spoofer_current = 0
            status._spoofer_game = "Loading catalog..."
            status._spoofer_app_id = ""
            status._spoofer_interval = interval
            try:
                resp = await tools._get_http_client().get("https://discord.com/api/v9/applications/detectable")
                catalog = [g for g in resp.json() if g.get("id") and g.get("name") and g.get("executables")]
                selected = random.sample(catalog, min(count, len(catalog)))
                total = len(selected)
                status._spoofer_total = total
                st_enum = status._discord_status_enum()
                for idx, game in enumerate(selected, 1):
                    if status._spoofer_cancel:
                        break
                    gname = game["name"]
                    gid = str(game["id"])
                    status._spoofer_current = idx
                    status._spoofer_game = gname
                    status._spoofer_app_id = gid
                    status._spoofer_completed_total += 1
                    act = discord.Activity(
                        type=discord.ActivityType.playing,
                        application_id=int(game["id"]),
                        name=gname,
                        details="In-Game",
                        timestamps={"start": int(time.time() * 1000)},
                    )
                    st_enum = status._discord_status_enum()
                    if st_enum is not None:
                        await bot.change_presence(activities=[act], status=st_enum)
                    else:
                        await bot.change_presence(activities=[act])
                    ticks = max(1, int(interval))
                    for sec_i in range(ticks):
                        if status._spoofer_cancel:
                            break
                        elapsed_s = int(time.time() - batch_start)
                        remaining_s = max(0, int((total - idx) * interval + (ticks - sec_i)))
                        pct = int((idx / max(1, total)) * 100)
                        await broadcast({
                            "type": "job",
                            "data": {
                                "job": "spoofer",
                                "current": idx,
                                "total": total,
                                "game": gname,
                                "app_id": gid,
                                "elapsed_s": elapsed_s,
                                "remaining_s": remaining_s,
                                "pct": pct,
                                "completed_total": status._spoofer_completed_total,
                                "done": False,
                            },
                        })
                        await asyncio.sleep(1.0)
                await status.apply_default_rpc()
                status._save_str("spoofer_completed_total", str(status._spoofer_completed_total))
                await broadcast({
                    "type": "job",
                    "data": {
                        "job": "spoofer",
                        "done": True,
                        "cancelled": status._spoofer_cancel,
                        "completed_total": status._spoofer_completed_total,
                        "elapsed_s": int(time.time() - batch_start),
                    },
                })
            except Exception as e:
                log_err(f"Web spoofer error: {e}")
                await broadcast({"type": "job", "data": {"job": "spoofer", "done": True, "error": str(e)}})
            finally:
                status._spoofer_running = False
                status._spoofer_cancel = False
                status._spoofer_game = ""
                status._spoofer_app_id = ""

        asyncio.create_task(_run_spoofer())
        return _json({"ok": True, "running": True, "count": count, "interval": interval})

    # ── Intelligence, Snipes, Radar, Stalker, Keywords & Profiler ─────────────

    async def get_snipes(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        q = request.query.get("q", "").strip()
        from data.tracker import tracker
        if q:
            rows = tracker.search_snipes(q, limit=40)
        else:
            conn = tracker._get_connection()
            cur = conn.cursor()
            cur.execute("SELECT channel_id, author_id, author_name, content, attachments, timestamp FROM snipes ORDER BY id DESC LIMIT 40")
            rows = [
                {
                    "channel_id": str(r[0]),
                    "author_id": str(r[1]),
                    "author_name": r[2],
                    "content": r[3],
                    "attachments": [u for u in r[4].split("\n") if u] if r[4] else [],
                    "timestamp": r[5],
                }
                for r in cur.fetchall()
            ]
        return _json({"snipes": rows})

    async def get_radar(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        tools = bot.get_cog("Tools")
        return _json({"radar": list(tools._ghost_pings)[::-1] if tools else []})

    async def clear_radar(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        tools = bot.get_cog("Tools")
        if tools:
            tools._ghost_pings.clear()
        return _json({"ok": True})

    async def get_stalk(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        tools = bot.get_cog("Tools")
        return _json({
            "targets": [str(u) for u in sorted(tools._stalk_targets)] if tools else [],
            "logs": list(tools._stalk_logs)[::-1] if tools else [],
        })

    async def update_stalk(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        tools = bot.get_cog("Tools")
        if not tools:
            return _json({"error": "Tools missing"}, status=503)
        data = await _body(request)
        action = str(data.get("action", "add"))
        uid = int(str(data.get("user_id", "0")).strip())
        if action == "clear":
            tools._stalk_targets.clear()
        elif uid:
            if action == "remove":
                tools._stalk_targets.discard(uid)
            else:
                tools._stalk_targets.add(uid)
        tools._save_state()
        return _json({"ok": True, "targets": [str(u) for u in sorted(tools._stalk_targets)]})

    async def get_keywords(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        tools = bot.get_cog("Tools")
        return _json({
            "keywords": sorted(tools._keywords) if tools else [],
            "hits": list(tools._keyword_hits)[::-1] if tools else [],
            "webhook_set": bool(tools and tools._alert_webhook),
        })

    async def update_keywords(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        tools = bot.get_cog("Tools")
        if not tools:
            return _json({"error": "Tools missing"}, status=503)
        data = await _body(request)
        action = str(data.get("action", "add"))
        phrase = str(data.get("phrase", "")).strip().lower()
        if action == "clear":
            tools._keywords.clear()
        elif action == "remove" and phrase:
            tools._keywords.discard(phrase)
        elif phrase:
            tools._keywords.add(phrase)
        tools._save_state()
        return _json({"ok": True, "keywords": sorted(tools._keywords)})

    async def set_alert_webhook(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        tools = bot.get_cog("Tools")
        if not tools:
            return _json({"error": "Tools missing"}, status=503)
        data = await _body(request)
        url = str(data.get("url", "")).strip()
        tools._alert_webhook = url if url.startswith("https://") else None
        tools._save_state()
        return _json({"ok": True, "webhook_set": bool(tools._alert_webhook)})

    async def vanity_handler(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        tools = bot.get_cog("Tools")
        if not tools:
            return _json({"error": "Tools missing"}, status=503)
        if request.method == "DELETE":
            auth.authenticate_request(request, require_csrf=True)
            if tools._vanity_task and not tools._vanity_task.done():
                tools._vanity_task.cancel()
                tools._vanity_task = None
            target = tools._vanity_target
            tools._vanity_target = None
            return _json({"ok": True, "stopped": target})
        if request.method == "POST":
            auth.authenticate_request(request, require_csrf=True)
            data = await _body(request)
            code = str(data.get("code", "")).rstrip("/").split("/")[-1].strip()
            if not code:
                return _json({"error": "Vanity code required"}, status=400)
            target_gid = int(str(data.get("guild_id") or "0") or 0) or None
            delay = max(5.0, min(float(data.get("interval", 8.0)), 60.0))
            if tools._vanity_task and not tools._vanity_task.done():
                tools._vanity_task.cancel()
            tools._vanity_target = code

            async def _poll() -> None:
                client = tools._get_http_client()
                token_val = getattr(bot.http, "token", "") or ""
                try:
                    while True:
                        resp = await client.get(f"https://discord.com/api/v9/invites/{code}")
                        if resp.status_code == 404:
                            note = "Alert only (no guild set)."
                            if target_gid and token_val:
                                cl = await client.patch(
                                    f"https://discord.com/api/v9/guilds/{target_gid}/vanity-url",
                                    headers={"Authorization": token_val},
                                    json={"code": code},
                                )
                                note = f"Auto-claim HTTP {cl.status_code}"
                            await broadcast({"type": "job", "data": {"job": "vanity", "code": code, "dropped": True, "note": note}})
                            await tools._forward_alert(f"Vanity `{code}` Dropped", note)
                            break
                        await asyncio.sleep(delay)
                except asyncio.CancelledError:
                    pass

            tools._vanity_task = asyncio.create_task(_poll())
            return _json({"ok": True, "target": code, "interval": delay})
        running = bool(tools._vanity_task and not tools._vanity_task.done())
        return _json({"running": running, "target": tools._vanity_target if running else None})

    async def inspect_tool(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        tools = bot.get_cog("Tools")
        if not tools:
            return _json({"error": "Tools missing"}, status=503)
        data = await _body(request)
        kind = str(data.get("kind", "ip")).lower().strip()
        target = str(data.get("target", "")).strip()
        if not target:
            return _json({"error": "Target input required"}, status=400)
        client = tools._get_http_client()
        try:
            if kind == "ip":
                host = target.replace("https://", "").replace("http://", "").split("/")[0]
                r = await client.get(f"http://ip-api.com/json/{host}?fields=status,message,country,regionName,city,timezone,isp,org,as,query")
                return _json({"ok": True, "kind": "ip", "result": r.json()})
            if kind == "dns":
                host = target.replace("https://", "").replace("http://", "").split("/")[0]
                infos = await asyncio.get_running_loop().getaddrinfo(host, None)
                ips = sorted({i[4][0] for i in infos})
                return _json({"ok": True, "kind": "dns", "result": {"host": host, "records": ips}})
            if kind == "headers":
                url = target if target.startswith(("http://", "https://")) else f"https://{target}"
                resp = await client.head(url, follow_redirects=True)
                return _json({"ok": True, "kind": "headers", "result": {"url": url, "status": resp.status_code, "headers": dict(list(resp.headers.items())[:14])}})
            if kind == "crypto":
                alias_map = {"btc": "bitcoin", "eth": "ethereum", "sol": "solana", "xrp": "ripple", "doge": "dogecoin", "ltc": "litecoin"}
                cid = alias_map.get(target.lower(), target.lower())
                r = await client.get(f"https://api.coingecko.com/api/v3/simple/price?ids={cid}&vs_currencies=usd&include_24hr_change=true")
                return _json({"ok": True, "kind": "crypto", "result": {"coin": cid, "data": r.json().get(cid)}})
            if kind == "token":
                r = await client.get("https://discord.com/api/v9/users/@me", headers={"Authorization": target})
                if r.status_code != 200:
                    return _json({"ok": True, "kind": "token", "result": {"valid": False, "status": r.status_code}})
                u = r.json()
                return _json({"ok": True, "kind": "token", "result": {"valid": True, "id": u.get("id"), "username": u.get("username"), "mfa": u.get("mfa_enabled"), "verified": u.get("verified")}})
        except Exception as e:
            return _json({"error": str(e)}, status=500)
        return _json({"error": "Unknown tool kind"}, status=400)

    async def friends_action(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        tools = bot.get_cog("Tools")
        if not tools:
            return _json({"error": "Tools missing"}, status=503)
        snap_file = Path("data") / "backups" / "friends.json"
        if request.method == "POST":
            auth.authenticate_request(request, require_csrf=True)
            data = await _body(request)
            act = str(data.get("action", "backup"))
            if act == "backup":
                snap = tools._snapshot_friends()
                snap_file.parent.mkdir(parents=True, exist_ok=True)
                snap_file.write_text(json.dumps({"ts": int(time.time()), "friends": snap}, indent=2), encoding="utf-8")
                return _json({"ok": True, "count": len(snap)})
            token_val = getattr(bot.http, "token", "") or ""
            client = tools._get_http_client()
            resp = await client.get("https://discord.com/api/v9/users/@me/relationships", headers={"Authorization": token_val})
            count = 0
            if resp.status_code == 200:
                target_type = 3 if act == "accept" else 4
                for rel in resp.json():
                    if rel.get("type") == target_type:
                        url = f"https://discord.com/api/v9/users/@me/relationships/{rel['id']}"
                        r = await (client.put(url, headers={"Authorization": token_val}, json={}) if act == "accept" else client.delete(url, headers={"Authorization": token_val}))
                        if r.status_code in (200, 204):
                            count += 1
                        await asyncio.sleep(0.45)
            return _json({"ok": True, "processed": count})

        # GET -> diff
        cur = tools._snapshot_friends()
        if not snap_file.exists():
            return _json({"baseline_exists": False, "current_count": len(cur), "removed": [], "added": []})
        old_data = json.loads(snap_file.read_text(encoding="utf-8"))
        removed, added = tools._diff_relationships(old_data.get("friends", {}), cur)
        return _json({
            "baseline_exists": True,
            "baseline_ts": old_data.get("ts", 0),
            "current_count": len(cur),
            "old_count": len(old_data.get("friends", {})),
            "removed": removed,
            "added": added,
        })

    async def profile_user(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        tools = bot.get_cog("Tools")
        if not tools:
            return _json({"error": "Tools missing"}, status=503)
        data = await _body(request)
        raw_uid = str(data.get("user_id", "")).strip()
        if raw_uid.lower() in ("me", "self", "@me") and getattr(bot, "user", None):
            uid = int(bot.user.id)
        else:
            try:
                uid = int(raw_uid)
            except ValueError:
                return _json({"error": "Enter a valid numeric Discord user ID (or 'me')"}, status=400)

        target = bot.get_user(uid)
        mutuals = []
        platforms: set[str] = set()
        live_status = "offline"
        voice_loc = None
        activities_out: list[dict[str, str]] = []

        for g in bot.guilds:
            m = g.get_member(uid)
            if not m:
                continue
            if not target:
                target = m
            if str(m.status) != "offline":
                live_status = str(m.status)
            if str(getattr(m, "desktop_status", "offline")) != "offline":
                platforms.add("Desktop")
            if str(getattr(m, "mobile_status", "offline")) != "offline":
                platforms.add("Mobile")
            if str(getattr(m, "web_status", "offline")) != "offline":
                platforms.add("Web")
            if m.voice and m.voice.channel and not voice_loc:
                voice_loc = f"{g.name} / #{m.voice.channel.name}"
            if not activities_out and getattr(m, "activities", None):
                for a in m.activities:
                    atype = getattr(a.type, "name", "activity") if hasattr(a, "type") else "activity"
                    adet = getattr(a, "state", None) or getattr(a, "details", None) or ""
                    activities_out.append({"type": atype, "name": getattr(a, "name", "") or "", "detail": str(adet)})
            roles_list = [r.name for r in reversed(m.roles) if not r.is_default()][:8]
            joined_iso = m.joined_at.strftime("%Y-%m-%d") if getattr(m, "joined_at", None) else "—"
            boost_iso = m.premium_since.strftime("%Y-%m-%d") if getattr(m, "premium_since", None) else ""
            mutuals.append({
                "guild": g.name,
                "guild_id": str(g.id),
                "nick": m.nick or "",
                "top_role": m.top_role.name if m.top_role and not m.top_role.is_default() else "@everyone",
                "joined": joined_iso,
                "boosting": boost_iso,
                "roles": roles_list,
            })

        if not target:
            try:
                target = await bot.fetch_user(uid)
            except Exception:
                target = None

        badges: list[str] = []
        flags = getattr(target, "public_flags", None) if target else None
        if flags:
            flag_names = [
                ("staff", "Staff"), ("partner", "Partner"), ("hypesquad", "HypeSquad"),
                ("hypesquad_bravery", "Bravery"), ("hypesquad_brilliance", "Brilliance"),
                ("hypesquad_balance", "Balance"), ("bug_hunter", "Bug Hunter"),
                ("bug_hunter_level_2", "Bug Hunter II"), ("early_supporter", "Early Supporter"),
                ("verified_bot_developer", "Verified Bot Dev"), ("active_developer", "Active Dev"),
            ]
            for attr, label in flag_names:
                if getattr(flags, attr, False):
                    badges.append(label)

        # Enrich with Discord REST profile when token is active
        bio = ""
        pronouns = ""
        banner_url = str(target.banner.url) if target and getattr(target, "banner", None) else ""
        nitro_since = ""
        connected: list[dict[str, str]] = []
        token_val = getattr(bot.http, "token", "") or ""
        if token_val:
            try:
                resp = await tools._get_http_client().get(
                    f"https://discord.com/api/v9/users/{uid}/profile?with_mutual_guilds=false&with_mutual_friends=false",
                    headers={"Authorization": token_val},
                )
                if resp.status_code == 200:
                    pdata = resp.json()
                    up = pdata.get("user_profile") or {}
                    bio = up.get("bio") or ""
                    pronouns = up.get("pronouns") or ""
                    nitro_since = (pdata.get("premium_since") or "")[:10]
                    connected = [
                        {"type": str(c.get("type", "")), "name": str(c.get("name", ""))}
                        for c in (pdata.get("connected_accounts") or [])[:8]
                    ]
                    uobj = pdata.get("user") or {}
                    if uobj.get("banner") and not banner_url:
                        ext = "gif" if str(uobj["banner"]).startswith("a_") else "png"
                        banner_url = f"https://cdn.discordapp.com/banners/{uid}/{uobj['banner']}.{ext}?size=600"
            except Exception:
                pass

        created_iso = "—"
        age_days = 0
        if target and getattr(target, "created_at", None):
            created_iso = target.created_at.strftime("%Y-%m-%d %H:%M UTC")
            age_days = max(0, int((time.time() - target.created_at.timestamp()) // 86400))

        from data.tracker import tracker
        msg_stats = tracker.get_stats(uid, None)

        return _json({
            "user_id": str(uid),
            "username": str(target) if target else f"User {uid}",
            "global_name": getattr(target, "global_name", None) or (target.name if target else f"User {uid}"),
            "avatar": str(target.display_avatar.url) if target and getattr(target, "display_avatar", None) else "",
            "banner": banner_url,
            "is_bot": bool(getattr(target, "bot", False)),
            "created_at": created_iso,
            "age_days": age_days,
            "badges": badges,
            "bio": bio,
            "pronouns": pronouns,
            "nitro_since": nitro_since,
            "connected_accounts": connected,
            "status": live_status,
            "platforms": sorted(platforms),
            "activities": activities_out,
            "voice": voice_loc,
            "mutuals": mutuals,
            "messages_global": msg_stats.get("global_all", 0),
            "messages_today": msg_stats.get("global_today", 0),
        })

    # ── Guilds, Moderation & Voice ────────────────────────────────────────────

    async def list_guilds(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        vtok, _ = _get_view_ctx(request)
        if vtok:
            gr = await _view_rest("GET", "/users/@me/guilds?with_counts=true", vtok)
            if gr.status_code != 200:
                return _json({"error": f"Discord HTTP {gr.status_code}"}, status=gr.status_code)
            raw_guilds = gr.json() or []
            sem = asyncio.Semaphore(6)

            async def _fetch_g(g: dict[str, Any]) -> dict[str, Any]:
                gid = str(g.get("id", ""))
                icon = g.get("icon")
                vcs: list[dict[str, Any]] = []
                tcs: list[dict[str, Any]] = []
                async with sem:
                    try:
                        cr = await _view_rest("GET", f"/guilds/{gid}/channels", vtok)
                        if cr.status_code == 200:
                            chs = sorted(cr.json() or [], key=lambda x: x.get("position", 0))
                            for c in chs:
                                ctype = c.get("type")
                                if ctype in (0, 5):
                                    tcs.append({"id": str(c["id"]), "name": c.get("name", "channel")})
                                elif ctype in (2, 13):
                                    vcs.append({"id": str(c["id"]), "name": c.get("name", "voice"), "members": 0})
                    except Exception:
                        pass
                return {
                    "id": gid,
                    "name": g.get("name", "Server"),
                    "icon": f"https://cdn.discordapp.com/icons/{gid}/{icon}.png?size=128" if icon else "",
                    "member_count": int(g.get("approximate_member_count") or 0),
                    "roles_count": 0,
                    "channels_count": len(tcs) + len(vcs),
                    "locked": False,
                    "voice_channels": vcs,
                    "text_channels": tcs,
                }

            out = await asyncio.gather(*[_fetch_g(g) for g in raw_guilds[:25]])
            return _json({"guilds": list(out)})

        b = _active_bot(request)
        mod = b.get_cog("Moderation")
        locked = set(getattr(mod, "_lockdown_saved", {}).keys()) if mod else set()
        out = []
        for g in b.guilds:
            me = getattr(g, "me", None) or (
                g.get_member(b.user.id) if getattr(b, "user", None) and hasattr(g, "get_member") else None
            )
            def _can_view(ch: Any) -> bool:
                if me is not None and hasattr(ch, "permissions_for"):
                    try:
                        return bool(ch.permissions_for(me).view_channel)
                    except Exception:
                        return True
                return True
            vcs = [
                {"id": str(c.id), "name": c.name, "members": len(getattr(c, "members", []) or [])}
                for c in sorted(getattr(g, "voice_channels", []) or [], key=lambda x: getattr(x, "position", 0))
                if _can_view(c)
            ]
            tcs = [
                {"id": str(c.id), "name": c.name}
                for c in sorted(getattr(g, "text_channels", []) or [], key=lambda x: getattr(x, "position", 0))
                if _can_view(c)
            ]
            out.append({
                "id": str(g.id),
                "name": g.name,
                "icon": str(g.icon.url) if g.icon else "",
                "member_count": g.member_count or len(g.members),
                "roles_count": len(g.roles),
                "channels_count": len(g.channels),
                "locked": g.id in locked,
                "voice_channels": vcs,
                "text_channels": tcs,
            })
        return _json({"guilds": out})

    async def dispatch_send(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        cid_raw = str(data.get("channel_id", "")).strip()
        content = str(data.get("content", "")).strip()[:2000]
        if not cid_raw or not content:
            return _json({"error": "Channel and message content required"}, status=400)
        ch = bot.get_channel(int(cid_raw))
        if not ch:
            return _json({"error": "Channel not found"}, status=404)
        msg = await ch.send(content)
        return _json({"ok": True, "message_id": str(msg.id)})

    async def dispatch_webhook(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        tools = bot.get_cog("Tools")
        if not tools:
            return _json({"error": "Tools missing"}, status=503)
        data = await _body(request)
        url = str(data.get("url", "")).strip()
        content = str(data.get("content", "")).strip()[:2000]
        username = str(data.get("username", "")).strip()[:80]
        if not url.startswith("https://discord.com/api/webhooks/") and not url.startswith("https://canary.discord.com/api/webhooks/"):
            return _json({"error": "Valid Discord webhook URL required"}, status=400)
        if not content:
            return _json({"error": "Message content required"}, status=400)
        payload: dict[str, Any] = {"content": content}
        if username:
            payload["username"] = username
        r = await tools._get_http_client().post(url, json=payload)
        return _json({"ok": r.status_code in (200, 204), "status": r.status_code})

    async def audit_guild(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        gid = int(request.match_info["id"])
        guild = bot.get_guild(gid)
        if not guild:
            return _json({"error": "Guild not found"}, status=404)
        flags = ("administrator", "manage_guild", "manage_roles", "manage_channels", "manage_webhooks", "ban_members", "kick_members", "mention_everyone")
        default_risks = [f for f in flags if getattr(guild.default_role.permissions, f, False)]
        admin_roles = [r.name for r in guild.roles if not r.is_default() and not r.managed and r.permissions.administrator]
        exposed_ch = [ch.name for ch in guild.channels if (ow := ch.overwrites_for(guild.default_role)) and (ow.manage_webhooks is True or ow.manage_channels is True or ow.manage_permissions is True)]
        return _json({
            "guild": guild.name,
            "roles_scanned": len(guild.roles),
            "channels_scanned": len(guild.channels),
            "everyone_risks": default_risks,
            "admin_roles": admin_roles,
            "exposed_channels": exposed_ch,
        })

    async def backup_guild_download(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        gid = int(request.match_info["id"])
        guild = bot.get_guild(gid)
        if not guild:
            return _json({"error": "Guild not found"}, status=404)
        snap = {
            "id": str(guild.id),
            "name": guild.name,
            "roles": [{"name": r.name, "color": r.color.value, "perms": r.permissions.value} for r in guild.roles if not r.is_default()],
            "categories": [{"name": c.name, "channels": [ch.name for ch in c.channels]} for c in guild.categories],
        }
        return web.Response(
            text=json.dumps(snap, indent=2),
            content_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="globe_backup_{guild.id}.json"'},
        )

    async def guild_lockdown(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        mod = bot.get_cog("Moderation")
        data = await _body(request)
        gid = int(str(data.get("guild_id", "0")))
        lock = bool(data.get("lock", True))
        guild = bot.get_guild(gid)
        if not mod or not guild:
            return _json({"error": "Guild not found"}, status=404)
        changed = 0
        if lock:
            saved = {}
            for ch in guild.text_channels:
                ow = ch.overwrites_for(guild.default_role)
                saved[ch.id] = ow.send_messages
                if ow.send_messages is not False:
                    ow.send_messages = False
                    try:
                        await ch.set_permissions(guild.default_role, overwrite=ow)
                        changed += 1
                        await asyncio.sleep(0.35)
                    except Exception:
                        pass
            mod._lockdown_saved[guild.id] = saved
        else:
            saved = mod._lockdown_saved.pop(guild.id, {})
            for ch in guild.text_channels:
                ow = ch.overwrites_for(guild.default_role)
                target_val = saved.get(ch.id, None)
                if ow.send_messages != target_val:
                    ow.send_messages = target_val
                    try:
                        await ch.set_permissions(guild.default_role, overwrite=ow)
                        changed += 1
                        await asyncio.sleep(0.35)
                    except Exception:
                        pass
        return _json({"ok": True, "locked": lock, "channels_updated": changed})

    async def voice_control(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        voice = bot.get_cog("Voice")
        if not voice:
            return _json({"error": "Voice module missing"}, status=503)
        data = await _body(request)
        act = str(data.get("action", "leave"))

        if act == "leave":
            voice._stay_channel_id = None
            for vc in list(bot.voice_clients):
                try:
                    await vc.disconnect(force=True)
                except Exception:
                    pass
            return _json({"ok": True, "connected": False})

        if act == "join":
            cid = int(str(data.get("channel_id", "0")))
            mode = str(data.get("mode", "deaf")).lower()
            ch = bot.get_channel(cid)
            if not isinstance(ch, (discord.VoiceChannel, discord.StageChannel)):
                return _json({"error": "Voice channel not found"}, status=404)
            voice._stay_mute = mode in ("deaf", "mute")
            voice._stay_deaf = mode == "deaf"
            voice._stay_channel_id = ch.id
            if ch.guild.voice_client:
                await ch.guild.voice_client.disconnect(force=True)
            await ch.connect(self_deaf=voice._stay_deaf, self_mute=voice._stay_mute, reconnect=True)
            return _json({"ok": True, "channel": ch.name})

        if act == "follow":
            uid_raw = str(data.get("user_id", "")).strip()
            if not uid_raw or uid_raw.lower() == "off":
                voice._follow_target_id = None
                return _json({"ok": True, "follow_id": None})
            voice._follow_target_id = int(uid_raw)
            return _json({"ok": True, "follow_id": str(voice._follow_target_id)})

        return _json({"error": "Invalid action"}, status=400)

    # ── DMs, Bookmarks, Schedules & System ────────────────────────────────────

    def _snowflake_ms(sf: Any) -> int:
        try:
            val = int(sf or 0)
            return ((val >> 22) + 1420070400000) if val > 0 else 0
        except Exception:
            return 0

    def _serialize_dm_msg(m: Any) -> dict[str, Any]:
        ref_info = None
        ref = getattr(m, "reference", None)
        if ref and getattr(ref, "resolved", None) and isinstance(ref.resolved, discord.Message):
            rm = ref.resolved
            ref_info = {
                "id": str(rm.id),
                "author": getattr(rm.author, "global_name", None) or getattr(rm.author, "name", None) or str(rm.author),
                "content": (rm.content or "[Attachment]")[:120],
            }
        elif ref and getattr(ref, "message_id", None):
            ref_info = {"id": str(ref.message_id), "author": "Message", "content": "Referenced message"}
        atts = [
            {
                "filename": a.filename,
                "url": a.url,
                "content_type": getattr(a, "content_type", "") or "",
                "is_image": str(getattr(a, "content_type", "") or "").startswith("image/")
                or str(a.filename).lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")),
                "size": getattr(a, "size", 0),
            }
            for a in (getattr(m, "attachments", []) or [])
        ]
        embeds = [
            {"title": e.title or "", "description": (e.description or "")[:300]}
            for e in (getattr(m, "embeds", []) or [])[:3]
        ]
        return {
            "id": str(m.id),
            "channel_id": str(m.channel.id),
            "author_id": str(m.author.id),
            "author": str(m.author),
            "global_name": getattr(m.author, "global_name", None) or getattr(m.author, "name", None) or str(m.author),
            "avatar": str(m.author.display_avatar.url) if getattr(m.author, "display_avatar", None) else "",
            "is_self": bool(getattr(bot, "user", None) and m.author.id == bot.user.id),
            "content": m.content or "",
            "created_at": m.created_at.strftime("%H:%M") if getattr(m, "created_at", None) else "",
            "ts_ms": int(m.created_at.timestamp() * 1000) if getattr(m, "created_at", None) else _snowflake_ms(m.id),
            "attachments": atts,
            "embeds": embeds,
            "reply_to": ref_info,
        }

    async def list_dms(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        vtok, _ = _get_view_ctx(request)
        if vtok:
            dr = await _view_rest("GET", "/users/@me/channels", vtok)
            if dr.status_code != 200:
                return _json({"error": f"Discord HTTP {dr.status_code}"}, status=dr.status_code)
            items = []
            for ch in (dr.json() or []):
                ctype = ch.get("type")
                if ctype not in (1, 3):
                    continue
                is_group = ctype == 3
                cid = str(ch.get("id", ""))
                last_sf = ch.get("last_message_id")
                last_ms = max(_snowflake_ms(int(last_sf)) if str(last_sf or "").isdigit() else 0, _snowflake_ms(int(cid)) if cid.isdigit() else 0)
                recips = ch.get("recipients") or []
                if not is_group and recips:
                    r0 = recips[0]
                    rid = str(r0.get("id", ""))
                    uname = r0.get("username") or "user"
                    label = r0.get("global_name") or uname
                    av_h = r0.get("avatar")
                    av = f"https://cdn.discordapp.com/avatars/{rid}/{av_h}.png?size=64" if av_h and rid else ""
                else:
                    label = ch.get("name") or f"Group ({len(recips)})"
                    uname = f"{len(recips)} members"
                    rid = ""
                    ic = ch.get("icon")
                    av = f"https://cdn.discordapp.com/channel-icons/{cid}/{ic}.png?size=64" if ic else ""
                items.append({
                    "id": cid,
                    "recipient": uname,
                    "global_name": label,
                    "recipient_id": rid,
                    "avatar": av,
                    "is_group": is_group,
                    "last_message_id": str(last_sf or ""),
                    "last_ms": last_ms,
                    "_sf_sort": int(last_sf or 0) if str(last_sf or "").isdigit() else 0,
                    "preview": "",
                })
            items.sort(key=lambda x: (x["last_ms"], x["_sf_sort"], int(x["id"]) if x["id"].isdigit() else 0), reverse=True)
            for it in items:
                it.pop("_sf_sort", None)
            return _json({"dms": items[:80]})

        from data.tracker import tracker
        b = _active_bot(request)
        dm_ts = tracker.get_dm_last_activity()
        items = []
        for ch in getattr(b, "private_channels", []) or []:
            is_dm = isinstance(ch, discord.DMChannel) and ch.recipient
            is_group = isinstance(ch, discord.GroupChannel)
            if not (is_dm or is_group):
                continue
            last_sf = getattr(ch, "last_message_id", None)
            last_ms = max(_snowflake_ms(last_sf), int(dm_ts.get(ch.id, 0.0) * 1000), _snowflake_ms(ch.id))
            last_msg = getattr(ch, "last_message", None)
            preview = (getattr(last_msg, "content", "") or "")[:72] if last_msg else ""
            if is_dm:
                rec = ch.recipient
                label = getattr(rec, "global_name", None) or getattr(rec, "name", None) or str(rec)
                uname = str(rec)
                rid = str(rec.id)
                av = str(rec.display_avatar.url) if rec.display_avatar else ""
            else:
                label = getattr(ch, "name", None) or f"Group ({len(getattr(ch, 'recipients', []))})"
                uname = f"{len(getattr(ch, 'recipients', []))} members"
                rid = ""
                av = str(ch.icon.url) if getattr(ch, "icon", None) else ""
            items.append({
                "id": str(ch.id),
                "recipient": uname,
                "global_name": label,
                "recipient_id": rid,
                "avatar": av,
                "is_group": is_group,
                "last_message_id": str(last_sf or ""),
                "last_ms": last_ms,
                "_sf_sort": int(last_sf or 0),
                "preview": preview,
            })
        items.sort(key=lambda x: (x["last_ms"], x["_sf_sort"], int(x["id"])), reverse=True)
        for it in items:
            it.pop("_sf_sort", None)
        return _json({"dms": items[:80]})

    async def _resolve_channel(cid: int, target_bot: Any = None) -> Any:
        tb = target_bot or bot
        ch = tb.get_channel(cid)
        if not ch:
            try:
                ch = await tb.fetch_channel(cid)
            except Exception:
                ch = None
        return ch

    async def _channel_messages_get(request: web.Request, cid: int) -> web.Response:
        limit = max(5, min(int(request.query.get("limit", "40")), 100))
        before_raw = request.query.get("before", "").strip()
        vtok, _ = _get_view_ctx(request)
        if vtok:
            qs = f"limit={limit}" + (f"&before={before_raw}" if before_raw.isdigit() else "")
            mr = await _view_rest("GET", f"/channels/{cid}/messages?{qs}", vtok)
            if mr.status_code != 200:
                return _json({"error": f"Discord HTTP {mr.status_code}"}, status=mr.status_code)
            raw_msgs = mr.json() or []
            rows = [_serialize_rest_msg(m) for m in reversed(raw_msgs)]
            return _json({
                "channel_id": str(cid),
                "messages": rows,
                "has_more": len(rows) == limit,
                "recipients": [],
            })

        ch = await _resolve_channel(cid, _active_bot(request))
        if not ch:
            return _json({"error": "Channel not found"}, status=404)

        kwargs: dict[str, Any] = {"limit": limit, "oldest_first": False}
        if before_raw.isdigit():
            kwargs["before"] = discord.Object(id=int(before_raw))

        rows = []
        async for m in ch.history(**kwargs):
            rows.append(_serialize_dm_msg(m))
        rows.reverse()

        rec = getattr(ch, "recipient", None)
        recipients_meta = []
        if rec:
            recipients_meta.append({"id": str(rec.id), "name": getattr(rec, "global_name", None) or rec.name, "username": str(rec)})
        elif getattr(ch, "recipients", None):
            for r_u in ch.recipients[:10]:
                recipients_meta.append({"id": str(r_u.id), "name": getattr(r_u, "global_name", None) or r_u.name, "username": str(r_u)})

        return _json({
            "channel_id": str(cid),
            "messages": rows,
            "has_more": len(rows) == limit,
            "recipients": recipients_meta,
        })

    async def _channel_messages_post(request: web.Request, cid: int) -> web.Response:
        vtok, _ = _get_view_ctx(request)
        if vtok:
            data = await _body(request)
            content = str(data.get("content", "")).strip()[:2000]
            reply_to = str(data.get("reply_to", "")).strip()
            mention_author = bool(data.get("mention_author", True))
            if not content:
                return _json({"error": "Message text required"}, status=400)
            payload: dict[str, Any] = {"content": content}
            if reply_to.isdigit():
                payload["message_reference"] = {"message_id": reply_to}
                if not mention_author:
                    payload["allowed_mentions"] = {"replied_user": False}
            sr = await _view_rest("POST", f"/channels/{cid}/messages", vtok, json=payload)
            if sr.status_code not in (200, 201):
                return _json({"error": f"Discord HTTP {sr.status_code}"}, status=sr.status_code)
            return _json({"ok": True, "message": _serialize_rest_msg(sr.json())})

        ch = await _resolve_channel(cid, _active_bot(request))
        if not ch:
            return _json({"error": "Channel not found"}, status=404)

        content = ""
        reply_to = ""
        mention_author = True
        files: list[discord.File] = []

        if (request.content_type or "").startswith("multipart/"):
            reader = await request.multipart()
            while True:
                part = await reader.next()
                if part is None:
                    break
                if part.name == "content":
                    content = (await part.text()).strip()[:2000]
                elif part.name == "reply_to":
                    reply_to = (await part.text()).strip()
                elif part.name == "mention_author":
                    mention_author = (await part.text()).strip().lower() not in ("0", "false", "no")
                elif part.name == "file" and part.filename:
                    buf = bytearray()
                    while True:
                        chunk = await part.read_chunk(65536)
                        if not chunk:
                            break
                        buf.extend(chunk)
                        if len(buf) > 25 * 1024 * 1024:
                            return _json({"error": "Attachment exceeds 25 MB limit"}, status=413)
                    if buf:
                        files.append(discord.File(io.BytesIO(bytes(buf)), filename=part.filename))
        else:
            data = await _body(request)
            content = str(data.get("content", "")).strip()[:2000]
            reply_to = str(data.get("reply_to", "")).strip()
            mention_author = bool(data.get("mention_author", True))

        if not content and not files:
            return _json({"error": "Message text or attachment required"}, status=400)

        send_kwargs: dict[str, Any] = {}
        if content:
            send_kwargs["content"] = content
        if files:
            send_kwargs["files"] = files
        if reply_to.isdigit():
            send_kwargs["reference"] = ch.get_partial_message(int(reply_to))
            send_kwargs["mention_author"] = mention_author

        msg = await ch.send(**send_kwargs)
        return _json({"ok": True, "message": _serialize_dm_msg(msg)})

    async def dm_messages_get(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        return await _channel_messages_get(request, int(request.match_info["id"]))

    async def dm_messages_post(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        return await _channel_messages_post(request, int(request.match_info["id"]))

    async def guild_channel_messages_get(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        return await _channel_messages_get(request, int(request.match_info["cid"]))

    async def guild_channel_messages_post(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        return await _channel_messages_post(request, int(request.match_info["cid"]))

    async def export_dm(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        cid = int(request.match_info["id"])
        limit = max(10, min(int(request.query.get("limit", "200")), 1000))
        ch = bot.get_channel(cid)
        if not ch:
            return _json({"error": "DM channel not found"}, status=404)
        rows = []
        async for m in ch.history(limit=limit, oldest_first=False):
            ts = m.created_at.strftime("%Y-%m-%d %H:%M:%S") if m.created_at else "unknown"
            rows.append(f"[{ts}] {m.author} ({m.author.id}): {m.content or '[Media/Embed]'}")
        rows.reverse()
        return web.Response(
            text="\n".join(rows),
            content_type="text/plain",
            headers={"Content-Disposition": f'attachment; filename="dm_transcript_{cid}.txt"'},
        )

    async def wipe_dm(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        cid = int(request.match_info["id"])
        ch = bot.get_channel(cid)
        if not ch or not bot.user:
            return _json({"error": "DM channel not found"}, status=404)

        async def _wipe_job() -> None:
            deleted = 0
            scanned = 0
            pace = 0.28
            async for m in ch.history(limit=None):
                scanned += 1
                if m.author.id != bot.user.id or m.type not in (discord.MessageType.default, discord.MessageType.reply):
                    continue
                for _ in range(3):
                    try:
                        await m.delete()
                        deleted += 1
                        if deleted % 10 == 0:
                            await broadcast({"type": "job", "data": {"job": "deletedm", "channel_id": str(cid), "deleted": deleted, "scanned": scanned, "done": False}})
                        await asyncio.sleep(pace + random.uniform(0.04, 0.14))
                        break
                    except discord.HTTPException as e:
                        if getattr(e, "status", None) == 429:
                            pace = min(pace + 0.05, 0.75)
                            await asyncio.sleep(float(getattr(e, "retry_after", 2.0) or 2.0) + 0.35)
                        else:
                            break
            await broadcast({"type": "job", "data": {"job": "deletedm", "channel_id": str(cid), "deleted": deleted, "scanned": scanned, "done": True}})

        asyncio.create_task(_wipe_job())
        return _json({"ok": True, "started": True})

    async def bookmarks_handler(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        from data.tracker import tracker
        if request.method == "POST":
            auth.authenticate_request(request, require_csrf=True)
            data = await _body(request)
            tag = str(data.get("tag", "web") or "web").strip()[:40]
            author_name = str(data.get("author_name", "Unknown") or "Unknown").strip()[:80]
            content = str(data.get("content", "") or "").strip()[:1500]
            jump_url = str(data.get("jump_url", "") or "").strip()[:300]
            if not content:
                return _json({"error": "Bookmark content required"}, status=400)
            bid = tracker.add_bookmark(tag, author_name, content, jump_url)
            return _json({"ok": True, "id": bid, "bookmarks": tracker.list_bookmarks(limit=30)})
        if request.method == "DELETE":
            auth.authenticate_request(request, require_csrf=True)
            bid = int(request.match_info["id"])
            return _json({"ok": tracker.delete_bookmark(bid)})
        tag = request.query.get("tag", "").strip()
        return _json({"bookmarks": tracker.list_bookmarks(tag=tag, limit=30)})

    async def schedules_handler(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        tools = bot.get_cog("Tools")
        if not tools:
            return _json({"schedules": []})
        if request.method == "POST":
            auth.authenticate_request(request, require_csrf=True)
            data = await _body(request)
            cid = int(str(data.get("channel_id", "0") or "0"))
            interval_str = str(data.get("interval", "")).strip()
            text = str(data.get("text", "")).strip()[:1900]
            ch = bot.get_channel(cid)
            if not ch or not text or not interval_str:
                return _json({"error": "Valid channel_id, interval, and text required"}, status=400)
            from modules.tools import _parse_duration
            secs = _parse_duration(interval_str)
            if secs is None or secs < 15:
                return _json({"error": "Minimum interval is 15s (e.g. 30s, 15m, 1h)"}, status=400)
            tools._schedule_seq += 1
            sid = tools._schedule_seq

            async def _sched_loop() -> None:
                try:
                    while True:
                        await asyncio.sleep(secs)
                        try:
                            await ch.send(text)
                        except Exception:
                            pass
                except asyncio.CancelledError:
                    pass

            task = asyncio.create_task(_sched_loop())
            tools._schedules[sid] = {
                "task": task,
                "interval": interval_str,
                "channel": getattr(ch, "name", str(cid)),
                "text": text[:60],
            }
            return _json({"ok": True, "id": sid})
        if request.method == "DELETE":
            auth.authenticate_request(request, require_csrf=True)
            sid = int(request.match_info["id"])
            info = tools._schedules.pop(sid, None)
            if info:
                info["task"].cancel()
            return _json({"ok": bool(info)})
        out = [
            {"id": sid, "interval": info["interval"], "channel": info["channel"], "text": info["text"]}
            for sid, info in tools._schedules.items()
        ]
        return _json({"schedules": out})

    async def system_action(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        act = str(data.get("action", ""))
        if act == "reload":
            mod = str(data.get("module", "")).strip().lower()
            await bot.reload_extension(f"modules.{mod}")
            return _json({"ok": True, "reloaded": mod})
        if act == "update":
            import subprocess
            res = subprocess.run(["git", "pull", "--ff-only", "origin", "main"], capture_output=True, text=True, timeout=15)
            reloaded = []
            for m in list(bot._loaded_modules):
                try:
                    await bot.reload_extension(f"modules.{m}")
                    reloaded.append(m)
                except Exception:
                    pass
            return _json({"ok": res.returncode == 0, "git": res.stdout.strip() or res.stderr.strip(), "reloaded": reloaded})
        if act == "restart":
            async def _delayed_exec() -> None:
                await asyncio.sleep(1.0)
                os.execv(sys.executable, [sys.executable] + sys.argv)
            asyncio.create_task(_delayed_exec())
            return _json({"ok": True, "restarting": True})
        return _json({"error": "Unknown system action"}, status=400)

    # ── Analytics, Channel Automation, Encoder, Cleanup & Troll ──────────────

    async def get_analytics(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        from data.tracker import tracker
        uid = bot.user.id if getattr(bot, "user", None) else 0
        hourly = tracker.get_hourly_activity(uid, hours=24) if uid else []
        stats = tracker.get_stats(uid, None) if uid else {}
        detailed = tracker.get_detailed_analytics(uid, bot=bot, days=14) if uid else {}
        return _json({"hourly": hourly, "stats": stats, **detailed})

    # ── Discord Orb Quest Completor ───────────────────────────────────────────

    async def quests_get(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        b = _active_bot(request)
        qcog = b.get_cog("Quests")
        if not qcog:
            return _json({"error": "Quests module missing"}, status=503)
        vtok, _ = _get_view_ctx(request)
        if vtok:
            snap = qcog.snapshot()
            snap["quests"] = []
            snap["orb_balance"] = 0
            try:
                br = await _view_rest("GET", "/users/@me/virtual-currency/balance", vtok)
                if br.status_code == 200:
                    snap["orb_balance"] = int((br.json() or {}).get("balance") or 0)
                qr = await _view_rest("GET", "/quests/@me", vtok)
                if qr.status_code == 200:
                    raw_q = (qr.json() or {}).get("quests") or []
                    parsed = [qcog.parse_quest(q) for q in raw_q]
                    snap["quests"] = [q for q in parsed if not q["expired"]]
                    snap["pending_eligible_count"] = sum(1 for q in snap["quests"] if not q["completed"] and q["supported"])
            except Exception:
                pass
            return _json(snap)
        sync = request.query.get("sync", "1") != "0"
        if sync and not qcog._running:
            snap = await qcog.sync_state()
        else:
            snap = qcog.snapshot()
        return _json(snap)

    async def quests_start(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        b = _active_bot(request)
        qcog = b.get_cog("Quests")
        if not qcog:
            return _json({"error": "Quests module missing"}, status=503)
        started = await qcog.start_runner(broadcast)
        if not started:
            return _json({"error": "Quest runner already running"}, status=409)
        return _json({"ok": True, **qcog.snapshot()})

    async def quests_stop(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        b = _active_bot(request)
        qcog = b.get_cog("Quests")
        if not qcog:
            return _json({"error": "Quests module missing"}, status=503)
        qcog.stop_runner()
        return _json({"ok": True, **qcog.snapshot()})

    async def quests_config(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        b = _active_bot(request)
        qcog = b.get_cog("Quests")
        if not qcog:
            return _json({"error": "Quests module missing"}, status=503)
        data = await _body(request)
        cfg = qcog.update_config(data)
        return _json({"ok": True, "config": cfg, **qcog.snapshot()})

    async def automation_handler(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        tools = bot.get_cog("Tools")
        if not tools:
            return _json({"error": "Tools module missing"}, status=503)
        if request.method == "POST":
            auth.authenticate_request(request, require_csrf=True)
            data = await _body(request)
            kind = str(data.get("kind", "autoreply"))
            cid = int(str(data.get("channel_id", "0") or "0"))
            if not cid:
                return _json({"error": "Valid channel ID required"}, status=400)
            if kind == "autoreact":
                emojis = [str(e).strip() for e in (data.get("emojis") or []) if str(e).strip()]
                if emojis:
                    tools._auto_react[cid] = emojis
                else:
                    tools._auto_react.pop(cid, None)
            elif kind == "autoreply":
                from modules.tools import AutoReplyRule
                trig = str(data.get("trigger", "")).strip()
                resp_txt = str(data.get("response", "")).strip()
                if not trig or not resp_txt:
                    return _json({"error": "Trigger and response required"}, status=400)
                is_re = trig.startswith("/") and trig.endswith("/") and len(trig) > 2
                clean = trig[1:-1] if is_re else trig
                tools._auto_reply.setdefault(cid, []).append(AutoReplyRule(trigger=clean, response=resp_txt, is_regex=is_re))
        elif request.method == "DELETE":
            auth.authenticate_request(request, require_csrf=True)
            data = await _body(request)
            kind = str(data.get("kind", "autoreply"))
            cid = int(str(data.get("channel_id", "0") or "0"))
            if kind == "autoreact":
                tools._auto_react.pop(cid, None)
            else:
                tools._auto_reply.pop(cid, None)

        reacts = [{"channel_id": str(k), "emojis": v} for k, v in tools._auto_react.items()]
        replies = [
            {
                "channel_id": str(k),
                "rules": [{"trigger": r.trigger, "response": r.response, "is_regex": r.is_regex} for r in rules],
            }
            for k, rules in tools._auto_reply.items()
        ]
        return _json({"autoreact": reacts, "autoreply": replies})

    async def encode_tool(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        import base64
        import hashlib
        from modules.tools import MORSE_MAP, REVERSE_MORSE_MAP
        data = await _body(request)
        mode = str(data.get("mode", "b64_enc"))
        text = str(data.get("text", ""))
        if not text:
            return _json({"error": "Input text required"}, status=400)
        try:
            if mode == "b64_enc":
                out = base64.b64encode(text.encode()).decode()
            elif mode == "b64_dec":
                out = base64.b64decode(text.encode()).decode("utf-8", errors="replace")
            elif mode == "hex_enc":
                out = text.encode().hex(" ")
            elif mode == "hex_dec":
                out = bytes.fromhex(text.replace(" ", "")).decode("utf-8", errors="replace")
            elif mode == "bin_enc":
                out = " ".join(f"{b:08b}" for b in text.encode())
            elif mode == "bin_dec":
                bits = text.split()
                out = bytes(int(b, 2) for b in bits).decode("utf-8", errors="replace")
            elif mode == "morse_enc":
                out = " ".join(MORSE_MAP.get(c.upper(), "?") for c in text)
            elif mode == "morse_dec":
                out = "".join(REVERSE_MORSE_MAP.get(tok, " ") if tok != "/" else " " for tok in text.split())
            elif mode == "sha256":
                out = hashlib.sha256(text.encode()).hexdigest()
            else:
                return _json({"error": "Unknown encoder mode"}, status=400)
            return _json({"ok": True, "output": out})
        except Exception as exc:
            return _json({"error": str(exc)}, status=400)

    async def guild_cleanup(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        cid = int(str(data.get("channel_id", "0") or "0"))
        action = str(data.get("action", "topchatters"))
        ch = bot.get_channel(cid)
        if not ch:
            return _json({"error": "Channel not found"}, status=404)
        if action == "slowmode":
            secs = max(0, min(int(data.get("seconds", 0)), 21600))
            await ch.edit(slowmode_delay=secs)
            return _json({"ok": True, "detail": f"Slowmode set to {secs}s in #{ch.name}"})
        if action in ("purgelinks", "purgebots"):
            limit = max(1, min(int(data.get("limit", 100)), 250))
            deleted = 0
            async for m in ch.history(limit=limit):
                hit = (m.author.bot if action == "purgebots" else ("http://" in m.content or "https://" in m.content or "discord.gg/" in m.content))
                if hit:
                    try:
                        await m.delete()
                        deleted += 1
                        await asyncio.sleep(0.35)
                    except Exception:
                        pass
            return _json({"ok": True, "detail": f"Removed {deleted} messages in #{ch.name}"})
        if action == "topchatters":
            counts: dict[str, int] = {}
            async for m in ch.history(limit=200):
                if not m.author.bot:
                    counts[str(m.author)] = counts.get(str(m.author), 0) + 1
            ranked = sorted(counts.items(), key=lambda x: x[1], reverse=True)[:8]
            return _json({"ok": True, "top": [{"user": u, "count": c} for u, c in ranked]})
        return _json({"error": "Unknown cleanup action"}, status=400)

    async def troll_handler(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        troll = bot.get_cog("Troll")
        if not troll:
            return _json({"error": "Troll module missing"}, status=503)
        if request.method == "POST":
            auth.authenticate_request(request, require_csrf=True)
            data = await _body(request)
            act = str(data.get("action", ""))
            if act == "mimic":
                cid = int(str(data.get("channel_id", "0") or "0"))
                uid = int(str(data.get("user_id", "0") or "0"))
                if cid and uid:
                    troll._mimic_targets[cid] = uid
                elif cid:
                    troll._mimic_targets.pop(cid, None)
            elif act == "react":
                uid = int(str(data.get("user_id", "0") or "0"))
                emoji = str(data.get("emoji", "")).strip()
                if uid and emoji:
                    troll._react_targets[uid] = emoji
                elif uid:
                    troll._react_targets.pop(uid, None)
        return _json({
            "mimic": [{"channel_id": str(c), "user_id": str(u)} for c, u in troll._mimic_targets.items()],
            "react": [{"user_id": str(u), "emoji": e} for u, e in troll._react_targets.items()],
        })

    # ── Phase 1–5 Expansion: Server Chat/Mod/Voice, Ops Console, Snipers & Assets ──

    async def guild_selfpurge(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        cid = int(str(data.get("channel_id", "0") or "0"))
        limit = max(1, min(int(data.get("limit", 40)), 120))
        ch = await _resolve_channel(cid)
        if not ch or not bot.user:
            return _json({"error": "Channel not found"}, status=404)
        deleted = 0
        async for m in ch.history(limit=limit):
            if m.author.id == bot.user.id:
                try:
                    await m.delete()
                    deleted += 1
                    await asyncio.sleep(0.32)
                except Exception:
                    pass
        return _json({"ok": True, "deleted": deleted, "detail": f"Deleted {deleted} own message(s)"})

    async def guild_member_action(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        gid = int(request.match_info["id"])
        guild = bot.get_guild(gid)
        if not guild:
            return _json({"error": "Guild not found"}, status=404)
        data = await _body(request)
        act = str(data.get("action", "")).lower().strip()
        uid = int(str(data.get("user_id", "0") or "0"))
        reason = str(data.get("reason", "")).strip() or "Dashboard action"
        if not uid:
            return _json({"error": "Valid user_id required"}, status=400)
        member = guild.get_member(uid)
        try:
            if act == "unban":
                user_obj = discord.Object(id=uid)
                await guild.unban(user_obj, reason=reason)
                return _json({"ok": True, "detail": f"Unbanned {uid}"})
            if not member:
                return _json({"error": "Member not cached in guild"}, status=404)
            if act == "kick":
                await member.kick(reason=reason)
            elif act == "ban":
                await member.ban(reason=reason, delete_message_days=0)
            elif act == "timeout":
                from datetime import timedelta
                mins = max(1, min(int(data.get("minutes", 10)), 10080))
                await member.timeout(timedelta(minutes=mins), reason=reason)
            elif act == "nick":
                nick = str(data.get("nick", "")).strip()[:32] or None
                await member.edit(nick=nick, reason=reason)
            elif act == "role":
                rid = int(str(data.get("role_id", "0") or "0"))
                role = guild.get_role(rid)
                if not role:
                    return _json({"error": "Role not found"}, status=404)
                if role in member.roles:
                    await member.remove_roles(role, reason=reason)
                    return _json({"ok": True, "detail": f"Removed @{role.name} from {member}"})
                await member.add_roles(role, reason=reason)
                return _json({"ok": True, "detail": f"Added @{role.name} to {member}"})
            else:
                return _json({"error": "Unknown member action"}, status=400)
            return _json({"ok": True, "detail": f"{act.title()} applied to {member}"})
        except Exception as exc:
            return _json({"error": str(exc)}, status=400)

    async def guild_webhooks_handler(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        gid = int(request.match_info["id"])
        guild = bot.get_guild(gid)
        if not guild:
            return _json({"error": "Guild not found"}, status=404)
        if request.method == "POST":
            auth.authenticate_request(request, require_csrf=True)
            data = await _body(request)
            cid = int(str(data.get("channel_id", "0") or "0"))
            name = str(data.get("name", "Globe Hook")).strip()[:80] or "Globe Hook"
            ch = guild.get_channel(cid)
            if not ch:
                return _json({"error": "Channel not found in guild"}, status=404)
            wh = await ch.create_webhook(name=name)
            return _json({"ok": True, "webhook": {"id": str(wh.id), "name": wh.name, "url": wh.url, "channel": ch.name}})
        if request.method == "DELETE":
            auth.authenticate_request(request, require_csrf=True)
            wid = int(request.match_info["wid"])
            hooks = await guild.webhooks()
            target = next((h for h in hooks if h.id == wid), None)
            if not target:
                return _json({"error": "Webhook not found"}, status=404)
            await target.delete()
            return _json({"ok": True})
        hooks = await guild.webhooks()
        return _json({
            "webhooks": [
                {"id": str(h.id), "name": h.name, "url": h.url, "channel": getattr(h.channel, "name", "—")}
                for h in hooks[:40]
            ]
        })

    async def guild_clone(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        b = _active_bot(request)
        data = await _body(request)
        src_id = int(str(data.get("source_id", "0") or "0"))
        dst_id = int(str(data.get("target_id", "0") or "0"))
        clone_meta = bool(data.get("clone_meta", True))
        clone_emojis = bool(data.get("clone_emojis", True))
        src = b.get_guild(src_id)
        dst = b.get_guild(dst_id)
        if not src or not dst or src.id == dst.id:
            return _json({"error": "Provide distinct valid Source and Target Guild IDs"}, status=400)

        def _map_overwrites(overwrites: dict[Any, discord.PermissionOverwrite], role_map: dict[int, discord.Role]) -> dict[Any, discord.PermissionOverwrite]:
            mapped: dict[Any, discord.PermissionOverwrite] = {}
            for target, ow in (overwrites or {}).items():
                if isinstance(target, discord.Role):
                    if target.is_default():
                        mapped[dst.default_role] = ow
                    elif target.id in role_map:
                        mapped[role_map[target.id]] = ow
            return mapped

        async def _clone_job() -> None:
            try:
                await broadcast({"type": "job", "data": {"job": "clone", "done": False, "stage": "Clearing target channels & roles..."}})
                for ch in list(dst.channels):
                    try:
                        await ch.delete()
                        await asyncio.sleep(0.35)
                    except Exception:
                        pass
                for r_obj in list(dst.roles):
                    if not r_obj.is_default() and not r_obj.managed:
                        try:
                            await r_obj.delete()
                            await asyncio.sleep(0.3)
                        except Exception:
                            pass

                if clone_meta:
                    await broadcast({"type": "job", "data": {"job": "clone", "done": False, "stage": "Cloning server name & icon..."}})
                    try:
                        icon_bytes = await src.icon.read() if src.icon else None
                        await dst.edit(name=src.name, icon=icon_bytes)
                    except Exception:
                        try:
                            await dst.edit(name=src.name)
                        except Exception:
                            pass

                await broadcast({"type": "job", "data": {"job": "clone", "done": False, "stage": f"Cloning {len(src.roles)} roles..."}})
                role_map: dict[int, discord.Role] = {}
                for r_obj in reversed(src.roles):
                    if not r_obj.is_default() and not r_obj.managed:
                        try:
                            new_r = await dst.create_role(
                                name=r_obj.name,
                                permissions=r_obj.permissions,
                                colour=r_obj.colour,
                                hoist=r_obj.hoist,
                                mentionable=r_obj.mentionable,
                            )
                            role_map[r_obj.id] = new_r
                            await asyncio.sleep(0.35)
                        except Exception:
                            pass

                await broadcast({"type": "job", "data": {"job": "clone", "done": False, "stage": "Cloning categories & channels..."}})
                for cat in sorted(src.categories, key=lambda c: getattr(c, "position", 0)):
                    try:
                        ncat = await dst.create_category(name=cat.name, overwrites=_map_overwrites(cat.overwrites, role_map))
                        for ch in sorted(cat.channels, key=lambda c: getattr(c, "position", 0)):
                            ow = _map_overwrites(ch.overwrites, role_map)
                            if isinstance(ch, discord.TextChannel):
                                await dst.create_text_channel(
                                    name=ch.name, category=ncat, topic=ch.topic,
                                    slowmode_delay=ch.slowmode_delay, nsfw=ch.nsfw, overwrites=ow,
                                )
                            elif isinstance(ch, discord.VoiceChannel):
                                await dst.create_voice_channel(
                                    name=ch.name, category=ncat,
                                    user_limit=ch.user_limit, overwrites=ow,
                                )
                            await asyncio.sleep(0.35)
                    except Exception:
                        pass

                for ch in sorted(src.channels, key=lambda c: getattr(c, "position", 0)):
                    if getattr(ch, "category", None) is not None or isinstance(ch, discord.CategoryChannel):
                        continue
                    try:
                        ow = _map_overwrites(ch.overwrites, role_map)
                        if isinstance(ch, discord.TextChannel):
                            await dst.create_text_channel(
                                name=ch.name, topic=ch.topic,
                                slowmode_delay=ch.slowmode_delay, nsfw=ch.nsfw, overwrites=ow,
                            )
                        elif isinstance(ch, discord.VoiceChannel):
                            await dst.create_voice_channel(name=ch.name, user_limit=ch.user_limit, overwrites=ow)
                        await asyncio.sleep(0.35)
                    except Exception:
                        pass

                emojis_cloned = 0
                if clone_emojis and getattr(src, "emojis", None):
                    await broadcast({"type": "job", "data": {"job": "clone", "done": False, "stage": "Cloning emojis..."}})
                    for em in list(src.emojis)[:25]:
                        try:
                            img_bytes = await em.read()
                            await dst.create_custom_emoji(name=em.name, image=img_bytes)
                            emojis_cloned += 1
                            await asyncio.sleep(0.6)
                        except Exception:
                            break

                await broadcast({
                    "type": "job",
                    "data": {"job": "clone", "done": True, "source": src.name, "target": dst.name, "emojis": emojis_cloned},
                })
            except Exception as exc:
                await broadcast({"type": "job", "data": {"job": "clone", "done": True, "error": str(exc)}})

        asyncio.create_task(_clone_job())
        return _json({"ok": True, "started": True})

    async def voice_roster(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        active = []
        for g in getattr(bot, "guilds", []) or []:
            for vc in getattr(g, "voice_channels", []) or []:
                if getattr(vc, "members", None):
                    active.append({
                        "guild_id": str(g.id),
                        "guild": g.name,
                        "channel_id": str(vc.id),
                        "channel": vc.name,
                        "members": [
                            {
                                "id": str(m.id),
                                "name": getattr(m, "global_name", None) or m.name,
                                "avatar": str(m.display_avatar.url) if getattr(m, "display_avatar", None) else "",
                                "mute": bool(getattr(getattr(m, "voice", None), "self_mute", False) or getattr(getattr(m, "voice", None), "mute", False)),
                                "deaf": bool(getattr(getattr(m, "voice", None), "self_deaf", False) or getattr(getattr(m, "voice", None), "deaf", False)),
                            }
                            for m in vc.members[:30]
                        ],
                    })
        return _json({"roster": active[:25]})

    async def voice_extra_control(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        act = str(data.get("action", ""))
        if act == "moveall":
            src = bot.get_channel(int(str(data.get("source_id", "0") or "0")))
            dst = bot.get_channel(int(str(data.get("dest_id", "0") or "0")))
            if not src or not dst:
                return _json({"error": "Source or destination VC not found"}, status=404)
            moved = 0
            for m in list(getattr(src, "members", [])):
                try:
                    await m.move_to(dst)
                    moved += 1
                    await asyncio.sleep(0.25)
                except Exception:
                    pass
            return _json({"ok": True, "moved": moved})
        if act == "vckick":
            gid = int(str(data.get("guild_id", "0") or "0"))
            uid = int(str(data.get("user_id", "0") or "0"))
            g = bot.get_guild(gid)
            m = g.get_member(uid) if g else None
            if not m or not getattr(m, "voice", None):
                return _json({"error": "Member not in voice"}, status=404)
            await m.move_to(None)
            return _json({"ok": True})
        return _json({"error": "Invalid voice extra action"}, status=400)

    async def afk_pings_handler(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        if request.method == "DELETE":
            auth.authenticate_request(request, require_csrf=True)
            if hasattr(bot, "_afk_pings"):
                bot._afk_pings.clear()
            return _json({"ok": True})
        return _json({
            "afk": bool(getattr(bot, "_afk_active", False)),
            "reason": getattr(bot, "_afk_reason", "") or "",
            "pings": list(getattr(bot, "_afk_pings", []))[::-1],
        })

    async def intel_esnipes(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        q = request.query.get("q", "").strip().lower()
        util = bot.get_cog("Utility")
        rows = []
        if util and getattr(util, "_edited", None):
            for cid, dq in util._edited.items():
                for rec in dq:
                    before_txt = getattr(rec, "before", "") or ""
                    after_txt = getattr(rec, "content", "") or ""
                    auth_txt = str(rec.author)
                    if q and q not in before_txt.lower() and q not in after_txt.lower() and q not in auth_txt.lower():
                        continue
                    rows.append({
                        "channel_id": str(cid),
                        "author": auth_txt,
                        "before": before_txt,
                        "after": after_txt,
                        "timestamp": rec.timestamp.timestamp() if getattr(rec, "timestamp", None) else 0,
                    })
        rows.sort(key=lambda x: x["timestamp"], reverse=True)
        return _json({"esnipes": rows[:40]})

    async def intel_snipers(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        tools = bot.get_cog("Tools")
        return _json({
            "snipers": list(getattr(tools, "_sniper_logs", []))[::-1] if tools else [],
            "keyword_hits": list(getattr(tools, "_keyword_hits", []))[::-1] if tools else [],
        })

    async def system_exec(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        raw = str(data.get("command", "")).strip()
        if not raw:
            return _json({"error": "Command required"}, status=400)
        if raw.startswith(settings.prefix):
            raw = raw[len(settings.prefix):].strip()
        parts = raw.split()
        cmd = bot.get_command(parts[0].lower()) if parts else None
        if not cmd:
            return _json({"ok": False, "output": [f"Unknown command: {parts[0] if parts else raw}"]})

        captured: list[str] = []

        class _WebMsg:
            id = 0
            author = getattr(bot, "user", None)
            content = f"{settings.prefix}{raw}"
            guild = None
            channel = None
            async def delete(self, **kw: Any) -> None:
                return None
            async def reply(self, txt: str = "", **kw: Any) -> Any:
                if txt:
                    captured.append(txt)
                return self

        class _WebCh:
            id = 0
            name = "web-console"
            async def send(self, txt: str = "", **kw: Any) -> Any:
                if txt:
                    captured.append(txt)
                return _WebMsg()

        wch = _WebCh()
        wmsg = _WebMsg()
        wmsg.channel = wch

        class _WebCtx:
            def __init__(self) -> None:
                self.bot = bot
                self.command = cmd
                self.cog = cmd.cog
                self.author = getattr(bot, "user", None)
                self.guild = None
                self.channel = wch
                self.message = wmsg
                self.prefix = settings.prefix
                self.invoked_with = parts[0]
            async def send(self, content: str = "", **kw: Any) -> Any:
                if content:
                    captured.append(str(content))
                return wmsg
            async def reply(self, content: str = "", **kw: Any) -> Any:
                return await self.send(content)

        ctx = _WebCtx()
        try:
            args_str = parts[1:]
            sig_params = list(cmd.clean_params.values())
            if not sig_params:
                await cmd.callback(cmd.cog, ctx) if cmd.cog else await cmd.callback(ctx)
            elif len(sig_params) == 1 and sig_params[0].kind == sig_params[0].KEYWORD_ONLY:
                val = " ".join(args_str)
                await cmd.callback(cmd.cog, ctx, **{sig_params[0].name: val}) if cmd.cog else await cmd.callback(ctx, **{sig_params[0].name: val})
            else:
                await cmd.callback(cmd.cog, ctx, *args_str) if cmd.cog else await cmd.callback(ctx, *args_str)
        except Exception as exc:
            captured.append(f"Error: {exc}")
        return _json({"ok": True, "command": raw, "output": captured or [f"Executed '{raw}'"]})

    async def token_from_creds(request: web.Request) -> web.Response:
        """Pre-auth endpoint — extracts a Discord user token from email/password credentials.
        No session auth required (called before Globe login).
        Automatically solves hCaptcha challenges via OpenRouter vision model when triggered.
        """
        import base64, json as _json_mod, re as _re, uuid as _uuid

        data = await _body(request)
        login_id = str(data.get("login", "")).strip()
        password = str(data.get("password", "")).strip()
        totp_code = str(data.get("totp_code", "")).strip()
        ticket = str(data.get("ticket", "")).strip()
        mfa_mode = str(data.get("mfa_mode", "totp")).strip().lower()

        if not login_id or not password:
            if not (totp_code and ticket):
                return _json({"error": "login and password required"}, status=400)

        # Mobile Android client fingerprint
        mobile_super_props = {
            "os": "Android", "browser": "Discord Android", "device": "Pixel 7 Pro",
            "system_locale": "en-US", "client_version": "225.17 - rn",
            "release_channel": "googleRelease",
            "device_vendor_id": "8fbbce30-bf52-44ec-9429-546beef21870",
            "browser_user_agent": "", "browser_version": "", "os_version": "34",
            "client_build_number": 225017, "client_event_source": None,
        }
        encoded_props = base64.b64encode(_json_mod.dumps(mobile_super_props).encode()).decode()
        discord_headers = {
            "Content-Type": "application/json",
            "User-Agent": "Discord-Android/225017; Mozilla/5.0 (Linux; Android 14; Pixel 7 Pro Build/UQ1A.240205.004; wv)",
            "X-Super-Properties": encoded_props,
            "X-Discord-Locale": "en-US",
            "Accept-Language": "en-US",
        }

        import httpx as _httpx

        # ── hCaptcha solver via OpenRouter vision model ──────────────────────────
        OPENROUTER_KEY = settings.openrouter_api_key
        CAPTCHA_MODEL  = "meta-llama/llama-3.2-11b-vision-instruct:free"
        HCAPTCHA_HOST  = "discord.com"
        HCAPTCHA_SITEKEY_DEFAULT = "4c672d35-0701-42b2-88c3-78380b0db560"  # Discord login sitekey

        async def _solve_hcaptcha(sitekey: str, rqdata: str = "") -> str | None:
            """Solve hCaptcha using OpenRouter vision model. Returns response token or None."""
            if not OPENROUTER_KEY:
                return None
            try:
                async with _httpx.AsyncClient(timeout=30.0) as hc:
                    # Step 1: get challenge from hCaptcha
                    version = "2.3.9"
                    widget_id = _uuid.uuid4().hex[:8]
                    params: dict[str, Any] = {
                        "v": version,
                        "host": HCAPTCHA_HOST,
                        "sitekey": sitekey,
                        "sc": "1",
                        "swa": "1",
                        "spst": "1",
                        "hl": "en",
                    }
                    if rqdata:
                        params["rqdata"] = rqdata

                    challenge_resp = await hc.post(
                        f"https://hcaptcha.com/getcaptcha/{sitekey}",
                        data=params,
                        headers={
                            "User-Agent": "Mozilla/5.0 (Linux; Android 14; Pixel 7 Pro) AppleWebKit/537.36",
                            "Origin": "https://newassets.hcaptcha.com",
                            "Referer": "https://newassets.hcaptcha.com/",
                        },
                    )
                    if challenge_resp.status_code != 200:
                        log_info(f"[captcha] getcaptcha HTTP {challenge_resp.status_code}")
                        return None

                    chal = challenge_resp.json()
                    challenge_key = chal.get("key", "")
                    tasklist = chal.get("tasklist", [])
                    request_type = chal.get("request_type", "image_label_binary")

                    if not challenge_key or not tasklist:
                        # Already passed (no challenge)
                        generated_pass_uuid = chal.get("generated_pass_UUID", "")
                        if generated_pass_uuid:
                            return f"P1_{generated_pass_uuid}"
                        log_info("[captcha] empty tasklist")
                        return None

                    # Extract task question for the AI
                    requester_question = chal.get("requester_question", {})
                    question_text = (
                        requester_question.get("en", "")
                        or chal.get("request_config", {}).get("label", "")
                        or "Select all images that match the category shown"
                    )

                    # Step 2: solve each task image with OpenRouter vision model
                    answers: dict[str, str] = {}
                    for task in tasklist:
                        task_key = task.get("task_key", "")
                        img_url  = task.get("datapoint_uri", "")
                        if not task_key or not img_url:
                            continue

                        prompt_text = (
                            f"You are solving an hCaptcha image challenge. "
                            f"Question: {question_text}. "
                            f"Does this image match the description? "
                            f"Reply with ONLY 'true' if yes, or 'false' if no."
                        )
                        or_payload = {
                            "model": CAPTCHA_MODEL,
                            "max_tokens": 5,
                            "messages": [
                                {
                                    "role": "user",
                                    "content": [
                                        {"type": "image_url", "image_url": {"url": img_url}},
                                        {"type": "text", "text": prompt_text},
                                    ],
                                }
                            ],
                        }
                        or_resp = await hc.post(
                            "https://openrouter.ai/api/v1/chat/completions",
                            json=or_payload,
                            headers={
                                "Authorization": f"Bearer {OPENROUTER_KEY}",
                                "Content-Type": "application/json",
                                "HTTP-Referer": "https://globe.local",
                                "X-Title": "Globe Selfbot",
                            },
                        )
                        if or_resp.status_code == 200:
                            choice = or_resp.json().get("choices", [{}])[0]
                            answer_text = choice.get("message", {}).get("content", "false").strip().lower()
                            answers[task_key] = "true" if answer_text.startswith("t") else "false"
                        else:
                            answers[task_key] = "true"  # optimistic fallback

                    # Step 3: submit answers
                    submit_payload = {
                        "v": version,
                        "job_mode": request_type,
                        "answers": answers,
                        "serverdomain": HCAPTCHA_HOST,
                        "sitekey": sitekey,
                        "motionData": _json_mod.dumps({
                            "st": 1000, "dct": 1000, "mm": [[100, 200, 1000]],
                        }),
                        "n": "undefined",
                        "c": _json_mod.dumps({"type": "hsw", "req": ""}),
                    }
                    if rqdata:
                        submit_payload["rqdata"] = rqdata

                    check_resp = await hc.post(
                        f"https://hcaptcha.com/checkcaptcha/{sitekey}/{challenge_key}",
                        json=submit_payload,
                        headers={
                            "User-Agent": "Mozilla/5.0 (Linux; Android 14; Pixel 7 Pro) AppleWebKit/537.36",
                            "Content-Type": "application/json",
                            "Origin": "https://newassets.hcaptcha.com",
                            "Referer": "https://newassets.hcaptcha.com/",
                        },
                    )
                    if check_resp.status_code == 200:
                        check_data = check_resp.json()
                        if check_data.get("pass"):
                            return check_data.get("generated_pass_UUID", "")
                    log_info(f"[captcha] checkcaptcha HTTP {check_resp.status_code}: {check_resp.text[:200]}")
                    return None
            except Exception as exc:
                log_info(f"[captcha] solver exception: {exc}")
                return None

        async def _discord_login(payload: dict[str, Any], headers: dict[str, str]) -> tuple[int, dict]:
            async with _httpx.AsyncClient(headers=headers, timeout=12.0) as client:
                resp = await client.post("https://discord.com/api/v9/auth/login", json=payload)
                return resp.status_code, resp.json()

        try:
            # Phase 2: MFA code submission (supports both /auth/mfa/finish and legacy /auth/mfa/{totp,backup,sms})
            if totp_code and ticket:
                clean_code = totp_code.replace(" ", "").replace("-", "").strip()
                raw_code = totp_code.strip()
                attempts: list[tuple[str, dict[str, Any]]] = []

                if mfa_mode == "backup" or (len(clean_code) == 8 and not clean_code.isdigit()):
                    attempts.extend([
                        ("https://discord.com/api/v9/auth/mfa/finish", {"ticket": ticket, "mfa_type": "backup", "data": clean_code}),
                        ("https://discord.com/api/v9/auth/mfa/finish", {"ticket": ticket, "mfa_type": "backup", "data": raw_code}),
                        ("https://discord.com/api/v9/auth/mfa/backup", {"code": clean_code, "ticket": ticket, "login_source": None}),
                        ("https://discord.com/api/v9/auth/mfa/backup", {"code": raw_code, "ticket": ticket, "login_source": None}),
                    ])
                else:
                    attempts.extend([
                        ("https://discord.com/api/v9/auth/mfa/finish", {"ticket": ticket, "mfa_type": "totp", "data": clean_code}),
                        ("https://discord.com/api/v9/auth/mfa/totp", {"code": clean_code, "ticket": ticket, "login_source": None}),
                        ("https://discord.com/api/v9/auth/mfa/finish", {"ticket": ticket, "mfa_type": "sms", "data": clean_code}),
                        ("https://discord.com/api/v9/auth/mfa/sms", {"code": clean_code, "ticket": ticket, "login_source": None}),
                    ])
                    if len(clean_code) == 8:
                        attempts.extend([
                            ("https://discord.com/api/v9/auth/mfa/finish", {"ticket": ticket, "mfa_type": "backup", "data": clean_code}),
                            ("https://discord.com/api/v9/auth/mfa/backup", {"code": clean_code, "ticket": ticket, "login_source": None}),
                        ])

                last_err = "Invalid 2FA code."
                async with _httpx.AsyncClient(headers=discord_headers, timeout=12.0) as client:
                    for ep, body_p in attempts:
                        mfa_resp = await client.post(ep, json=body_p)
                        try:
                            mfa_data = mfa_resp.json()
                        except Exception:
                            mfa_data = {}
                        if mfa_resp.status_code == 200 and "token" in mfa_data:
                            return _json({"ok": True, "token": mfa_data["token"]})
                        log_info(f"[mfa] {ep} ({body_p.get('mfa_type', 'legacy')}) -> HTTP {mfa_resp.status_code}: {mfa_resp.text[:160]}")
                        if mfa_data.get("message"):
                            last_err = mfa_data["message"]
                return _json({"error": f"2FA failed: {last_err}"}, status=401)

            # Phase 1: Initial login (with automatic captcha retry)
            base_payload: dict[str, Any] = {
                "login": login_id, "password": password,
                "undelete": False, "login_source": None, "gift_code_sku_id": None,
            }

            status, resp_data = await _discord_login(base_payload, discord_headers)

            # Direct token — no captcha
            if status == 200 and "token" in resp_data:
                return _json({"ok": True, "token": resp_data["token"]})

            # MFA required — no captcha
            if status == 200 and resp_data.get("mfa") is True:
                return _json({
                    "ok": True, "mfa": True,
                    "ticket": resp_data.get("ticket", ""),
                    "totp": resp_data.get("totp", False),
                    "sms": resp_data.get("sms", False),
                })

            # Captcha required — solve and retry
            if resp_data.get("captcha_key") or resp_data.get("captcha_sitekey"):
                sitekey  = resp_data.get("captcha_sitekey") or HCAPTCHA_SITEKEY_DEFAULT
                rqdata   = resp_data.get("captcha_rqdata", "")
                rqtoken  = resp_data.get("captcha_rqtoken", "")

                log_info(f"[captcha] Discord triggered hCaptcha sitekey={sitekey}")

                if not OPENROUTER_KEY:
                    return _json({
                        "error": "Discord requires captcha verification and no OPENROUTER_API_KEY is configured. "
                                 "Log into Discord mobile once to clear the captcha, then retry."
                    }, status=401)

                captcha_token = await _solve_hcaptcha(sitekey, rqdata)

                if not captcha_token:
                    return _json({
                        "error": "Captcha challenge appeared but solver could not complete it. "
                                 "Log into Discord mobile once to clear captcha, then retry."
                    }, status=401)

                # Retry with captcha token
                retry_payload: dict[str, Any] = {**base_payload, "captcha_key": captcha_token}
                if rqtoken:
                    retry_payload["captcha_rqtoken"] = rqtoken

                status, resp_data = await _discord_login(retry_payload, discord_headers)

                if status == 200 and "token" in resp_data:
                    return _json({"ok": True, "token": resp_data["token"]})
                if status == 200 and resp_data.get("mfa") is True:
                    return _json({
                        "ok": True, "mfa": True,
                        "ticket": resp_data.get("ticket", ""),
                        "totp": resp_data.get("totp", False),
                        "sms": resp_data.get("sms", False),
                    })
                return _json({"error": f"Captcha solved but login still failed: {resp_data.get('message', 'unknown')}"}, status=401)

            # Other errors
            message = resp_data.get("message", "Authentication failed.")
            errors  = resp_data.get("errors", {})
            if "login" in errors:
                message = "Account does not exist or invalid email/phone."
            elif "password" in errors:
                message = "Incorrect password."
            return _json({"error": f"{message} (HTTP {status})"}, status=401)

        except Exception as exc:
            return _json({"error": f"Network error: {exc}"}, status=503)

    async def invite_inspect(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        tools = bot.get_cog("Tools")
        if not tools:
            return _json({"error": "Tools missing"}, status=503)
        data = await _body(request)
        code = str(data.get("invite", "")).rstrip("/").split("/")[-1].split("?")[0].strip()
        if not code:
            return _json({"error": "Invite code required"}, status=400)
        resp = await tools._get_http_client().get(f"https://discord.com/api/v9/invites/{code}?with_counts=true&with_expiration=true")
        if resp.status_code != 200:
            return _json({"error": f"Discord HTTP {resp.status_code}"}, status=resp.status_code)
        d = resp.json()
        g = d.get("guild") or {}
        inv = d.get("inviter") or {}
        return _json({
            "ok": True,
            "result": {
                "code": d.get("code"),
                "guild": g.get("name"),
                "guild_id": g.get("id"),
                "members": d.get("approximate_member_count"),
                "online": d.get("approximate_presence_count"),
                "vanity": g.get("vanity_url_code"),
                "boosts": g.get("premium_subscription_count"),
                "verification_level": g.get("verification_level"),
                "inviter": inv.get("username"),
                "expires_at": d.get("expires_at"),
            },
        })

    async def steal_emoji(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        tools = bot.get_cog("Tools")
        if not tools:
            return _json({"error": "Tools missing"}, status=503)
        data = await _body(request)
        gid = int(str(data.get("guild_id", "0") or "0"))
        name = str(data.get("name", "")).strip()[:32]
        src = str(data.get("source", "")).strip()
        guild = bot.get_guild(gid)
        if not guild or not src:
            return _json({"error": "Valid guild_id and emoji/URL required"}, status=400)
        import re as _re
        m = _re.match(r"<(a?):([A-Za-z0-9_]+):(\d+)>", src)
        if m:
            anim, ename, eid = m.groups()
            ext = "gif" if anim else "png"
            url = f"https://cdn.discordapp.com/emojis/{eid}.{ext}"
            name = name or ename
        elif src.isdigit():
            url = f"https://cdn.discordapp.com/emojis/{src}.png"
        else:
            url = src
        if not name:
            name = "stolen_emoji"
        img_resp = await tools._get_http_client().get(url)
        if img_resp.status_code != 200:
            return _json({"error": f"Failed to fetch image (HTTP {img_resp.status_code})"}, status=400)
        em = await guild.create_custom_emoji(name=name, image=img_resp.content)
        return _json({"ok": True, "emoji": str(em), "name": em.name, "id": str(em.id)})

    async def translate_tool(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        tools = bot.get_cog("Tools")
        if not tools:
            return _json({"error": "Tools missing"}, status=503)
        data = await _body(request)
        text = str(data.get("text", "")).strip()[:1500]
        target = str(data.get("target_lang", "en")).strip()[:10] or "en"
        if not text:
            return _json({"error": "Text required"}, status=400)
        r = await tools._get_http_client().get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "auto", "tl": target, "dt": "t", "q": text},
        )
        arr = r.json()
        translated = "".join(seg[0] for seg in (arr[0] or []) if seg and seg[0])
        return _json({"ok": True, "translated": translated, "detected": arr[2] if len(arr) > 2 else "auto"})

    async def qr_tool(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        import base64
        import qrcode
        import qrcode.image.svg
        data = await _body(request)
        text = str(data.get("text", "")).strip()[:1000]
        if not text:
            return _json({"error": "Text or URL required"}, status=400)
        buf = io.BytesIO()
        try:
            img = qrcode.make(text)
            img.save(buf, format="PNG")
            mime = "image/png"
        except Exception:
            buf = io.BytesIO()
            img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage)
            img.save(buf)
            mime = "image/svg+xml"
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return _json({"ok": True, "data_uri": f"data:{mime};base64,{b64}"})

    async def set_profile_identity(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        tools = bot.get_cog("Tools")
        token_val = getattr(bot.http, "token", "") or ""
        if not tools or not token_val:
            return _json({"error": "Unavailable"}, status=503)
        data = await _body(request)
        payload: dict[str, Any] = {}
        if "global_name" in data:
            payload["global_name"] = str(data.get("global_name", "")).strip()[:32]
        if data.get("avatar_url"):
            import base64
            img_r = await tools._get_http_client().get(str(data["avatar_url"]).strip())
            if img_r.status_code != 200:
                return _json({"error": "Could not download avatar URL"}, status=400)
            ct = img_r.headers.get("content-type", "image/png").split(";")[0]
            payload["avatar"] = f"data:{ct};base64,{base64.b64encode(img_r.content).decode('ascii')}"
        if not payload:
            return _json({"error": "Provide global_name or avatar_url"}, status=400)
        r = await tools._get_http_client().patch(
            "https://discord.com/api/v9/users/@me",
            headers={"Authorization": token_val},
            json=payload,
        )
        if r.status_code != 200:
            return _json({"error": f"Discord HTTP {r.status_code}"}, status=r.status_code)
        return _json({"ok": True})

    async def troll_extra(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        act = str(data.get("action", ""))
        cid = int(str(data.get("channel_id", "0") or "0"))
        ch = await _resolve_channel(cid)
        if not ch:
            return _json({"error": "Channel not found"}, status=404)
        if act == "faketyping":
            secs = max(3, min(int(data.get("seconds", 12)), 90))
            async def _type_job() -> None:
                async with ch.typing():
                    await asyncio.sleep(secs)
            asyncio.create_task(_type_job())
            return _json({"ok": True, "detail": f"Typing in #{getattr(ch, 'name', cid)} for {secs}s"})
        if act == "ghostedit":
            first = str(data.get("text", "...")).strip()[:1800] or "..."
            edit_to = str(data.get("edit_to", "")).strip()[:1800]
            delay = max(1.0, min(float(data.get("delay", 3.0)), 30.0))
            async def _ge_job() -> None:
                m = await ch.send(first)
                await asyncio.sleep(delay)
                if edit_to:
                    await m.edit(content=edit_to)
                else:
                    await m.delete()
            asyncio.create_task(_ge_job())
            return _json({"ok": True, "detail": "Ghost-edit dispatched"})
        return _json({"error": "Unknown tactical action"}, status=400)

    # ── Multi-Account Vault & Token Management ────────────────────────────────

    async def _verify_discord_token(raw_token: str) -> dict[str, Any]:
        clean = raw_token.strip().strip("'\"")
        if len(clean) < 30:
            raise ValueError("Token format is too short.")
        tools = bot.get_cog("Tools")
        if not tools:
            raise RuntimeError("Tools HTTP client unavailable")
        resp = await tools._get_http_client().get(
            "https://discord.com/api/v9/users/@me",
            headers={"Authorization": clean},
        )
        if resp.status_code != 200:
            raise ValueError(f"Discord rejected token (HTTP {resp.status_code}).")
        u = resp.json()
        uid = str(u.get("id", ""))
        uname = f"{u.get('username', 'user')}#{u.get('discriminator', '0')}"
        gname = u.get("global_name") or u.get("username") or uname
        av = u.get("avatar")
        avatar_url = f"https://cdn.discordapp.com/avatars/{uid}/{av}.png?size=128" if av and uid else ""
        return {"id": uid, "username": uname, "global_name": gname, "avatar": avatar_url, "token": clean}

    def _activate_token_and_restart(new_token: str) -> None:
        from dotenv import set_key
        clean = new_token.strip().strip("'\"")
        env_path = Path(".env")
        if not env_path.exists():
            env_path.write_text("", encoding="utf-8")
        set_key(str(env_path), "DISCORD_TOKEN", clean)
        global_auth._token = clean
        global_auth.save_token_to_file(clean)
        settings.discord_token = clean  # type: ignore[misc]
        os.environ["DISCORD_TOKEN"] = clean

        async def _delayed_exec() -> None:
            await asyncio.sleep(1.0)
            os.execv(sys.executable, [sys.executable] + sys.argv)

        asyncio.create_task(_delayed_exec())

    async def accounts_list(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        _sync_active_account_vault()
        uid = str(bot.user.id) if getattr(bot, "user", None) else ""
        rows = auth.list_accounts(uid)
        for row in rows:
            rid = str(row.get("id", ""))
            entry = _bot_pool.get(rid)
            row["instance_running"] = bool(entry and not entry[1].done() and not entry[0].is_closed())
        return _json({"accounts": rows})

    async def accounts_instance(request: web.Request) -> web.Response:
        """Start or stop a secondary live GlobeBot instance for a saved account without restarting primary."""
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        aid = str(data.get("account_id", "")).strip()
        action = str(data.get("action", "start")).strip().lower()
        active_uid = str(bot.user.id) if getattr(bot, "user", None) else ""
        if not aid or aid == active_uid:
            return _json({"error": "Select a non-primary saved account"}, status=400)

        if action == "stop":
            entry = _bot_pool.pop(aid, None)
            if entry:
                inst, task = entry
                try:
                    await inst.close()
                except Exception:
                    pass
                if not task.done():
                    task.cancel()
            return _json({"ok": True, "running": False, "account_id": aid})

        existing = _bot_pool.get(aid)
        if existing and not existing[1].done() and not existing[0].is_closed():
            return _json({"ok": True, "running": True, "ready": existing[0].is_ready(), "account_id": aid})

        tok = auth.get_account_token(aid)
        if not tok:
            return _json({"error": "Account token not found in vault"}, status=404)

        from core.bot import GlobeBot
        sec = GlobeBot()
        sec._is_secondary = True  # type: ignore[attr-defined]
        sec._dashboard_broadcast = broadcast  # type: ignore[attr-defined]
        task = asyncio.create_task(sec.start(tok, reconnect=True))
        _bot_pool[aid] = (sec, task)

        for _ in range(16):
            if sec.is_ready() or task.done():
                break
            await asyncio.sleep(0.5)

        if task.done():
            _bot_pool.pop(aid, None)
            exc = task.exception() if not task.cancelled() else None
            return _json({"error": f"Instance failed to start: {exc or 'closed'}"}, status=500)

        return _json({"ok": True, "running": True, "ready": sec.is_ready(), "account_id": aid})

    async def accounts_add(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        tok = str(data.get("token", "")).strip()
        switch_now = bool(data.get("switch_now", False))
        try:
            info = await _verify_discord_token(tok)
        except ValueError as exc:
            return _json({"error": str(exc)}, status=400)
        except Exception as exc:
            return _json({"error": str(exc)}, status=503)

        auth.register_account(info["id"], info["username"], info["global_name"], info["avatar"], info["token"])
        global_auth.save_token_to_file(info["token"])
        if switch_now:
            _activate_token_and_restart(info["token"])
            return _json({"ok": True, "restarting": True, "active_id": info["id"]})
        uid = str(bot.user.id) if getattr(bot, "user", None) else ""
        return _json({"ok": True, "accounts": auth.list_accounts(uid), "added": info["id"]})

    async def accounts_delete(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        aid = str(request.match_info["id"])
        uid = str(bot.user.id) if getattr(bot, "user", None) else ""
        if aid == uid:
            return _json({"error": "Cannot remove the currently active account."}, status=400)
        tok = auth.get_account_token(aid)
        ok = auth.remove_account(aid)
        if tok:
            global_auth.remove_token_from_file(tok)
        return _json({"ok": ok, "accounts": auth.list_accounts(uid)})

    async def accounts_switch(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        aid = str(data.get("account_id", "")).strip()
        tok = auth.get_account_token(aid) if aid else str(data.get("token", "")).strip()
        if not tok:
            return _json({"error": "Account token not found in vault."}, status=404)
        try:
            await _verify_discord_token(tok)
        except ValueError as exc:
            return _json({"error": f"Cannot switch — {exc}"}, status=400)
        except Exception as exc:
            return _json({"error": f"Token check failed: {exc}"}, status=503)
        _activate_token_and_restart(tok)
        return _json({"ok": True, "restarting": True, "account_id": aid})

    async def update_active_token(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        tok = str(data.get("token", "")).strip()
        try:
            info = await _verify_discord_token(tok)
        except ValueError as exc:
            return _json({"error": str(exc)}, status=400)
        except Exception as exc:
            return _json({"error": str(exc)}, status=503)
        auth.register_account(info["id"], info["username"], info["global_name"], info["avatar"], info["token"])
        _activate_token_and_restart(info["token"])
        return _json({"ok": True, "restarting": True, "account_id": info["id"], "username": info["username"]})

    # ── Phase 1-5 V4 Expansion: Reminders, CheckToken, Chat Actions, Social, Guild Tools, Presets ──

    async def reminders_handler(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        store = getattr(bot, "_web_reminders", None)
        if not isinstance(store, dict):
            store = {}
            bot._web_reminders = store

        def _list_rows() -> list[dict[str, Any]]:
            now = time.time()
            return [
                {
                    "id": rid,
                    "text": r["text"],
                    "channel_id": r["channel_id"],
                    "due_in": max(0, int(r["due_at"] - now)),
                    "due_at": int(r["due_at"]),
                }
                for rid, r in sorted(store.items(), key=lambda x: x[1]["due_at"])
            ]

        if request.method == "DELETE":
            auth.authenticate_request(request, require_csrf=True)
            rid = int(request.match_info["id"])
            entry = store.pop(rid, None)
            if entry and entry.get("task") and not entry["task"].done():
                entry["task"].cancel()
            return _json({"ok": bool(entry), "reminders": _list_rows()})

        if request.method == "POST":
            auth.authenticate_request(request, require_csrf=True)
            data = await _body(request)
            dur_str = str(data.get("duration", "")).strip()
            text = str(data.get("text", "")).strip()[:500]
            cid_raw = str(data.get("channel_id", "")).strip()
            from modules.tools import _parse_duration
            secs = _parse_duration(dur_str)
            if not secs or secs < 5 or not text:
                return _json({"error": "Valid duration (e.g. 5m, 1h) and text required"}, status=400)
            cur_seq = getattr(bot, "_web_reminder_seq", 0)
            seq = (cur_seq if isinstance(cur_seq, int) else 0) + 1
            bot._web_reminder_seq = seq
            due_at = time.time() + secs

            async def _fire(rid: int, wait_s: int, msg_text: str, cid_str: str) -> None:
                try:
                    await asyncio.sleep(wait_s)
                    store.pop(rid, None)
                    if cid_str.isdigit():
                        ch = await _resolve_channel(int(cid_str))
                        if ch:
                            await ch.send(f"⏰ **Reminder:** {msg_text}")
                    await broadcast({"type": "reminder", "data": {"id": rid, "text": msg_text}})
                except asyncio.CancelledError:
                    pass
                except Exception:
                    pass

            task = asyncio.create_task(_fire(seq, secs, text, cid_raw))
            store[seq] = {"text": text, "channel_id": cid_raw, "due_at": due_at, "task": task}
            return _json({"ok": True, "id": seq, "reminders": _list_rows()})

        return _json({"reminders": _list_rows()})

    async def checktoken_tool(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        tools = bot.get_cog("Tools")
        if not tools:
            return _json({"error": "Tools cog unavailable"}, status=503)
        data = await _body(request)
        aid = str(data.get("account_id", "")).strip()
        raw_tok = auth.get_account_token(aid) if aid else str(data.get("token", "")).strip().strip("'\"")
        if not raw_tok or len(raw_tok) < 20:
            return _json({"error": "Valid token or account_id required"}, status=400)
        resp = await tools._get_http_client().get(
            "https://discord.com/api/v9/users/@me",
            headers={"Authorization": raw_tok},
        )
        if resp.status_code != 200:
            return _json({"valid": False, "status": resp.status_code, "error": f"Rejected (HTTP {resp.status_code})"})
        u = resp.json()
        prem_map = {0: "None", 1: "Nitro Classic", 2: "Nitro", 3: "Nitro Basic"}
        return _json({
            "valid": True,
            "id": str(u.get("id", "")),
            "username": f"{u.get('username', '')}#{u.get('discriminator', '0')}",
            "global_name": u.get("global_name") or u.get("username") or "",
            "nitro": prem_map.get(u.get("premium_type", 0), "Unknown"),
            "mfa": bool(u.get("mfa_enabled", False)),
            "verified": bool(u.get("verified", False)),
            "phone": bool(u.get("phone")),
            "email": bool(u.get("email")),
        })

    async def channel_message_edit(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        cid = int(request.match_info["cid"])
        mid = int(request.match_info["mid"])
        data = await _body(request)
        content = str(data.get("content", "")).strip()[:2000]
        if not content:
            return _json({"error": "Content required"}, status=400)
        vtok, _ = _get_view_ctx(request)
        if vtok:
            r = await _view_rest("PATCH", f"/channels/{cid}/messages/{mid}", vtok, json={"content": content})
            if r.status_code != 200:
                return _json({"error": f"Discord HTTP {r.status_code}"}, status=r.status_code)
            return _json({"ok": True, "message": _serialize_rest_msg(r.json())})
        ch = await _resolve_channel(cid, _active_bot(request))
        if not ch:
            return _json({"error": "Channel not found"}, status=404)
        msg = await ch.fetch_message(mid)
        edited = await msg.edit(content=content)
        return _json({"ok": True, "message": _serialize_dm_msg(edited)})

    async def channel_message_delete(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        cid = int(request.match_info["cid"])
        mid = int(request.match_info["mid"])
        vtok, _ = _get_view_ctx(request)
        if vtok:
            r = await _view_rest("DELETE", f"/channels/{cid}/messages/{mid}", vtok)
            if r.status_code not in (200, 204):
                return _json({"error": f"Discord HTTP {r.status_code}"}, status=r.status_code)
            return _json({"ok": True, "deleted_id": str(mid)})
        ch = await _resolve_channel(cid, _active_bot(request))
        if not ch:
            return _json({"error": "Channel not found"}, status=404)
        msg = await ch.fetch_message(mid)
        await msg.delete()
        return _json({"ok": True, "deleted_id": str(mid)})

    async def channel_message_react(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        cid = int(request.match_info["cid"])
        mid = int(request.match_info["mid"])
        data = await _body(request)
        emoji = str(data.get("emoji", "")).strip()
        if not emoji:
            return _json({"error": "Emoji required"}, status=400)
        vtok, _ = _get_view_ctx(request)
        if vtok:
            from urllib.parse import quote as _urlquote
            r = await _view_rest("PUT", f"/channels/{cid}/messages/{mid}/reactions/{_urlquote(emoji)}/@me", vtok)
            if r.status_code not in (200, 204):
                return _json({"error": f"Discord HTTP {r.status_code}"}, status=r.status_code)
            return _json({"ok": True})
        ch = await _resolve_channel(cid, _active_bot(request))
        if not ch:
            return _json({"error": "Channel not found"}, status=404)
        msg = await ch.fetch_message(mid)
        await msg.add_reaction(emoji)
        return _json({"ok": True})

    async def guild_channel_export(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        cid = int(request.match_info["cid"])
        limit = max(10, min(int(request.query.get("limit", "150")), 400))
        ch = await _resolve_channel(cid)
        if not ch:
            return _json({"error": "Channel not found"}, status=404)
        lines = []
        async for m in ch.history(limit=limit, oldest_first=False):
            ts = m.created_at.strftime("%Y-%m-%d %H:%M:%S") if m.created_at else ""
            lines.append(f"[{ts}] {m.author}: {m.content or '[Attachment/Embed]'}")
        lines.reverse()
        cname = getattr(ch, "name", str(cid))
        return web.Response(
            text="\n".join(lines),
            headers={"Content-Disposition": f'attachment; filename="channel_{cname}_{cid}.txt"'},
            content_type="text/plain",
        )

    async def social_relationships_handler(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        b = _active_bot(request)
        tools = b.get_cog("Tools")
        vtok, _ = _get_view_ctx(request)
        token_val = vtok or getattr(b.http, "token", "") or ""
        if request.method == "POST":
            auth.authenticate_request(request, require_csrf=True)
            if not tools or not token_val:
                return _json({"error": "Unavailable"}, status=503)
            data = await _body(request)
            act = str(data.get("action", "")).strip()
            uid = str(data.get("user_id", "")).strip()
            uname = str(data.get("username", "")).strip()
            cli = tools._get_http_client()
            hdr = {"Authorization": token_val}
            if act == "send_request" and uname:
                r = await cli.post("https://discord.com/api/v9/users/@me/relationships", headers=hdr, json={"username": uname})
                return _json({"ok": r.status_code in (200, 204), "status": r.status_code, "detail": f"Sent request to {uname}" if r.status_code in (200, 204) else r.text[:140]})
            if not uid.isdigit():
                return _json({"error": "Valid user_id required"}, status=400)
            if act == "accept":
                r = await cli.put(f"https://discord.com/api/v9/users/@me/relationships/{uid}", headers=hdr, json={})
                return _json({"ok": r.status_code in (200, 204), "detail": "Friend request accepted"})
            if act in ("remove", "unblock"):
                r = await cli.delete(f"https://discord.com/api/v9/users/@me/relationships/{uid}", headers=hdr)
                return _json({"ok": r.status_code in (200, 204), "detail": "Relationship removed"})
            if act == "block":
                r = await cli.put(f"https://discord.com/api/v9/users/@me/relationships/{uid}", headers=hdr, json={"type": 2})
                return _json({"ok": r.status_code in (200, 204), "detail": "User blocked"})
            return _json({"error": "Unknown relationship action"}, status=400)

        friends, incoming, outgoing, blocked = [], [], [], []
        if vtok:
            rr = await _view_rest("GET", "/users/@me/relationships", vtok)
            if rr.status_code == 200:
                for rel in (rr.json() or []):
                    u = rel.get("user") or {}
                    uid = str(u.get("id", ""))
                    if not uid:
                        continue
                    av = u.get("avatar")
                    item = {
                        "id": uid,
                        "username": u.get("username") or "user",
                        "global_name": u.get("global_name") or u.get("username") or uid,
                        "avatar": f"https://cdn.discordapp.com/avatars/{uid}/{av}.png?size=64" if av else "",
                        "status": "offline",
                    }
                    rtype = rel.get("type")
                    if rtype == 1:
                        friends.append(item)
                    elif rtype == 3:
                        incoming.append(item)
                    elif rtype == 4:
                        outgoing.append(item)
                    elif rtype == 2:
                        blocked.append(item)
            return _json({"friends": friends, "incoming": incoming, "outgoing": outgoing, "blocked": blocked})

        rels = list(getattr(b, "relationships", []) or [])
        seen_ids: set[str] = set()
        for rel in rels:
            u = getattr(rel, "user", None)
            if not u:
                continue
            uid = str(u.id)
            seen_ids.add(uid)
            rtype = str(getattr(rel, "type", "")).lower()
            item = {
                "id": uid,
                "username": str(u),
                "global_name": getattr(u, "global_name", None) or u.name,
                "avatar": str(u.display_avatar.url) if getattr(u, "display_avatar", None) else "",
                "status": str(getattr(rel, "status", "offline") or "offline"),
            }
            if "friend" in rtype:
                friends.append(item)
            elif "incoming" in rtype:
                incoming.append(item)
            elif "outgoing" in rtype:
                outgoing.append(item)
            elif "blocked" in rtype:
                blocked.append(item)
        if not rels:
            for u in getattr(bot, "friends", []) or []:
                uid = str(u.id)
                if uid in seen_ids:
                    continue
                friends.append({
                    "id": uid,
                    "username": str(u),
                    "global_name": getattr(u, "global_name", None) or u.name,
                    "avatar": str(u.display_avatar.url) if getattr(u, "display_avatar", None) else "",
                    "status": str(getattr(u, "status", "offline") or "offline"),
                })
        return _json({"friends": friends, "incoming": incoming, "outgoing": outgoing, "blocked": blocked})

    async def dms_close_bulk(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        b = _active_bot(request)
        data = await _body(request)
        count = max(1, min(int(data.get("count", 15)), 50))
        closed = 0
        for ch in list(getattr(b, "private_channels", []) or []):
            if closed >= count:
                break
            if isinstance(ch, discord.DMChannel):
                try:
                    await ch.close()
                    closed += 1
                    await asyncio.sleep(0.25)
                except Exception:
                    pass
        return _json({"ok": True, "closed": closed})

    async def scrape_media(request: web.Request) -> web.Response:
        """Scan up to 500 messages in a channel/DM and extract images, videos, files, invites, and URLs."""
        import re as _re
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        cid_raw = str(data.get("channel_id", "")).strip()
        if not cid_raw.isdigit():
            return _json({"error": "Valid numeric channel_id required"}, status=400)
        cid = int(cid_raw)
        limit = max(10, min(int(data.get("limit", 200) or 200), 500))

        img_exts = (".png", ".jpg", ".jpeg", ".gif", ".webp")
        vid_exts = (".mp4", ".mov", ".webm", ".mkv")
        url_re = _re.compile(r"https?://[^\s<>()\"']+", _re.IGNORECASE)
        inv_re = _re.compile(r"(?:https?://)?(?:www\.)?(?:discord\.gg|discord\.com/invite)/[A-Za-z0-9-]+", _re.IGNORECASE)

        images: list[str] = []
        videos: list[str] = []
        files: list[str] = []
        invites: list[str] = []
        links: list[str] = []
        seen: set[str] = set()

        def _classify(u: str) -> None:
            clean = u.strip()
            if not clean or clean in seen:
                return
            seen.add(clean)
            low = clean.split("?")[0].lower()
            if low.endswith(img_exts):
                images.append(clean)
            elif low.endswith(vid_exts):
                videos.append(clean)
            elif inv_re.search(clean):
                invites.append(clean)
            else:
                links.append(clean)

        scanned = 0
        vtok, _ = _get_view_ctx(request)
        if vtok:
            before = ""
            while scanned < limit:
                batch = min(100, limit - scanned)
                qs = f"limit={batch}" + (f"&before={before}" if before else "")
                mr = await _view_rest("GET", f"/channels/{cid}/messages?{qs}", vtok)
                if mr.status_code != 200:
                    return _json({"error": f"Discord HTTP {mr.status_code}"}, status=mr.status_code)
                msgs = mr.json() or []
                if not msgs:
                    break
                for m in msgs:
                    scanned += 1
                    for a in (m.get("attachments") or []):
                        u = a.get("url") or ""
                        low = u.split("?")[0].lower()
                        if low.endswith(img_exts) or low.endswith(vid_exts):
                            _classify(u)
                        elif u and u not in seen:
                            seen.add(u)
                            files.append(u)
                    for e in (m.get("embeds") or []):
                        for k in ("image", "thumbnail"):
                            eu = ((e.get(k) or {}).get("url")) or ""
                            if eu:
                                _classify(eu)
                    content = m.get("content") or ""
                    for inv in inv_re.findall(content):
                        _classify(inv if inv.startswith("http") else f"https://{inv}")
                    for u in url_re.findall(content):
                        _classify(u)
                before = str(msgs[-1].get("id", ""))
                if len(msgs) < batch:
                    break
        else:
            b = _active_bot(request)
            ch = await _resolve_channel(cid, b)
            if not ch:
                return _json({"error": "Channel not found"}, status=404)
            async for m in ch.history(limit=limit, oldest_first=False):
                scanned += 1
                for a in getattr(m, "attachments", []) or []:
                    u = str(a.url)
                    low = u.split("?")[0].lower()
                    if low.endswith(img_exts) or low.endswith(vid_exts):
                        _classify(u)
                    elif u not in seen:
                        seen.add(u)
                        files.append(u)
                for e in getattr(m, "embeds", []) or []:
                    if getattr(e, "image", None) and getattr(e.image, "url", None):
                        _classify(str(e.image.url))
                    if getattr(e, "thumbnail", None) and getattr(e.thumbnail, "url", None):
                        _classify(str(e.thumbnail.url))
                content = m.content or ""
                for inv in inv_re.findall(content):
                    _classify(inv if inv.startswith("http") else f"https://{inv}")
                for u in url_re.findall(content):
                    _classify(u)

        return _json({
            "channel_id": str(cid),
            "scanned": scanned,
            "images": images[:120],
            "videos": videos[:60],
            "files": files[:60],
            "invites": invites[:60],
            "links": links[:120],
        })

    async def massdm_handler(request: web.Request) -> web.Response:
        """GET status / POST start or stop Mass DM Broadcaster on active bot instance."""
        auth.authenticate_request(request)
        b = _active_bot(request)
        st = getattr(b, "_massdm_state", None)
        if not isinstance(st, dict):
            st = {"running": False, "sent": 0, "failed": 0, "total": 0, "status_line": "Standby"}
            b._massdm_state = st

        if request.method == "GET":
            return _json(st)

        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        action = str(data.get("action", "start")).strip().lower()
        if action == "stop":
            b._massdm_cancel = True
            st["status_line"] = "Stopping..."
            return _json({"ok": True, **st})

        if st.get("running"):
            return _json({"error": "Mass DM broadcast already running"}, status=409)

        msg_tpl = str(data.get("message", "")).strip()[:2000]
        if not msg_tpl:
            return _json({"error": "Message text is required"}, status=400)
        mode = str(data.get("target_mode", "friends")).strip().lower()
        min_d = max(1.0, min(float(data.get("min_delay", 3.5) or 3.5), 30.0))
        max_d = max(min_d, min(float(data.get("max_delay", 7.0) or 7.0), 60.0))
        cap = max(1, min(int(data.get("limit", 40) or 40), 200))

        targets: list[Any] = []
        if mode == "friends":
            for rel in getattr(b, "relationships", []) or []:
                if "friend" in str(getattr(rel, "type", "")).lower() and getattr(rel, "user", None):
                    targets.append(rel.user)
            if not targets:
                targets = list(getattr(b, "friends", []) or [])
        elif mode == "guild":
            gid_str = str(data.get("guild_id", "")).strip()
            g = b.get_guild(int(gid_str)) if gid_str.isdigit() else None
            if not g:
                return _json({"error": "Valid guild_id required for guild target"}, status=400)
            my_id = b.user.id if getattr(b, "user", None) else 0
            targets = [m for m in getattr(g, "members", []) or [] if not m.bot and m.id != my_id]
        elif mode == "custom":
            raw_ids = [x.strip() for x in str(data.get("user_ids", "")).replace("\n", ",").split(",") if x.strip().isdigit()]
            for uid_s in raw_ids:
                u = b.get_user(int(uid_s))
                if not u:
                    try:
                        u = await b.fetch_user(int(uid_s))
                    except Exception:
                        u = None
                if u:
                    targets.append(u)

        targets = targets[:cap]
        if not targets:
            return _json({"error": "No valid recipients resolved"}, status=400)

        b._massdm_cancel = False
        st.update({"running": True, "sent": 0, "failed": 0, "total": len(targets), "status_line": f"Starting broadcast to {len(targets)} users..."})

        async def _run_massdm() -> None:
            try:
                for u in targets:
                    if getattr(b, "_massdm_cancel", False):
                        st["status_line"] = "Cancelled by user"
                        break
                    disp = getattr(u, "global_name", None) or getattr(u, "name", None) or str(u)
                    body_txt = msg_tpl.replace("{user}", disp).replace("{username}", str(u))
                    try:
                        await u.send(body_txt)
                        st["sent"] += 1
                    except Exception:
                        st["failed"] += 1
                    st["status_line"] = f"Sent {st['sent']}/{st['total']} (failed {st['failed']})"
                    await broadcast({"type": "job", "data": {"job": "massdm", **st}})
                    await asyncio.sleep(random.uniform(min_d, max_d))
                else:
                    st["status_line"] = f"Done · Sent {st['sent']}/{st['total']}"
            finally:
                st["running"] = False
                await broadcast({"type": "job", "data": {"job": "massdm", **st}})

        asyncio.create_task(_run_massdm())
        return _json({"ok": True, **st})

    async def guild_members_search(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        gid = int(request.match_info["id"])
        q = request.query.get("q", "").strip().lower()
        g = bot.get_guild(gid)
        if not g:
            return _json({"error": "Guild not found"}, status=404)
        out = []
        for m in getattr(g, "members", []) or []:
            hay = f"{m.name} {getattr(m, 'global_name', '') or ''} {getattr(m, 'nick', '') or ''} {m.id}".lower()
            if q and q not in hay:
                continue
            out.append({
                "id": str(m.id),
                "username": str(m),
                "display_name": getattr(m, "display_name", None) or m.name,
                "avatar": str(m.display_avatar.url) if getattr(m, "display_avatar", None) else "",
                "bot": bool(getattr(m, "bot", False)),
                "top_role": str(getattr(m, "top_role", "")) if getattr(m, "top_role", None) else "",
            })
            if len(out) >= 30:
                break
        return _json({"members": out})

    async def guild_steal_all(request: web.Request) -> web.Response:
        auth.authenticate_request(request, require_csrf=True)
        dst_id = int(request.match_info["id"])
        data = await _body(request)
        src_id = int(str(data.get("source_guild_id", "0") or "0"))
        limit = max(1, min(int(data.get("limit", 10)), 15))
        src = bot.get_guild(src_id)
        dst = bot.get_guild(dst_id)
        tools = bot.get_cog("Tools")
        if not src or not dst or not tools:
            return _json({"error": "Source/target guild not found"}, status=404)
        copied = 0
        for em in list(getattr(src, "emojis", []) or [])[:limit]:
            try:
                r = await tools._get_http_client().get(str(em.url))
                if r.status_code == 200:
                    await dst.create_custom_emoji(name=em.name, image=r.content)
                    copied += 1
                    await asyncio.sleep(0.4)
            except Exception:
                pass
        return _json({"ok": True, "copied": copied, "detail": f"Copied {copied} emoji(s) to {dst.name}"})

    async def guild_invites_handler(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        gid = int(request.match_info["id"])
        g = bot.get_guild(gid)
        if not g:
            return _json({"error": "Guild not found"}, status=404)
        if request.method == "POST":
            auth.authenticate_request(request, require_csrf=True)
            data = await _body(request)
            cid = int(str(data.get("channel_id", "0") or "0"))
            ch = g.get_channel(cid) or (g.text_channels[0] if g.text_channels else None)
            if not ch:
                return _json({"error": "No channel available for invite"}, status=404)
            inv = await ch.create_invite(max_age=int(data.get("max_age", 0)), max_uses=int(data.get("max_uses", 0)))
            return _json({"ok": True, "url": str(inv.url), "code": inv.code})
        try:
            invs = await g.invites()
            return _json({"invites": [{"code": i.code, "url": str(i.url), "uses": i.uses or 0, "channel": str(i.channel)} for i in invs[:25]]})
        except Exception as exc:
            return _json({"invites": [], "error": str(exc)})

    async def presence_presets_handler(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        from data.tracker import tracker
        raw = tracker.get_state("presence_presets") or "[]"
        try:
            presets: list[dict[str, Any]] = json.loads(raw)
        except Exception:
            presets = []
        if request.method == "DELETE":
            auth.authenticate_request(request, require_csrf=True)
            name = request.match_info["name"]
            presets = [p for p in presets if p.get("name") != name]
            tracker.set_state("presence_presets", json.dumps(presets))
            return _json({"ok": True, "presets": presets})
        if request.method == "POST":
            auth.authenticate_request(request, require_csrf=True)
            data = await _body(request)
            if data.get("apply"):
                name = str(data.get("name", "")).strip()
                match = next((p for p in presets if p.get("name") == name), None)
                if not match:
                    return _json({"error": "Preset not found"}, status=404)
                status_cog = bot.get_cog("Status")
                if status_cog:
                    status_cog._online_status = match.get("online_status", "online")
                    status_cog._custom_status_text = match.get("custom_status", "")
                    status_cog._custom_status_enabled = bool(status_cog._custom_status_text)
                    status_cog._activity_kind = match.get("activity_kind", "")
                    status_cog._activity_title = match.get("activity_title", "")
                    await status_cog.apply_default_rpc()
                return _json({"ok": True, "applied": match})
            name = str(data.get("name", "")).strip()[:30]
            if not name:
                return _json({"error": "Preset name required"}, status=400)
            status_cog = bot.get_cog("Status")
            entry = {
                "name": name,
                "online_status": str(data.get("online_status") or (getattr(status_cog, "_online_status", "online") if status_cog else "online")),
                "custom_status": str(data.get("custom_status") if "custom_status" in data else (getattr(status_cog, "_custom_status_text", "") if status_cog else "")),
                "activity_kind": str(data.get("activity_kind") if "activity_kind" in data else (getattr(status_cog, "_activity_kind", "") if status_cog else "")),
                "activity_title": str(data.get("activity_title") if "activity_title" in data else (getattr(status_cog, "_activity_title", "") if status_cog else "")),
            }
            presets = [p for p in presets if p.get("name") != name]
            presets.insert(0, entry)
            tracker.set_state("presence_presets", json.dumps(presets[:20]))
            return _json({"ok": True, "presets": presets[:20]})
        return _json({"presets": presets})

    async def sniper_filters_handler(request: web.Request) -> web.Response:
        auth.authenticate_request(request)
        tools = bot.get_cog("Tools")
        if not tools:
            return _json({"ignored_guilds": []})
        if request.method == "POST":
            auth.authenticate_request(request, require_csrf=True)
            data = await _body(request)
            act = str(data.get("action", "add"))
            gid_str = str(data.get("guild_id", "")).strip()
            if not gid_str.isdigit():
                return _json({"error": "Valid guild_id required"}, status=400)
            gid = int(gid_str)
            if act == "remove":
                tools._sniper_ignored_guilds.discard(gid)
            else:
                tools._sniper_ignored_guilds.add(gid)
            tools._save_state()
        return _json({"ignored_guilds": [str(g) for g in sorted(tools._sniper_ignored_guilds)]})

    # ── Smart AI Auto-Replier, Style Setup & Providers ────────────────────────

    async def ai_config_handler(request: web.Request) -> web.Response:
        from core.ai_replier import load_ai_config, save_ai_config
        auth.authenticate_request(request)
        if request.method == "POST":
            auth.authenticate_request(request, require_csrf=True)
            data = await _body(request)
            return _json({"ok": True, "config": save_ai_config(data)})
        return _json({"config": load_ai_config()})

    async def ai_setup_handler(request: web.Request) -> web.Response:
        from core.ai_replier import run_style_setup
        auth.authenticate_request(request, require_csrf=True)
        b = _active_bot(request)
        data = await _body(request)
        age = str(data.get("age", "")).strip()
        choices = str(data.get("choices", "")).strip()
        bio = str(data.get("bio", "")).strip()
        asyncio.create_task(run_style_setup(b, broadcast, age=age, choices=choices, bio=bio))
        return _json({"ok": True, "started": True})

    async def ai_scrape_download(request: web.Request) -> web.Response:
        from core.ai_replier import SCRAPED_DIR
        auth.authenticate_request(request)
        fmt = request.query.get("format", "txt").lower()
        target = SCRAPED_DIR / ("latest_scrape.json" if fmt == "json" else "latest_scrape.txt")
        if not target.exists():
            return _json({"error": "No scraped file saved yet. Run Setup first."}, status=404)
        return web.Response(
            text=target.read_text(encoding="utf-8"),
            headers={"Content-Disposition": f'attachment; filename="{target.name}"'},
            content_type="application/json" if fmt == "json" else "text/plain",
        )

    async def ai_analyze_saved(request: web.Request) -> web.Response:
        from core.ai_replier import analyze_saved_scrape
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        age = str(data.get("age", "")).strip()
        choices = str(data.get("choices", "")).strip()
        bio = str(data.get("bio", "")).strip()
        asyncio.create_task(analyze_saved_scrape(broadcast=broadcast, age=age, choices=choices, bio=bio))
        return _json({"ok": True, "started": True})

    async def ai_test_handler(request: web.Request) -> web.Response:
        from core.ai_replier import ai_chat, build_full_system_prompt, load_ai_config
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        prompt = str(data.get("message", "")).strip()[:500]
        if not prompt:
            return _json({"error": "Test message required"}, status=400)
        cfg = load_ai_config()
        try:
            reply = await ai_chat(
                [
                    {"role": "system", "content": build_full_system_prompt(cfg)},
                    {"role": "user", "content": f"Friend: {prompt}"},
                ],
                max_tokens=int(cfg.get("max_tokens", 120)),
            )
            return _json({"ok": True, "reply": reply})
        except Exception as exc:
            return _json({"error": str(exc)}, status=400)

    async def ai_providers_handler(request: web.Request) -> web.Response:
        from core.ai_replier import load_providers, save_providers, save_ai_config
        auth.authenticate_request(request)
        provs = load_providers()

        if request.method == "DELETE":
            auth.authenticate_request(request, require_csrf=True)
            pid = str(request.match_info.get("id", "")).strip()
            kept = [p for p in provs if p.get("id") != pid]
            if not kept:
                return _json({"error": "Cannot delete last provider"}, status=400)
            save_providers(kept)
            return _json({"ok": True, "providers": _mask_provs(kept)})

        if request.method == "POST":
            auth.authenticate_request(request, require_csrf=True)
            data = await _body(request)
            pid = str(data.get("id") or data.get("name", "custom")).lower().strip().replace(" ", "_")[:32]
            name = str(data.get("name") or pid).strip()[:40]
            ptype = str(data.get("type", "openai")).strip()
            base_url = str(data.get("base_url") or "https://openrouter.ai/api/v1").strip()
            api_key = str(data.get("api_key", "")).strip()
            model = str(data.get("model", "")).strip()

            existing = next((p for p in provs if p.get("id") == pid), None)
            final_key = api_key if api_key else (existing.get("api_key", "") if existing else "")
            entry = {
                **(existing or {}),
                "id": pid,
                "name": name,
                "type": ptype,
                "base_url": base_url,
                "api_key": final_key,
                "model": model or (existing.get("model", "") if existing else ""),
            }
            new_provs = [p for p in provs if p.get("id") != pid]
            new_provs.append(entry)
            save_providers(new_provs)
            if data.get("set_active", True):
                save_ai_config({"active_provider_id": pid})
            return _json({"ok": True, "id": pid, "providers": _mask_provs(new_provs)})

        return _json({"providers": _mask_provs(provs)})

    def _mask_provs(provs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for p in provs:
            k = str(p.get("api_key", ""))
            masked = (k[:6] + "••••" + k[-4:]) if len(k) > 12 else ("Configured" if k else "")
            out.append({
                "id": p.get("id", ""),
                "name": p.get("name", ""),
                "type": p.get("type", "openai"),
                "base_url": p.get("base_url", ""),
                "model": p.get("model", ""),
                "has_key": bool(k),
                "key_masked": masked,
            })
        return out

    async def ai_models_handler(request: web.Request) -> web.Response:
        from core.ai_replier import fetch_provider_models, load_providers
        auth.authenticate_request(request, require_csrf=True)
        data = await _body(request)
        pid = str(data.get("id", "")).strip()
        provs = load_providers()
        existing = next((p for p in provs if p.get("id") == pid), None)
        base_url = str(data.get("base_url") or (existing or {}).get("base_url") or "https://openrouter.ai/api/v1").strip()
        api_key = str(data.get("api_key") or (existing or {}).get("api_key") or "").strip()
        ptype = str(data.get("type") or (existing or {}).get("type") or "openai").strip()
        try:
            models = await fetch_provider_models(base_url, api_key, ptype)
            return _json({"ok": True, "models": models[:200]})
        except Exception as exc:
            return _json({"error": str(exc)}, status=400)

    _google_oauth_pending: dict[str, dict[str, str]] = {}

    async def ai_google_start(request: web.Request) -> web.Response:
        from urllib.parse import urlencode
        import secrets as _secrets
        auth.authenticate_request(request)
        cid = (request.query.get("client_id", "") or settings.google_oauth_client_id).strip()
        csec = (request.query.get("client_secret", "") or settings.google_oauth_client_secret).strip()
        proto = request.headers.get("X-Forwarded-Proto", request.scheme)
        host = request.headers.get("Host", f"{settings.dashboard_host}:{settings.dashboard_port}")
        redirect_uri = f"{proto}://{host}/api/v1/ai/google/callback"
        if not cid or not csec:
            return _json({
                "error": f"Set GOOGLE_OAUTH_CLIENT_ID and GOOGLE_OAUTH_CLIENT_SECRET in .env (redirect URI: {redirect_uri})",
                "redirect_uri": redirect_uri,
            }, status=400)
        state = _secrets.token_urlsafe(16)
        _google_oauth_pending[state] = {"client_id": cid, "client_secret": csec, "redirect_uri": redirect_uri}
        qs = urlencode({
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "https://www.googleapis.com/auth/generative-language.retriever https://www.googleapis.com/auth/cloud-platform openid email",
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        })
        return _json({"ok": True, "auth_url": f"https://accounts.google.com/o/oauth2/v2/auth?{qs}"})

    async def ai_google_callback(request: web.Request) -> web.Response:
        import httpx as _httpx
        from core.ai_replier import load_providers, save_providers, save_ai_config
        code = request.query.get("code", "").strip()
        state = request.query.get("state", "").strip()
        pending = _google_oauth_pending.pop(state, None)
        if not code or not pending:
            return web.Response(text="Google OAuth failed or expired. Close this tab and retry.", status=400)
        try:
            async with _httpx.AsyncClient(timeout=15.0) as hc:
                r = await hc.post(
                    "https://oauth2.googleapis.com/token",
                    data={
                        "code": code,
                        "client_id": pending["client_id"],
                        "client_secret": pending["client_secret"],
                        "redirect_uri": pending["redirect_uri"],
                        "grant_type": "authorization_code",
                    },
                )
            d = r.json()
            if r.status_code != 200 or not d.get("access_token"):
                return web.Response(text=f"Google token exchange failed: {d}", status=400)
            provs = [p for p in load_providers() if p.get("id") != "google_oauth"]
            provs.append({
                "id": "google_oauth",
                "name": "Google Account (Gemini)",
                "type": "google_oauth",
                "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                "api_key": d["access_token"],
                "refresh_token": d.get("refresh_token", ""),
                "client_id": pending["client_id"],
                "client_secret": pending["client_secret"],
                "expires_at": time.time() + int(d.get("expires_in", 3600)),
                "model": "gemini-2.5-flash",
            })
            save_providers(provs)
            save_ai_config({"active_provider_id": "google_oauth"})
            return web.Response(
                text="<script>window.opener?.postMessage('globe_google_ok','*');window.close();</script>Google Account connected! You can close this tab.",
                content_type="text/html",
            )
        except Exception as exc:
            return web.Response(text=f"OAuth error: {exc}", status=500)

    # Register Routes
    r = app.router
    r.add_get("/api/v1/auth/me", auth_me)
    r.add_post("/api/v1/auth/login", auth_login)
    r.add_post("/api/v1/auth/logout", auth_logout)
    r.add_post("/api/v1/auth/revoke", auth_revoke)

    r.add_get("/api/v1/accounts", accounts_list)
    r.add_post("/api/v1/accounts", accounts_add)
    r.add_delete("/api/v1/accounts/{id}", accounts_delete)
    r.add_post("/api/v1/accounts/switch", accounts_switch)
    r.add_post("/api/v1/accounts/instance", accounts_instance)
    r.add_post("/api/v1/settings/token", update_active_token)

    r.add_get("/api/v1/overview", get_overview)
    r.add_get("/api/v1/analytics", get_analytics)
    r.add_post("/api/v1/toggles", update_toggles)

    r.add_post("/api/v1/presence/custom", set_custom_status)
    r.add_post("/api/v1/presence/status", set_online_status)
    r.add_post("/api/v1/presence/activity", set_rich_activity)
    r.add_post("/api/v1/presence/bio", set_bio)
    r.add_post("/api/v1/presence/profile", set_profile_identity)
    r.add_post("/api/v1/presence/hypesquad", set_hypesquad)
    r.add_post("/api/v1/presence/rotate", set_status_rotate)
    r.add_post("/api/v1/presence/spoofer", control_spoofer)
    r.add_get("/api/v1/presence/presets", presence_presets_handler)
    r.add_post("/api/v1/presence/presets", presence_presets_handler)
    r.add_delete("/api/v1/presence/presets/{name}", presence_presets_handler)

    r.add_get("/api/v1/intel/snipes", get_snipes)
    r.add_get("/api/v1/intel/esnipes", intel_esnipes)
    r.add_get("/api/v1/intel/snipers", intel_snipers)
    r.add_get("/api/v1/intel/sniper-filters", sniper_filters_handler)
    r.add_post("/api/v1/intel/sniper-filters", sniper_filters_handler)
    r.add_get("/api/v1/intel/radar", get_radar)
    r.add_delete("/api/v1/intel/radar", clear_radar)
    r.add_get("/api/v1/intel/stalk", get_stalk)
    r.add_post("/api/v1/intel/stalk", update_stalk)
    r.add_get("/api/v1/intel/keywords", get_keywords)
    r.add_post("/api/v1/intel/keywords", update_keywords)
    r.add_post("/api/v1/intel/webhook", set_alert_webhook)
    r.add_get("/api/v1/intel/vanity", vanity_handler)
    r.add_post("/api/v1/intel/vanity", vanity_handler)
    r.add_delete("/api/v1/intel/vanity", vanity_handler)
    r.add_post("/api/v1/tools/inspect", inspect_tool)
    r.add_post("/api/v1/tools/checktoken", checktoken_tool)
    r.add_post("/api/v1/tools/invite-inspect", invite_inspect)
    r.add_post("/api/v1/tools/steal-emoji", steal_emoji)
    r.add_post("/api/v1/tools/scrape-media", scrape_media)
    r.add_post("/api/v1/tools/translate", translate_tool)
    r.add_post("/api/v1/tools/qr", qr_tool)
    r.add_post("/api/v1/tools/encode", encode_tool)
    r.add_get("/api/v1/tools/automation", automation_handler)
    r.add_post("/api/v1/tools/automation", automation_handler)
    r.add_delete("/api/v1/tools/automation", automation_handler)
    r.add_get("/api/v1/troll/control", troll_handler)
    r.add_post("/api/v1/troll/control", troll_handler)
    r.add_post("/api/v1/troll/extra", troll_extra)
    r.add_get("/api/v1/intel/friends/diff", friends_action)
    r.add_post("/api/v1/intel/friends", friends_action)
    r.add_post("/api/v1/intel/user-profile", profile_user)

    r.add_get("/api/v1/guilds", list_guilds)
    r.add_get("/api/v1/guilds/{id}/channels/{cid}/messages", guild_channel_messages_get)
    r.add_post("/api/v1/guilds/{id}/channels/{cid}/messages", guild_channel_messages_post)
    r.add_get("/api/v1/guilds/{id}/channels/{cid}/export", guild_channel_export)
    r.add_post("/api/v1/guilds/{id}/selfpurge", guild_selfpurge)
    r.add_get("/api/v1/guilds/{id}/members", guild_members_search)
    r.add_post("/api/v1/guilds/{id}/members/action", guild_member_action)
    r.add_post("/api/v1/guilds/{id}/steal-all", guild_steal_all)
    r.add_get("/api/v1/guilds/{id}/invites", guild_invites_handler)
    r.add_post("/api/v1/guilds/{id}/invites", guild_invites_handler)
    r.add_get("/api/v1/guilds/{id}/webhooks", guild_webhooks_handler)
    r.add_post("/api/v1/guilds/{id}/webhooks", guild_webhooks_handler)
    r.add_delete("/api/v1/guilds/{id}/webhooks/{wid}", guild_webhooks_handler)
    r.add_post("/api/v1/guilds/clone", guild_clone)
    r.add_post("/api/v1/guilds/cleanup", guild_cleanup)
    r.add_post("/api/v1/dispatch/send", dispatch_send)
    r.add_post("/api/v1/dispatch/webhook", dispatch_webhook)
    r.add_get("/api/v1/guilds/{id}/audit", audit_guild)
    r.add_get("/api/v1/guilds/{id}/backup", backup_guild_download)
    r.add_post("/api/v1/guilds/lockdown", guild_lockdown)
    r.add_get("/api/v1/voice/roster", voice_roster)
    r.add_post("/api/v1/voice", voice_control)
    r.add_post("/api/v1/voice/extra", voice_extra_control)

    r.add_patch("/api/v1/channels/{cid}/messages/{mid}", channel_message_edit)
    r.add_delete("/api/v1/channels/{cid}/messages/{mid}", channel_message_delete)
    r.add_post("/api/v1/channels/{cid}/messages/{mid}/react", channel_message_react)

    r.add_get("/api/v1/social/relationships", social_relationships_handler)
    r.add_post("/api/v1/social/relationships", social_relationships_handler)

    r.add_get("/api/v1/afk/pings", afk_pings_handler)
    r.add_delete("/api/v1/afk/pings", afk_pings_handler)
    r.add_get("/api/v1/dms", list_dms)
    r.add_post("/api/v1/dms/close-bulk", dms_close_bulk)
    r.add_get("/api/v1/dms/broadcast", massdm_handler)
    r.add_post("/api/v1/dms/broadcast", massdm_handler)
    r.add_get("/api/v1/dms/{id}/messages", dm_messages_get)
    r.add_post("/api/v1/dms/{id}/messages", dm_messages_post)
    r.add_get("/api/v1/dms/{id}/export", export_dm)
    r.add_post("/api/v1/dms/{id}/wipe", wipe_dm)
    r.add_get("/api/v1/quests", quests_get)
    r.add_post("/api/v1/quests/start", quests_start)
    r.add_post("/api/v1/quests/stop", quests_stop)
    r.add_post("/api/v1/quests/config", quests_config)
    r.add_get("/api/v1/bookmarks", bookmarks_handler)
    r.add_post("/api/v1/bookmarks", bookmarks_handler)
    r.add_delete("/api/v1/bookmarks/{id}", bookmarks_handler)
    r.add_get("/api/v1/reminders", reminders_handler)
    r.add_post("/api/v1/reminders", reminders_handler)
    r.add_delete("/api/v1/reminders/{id}", reminders_handler)
    r.add_get("/api/v1/schedules", schedules_handler)
    r.add_post("/api/v1/schedules", schedules_handler)
    r.add_delete("/api/v1/schedules/{id}", schedules_handler)
    r.add_post("/api/v1/system", system_action)
    r.add_post("/api/v1/system/exec", system_exec)
    r.add_post("/api/v1/auth/token-from-creds", token_from_creds)
    r.add_get("/api/v1/ai/config", ai_config_handler)
    r.add_post("/api/v1/ai/config", ai_config_handler)
    r.add_post("/api/v1/ai/setup", ai_setup_handler)
    r.add_get("/api/v1/ai/scrape/download", ai_scrape_download)
    r.add_post("/api/v1/ai/analyze-saved", ai_analyze_saved)
    r.add_post("/api/v1/ai/test", ai_test_handler)
    r.add_get("/api/v1/ai/providers", ai_providers_handler)
    r.add_post("/api/v1/ai/providers", ai_providers_handler)
    r.add_delete("/api/v1/ai/providers/{id}", ai_providers_handler)
    r.add_post("/api/v1/ai/models", ai_models_handler)
    r.add_get("/api/v1/ai/google/start", ai_google_start)
    r.add_get("/api/v1/ai/google/callback", ai_google_callback)
