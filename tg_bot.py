# -*- coding: utf-8 -*-
"""
r4advai GLORY — Standalone-Clean User Telegram Bot Engine (Pure aiohttp)
Design Guarantees:
- 100% Zero Web URLs / Zero Hosting Links / Zero Web References inside Telegram!
  (Never leaks Render, Railway, IP, localhost, or dashboard mentions anywhere.)
- Pure User-Focused Bot: All admin management happens cleanly from your private Web Admin Panel!
- Anti-Cheat Referral System: Configurable On/Off & per-referral credit reward from Web Admin.
  Rewards are credited ONLY after a brand-new user passes Force-Join verification!
- Force-Join Channel Verification + Automatic Access Revocation when user leaves channel!
- Independent ON/OFF Bot Toggle from Web Admin (stopping Telegram Bot NEVER stops Web Server or active FF BR Bots!).
"""

import asyncio
import json
import os
import re
import secrets
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote
import aiohttp


# Safety sanitizer: strip any accidental http(s) links except allowed t.me links in text if ever passed
_RAW_HTTP_RE = re.compile(r"https?://(?!t\.me/)[^\s<>\"']+", re.IGNORECASE)


class TelegramBotManager:
    def __init__(self, config_path: str, callbacks: Dict[str, Callable]):
        self.config_path = config_path
        self.cb = callbacks
        self.task: Optional[asyncio.Task] = None
        self.running: bool = False
        self.bot_info: Optional[dict] = None
        self.last_error: Optional[str] = None
        self.started_at: Optional[float] = None
        self.processed_updates: int = 0
        self.offset: int = 0

        self.user_states: Dict[int, dict] = {}
        self.launch_drafts: Dict[int, dict] = {}

    # ==================== CONFIG & CHANNEL PARSING ====================
    @staticmethod
    def _normalize_channels(raw: Any) -> List[dict]:
        out: List[dict] = []
        if isinstance(raw, str):
            items = [x.strip() for x in raw.replace("\r", "\n").replace(",", "\n").split("\n") if x.strip()]
        elif isinstance(raw, list):
            items = raw
        else:
            return out

        for item in items:
            if isinstance(item, dict):
                cid = str(item.get("chat_id") or "").strip()
                inv = str(item.get("invite_link") or "").strip()
                ttl = str(item.get("title") or "").strip()
            else:
                parts = [p.strip() for p in str(item).split("|") if p.strip()]
                if not parts:
                    continue
                cid = parts[0]
                inv = parts[1] if len(parts) >= 2 else ""
                ttl = parts[2] if len(parts) >= 3 else ""

            if not cid:
                continue

            if cid.startswith("https://t.me/") or cid.startswith("http://t.me/") or cid.startswith("t.me/"):
                slug = cid.split("t.me/", 1)[1].strip("/").split("?")[0]
                if slug and not slug.startswith("+") and not slug.startswith("joinchat"):
                    inv = inv or f"https://t.me/{slug}"
                    cid = f"@{slug}"
                else:
                    inv = inv or (cid if cid.startswith("http") else f"https://{cid}")

            if not cid.startswith("@") and not cid.lstrip("-").isdigit() and not cid.startswith("http"):
                cid = "@" + cid

            # Strictly allow ONLY t.me invite links so no external web link ever enters buttons
            if not inv or "t.me/" not in inv:
                if cid.startswith("@"):
                    inv = f"https://t.me/{cid.lstrip('@')}"
                else:
                    inv = "https://t.me/"

            if not ttl:
                ttl = cid if cid.startswith("@") else "Official Channel"

            out.append({"chat_id": cid, "invite_link": inv, "title": ttl})
        return out

    @staticmethod
    def channels_to_text(channels: List[dict]) -> str:
        lines = []
        for ch in (channels or []):
            cid = str(ch.get("chat_id") or "").strip()
            inv = str(ch.get("invite_link") or "").strip()
            ttl = str(ch.get("title") or "").strip()
            if cid.startswith("@") and inv == f"https://t.me/{cid.lstrip('@')}" and (not ttl or ttl == cid):
                lines.append(cid)
            elif ttl and ttl != "Official Channel" and ttl != cid:
                lines.append(f"{cid} | {inv} | {ttl}")
            elif inv and inv != "https://t.me/":
                lines.append(f"{cid} | {inv}")
            else:
                lines.append(cid)
        return "\n".join(lines)

    def load_config(self) -> dict:
        default_cfg = {
            "enabled": True,
            "bot_token": os.environ.get("TG_BOT_TOKEN", ""),
            "admin_ids": [],
            "force_channels": [],
            "lock_on_leave": True,
            "pause_bots_on_leave": True,
            "start_bonus": 4,
            "cost_per_bot": 1,
            "referral_enabled": True,
            "referral_bonus": 1,
            "support_username": "",
            "updated_at": 0,
        }
        if not os.path.exists(self.config_path):
            return default_cfg
        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                merged = {**default_cfg, **data}
                raw_ids = merged.get("admin_ids", [])
                if isinstance(raw_ids, str):
                    raw_ids = [x.strip() for x in raw_ids.replace(";", ",").split(",") if x.strip()]
                clean_ids = []
                if isinstance(raw_ids, list):
                    for x in raw_ids:
                        s = str(x).strip()
                        if s.lstrip("-").isdigit():
                            clean_ids.append(int(s))
                merged["enabled"] = bool(merged.get("enabled", True))
                merged["admin_ids"] = list(dict.fromkeys(clean_ids))
                merged["force_channels"] = self._normalize_channels(merged.get("force_channels", []))
                merged["lock_on_leave"] = bool(merged.get("lock_on_leave", True))
                merged["pause_bots_on_leave"] = bool(merged.get("pause_bots_on_leave", True))
                merged["start_bonus"] = max(0, int(merged.get("start_bonus", 4) or 0))
                merged["cost_per_bot"] = max(1, int(merged.get("cost_per_bot", 1) or 1))
                merged["referral_enabled"] = bool(merged.get("referral_enabled", True))
                merged["referral_bonus"] = max(0, float(merged.get("referral_bonus", 1) or 0))
                if merged["referral_bonus"] == int(merged["referral_bonus"]):
                    merged["referral_bonus"] = int(merged["referral_bonus"])
                return merged
        except Exception:
            pass
        return default_cfg

    def save_config(self, new_data: dict) -> dict:
        cfg = self.load_config()
        if "enabled" in new_data:
            cfg["enabled"] = bool(new_data["enabled"])
        if "bot_token" in new_data and new_data["bot_token"] is not None:
            tok = str(new_data["bot_token"]).strip()
            if tok and "..." not in tok and "••" not in tok:
                cfg["bot_token"] = tok
            elif tok == "":
                cfg["bot_token"] = ""
        if "admin_ids" in new_data:
            raw_ids = new_data["admin_ids"]
            if isinstance(raw_ids, str):
                raw_ids = [x.strip() for x in raw_ids.replace(";", ",").replace("\n", ",").split(",") if x.strip()]
            clean_ids = []
            if isinstance(raw_ids, list):
                for x in raw_ids:
                    s = str(x).strip()
                    if s.lstrip("-").isdigit():
                        clean_ids.append(int(s))
            cfg["admin_ids"] = list(dict.fromkeys(clean_ids))
        if "force_channels" in new_data:
            cfg["force_channels"] = self._normalize_channels(new_data["force_channels"])
        if "lock_on_leave" in new_data:
            cfg["lock_on_leave"] = bool(new_data["lock_on_leave"])
        if "pause_bots_on_leave" in new_data:
            cfg["pause_bots_on_leave"] = bool(new_data["pause_bots_on_leave"])
        if "start_bonus" in new_data:
            cfg["start_bonus"] = max(0, int(new_data["start_bonus"] or 0))
        if "cost_per_bot" in new_data:
            cfg["cost_per_bot"] = max(1, int(new_data["cost_per_bot"] or 1))
        if "referral_enabled" in new_data:
            cfg["referral_enabled"] = bool(new_data["referral_enabled"])
        if "referral_bonus" in new_data:
            val = max(0, float(new_data["referral_bonus"] or 0))
            cfg["referral_bonus"] = int(val) if val == int(val) else round(val, 2)
        if "support_username" in new_data:
            sup = str(new_data["support_username"] or "").strip()
            if "t.me/" in sup:
                sup = sup.split("t.me/", 1)[1].strip("/").split("?")[0]
            cfg["support_username"] = sup.lstrip("@")
        cfg["updated_at"] = time.time()
        tmp = self.config_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        os.replace(tmp, self.config_path)
        return cfg

    def get_public_status(self) -> dict:
        cfg = self.load_config()
        tok = cfg.get("bot_token", "")
        masked = (tok[:8] + "••••••••" + tok[-5:]) if len(tok) > 15 else ("Configured" if tok else "")
        f_chans = cfg.get("force_channels", [])
        return {
            "enabled": cfg.get("enabled", True),
            "running": bool(self.running and self.task and not self.task.done()),
            "bot_info": self.bot_info,
            "has_token": bool(tok),
            "masked_token": masked,
            "admin_ids": cfg.get("admin_ids", []),
            "force_channels": f_chans,
            "force_channels_text": self.channels_to_text(f_chans),
            "lock_on_leave": cfg.get("lock_on_leave", True),
            "pause_bots_on_leave": cfg.get("pause_bots_on_leave", True),
            "start_bonus": cfg.get("start_bonus", 4),
            "cost_per_bot": cfg.get("cost_per_bot", 1),
            "referral_enabled": cfg.get("referral_enabled", True),
            "referral_bonus": cfg.get("referral_bonus", 1),
            "support_username": cfg.get("support_username", ""),
            "last_error": self.last_error,
            "started_at": self.started_at,
            "processed_updates": self.processed_updates,
        }

    # ==================== LIFECYCLE (ISOLATED FROM WEB & FF ENGINE) ====================
    async def start(self, custom_token: Optional[str] = None) -> Tuple[bool, str]:
        await self.stop()
        cfg = self.load_config()
        token = (custom_token or cfg.get("bot_token") or "").strip()
        if not token:
            self.last_error = "Bot token is empty"
            return False, "Bot token is required"

        ok, me_or_err = await self._api_call(token, "getMe", {})
        if not ok or not isinstance(me_or_err, dict):
            self.last_error = str(me_or_err or "Invalid Telegram Bot Token")
            return False, self.last_error

        await self._api_call(token, "deleteWebhook", {"drop_pending_updates": False})

        # Pure User Commands — No admin or web links anywhere!
        await self._api_call(token, "setMyCommands", {
            "commands": [
                {"command": "start", "description": "🏠 Main Menu & Claim Free Bonus"},
                {"command": "launch", "description": "🚀 Launch BR Rank Glory Squad"},
                {"command": "squads", "description": "🛡️ My Live Guilds & Bots"},
                {"command": "refer", "description": "🎁 Invite Friends & Earn Free Credits"},
                {"command": "redeem", "description": "🎟️ Redeem Code for Credits"},
                {"command": "wallet", "description": "💎 My Credits & Profile"},
            ]
        })

        self.bot_info = me_or_err
        self.last_error = None
        self.running = True
        self.started_at = time.time()
        self.save_config({"enabled": True})
        self.task = asyncio.create_task(self._poll_loop(token))
        self._log(f"[TELEGRAM] Bot @{me_or_err.get('username')} is ONLINE & polling!", "info")
        return True, f"Telegram Bot @{me_or_err.get('username')} is now ONLINE!"

    async def stop(self, persist_disabled: bool = False) -> None:
        """
        Disconnects ONLY the Telegram polling task.
        Web Dashboard, Admin Panel, and all active Free Fire BR Squad Bots keep running 100% untouched!
        """
        self.running = False
        if persist_disabled:
            self.save_config({"enabled": False})
        if self.task and not self.task.done():
            self.task.cancel()
            try:
                await self.task
            except BaseException:
                pass
        self.task = None
        self.bot_info = None

    def _log(self, msg: str, level: str = "info"):
        fn = self.cb.get("log")
        if fn:
            try:
                fn(msg, level)
            except Exception:
                pass

    # ==================== TELEGRAM HTTP CLIENT (NO WEB LINK LEAKS) ====================
    @staticmethod
    def _strip_external_urls(text: str) -> str:
        """Guarantees zero Railway/Render/Web/IP URLs ever get sent inside Telegram messages."""
        return _RAW_HTTP_RE.sub("[hidden]", str(text or ""))

    async def _api_call(self, token: str, method: str, payload: dict, http_timeout: float = 35.0) -> Tuple[bool, Any]:
        url = f"https://api.telegram.org/bot{token}/{method}"
        try:
            timeout = aiohttp.ClientTimeout(total=http_timeout)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(url, json=payload) as resp:
                    data = await resp.json(content_type=None)
                    if data and data.get("ok"):
                        return True, data.get("result")
                    desc = (data or {}).get("description") or f"HTTP {resp.status}"
                    return False, desc
        except asyncio.CancelledError:
            raise
        except Exception as e:
            return False, str(e)

    async def send_msg(self, token: str, chat_id: int, text: str, reply_markup: Optional[dict] = None) -> Optional[dict]:
        clean_text = self._strip_external_urls(text)
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "text": clean_text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        ok, res = await self._api_call(token, "sendMessage", payload, http_timeout=15.0)
        if not ok:
            payload.pop("parse_mode", None)
            ok, res = await self._api_call(token, "sendMessage", payload, http_timeout=15.0)
        return res if ok else None

    async def edit_msg(self, token: str, chat_id: int, message_id: int, text: str, reply_markup: Optional[dict] = None) -> bool:
        clean_text = self._strip_external_urls(text)
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": clean_text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        ok, err = await self._api_call(token, "editMessageText", payload, http_timeout=15.0)
        if not ok and "message is not modified" in str(err).lower():
            return True
        if not ok:
            await self.send_msg(token, chat_id, clean_text, reply_markup=reply_markup)
        return ok

    async def answer_cb(self, token: str, cb_id: str, text: str = "", alert: bool = False):
        payload = {"callback_query_id": cb_id, "show_alert": alert}
        if text:
            payload["text"] = self._strip_external_urls(text)[:195]
        await self._api_call(token, "answerCallbackQuery", payload, http_timeout=10.0)

    async def send_doc_bytes(self, token: str, chat_id: int, filename: str, content_str: str, caption: str = ""):
        url = f"https://api.telegram.org/bot{token}/{method}" if False else f"https://api.telegram.org/bot{token}/sendDocument"
        try:
            form = aiohttp.FormData()
            form.add_field("chat_id", str(chat_id))
            if caption:
                form.add_field("caption", self._strip_external_urls(caption))
                form.add_field("parse_mode", "HTML")
            form.add_field("document", self._strip_external_urls(content_str).encode("utf-8"), filename=filename, content_type="text/plain")
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
                async with session.post(url, data=form) as resp:
                    await resp.read()
        except Exception:
            pass

    async def broadcast_message(self, message_text: str) -> Tuple[bool, str, int]:
        """Called from Web Admin Panel to send an announcement to all Telegram users."""
        cfg = self.load_config()
        token = (cfg.get("bot_token") or "").strip()
        if not token or not self.running:
            return False, "Telegram Bot is currently OFF/disconnected.", 0
        users = self.cb["load_users"]()
        tg_ids = [int(v["tg_id"]) for v in users.values() if v.get("tg_id") and not v.get("banned")]
        sent = 0
        formatted = (
            f"📣 <b>OFFICIAL ANNOUNCEMENT</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{self._esc(message_text)}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━"
        )
        for tid in tg_ids:
            res = await self.send_msg(token, tid, formatted)
            if res:
                sent += 1
            await asyncio.sleep(0.04)
        return True, f"Broadcast delivered to {sent} Telegram user(s)!", sent

    # ==================== POLLING LOOP ====================
    async def _poll_loop(self, token: str):
        while self.running:
            try:
                ok, updates = await self._api_call(
                    token,
                    "getUpdates",
                    {
                        "offset": self.offset,
                        "timeout": 25,
                        "allowed_updates": ["message", "callback_query", "chat_member"],
                    },
                    http_timeout=35.0,
                )
                if not ok:
                    err_s = str(updates or "")
                    self.last_error = err_s
                    if "unauthorized" in err_s.lower() or "not found" in err_s.lower():
                        self._log(f"[TELEGRAM ERR] Invalid token, stopping bot: {err_s}", "error")
                        self.running = False
                        break
                    await asyncio.sleep(3.0)
                    continue

                self.last_error = None
                for upd in (updates or []):
                    uid_up = int(upd.get("update_id", 0))
                    if uid_up >= self.offset:
                        self.offset = uid_up + 1
                    self.processed_updates += 1
                    asyncio.create_task(self._handle_update_safe(token, upd))
            except asyncio.CancelledError:
                break
            except Exception as e:
                self.last_error = str(e)
                await asyncio.sleep(2.5)

    async def _handle_update_safe(self, token: str, upd: dict):
        try:
            if "chat_member" in upd:
                await self._on_chat_member(token, upd["chat_member"])
            elif "message" in upd:
                await self._on_message(token, upd["message"])
            elif "callback_query" in upd:
                await self._on_callback(token, upd["callback_query"])
        except Exception as e:
            self._log(f"[TELEGRAM HANDLER ERR] {e}", "error")

    # ==================== FORCE-JOIN & ACCESS REVOCATION ====================
    def _matches_configured_channel(self, chat_obj: dict, force_channels: List[dict]) -> Optional[dict]:
        cid_num = str(chat_obj.get("id") or "")
        uname = str(chat_obj.get("username") or "").lower()
        for ch in force_channels:
            target = str(ch.get("chat_id") or "").strip()
            if target == cid_num:
                return ch
            if uname and target.lower().lstrip("@") == uname:
                return ch
        return None

    async def _on_chat_member(self, token: str, cm: dict):
        cfg = self.load_config()
        f_chans = cfg.get("force_channels", [])
        if not f_chans:
            return
        chat_obj = cm.get("chat") or {}
        matched_ch = self._matches_configured_channel(chat_obj, f_chans)
        if not matched_ch:
            return

        new_mem = cm.get("new_chat_member") or {}
        user_obj = new_mem.get("user") or {}
        tg_id = int(user_obj.get("id") or 0)
        new_status = str(new_mem.get("status") or "").lower()
        if not tg_id or user_obj.get("is_bot") or self._is_vip_or_exempt(tg_id):
            return

        if new_status in ("left", "kicked"):
            await self._handle_user_left_channel(token, tg_id, matched_ch)

    async def _handle_user_left_channel(self, token: str, tg_id: int, ch_info: dict):
        cfg = self.load_config()
        users = self.cb["load_users"]()
        uname_key = None
        for k, v in users.items():
            if int(v.get("tg_id") or 0) == tg_id:
                uname_key = k
                break
        if not uname_key:
            return
        u = users[uname_key]
        if u.get("vip_bypass"):
            return

        ch_title = ch_info.get("title") or ch_info.get("chat_id") or "Official Channel"
        if cfg.get("lock_on_leave", True):
            u["access_revoked"] = True
            u["revoked_reason"] = f"Left channel {ch_title}"
            u["revoked_at"] = time.time()
        u["channel_verified"] = False
        self.cb["save_users"](users)

        paused_cnt = 0
        if cfg.get("pause_bots_on_leave", True) and "pause_user_squads" in self.cb:
            try:
                paused_cnt = self.cb["pause_user_squads"](uname_key, True)
            except Exception:
                pass

        self._log(f"[FORCE-JOIN] User {uname_key} ({tg_id}) left {ch_title} -> Bot access revoked! (Paused {paused_cnt} bots)", "warning")

        lock_note = (
            "🚫 <b>BOT ACCESS REVOKED!</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"You left our required channel (<b>{self._esc(ch_title)}</b>)!\n\n"
            + (
                "🔒 Your bot access has been <b>locked</b>. "
                "Please re-join the channel below and contact Support with your UID to restore access!\n"
                f"🆔 <b>Your UID:</b> <code>{tg_id}</code>"
                if cfg.get("lock_on_leave", True)
                else "⚠️ Please re-join the channel below and tap <b>✅ Verify Access</b> to continue!"
            )
            + (f"\n\n⏸️ <i>Your {paused_cnt} active bot(s) have been paused.</i>" if paused_cnt else "")
        )
        await self.send_msg(token, tg_id, lock_note, reply_markup=self._force_join_kb(cfg.get("force_channels", [])))

    async def _check_channel_membership(self, token: str, tg_id: int) -> Tuple[bool, List[dict]]:
        cfg = self.load_config()
        f_chans = cfg.get("force_channels", [])
        if not f_chans:
            return True, []

        missing = []
        for ch in f_chans:
            cid = str(ch.get("chat_id") or "").strip()
            if not cid or cid.startswith("http"):
                continue
            ok, mem = await self._api_call(token, "getChatMember", {"chat_id": cid, "user_id": tg_id}, http_timeout=10.0)
            if not ok:
                self._log(f"[FORCE-JOIN WARN] Cannot check {cid} for {tg_id}: {mem} (Ensure Bot is Admin in {cid}!)", "warning")
                missing.append(ch)
                continue
            status = str((mem or {}).get("status") or "").lower()
            is_member_flag = bool((mem or {}).get("is_member", False))
            if status in ("creator", "administrator", "member") or (status == "restricted" and is_member_flag):
                continue
            missing.append(ch)

        return (len(missing) == 0), missing

    def _force_join_kb(self, channels: List[dict]) -> dict:
        rows = []
        for idx, ch in enumerate(channels, 1):
            ttl = ch.get("title") or ch.get("chat_id") or f"Official Channel #{idx}"
            inv = ch.get("invite_link") or "https://t.me/"
            rows.append([{"text": f"📢 Join {ttl}", "url": inv}])
        cfg = self.load_config()
        sup = cfg.get("support_username", "")
        if sup:
            rows.append([{"text": "💬 Contact Support", "url": f"https://t.me/{sup}"}])
        rows.append([{"text": "✅ Joined! Verify Access", "callback_data": "fjoin:verify"}])
        return {"inline_keyboard": rows}

    # ==================== REFERRAL SYSTEM (ANTI-CHEAT) ====================
    def _parse_referral_payload(self, text: str) -> Optional[int]:
        """Extracts inviter Telegram UID from `/start ref_12345678`."""
        if not text.startswith("/start"):
            return None
        parts = text.split(maxsplit=1)
        if len(parts) < 2:
            return None
        arg = parts[1].strip()
        if arg.lower().startswith("ref_"):
            num_s = arg[4:].strip()
            if num_s.isdigit():
                return int(num_s)
        elif arg.isdigit():
            return int(arg)
        return None

    async def _process_referral_reward_if_eligible(self, token: str, new_uname_key: str, from_user: dict):
        """
        Grants referral bonus to the inviter ONLY ONCE, and ONLY when:
        1. Referral system is enabled & referral_bonus > 0
        2. The invited user is a brand-new user who hasn't been rewarded before
        3. Inviter != Invited user
        4. Invited user has now verified Force-Join channel membership!
        """
        cfg = self.load_config()
        if not cfg.get("referral_enabled", True):
            return
        ref_bonus = cfg.get("referral_bonus", 1)
        if ref_bonus <= 0:
            return

        users = self.cb["load_users"]()
        new_u = users.get(new_uname_key)
        if not new_u or new_u.get("referral_rewarded"):
            return

        inviter_tid = new_u.get("pending_referrer_tid")
        my_tid = int(from_user.get("id") or 0)
        if not inviter_tid or int(inviter_tid) == my_tid:
            new_u["referral_rewarded"] = True
            self.cb["save_users"](users)
            return

        # Find inviter account
        inviter_key = None
        for k, v in users.items():
            if int(v.get("tg_id") or 0) == int(inviter_tid):
                inviter_key = k
                break

        if not inviter_key or inviter_key == new_uname_key:
            new_u["referral_rewarded"] = True
            self.cb["save_users"](users)
            return

        inv_u = users[inviter_key]
        cur_cr = float(inv_u.get("credits", 0)) + float(ref_bonus)
        inv_u["credits"] = int(cur_cr) if cur_cr == int(cur_cr) else round(cur_cr, 2)
        inv_u["referral_count"] = int(inv_u.get("referral_count", 0)) + 1
        cur_earned = float(inv_u.get("referral_earned", 0)) + float(ref_bonus)
        inv_u["referral_earned"] = int(cur_earned) if cur_earned == int(cur_earned) else round(cur_earned, 2)

        new_u["referred_by"] = int(inviter_tid)
        new_u["referral_rewarded"] = True
        new_u.pop("pending_referrer_tid", None)
        self.cb["save_users"](users)

        friend_name = self._esc(from_user.get("first_name") or "A friend")
        self._log(f"[REFERRAL] {inviter_key} earned +{ref_bonus} credit(s) for inviting {new_uname_key}!", "info")

        # Notify the inviter in Telegram!
        await self.send_msg(
            token,
            int(inviter_tid),
            f"🎉 <b>NEW REFERRAL REWARD!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"👤 <b>{friend_name}</b> joined via your invite link!\n"
            f"🎁 <b>Reward Added:</b> <b>+{ref_bonus} Credit(s)</b>\n"
            f"💰 <b>New Balance:</b> <b>{inv_u['credits']} Credits</b>\n"
            f"👥 <b>Total Referrals:</b> <b>{inv_u['referral_count']}</b>",
        )

    # ==================== ACCESS GATE ====================
    def _is_vip_or_exempt(self, tg_id: int) -> bool:
        cfg = self.load_config()
        return int(tg_id) in cfg.get("admin_ids", [])

    async def _enforce_access_gate(
        self,
        token: str,
        chat_id: int,
        from_user: dict,
        pending_ref_tid: Optional[int] = None,
        is_verify_click: bool = False,
        cb_id: str = "",
    ) -> Tuple[bool, Optional[str], Optional[dict], bool, int]:
        tg_id = int(from_user.get("id") or 0)
        uname_key, u = self._get_or_create_base_user(from_user, pending_ref_tid=pending_ref_tid)
        cfg = self.load_config()
        bonus_amt = int(cfg.get("start_bonus", 4))

        # Exempt UID or VIP Bypass -> full access immediately
        if self._is_vip_or_exempt(tg_id) or u.get("vip_bypass"):
            just_claimed = self._grant_bonus_if_unclaimed(uname_key, bonus_amt)
            await self._process_referral_reward_if_eligible(token, uname_key, from_user)
            users = self.cb["load_users"]()
            return True, uname_key, users[uname_key], just_claimed, bonus_amt

        # Hard Ban check
        if u.get("banned"):
            reason = u.get("ban_reason") or "Account suspended"
            if cb_id:
                await self.answer_cb(token, cb_id, f"⛔ {reason}", alert=True)
            else:
                await self.send_msg(
                    token,
                    chat_id,
                    f"⛔ <b>ACCESS SUSPENDED</b>\n━━━━━━━━━━━━━━━━━━━━━━\nReason: <b>{self._esc(reason)}</b>\n🆔 UID: <code>{tg_id}</code>",
                )
            return False, uname_key, u, False, bonus_amt

        # Force-Join live check
        f_chans = cfg.get("force_channels", [])
        if f_chans:
            all_ok, missing = await self._check_channel_membership(token, tg_id)
            if not all_ok:
                if u.get("channel_verified") and not u.get("access_revoked"):
                    await self._handle_user_left_channel(token, tg_id, missing[0])
                    users = self.cb["load_users"]()
                    u = users.get(uname_key, u)
                    if cb_id:
                        await self.answer_cb(token, cb_id, "🚫 You left our channel! Access revoked.", alert=True)
                    return False, uname_key, u, False, bonus_amt

                if u.get("access_revoked"):
                    msg_txt = (
                        "🔒 <b>BOT ACCESS LOCKED</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━━━\n"
                        "Your bot access was revoked because you left our official channel.\n"
                        f"🆔 <b>Your UID:</b> <code>{tg_id}</code>\n\n"
                        "1️⃣ Re-join all required channel(s) below.\n"
                        "2️⃣ Contact Support with your UID to unlock access!"
                    )
                else:
                    msg_txt = (
                        "📢 <b>CHANNEL JOIN REQUIRED</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"Welcome to <b>r4advai GLORY BOT</b>! 🔥\n\n"
                        f"Join our official channel(s) below to unlock the bot and get <b>+{bonus_amt} Free Bonus Credits</b>!\n\n"
                        "⚠️ <i>Note: Leaving the channel later will automatically lock your bot access.</i>"
                    )
                if cb_id:
                    await self.answer_cb(token, cb_id, "❌ Please join all required channels first!", alert=True)
                if not is_verify_click or not cb_id:
                    await self.send_msg(token, chat_id, msg_txt, reply_markup=self._force_join_kb(missing))
                return False, uname_key, u, False, bonus_amt

        # User is currently inside all required channels — check if locked from earlier leave
        if u.get("access_revoked"):
            if cfg.get("lock_on_leave", True):
                if cb_id:
                    await self.answer_cb(token, cb_id, "🔒 Access locked! Contact Support with your UID to unlock.", alert=True)
                await self.send_msg(
                    token,
                    chat_id,
                    "🔒 <b>ACCESS LOCKED — CONTACT SUPPORT</b>\n"
                    "━━━━━━━━━━━━━━━━━━━━━━\n"
                    "Because you previously left our channel, your bot access was locked.\n"
                    f"🆔 <b>Your UID:</b> <code>{tg_id}</code>\n\n"
                    "Send your UID to Support so your access can be restored!",
                    reply_markup=self._force_join_kb([]),
                )
                return False, uname_key, u, False, bonus_amt
            else:
                users = self.cb["load_users"]()
                users[uname_key]["access_revoked"] = False
                self.cb["save_users"](users)

        users = self.cb["load_users"]()
        if not users[uname_key].get("channel_verified"):
            users[uname_key]["channel_verified"] = True
            self.cb["save_users"](users)

        just_claimed = self._grant_bonus_if_unclaimed(uname_key, bonus_amt)
        await self._process_referral_reward_if_eligible(token, uname_key, from_user)
        users = self.cb["load_users"]()
        return True, uname_key, users[uname_key], just_claimed, bonus_amt

    # ==================== USER STORAGE HELPERS ====================
    def _get_or_create_base_user(self, from_user: dict, pending_ref_tid: Optional[int] = None) -> Tuple[str, dict]:
        tg_id = int(from_user.get("id", 0))
        tg_uname = str(from_user.get("username") or "").strip()
        first_name = str(from_user.get("first_name") or "Player").strip()
        users = self.cb["load_users"]()

        uname_key = None
        for k, v in users.items():
            if int(v.get("tg_id") or 0) == tg_id:
                uname_key = k
                break

        if not uname_key:
            uname_key = f"tg_{tg_id}"
            raw_pw = "r4-" + secrets.token_hex(3)
            rec: Dict[str, Any] = {
                "password": self.cb["hash_password"](raw_pw),
                "is_admin": False,
                "credits": 0,
                "bonus_claimed": False,
                "channel_verified": False,
                "access_revoked": False,
                "banned": False,
                "vip_bypass": False,
                "referral_count": 0,
                "referral_earned": 0,
                "referral_rewarded": False,
                "tg_id": tg_id,
                "tg_username": tg_uname,
                "tg_name": first_name,
                "guilds": [],
                "created": time.time(),
            }
            if pending_ref_tid and int(pending_ref_tid) != tg_id:
                rec["pending_referrer_tid"] = int(pending_ref_tid)
            users[uname_key] = rec
            self.cb["save_users"](users)
        else:
            u = users[uname_key]
            changed = False
            if u.get("tg_username") != tg_uname:
                u["tg_username"] = tg_uname
                changed = True
            if u.get("tg_name") != first_name:
                u["tg_name"] = first_name
                changed = True
            # If user was pre-created before ever claiming bonus, allow storing referrer once
            if pending_ref_tid and int(pending_ref_tid) != tg_id and not u.get("bonus_claimed") and not u.get("pending_referrer_tid") and not u.get("referred_by"):
                u["pending_referrer_tid"] = int(pending_ref_tid)
                changed = True
            if changed:
                self.cb["save_users"](users)

        return uname_key, users[uname_key]

    def _grant_bonus_if_unclaimed(self, uname_key: str, bonus_amt: int) -> bool:
        users = self.cb["load_users"]()
        u = users.get(uname_key)
        if not u or u.get("bonus_claimed"):
            return False
        cur = float(u.get("credits", 0)) + float(bonus_amt)
        u["credits"] = int(cur) if cur == int(cur) else round(cur, 2)
        u["bonus_claimed"] = True
        self.cb["save_users"](users)
        self._log(f"[TELEGRAM] User {uname_key} unlocked +{bonus_amt} free start bonus credits!", "info")
        return True

    def _ensure_tg_user(self, from_user: dict) -> Tuple[str, dict, bool, int]:
        uname_key, _ = self._get_or_create_base_user(from_user)
        bonus_amt = int(self.load_config().get("start_bonus", 4))
        claimed = self._grant_bonus_if_unclaimed(uname_key, bonus_amt)
        users = self.cb["load_users"]()
        return uname_key, users[uname_key], claimed, bonus_amt

    @staticmethod
    def _esc(s: Any) -> str:
        return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    # ==================== POLISHED USER UI & KEYBOARDS ====================
    def _main_menu_kb(self, tg_id: int) -> dict:
        cfg = self.load_config()
        rows = [
            [
                {"text": "🚀 Launch Guild", "callback_data": "menu:launch"},
                {"text": "🛡️ My Squads", "callback_data": "menu:squads"},
            ],
            [
                {"text": "🎟️ Redeem Code", "callback_data": "menu:redeem"},
                {"text": "💎 My Profile", "callback_data": "menu:wallet"},
            ],
        ]
        if cfg.get("referral_enabled", True):
            ref_b = cfg.get("referral_bonus", 1)
            rows.append([{"text": f"🎁 Refer & Earn (+{ref_b} Cr / Invite)", "callback_data": "menu:refer"}])
        rows.append([
            {"text": "📜 History", "callback_data": "menu:history"},
            {"text": "📊 Live Engine", "callback_data": "menu:status"},
        ])
        sup = cfg.get("support_username", "")
        if sup:
            rows.append([{"text": "💬 Buy Credits / Support", "url": f"https://t.me/{sup}"}])
        return {"inline_keyboard": rows}

    def _home_text(self, from_user: dict, uname_key: str, u: dict, just_claimed: bool, bonus_amt: int) -> str:
        cfg = self.load_config()
        cost = int(cfg.get("cost_per_bot", 1))
        tg_id = int(from_user.get("id", 0))
        first = self._esc(from_user.get("first_name") or "Player")
        credits = u.get("credits", 0)
        guilds_cnt = len(u.get("guilds", []))
        refs_cnt = int(u.get("referral_count", 0))
        badge = "💎 VIP" if (u.get("vip_bypass") or self._is_vip_or_exempt(tg_id)) else "⚡ ACTIVE"

        bonus_banner = ""
        if just_claimed and bonus_amt > 0:
            bonus_banner = (
                f"🎉 <b>WELCOME GIFT UNLOCKED!</b>\n"
                f"✨ <b>+{bonus_amt} Free Credits</b> added to your account (1 Full Squad Ready)!\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
            )

        ref_line = ""
        if cfg.get("referral_enabled", True):
            ref_line = f"\n👥 <b>Referrals:</b> <b>{refs_cnt}</b> (<code>+{cfg.get('referral_bonus', 1)} Cr</code> per invite)"

        return (
            f"👑 <b>r4advai BR RANK GLORY</b>\n"
            f"<i>Automated OB55 Guild Glory System</i>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{bonus_banner}"
            f"👤 <b>Player:</b> {first} [{badge}]\n"
            f"🆔 <b>UID:</b> <code>{tg_id}</code>\n"
            f"💰 <b>Balance:</b> <b>{credits} Credits</b>\n"
            f"🤖 <b>Rate:</b> <code>{cost} Cr = 1 Bot</code> · <code>{cost * 4} Cr = Full Squad</code>\n"
            f"🛡️ <b>Squads Launched:</b> <b>{guilds_cnt}</b>{ref_line}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"👇 <b>Choose an option from the menu below:</b>"
        )

    def _launch_kb(self, tg_id: int) -> dict:
        draft = self.launch_drafts.setdefault(tg_id, {"region": "BD", "count": 4})
        reg = draft["region"]
        cnt = draft["count"]
        cfg = self.load_config()
        cost_per = int(cfg.get("cost_per_bot", 1))

        regions = ["BD", "IND", "ID", "PK", "ME", "VN", "TH", "BR", "NA"]
        reg_rows = []
        row = []
        for r in regions:
            lbl = f"🟢 {r}" if r == reg else r
            row.append({"text": lbl, "callback_data": f"lreg:{r}"})
            if len(row) == 3:
                reg_rows.append(row)
                row = []
        if row:
            reg_rows.append(row)

        cnt_row = []
        for c in (1, 2, 3, 4):
            lbl = f"🟢 {c}B" if c == cnt else f"{c}B"
            if c == 4:
                lbl = "🟢 4B (Squad)" if c == cnt else "4B (Squad)"
            cnt_row.append({"text": lbl, "callback_data": f"lcnt:{c}"})

        total_cost = cnt * cost_per
        kb = reg_rows + [
            cnt_row,
            [{"text": f"🚀 Enter Clan ID & Launch ({total_cost} Cr)", "callback_data": "lgo:ask_clan"}],
            [{"text": "⬅️ Back to Menu", "callback_data": "menu:home"}],
        ]
        return {"inline_keyboard": kb}

    def _launch_text(self, tg_id: int, credits: Any) -> str:
        draft = self.launch_drafts.setdefault(tg_id, {"region": "BD", "count": 4})
        cfg = self.load_config()
        cost_per = int(cfg.get("cost_per_bot", 1))
        total_cost = draft["count"] * cost_per
        enough = "✅ Ready to Launch" if float(credits) >= total_cost else f"❌ Need {round(total_cost - float(credits), 2)} more Cr"
        return (
            f"🚀 <b>LAUNCH BR RANK GLORY SQUAD</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🌍 <b>Server Region:</b> <code>{draft['region']}</code>\n"
            f"🤖 <b>Squad Size:</b> <code>{draft['count']} Bot(s)</code> {'(Full Squad)' if draft['count'] == 4 else ''}\n"
            f"💎 <b>Required Cost:</b> <b>{total_cost} Credit(s)</b>\n"
            f"💰 <b>Your Balance:</b> <b>{credits} Credit(s)</b> ({enough})\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"1️⃣ Select your <b>Region</b> and <b>Squad Size</b>.\n"
            f"2️⃣ Tap <b>Enter Clan ID & Launch</b> below!"
        )

    # ==================== MESSAGE HANDLER ====================
    async def _on_message(self, token: str, msg: dict):
        chat = msg.get("chat") or {}
        if chat.get("type") != "private":
            return
        chat_id = int(chat.get("id", 0))
        from_user = msg.get("from") or {}
        tg_id = int(from_user.get("id", 0))
        text = str(msg.get("text") or "").strip()
        if not tg_id or not text:
            return

        if text.lower().split("@")[0] == "/id":
            await self.send_msg(token, chat_id, f"🆔 <b>Your UID:</b> <code>{tg_id}</code>")
            return

        pending_ref = self._parse_referral_payload(text)
        allowed, uname_key, u, just_claimed, bonus_amt = await self._enforce_access_gate(
            token, chat_id, from_user, pending_ref_tid=pending_ref
        )
        if not allowed or not uname_key or u is None:
            return

        if text.lower() in ("/cancel", "cancel", "❌ cancel"):
            self.user_states.pop(tg_id, None)
            await self.send_msg(token, chat_id, "✅ Cancelled.", reply_markup=self._main_menu_kb(tg_id))
            return

        if text.startswith("/"):
            self.user_states.pop(tg_id, None)
            parts = text.split(maxsplit=2)
            cmd = parts[0].lower().split("@")[0]

            if cmd == "/start":
                await self.send_msg(
                    token,
                    chat_id,
                    self._home_text(from_user, uname_key, u, just_claimed, bonus_amt),
                    reply_markup=self._main_menu_kb(tg_id),
                )
                return

            if cmd in ("/refer", "/invite"):
                await self._send_refer_page(token, chat_id, tg_id, u)
                return

            if cmd in ("/wallet", "/profile", "/balance"):
                await self._send_wallet(token, chat_id, tg_id, u)
                return

            if cmd == "/launch":
                if len(parts) >= 2 and parts[1].isdigit():
                    rest = text.split()[1:]
                    clan_id = rest[0]
                    reg = rest[1].upper() if len(rest) >= 2 else "BD"
                    cnt = int(rest[2]) if (len(rest) >= 3 and rest[2].isdigit()) else 4
                    cnt = max(1, min(4, cnt))
                    await self._execute_launch(token, chat_id, tg_id, uname_key, clan_id, reg, cnt)
                    return
                await self.send_msg(
                    token, chat_id, self._launch_text(tg_id, u.get("credits", 0)), reply_markup=self._launch_kb(tg_id)
                )
                return

            if cmd == "/redeem":
                if len(parts) >= 2:
                    await self._execute_redeem(token, chat_id, tg_id, uname_key, parts[1].strip())
                    return
                self.user_states[tg_id] = {"action": "await_redeem"}
                await self.send_msg(
                    token,
                    chat_id,
                    "🎟️ <b>REDEEM COUPON CODE</b>\n━━━━━━━━━━━━━━━━━━━━━━\nSend your redeem code now (e.g. <code>r4advai-XXXX</code>):\n\n<i>Send /cancel to go back.</i>",
                )
                return

            if cmd == "/squads":
                await self._send_squads_list(token, chat_id, tg_id, uname_key)
                return

        # Conversational states
        state = self.user_states.get(tg_id)
        if state:
            act = state.get("action")
            if act == "await_redeem":
                self.user_states.pop(tg_id, None)
                await self._execute_redeem(token, chat_id, tg_id, uname_key, text)
                return

            if act == "await_clan_id":
                clan_id = text.strip()
                if not clan_id.isdigit() or len(clan_id) < 5:
                    await self.send_msg(
                        token,
                        chat_id,
                        "⚠️ <b>Invalid Clan ID!</b>\nPlease send a valid numeric Free Fire Guild/Clan ID (e.g. <code>3101807266</code>), or send /cancel:",
                    )
                    return
                self.user_states.pop(tg_id, None)
                draft = self.launch_drafts.get(tg_id, {"region": "BD", "count": 4})
                await self._execute_launch(token, chat_id, tg_id, uname_key, clan_id, draft["region"], draft["count"])
                return

        await self.send_msg(
            token,
            chat_id,
            self._home_text(from_user, uname_key, u, just_claimed, bonus_amt),
            reply_markup=self._main_menu_kb(tg_id),
        )

    # ==================== CALLBACK HANDLER ====================
    async def _on_callback(self, token: str, cq: dict):
        cb_id = str(cq.get("id", ""))
        from_user = cq.get("from") or {}
        tg_id = int(from_user.get("id", 0))
        msg = cq.get("message") or {}
        chat_id = int((msg.get("chat") or {}).get("id", 0))
        msg_id = int(msg.get("message_id", 0))
        data = str(cq.get("data") or "")
        if not tg_id or not chat_id:
            return

        is_verify = (data == "fjoin:verify")
        allowed, uname_key, u, just_claimed, bonus_amt = await self._enforce_access_gate(
            token, chat_id, from_user, is_verify_click=is_verify, cb_id=cb_id
        )
        if not allowed or not uname_key or u is None:
            return

        if is_verify:
            await self.answer_cb(token, cb_id, "✅ Verified! Welcome to r4advai GLORY!")
            await self.edit_msg(
                token,
                chat_id,
                msg_id,
                self._home_text(from_user, uname_key, u, just_claimed, bonus_amt),
                reply_markup=self._main_menu_kb(tg_id),
            )
            return

        if data == "menu:home":
            self.user_states.pop(tg_id, None)
            await self.answer_cb(token, cb_id)
            await self.edit_msg(
                token,
                chat_id,
                msg_id,
                self._home_text(from_user, uname_key, u, False, bonus_amt),
                reply_markup=self._main_menu_kb(tg_id),
            )
            return

        if data == "menu:launch":
            self.user_states.pop(tg_id, None)
            await self.answer_cb(token, cb_id)
            await self.edit_msg(
                token, chat_id, msg_id, self._launch_text(tg_id, u.get("credits", 0)), reply_markup=self._launch_kb(tg_id)
            )
            return

        if data.startswith("lreg:"):
            reg = data.split(":", 1)[1].upper()
            self.launch_drafts.setdefault(tg_id, {"region": "BD", "count": 4})["region"] = reg
            await self.answer_cb(token, cb_id, f"Region: {reg}")
            await self.edit_msg(
                token, chat_id, msg_id, self._launch_text(tg_id, u.get("credits", 0)), reply_markup=self._launch_kb(tg_id)
            )
            return

        if data.startswith("lcnt:"):
            cnt = max(1, min(4, int(data.split(":", 1)[1])))
            self.launch_drafts.setdefault(tg_id, {"region": "BD", "count": 4})["count"] = cnt
            await self.answer_cb(token, cb_id, f"Squad Size: {cnt}")
            await self.edit_msg(
                token, chat_id, msg_id, self._launch_text(tg_id, u.get("credits", 0)), reply_markup=self._launch_kb(tg_id)
            )
            return

        if data == "lgo:ask_clan":
            draft = self.launch_drafts.setdefault(tg_id, {"region": "BD", "count": 4})
            cfg = self.load_config()
            need = draft["count"] * int(cfg.get("cost_per_bot", 1))
            have = float(u.get("credits", 0))
            if have < need:
                await self.answer_cb(token, cb_id, f"Insufficient Credits! Need {need}, Have {u.get('credits', 0)}.", alert=True)
                return
            self.user_states[tg_id] = {"action": "await_clan_id"}
            await self.answer_cb(token, cb_id)
            await self.send_msg(
                token,
                chat_id,
                f"🛡️ <b>SEND YOUR GUILD / CLAN ID</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🌍 Region: <code>{draft['region']}</code> · 🤖 Bots: <code>{draft['count']}</code> · 💎 Cost: <b>{need} Cr</b>\n\n"
                f"👉 Reply with your numeric Free Fire <b>Clan ID</b> (e.g. <code>3101807266</code>):\n"
                f"<i>Send /cancel to abort.</i>",
            )
            return

        if data == "menu:redeem":
            self.user_states[tg_id] = {"action": "await_redeem"}
            await self.answer_cb(token, cb_id)
            await self.send_msg(
                token,
                chat_id,
                "🎟️ <b>REDEEM COUPON CODE</b>\n━━━━━━━━━━━━━━━━━━━━━━\nReply with your coupon code now (e.g. <code>r4advai-XXXX</code>):\n\n<i>Send /cancel to go back.</i>",
            )
            return

        if data == "menu:refer":
            await self.answer_cb(token, cb_id)
            await self._send_refer_page(token, chat_id, tg_id, u, edit_mid=msg_id)
            return

        if data == "menu:wallet":
            await self.answer_cb(token, cb_id)
            await self._send_wallet(token, chat_id, tg_id, u, edit_mid=msg_id)
            return

        if data == "menu:history":
            await self.answer_cb(token, cb_id)
            guilds = list(u.get("guilds", []))[-12:]
            guilds.reverse()
            if not guilds:
                txt = "📜 <b>LAUNCH HISTORY</b>\n━━━━━━━━━━━━━━━━━━━━━━\nYou haven't launched any squads yet."
            else:
                lines = ["📜 <b>MY LAUNCH HISTORY</b>\n━━━━━━━━━━━━━━━━━━━━━━"]
                for g in guilds:
                    cid = self._esc(g.get("clan_id") or g.get("guild_id"))
                    reg = self._esc(g.get("region", "BD"))
                    cnt = int(g.get("count", 4))
                    ts = time.strftime("%d %b %H:%M", time.localtime(g.get("at", time.time())))
                    lines.append(f"• Clan <code>{cid}</code> ({reg}) — <b>{cnt} Bot(s)</b> · <i>{ts}</i>")
                txt = "\n".join(lines)
            await self.edit_msg(
                token,
                chat_id,
                msg_id,
                txt,
                reply_markup={"inline_keyboard": [[{"text": "⬅️ Back to Menu", "callback_data": "menu:home"}]]},
            )
            return

        if data == "menu:status":
            await self.answer_cb(token, cb_id, "Updated!")
            st = self.cb["get_admin_stats"]()
            txt = (
                f"📊 <b>r4advai LIVE ENGINE STATUS</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🟢 <b>Bots Online:</b> <b>{st['online_bots']}</b> / {st['total_bots']}\n"
                f"🎮 <b>Live BR Matches:</b> <b>{st['active_matches']}</b>\n"
                f"🏆 <b>Completed Matches:</b> <b>{st['total_matches']:,}</b>\n"
                f"🔥 <b>Tracked Weekly Glory:</b> <b>{st['total_glory']:,}</b>\n"
                f"⚡ <b>Version:</b> OB55 Ranked Squad Engine"
            )
            await self.edit_msg(
                token,
                chat_id,
                msg_id,
                txt,
                reply_markup={
                    "inline_keyboard": [
                        [{"text": "🔄 Refresh Live Status", "callback_data": "menu:status"}],
                        [{"text": "⬅️ Back to Menu", "callback_data": "menu:home"}],
                    ]
                },
            )
            return

        if data == "menu:squads":
            await self.answer_cb(token, cb_id)
            await self._send_squads_list(token, chat_id, tg_id, uname_key, edit_mid=msg_id)
            return

        if data.startswith("sq:view:"):
            gid = data.split(":", 2)[2]
            await self.answer_cb(token, cb_id)
            await self._send_squad_detail(token, chat_id, tg_id, uname_key, gid, edit_mid=msg_id)
            return

        if data.startswith("sq:act:"):
            _, _, action, gid = data.split(":", 3)
            ok_act, msg_act = await self.cb["squad_action"](uname_key, False, gid, action)
            await self.answer_cb(token, cb_id, msg_act, alert=not ok_act)
            if action == "delete" and ok_act:
                await self._send_squads_list(token, chat_id, tg_id, uname_key, edit_mid=msg_id)
            else:
                await self._send_squad_detail(token, chat_id, tg_id, uname_key, gid, edit_mid=msg_id)
            return

        if data.startswith("sq:export:"):
            gid = data.split(":", 2)[2]
            ok_ex, fname, content = self.cb["export_squad"](uname_key, False, gid)
            if not ok_ex:
                await self.answer_cb(token, cb_id, content, alert=True)
                return
            await self.answer_cb(token, cb_id, "Sending bot credentials...")
            await self.send_doc_bytes(token, chat_id, fname, content, caption=f"📄 <b>r4advai Squad Bots</b> (<code>#{self._esc(gid)}</code>)")
            return

    # ==================== USER FEATURE PAGES (ZERO WEB LINKS) ====================
    async def _send_refer_page(self, token: str, chat_id: int, tg_id: int, u: dict, edit_mid: Optional[int] = None):
        cfg = self.load_config()
        if not cfg.get("referral_enabled", True):
            txt = "🎁 <b>REFERRAL PROGRAM</b>\n━━━━━━━━━━━━━━━━━━━━━━\nThe referral program is currently paused. Check back soon!"
            kb = {"inline_keyboard": [[{"text": "⬅️ Back to Menu", "callback_data": "menu:home"}]]}
            if edit_mid:
                await self.edit_msg(token, chat_id, edit_mid, txt, reply_markup=kb)
            else:
                await self.send_msg(token, chat_id, txt, reply_markup=kb)
            return

        bot_uname = (self.bot_info or {}).get("username") or ""
        ref_link = f"https://t.me/{bot_uname}?start=ref_{tg_id}" if bot_uname else f"ref_{tg_id}"
        ref_bonus = cfg.get("referral_bonus", 1)
        ref_cnt = int(u.get("referral_count", 0))
        ref_earned = u.get("referral_earned", 0)

        share_text = f"🔥 Join r4advai Free Fire Guild Glory Bot & claim +{cfg.get('start_bonus', 4)} Free Squad Credits!"
        share_url = f"https://t.me/share/url?url={quote(ref_link)}&text={quote(share_text)}"

        txt = (
            f"🎁 <b>INVITE FRIENDS & EARN CREDITS</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"💎 <b>Reward Per Invite:</b> <b>+{ref_bonus} Credit(s)</b>\n"
            f"👥 <b>Total Invited:</b> <b>{ref_cnt} Friend(s)</b>\n"
            f"💰 <b>Total Earned:</b> <b>{ref_earned} Credit(s)</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🔗 <b>Your Personal Telegram Invite Link:</b>\n"
            f"<code>{self._esc(ref_link)}</code>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📌 <i>Share your link! As soon as a new friend starts the bot and joins our channel, <b>+{ref_bonus} Credit(s)</b> are added to your balance automatically!</i>"
        )
        rows = []
        if bot_uname:
            rows.append([{"text": "📤 Share Invite Link on Telegram", "url": share_url}])
        rows.append([{"text": "⬅️ Back to Menu", "callback_data": "menu:home"}])
        kb = {"inline_keyboard": rows}
        if edit_mid:
            await self.edit_msg(token, chat_id, edit_mid, txt, reply_markup=kb)
        else:
            await self.send_msg(token, chat_id, txt, reply_markup=kb)

    async def _send_wallet(self, token: str, chat_id: int, tg_id: int, u: dict, edit_mid: Optional[int] = None):
        cfg = self.load_config()
        cost = int(cfg.get("cost_per_bot", 1))
        refs = int(u.get("referral_count", 0))
        ref_earned = u.get("referral_earned", 0)
        guilds_cnt = len(u.get("guilds", []))
        txt = (
            f"💎 <b>MY WALLET & PROFILE</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 <b>Telegram UID:</b> <code>{tg_id}</code>\n"
            f"💰 <b>Available Credits:</b> <b>{u.get('credits', 0)} Credits</b>\n"
            f"🤖 <b>Squad Pricing:</b> <code>{cost} Cr = 1 Bot</code> | <code>{cost * 4} Cr = Full Squad</code>\n"
            f"🛡️ <b>Total Squads Launched:</b> <b>{guilds_cnt}</b>\n"
            f"👥 <b>Referrals:</b> <b>{refs}</b> (Earned: <b>{ref_earned} Cr</b>)\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"💡 <i>Need more credits? Redeem a code or invite friends!</i>"
        )
        rows = [
            [
                {"text": "🎟️ Redeem Code", "callback_data": "menu:redeem"},
                {"text": "🎁 Refer & Earn", "callback_data": "menu:refer"},
            ]
        ]
        sup = cfg.get("support_username", "")
        if sup:
            rows.append([{"text": "💬 Buy Credits", "url": f"https://t.me/{sup}"}])
        rows.append([{"text": "⬅️ Back to Menu", "callback_data": "menu:home"}])
        kb = {"inline_keyboard": rows}
        if edit_mid:
            await self.edit_msg(token, chat_id, edit_mid, txt, reply_markup=kb)
        else:
            await self.send_msg(token, chat_id, txt, reply_markup=kb)

    async def _execute_redeem(self, token: str, chat_id: int, tg_id: int, uname_key: str, raw_code: str):
        ok, msg_txt = self.cb["redeem_code"](uname_key, raw_code)
        await self.send_msg(
            token,
            chat_id,
            ("✅ " if ok else "❌ ") + msg_txt,
            reply_markup=self._main_menu_kb(tg_id),
        )

    async def _execute_launch(self, token: str, chat_id: int, tg_id: int, uname_key: str, clan_id: str, region: str, count: int):
        cfg = self.load_config()
        cost_per = int(cfg.get("cost_per_bot", 1))
        total_cost = count * cost_per

        ok, err_or_left = self.cb["start_guild_for_user"](uname_key, clan_id, region, count, total_cost)
        if not ok:
            await self.send_msg(token, chat_id, f"❌ <b>Launch Failed:</b> {self._esc(err_or_left)}", reply_markup=self._main_menu_kb(tg_id))
            return

        status_msg = await self.send_msg(
            token,
            chat_id,
            f"⚡ <b>PREPARING r4advai SQUAD...</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🛡️ <b>Clan ID:</b> <code>{self._esc(clan_id)}</code>\n"
            f"🌍 <b>Region:</b> <code>{region}</code> · 🤖 <b>Bots:</b> <code>{count}</code>\n"
            f"💎 <b>Used:</b> {total_cost} Cr (Balance: <b>{err_or_left} Cr</b>)\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"⏳ <i>Creating guest accounts & joining OB55 BR lobby...</i>",
        )

        async def _run_and_notify():
            accs = await self.cb["create_squad_async"](region, clan_id, count, uname_key)
            if accs:
                bot_lines = "\n".join(
                    f"  🟢 <code>{self._esc(a.get('name') or a.get('nickname'))}</code> — UID: <code>{a.get('account_id') or a.get('uid')}</code>"
                    for a in accs
                )
                done_txt = (
                    f"✅ <b>SQUAD ACTIVE & FARMING GLORY!</b>\n"
                    f"━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"🛡️ <b>Clan ID:</b> <code>{self._esc(clan_id)}</code> ({region})\n"
                    f"🤖 <b>Bots Deployed ({len(accs)}/{count}):</b>\n{bot_lines}\n"
                    f"━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"🔥 Your squad is automatically joining your guild & playing BR Ranked!"
                )
            else:
                self.cb["add_credits_flexible"](uname_key, total_cost)
                done_txt = (
                    f"⚠️ <b>Squad Generation Busy!</b>\n"
                    f"Your <b>{total_cost} Credit(s)</b> have been automatically refunded to your balance. Please try again in a few seconds."
                )
            kb = {
                "inline_keyboard": [
                    [{"text": "🛡️ Manage My Squads", "callback_data": "menu:squads"}],
                    [{"text": "🏠 Main Menu", "callback_data": "menu:home"}],
                ]
            }
            if status_msg and status_msg.get("message_id"):
                await self.edit_msg(token, chat_id, int(status_msg["message_id"]), done_txt, reply_markup=kb)
            else:
                await self.send_msg(token, chat_id, done_txt, reply_markup=kb)

        asyncio.create_task(_run_and_notify())

    async def _send_squads_list(self, token: str, chat_id: int, tg_id: int, uname_key: str, edit_mid: Optional[int] = None):
        squads = self.cb["get_user_squads"](uname_key, False)
        title = "🛡️ <b>MY ACTIVE SQUADS</b>"
        if not squads:
            txt = f"{title}\n━━━━━━━━━━━━━━━━━━━━━━\nYou have no active squads right now.\nTap <b>🚀 Launch Guild</b> to deploy bots!"
            kb = {
                "inline_keyboard": [
                    [{"text": "🚀 Launch New Guild", "callback_data": "menu:launch"}],
                    [{"text": "⬅️ Back to Menu", "callback_data": "menu:home"}],
                ]
            }
        else:
            lines = [f"{title} ({len(squads)})\n━━━━━━━━━━━━━━━━━━━━━━"]
            btn_rows = []
            for s in squads[:15]:
                gid = str(s["group_id"])
                cid = str(s["clan_id"])
                cname = self._esc(s.get("clan_name") or f"Guild {cid}")
                reg = s.get("region", "BD")
                alive = s.get("alive_bots", 0)
                total_b = s.get("total_bots", 0)
                played = s.get("matches_played", 0)
                w_glory = s.get("weekly_glory", 0)
                lines.append(
                    f"🏰 <b>{cname}</b> (<code>{cid}</code> · {reg})\n"
                    f"   🤖 Bots: <b>{alive}/{total_b}</b> · 🎮 Matches: <b>{played}</b> · 🔥 Glory: <b>{w_glory:,}</b>"
                )
                btn_rows.append([{"text": f"⚙️ Control {cname[:18]} (#{gid})", "callback_data": f"sq:view:{gid}"}])
            btn_rows.append([
                {"text": "🔄 Refresh", "callback_data": "menu:squads"},
                {"text": "⬅️ Back to Menu", "callback_data": "menu:home"},
            ])
            txt = "\n".join(lines)
            kb = {"inline_keyboard": btn_rows}

        if edit_mid:
            await self.edit_msg(token, chat_id, edit_mid, txt, reply_markup=kb)
        else:
            await self.send_msg(token, chat_id, txt, reply_markup=kb)

    async def _send_squad_detail(self, token: str, chat_id: int, tg_id: int, uname_key: str, gid: str, edit_mid: Optional[int] = None):
        s = self.cb["get_single_squad"](uname_key, False, gid)
        if not s:
            txt = "⚠️ Squad not found or already deleted."
            kb = {"inline_keyboard": [[{"text": "⬅️ Back to My Squads", "callback_data": "menu:squads"}]]}
            if edit_mid:
                await self.edit_msg(token, chat_id, edit_mid, txt, reply_markup=kb)
            else:
                await self.send_msg(token, chat_id, txt, reply_markup=kb)
            return

        bot_lines = []
        for b in s.get("bots", []):
            ic = "⏸️" if b["paused"] else ("🟢" if any(x in b["status"] for x in ("MATCH", "ONLINE", "TEAM")) else "🟡")
            bot_lines.append(
                f"{ic} <code>{self._esc(b['nickname'])}</code> · UID: <code>{b['uid']}</code> · <b>{self._esc(b['status'])}</b>"
            )
        bots_txt = "\n".join(bot_lines) or "No bots"

        txt = (
            f"⚙️ <b>SQUAD CONTROL — #{self._esc(gid)}</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🏰 <b>Guild:</b> {self._esc(s['clan_name'])} (<code>{s['clan_id']}</code>)\n"
            f"🌍 <b>Region:</b> {s['region']} · 🏆 <b>Matches:</b> {s['matches_played']}\n"
            f"🔥 <b>Weekly Glory:</b> {s['weekly_glory']:,} (<b>+{s['weekly_gained']:,}</b> gained)\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🤖 <b>Live Bots:</b>\n{bots_txt}"
        )
        kb = {
            "inline_keyboard": [
                [
                    {"text": "⏯️ Pause / Resume", "callback_data": f"sq:act:toggle_pause:{gid}"},
                    {"text": "🔄 Restart Squad", "callback_data": f"sq:act:restart:{gid}"},
                ],
                [
                    {"text": "📄 Download Bots TXT", "callback_data": f"sq:export:{gid}"},
                    {"text": "🗑️ Delete Squad", "callback_data": f"sq:act:delete:{gid}"},
                ],
                [
                    {"text": "🔄 Refresh", "callback_data": f"sq:view:{gid}"},
                    {"text": "⬅️ My Squads", "callback_data": "menu:squads"},
                ],
            ]
        }
        if edit_mid:
            await self.edit_msg(token, chat_id, edit_mid, txt, reply_markup=kb)
        else:
            await self.send_msg(token, chat_id, txt, reply_markup=kb)
