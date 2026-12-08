# -*- coding: utf-8 -*-
"""
r4advai GLORY — Full Async Telegram Bot Engine (Zero External Dependencies, Pure aiohttp)
Features:
- Force-Join Channel Verification (supports public @channel or numeric -100... + custom invite link)
- Automatic Bot Access Revocation/Lock when a user leaves a required channel!
- Admin Grant/Revoke User Access (Restore access after channel leave, Ban/Unban, or VIP Force-Join Bypass)
- Free /start Bonus (4 Credits default), 1 Credit = 1 Bot (4 Credits = Full Squad)
- Redeem Code System, Live Squad Control, Export Credentials & Master Admin Panel
"""

import asyncio
import json
import os
import secrets
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import aiohttp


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
        """
        Accepts list of dicts OR comma/newline separated strings like:
        - "@r4advai_channel"
        - "https://t.me/r4advai_channel"
        - "-1001234567890|https://t.me/+InviteHash|Official Channel"
        Returns normalized list: [{"chat_id": "@...", "invite_link": "https://t.me/...", "title": "..."}]
        """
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

            # Convert t.me/username URL into @username
            if cid.startswith("https://t.me/") or cid.startswith("http://t.me/") or cid.startswith("t.me/"):
                slug = cid.split("t.me/", 1)[1].strip("/").split("?")[0]
                if slug and not slug.startswith("+") and not slug.startswith("joinchat"):
                    inv = inv or f"https://t.me/{slug}"
                    cid = f"@{slug}"
                else:
                    # Private invite link without chat_id cannot be verified unless chat_id given
                    inv = inv or (cid if cid.startswith("http") else f"https://{cid}")

            if not cid.startswith("@") and not cid.lstrip("-").isdigit() and not cid.startswith("http"):
                cid = "@" + cid

            if not inv:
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
            "bot_token": os.environ.get("TG_BOT_TOKEN", ""),
            "admin_ids": [],
            "force_channels": [],
            "lock_on_leave": True,
            "pause_bots_on_leave": True,
            "start_bonus": 4,
            "cost_per_bot": 1,
            "auto_start": True,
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
                merged["admin_ids"] = list(dict.fromkeys(clean_ids))
                merged["force_channels"] = self._normalize_channels(merged.get("force_channels", []))
                merged["lock_on_leave"] = bool(merged.get("lock_on_leave", True))
                merged["pause_bots_on_leave"] = bool(merged.get("pause_bots_on_leave", True))
                merged["start_bonus"] = max(0, int(merged.get("start_bonus", 4) or 0))
                merged["cost_per_bot"] = max(1, int(merged.get("cost_per_bot", 1) or 1))
                merged["auto_start"] = bool(merged.get("auto_start", True))
                return merged
        except Exception:
            pass
        return default_cfg

    def save_config(self, new_data: dict) -> dict:
        cfg = self.load_config()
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
        if "auto_start" in new_data:
            cfg["auto_start"] = bool(new_data["auto_start"])
        if "support_username" in new_data:
            cfg["support_username"] = str(new_data["support_username"] or "").strip().lstrip("@")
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
            "auto_start": cfg.get("auto_start", True),
            "support_username": cfg.get("support_username", ""),
            "last_error": self.last_error,
            "started_at": self.started_at,
            "processed_updates": self.processed_updates,
        }

    # ==================== LIFECYCLE ====================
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

        await self._api_call(token, "setMyCommands", {
            "commands": [
                {"command": "start", "description": "Start bot & claim 4 free bonus credits"},
                {"command": "launch", "description": "Launch BR Rank Glory Squad"},
                {"command": "squads", "description": "Manage live guilds & bots"},
                {"command": "redeem", "description": "Redeem coupon code for credits"},
                {"command": "wallet", "description": "Check credits balance & Web login"},
                {"command": "admin", "description": "Admin control center (Admin UID only)"},
            ]
        })

        self.bot_info = me_or_err
        self.last_error = None
        self.running = True
        self.started_at = time.time()
        self.task = asyncio.create_task(self._poll_loop(token))
        self._log(f"[TELEGRAM] Bot @{me_or_err.get('username')} connected & polling live!", "info")
        return True, f"Connected as @{me_or_err.get('username')}"

    async def stop(self) -> None:
        self.running = False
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

    # ==================== TELEGRAM HTTP CLIENT ====================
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
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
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
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        ok, err = await self._api_call(token, "editMessageText", payload, http_timeout=15.0)
        if not ok and "message is not modified" in str(err).lower():
            return True
        if not ok:
            await self.send_msg(token, chat_id, text, reply_markup=reply_markup)
        return ok

    async def answer_cb(self, token: str, cb_id: str, text: str = "", alert: bool = False):
        payload = {"callback_query_id": cb_id, "show_alert": alert}
        if text:
            payload["text"] = text[:195]
        await self._api_call(token, "answerCallbackQuery", payload, http_timeout=10.0)

    async def send_doc_bytes(self, token: str, chat_id: int, filename: str, content_str: str, caption: str = ""):
        url = f"https://api.telegram.org/bot{token}/sendDocument"
        try:
            form = aiohttp.FormData()
            form.add_field("chat_id", str(chat_id))
            if caption:
                form.add_field("caption", caption)
                form.add_field("parse_mode", "HTML")
            form.add_field("document", content_str.encode("utf-8"), filename=filename, content_type="text/plain")
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
                async with session.post(url, data=form) as resp:
                    await resp.read()
        except Exception:
            pass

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
        """
        Instant real-time detection when a user leaves or gets kicked from a required channel!
        Revokes their bot access immediately (and optionally pauses their active squads).
        """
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
        if not tg_id or user_obj.get("is_bot") or self._is_admin(tg_id):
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

        ch_title = ch_info.get("title") or ch_info.get("chat_id") or "Required Channel"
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
            "⛔ <b>BOT ACCESS REVOKED!</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"You left our required channel (<b>{self._esc(ch_title)}</b>)!\n\n"
            + (
                "🔒 Your account access has been <b>locked</b> because leaving the channel revokes bot permission. "
                "Please re-join the channel and contact Admin to restore your access!"
                if cfg.get("lock_on_leave", True)
                else "⚠️ Please re-join the channel below and tap <b>✅ Verify Join</b> to use the bot again!"
            )
            + (f"\n⏸️ <i>Your {paused_cnt} active bot(s) have also been paused.</i>" if paused_cnt else "")
        )
        await self.send_msg(token, tg_id, lock_note, reply_markup=self._force_join_kb(cfg.get("force_channels", [])))

    async def _check_channel_membership(self, token: str, tg_id: int) -> Tuple[bool, List[dict]]:
        """
        Calls Telegram getChatMember on every configured force_channel on EVERY interaction!
        Returns (all_joined, list_of_missing_channels).
        """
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
                # If bot is not yet admin in that channel or invalid chat_id, log warning so admin knows
                self._log(f"[FORCE-JOIN WARN] Cannot check {cid} for {tg_id}: {mem} (Make sure bot is Admin in {cid}!)", "warning")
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
            ttl = ch.get("title") or ch.get("chat_id") or f"Channel #{idx}"
            inv = ch.get("invite_link") or "https://t.me/"
            rows.append([{"text": f"📢 Join {ttl}", "url": inv}])
        cfg = self.load_config()
        sup = cfg.get("support_username", "")
        if sup:
            rows.append([{"text": "💬 Contact Admin Support", "url": f"https://t.me/{sup}"}])
        rows.append([{"text": "✅ Joined! Verify Access", "callback_data": "fjoin:verify"}])
        return {"inline_keyboard": rows}

    async def _enforce_access_gate(self, token: str, chat_id: int, from_user: dict, is_verify_click: bool = False, cb_id: str = "") -> Tuple[bool, Optional[str], Optional[dict], bool, int]:
        """
        Central security gate before ANY user command or button!
        1. Registers/loads user (WITHOUT giving bonus yet if they haven't joined channel!)
        2. Admins & VIP-bypass users always pass.
        3. Checks if user is Banned or Access-Revoked (left channel earlier).
        4. Verifies live channel membership via getChatMember:
           - If user previously had channel_verified=True and now is missing -> triggers Left-Channel Revocation!
           - If user hasn't joined yet -> blocks & shows Join Channel buttons.
        5. Once verified -> grants the 4-Credit Free Start Bonus (one-time) & lets them through!
        """
        tg_id = int(from_user.get("id") or 0)
        uname_key, u = self._get_or_create_base_user(from_user)
        cfg = self.load_config()
        bonus_amt = int(cfg.get("start_bonus", 4))

        # Admin or VIP Bypass -> full access immediately
        if self._is_admin(tg_id) or u.get("vip_bypass"):
            just_claimed = self._grant_bonus_if_unclaimed(uname_key, bonus_amt)
            users = self.cb["load_users"]()
            return True, uname_key, users[uname_key], just_claimed, bonus_amt

        # Hard Admin Ban check
        if u.get("banned"):
            reason = u.get("ban_reason") or "Banned by Administrator"
            if cb_id:
                await self.answer_cb(token, cb_id, f"⛔ Access Denied: {reason}", alert=True)
            else:
                await self.send_msg(
                    token,
                    chat_id,
                    f"⛔ <b>ACCOUNT BANNED</b>\n━━━━━━━━━━━━━━━━━━━━━━\nReason: <b>{self._esc(reason)}</b>\nContact Admin if you believe this is a mistake.",
                )
            return False, uname_key, u, False, bonus_amt

        # Check live membership first so we detect leaves even on polling
        f_chans = cfg.get("force_channels", [])
        if f_chans:
            all_ok, missing = await self._check_channel_membership(token, tg_id)
            if not all_ok:
                # Did this user PREVIOUSLY verify and then leave the channel?
                if u.get("channel_verified") and not u.get("access_revoked"):
                    await self._handle_user_left_channel(token, tg_id, missing[0])
                    users = self.cb["load_users"]()
                    u = users.get(uname_key, u)
                    if cb_id:
                        await self.answer_cb(token, cb_id, "⛔ You left our channel! Access revoked.", alert=True)
                    return False, uname_key, u, False, bonus_amt

                # If already access_revoked and still hasn't joined
                if u.get("access_revoked"):
                    msg_txt = (
                        "🔒 <b>BOT ACCESS LOCKED (LEFT CHANNEL)</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"Your bot access was revoked because you left our channel.\n"
                        f"🆔 Your Telegram UID: <code>{tg_id}</code>\n\n"
                        "1️⃣ Re-join all required channel(s) below.\n"
                        "2️⃣ Ask the <b>Admin</b> to restore your access!"
                    )
                else:
                    msg_txt = (
                        "📢 <b>FORCE JOIN REQUIRED!</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"To use <b>r4advai GLORY BOT</b> and claim your <b>+{bonus_amt} Free Bonus Credits</b>, you MUST join our official channel(s) below!\n\n"
                        "⚠️ <i>Warning: If you leave the channel later, the bot will automatically revoke your access!</i>"
                    )
                if cb_id:
                    await self.answer_cb(token, cb_id, "❌ You haven't joined all required channels yet!", alert=True)
                if not is_verify_click or not cb_id:
                    await self.send_msg(token, chat_id, msg_txt, reply_markup=self._force_join_kb(missing))
                return False, uname_key, u, False, bonus_amt

        # User IS in all channels now! Check if access_revoked is still active (requires Admin approval when lock_on_leave=True)
        if u.get("access_revoked"):
            if cfg.get("lock_on_leave", True):
                if cb_id:
                    await self.answer_cb(token, cb_id, "🔒 Access locked for leaving channel! Contact Admin to re-enable.", alert=True)
                await self.send_msg(
                    token,
                    chat_id,
                    "🔒 <b>ACCESS PENDING ADMIN APPROVAL</b>\n"
                    "━━━━━━━━━━━━━━━━━━━━━━\n"
                    "Because you previously left our channel, your bot access was revoked.\n"
                    f"🆔 Your Telegram UID: <code>{tg_id}</code>\n\n"
                    "Please send your UID to the <b>Admin</b> so they can re-grant your access from the Admin Panel!",
                    reply_markup=self._force_join_kb([]),
                )
                return False, uname_key, u, False, bonus_amt
            else:
                # Auto-unlock if admin disabled strict lock_on_leave
                users = self.cb["load_users"]()
                users[uname_key]["access_revoked"] = False
                self.cb["save_users"](users)

        # Mark channel_verified = True and grant 4-credit welcome bonus if not yet claimed!
        users = self.cb["load_users"]()
        if not users[uname_key].get("channel_verified"):
            users[uname_key]["channel_verified"] = True
            self.cb["save_users"](users)
        just_claimed = self._grant_bonus_if_unclaimed(uname_key, bonus_amt)
        users = self.cb["load_users"]()
        return True, uname_key, users[uname_key], just_claimed, bonus_amt

    # ==================== USER & ADMIN HELPERS ====================
    def _is_admin(self, tg_id: int) -> bool:
        cfg = self.load_config()
        return int(tg_id) in cfg.get("admin_ids", [])

    def _get_or_create_base_user(self, from_user: dict) -> Tuple[str, dict]:
        tg_id = int(from_user.get("id", 0))
        tg_uname = str(from_user.get("username") or "").strip()
        first_name = str(from_user.get("first_name") or "User").strip()
        users = self.cb["load_users"]()

        uname_key = None
        for k, v in users.items():
            if int(v.get("tg_id") or 0) == tg_id:
                uname_key = k
                break

        if not uname_key:
            uname_key = f"tg_{tg_id}"
            raw_pw = "r4-" + secrets.token_hex(3)
            users[uname_key] = {
                "password": self.cb["hash_password"](raw_pw),
                "web_plain_hint": raw_pw,
                "is_admin": False,
                "credits": 0,
                "bonus_claimed": False,
                "channel_verified": False,
                "access_revoked": False,
                "banned": False,
                "vip_bypass": False,
                "tg_id": tg_id,
                "tg_username": tg_uname,
                "tg_name": first_name,
                "guilds": [],
                "created": time.time(),
            }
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
            if changed:
                self.cb["save_users"](users)

        return uname_key, users[uname_key]

    def _grant_bonus_if_unclaimed(self, uname_key: str, bonus_amt: int) -> bool:
        users = self.cb["load_users"]()
        u = users.get(uname_key)
        if not u or u.get("bonus_claimed"):
            return False
        u["credits"] = int(u.get("credits", 0)) + bonus_amt
        u["bonus_claimed"] = True
        self.cb["save_users"](users)
        self._log(f"[TELEGRAM] User {uname_key} verified & received +{bonus_amt} free start bonus credits!", "info")
        return True

    def _ensure_tg_user(self, from_user: dict) -> Tuple[str, dict, bool, int]:
        """Direct helper used when no force-join channels are set or for tests."""
        uname_key, _ = self._get_or_create_base_user(from_user)
        bonus_amt = int(self.load_config().get("start_bonus", 4))
        claimed = self._grant_bonus_if_unclaimed(uname_key, bonus_amt)
        users = self.cb["load_users"]()
        return uname_key, users[uname_key], claimed, bonus_amt

    @staticmethod
    def _esc(s: Any) -> str:
        return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    # ==================== KEYBOARDS ====================
    def _main_menu_kb(self, tg_id: int) -> dict:
        rows = [
            [
                {"text": "🚀 Launch Guild", "callback_data": "menu:launch"},
                {"text": "🛡️ My Squads", "callback_data": "menu:squads"},
            ],
            [
                {"text": "🎟️ Redeem Code", "callback_data": "menu:redeem"},
                {"text": "💰 Wallet & Web Login", "callback_data": "menu:wallet"},
            ],
            [
                {"text": "📜 History", "callback_data": "menu:history"},
                {"text": "📊 Live Status", "callback_data": "menu:status"},
            ],
        ]
        cfg = self.load_config()
        sup = cfg.get("support_username", "")
        if sup:
            rows.append([{"text": "💬 Buy Credits / Support", "url": f"https://t.me/{sup}"}])
        if self._is_admin(tg_id):
            rows.append([{"text": "👑 Admin Control Panel", "callback_data": "adm:home"}])
        return {"inline_keyboard": rows}

    def _home_Text(self, from_user: dict, uname_key: str, u: dict, just_claimed: bool, bonus_amt: int) -> str:
        cfg = self.load_config()
        cost = int(cfg.get("cost_per_bot", 1))
        tg_id = int(from_user.get("id", 0))
        first = self._esc(from_user.get("first_name") or "Player")
        credits = int(u.get("credits", 0))
        guilds_cnt = len(u.get("guilds", []))
        role_badge = "👑 <b>ADMIN</b>" if self._is_admin(tg_id) else ("💎 <b>VIP</b>" if u.get("vip_bypass") else "⚡ <b>VERIFIED</b>")

        bonus_banner = ""
        if just_claimed and bonus_amt > 0:
            bonus_banner = (
                f"🎁 <b>WELCOME BONUS UNLOCKED!</b>\n"
                f"You received <b>+{bonus_amt} Free Credits</b> (Enough for 1 Full Squad of 4 Bots)!\n\n"
            )

        return (
            f"🔥 <b>r4advai BR RANK GLORY — OFFICIAL BOT</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{bonus_banner}"
            f"👤 <b>User:</b> {first} ({role_badge})\n"
            f"🆔 <b>Telegram UID:</b> <code>{tg_id}</code>\n"
            f"💰 <b>Credits Balance:</b> <b>{credits}</b> Credits\n"
            f"🤖 <b>Pricing:</b> <code>{cost} Credit = 1 Bot</code> | <code>{cost * 4} Credits = Full Squad (4 Bots)</code>\n"
            f"🛡️ <b>Launched Guilds:</b> {guilds_cnt}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"Select an option below to launch bots, redeem codes, or control your squads live:"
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
            lbl = f"✅ {r}" if r == reg else r
            row.append({"text": lbl, "callback_data": f"lreg:{r}"})
            if len(row) == 3:
                reg_rows.append(row)
                row = []
        if row:
            reg_rows.append(row)

        cnt_row = []
        for c in (1, 2, 3, 4):
            lbl = f"✅ {c} Bot{'s' if c > 1 else ''}" if c == cnt else f"{c} Bot{'s' if c > 1 else ''}"
            if c == 4:
                lbl = f"✅ 4 Bots (Squad)" if c == cnt else "4 Bots (Squad)"
            cnt_row.append({"text": lbl, "callback_data": f"lcnt:{c}"})

        total_cost = cnt * cost_per
        kb = reg_rows + [
            cnt_row,
            [{"text": f"🚀 Enter Guild ID & Launch ({total_cost} Cr)", "callback_data": "lgo:ask_clan"}],
            [{"text": "⬅️ Back to Main Menu", "callback_data": "menu:home"}],
        ]
        return {"inline_keyboard": kb}

    def _launch_text(self, tg_id: int, credits: int) -> str:
        draft = self.launch_drafts.setdefault(tg_id, {"region": "BD", "count": 4})
        cfg = self.load_config()
        cost_per = int(cfg.get("cost_per_bot", 1))
        total_cost = draft["count"] * cost_per
        enough = "✅ Ready to Launch" if credits >= total_cost else f"❌ Need {total_cost - credits} more credit(s)"
        return (
            f"🚀 <b>LAUNCH NEW BR GLORY SQUAD</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🌍 <b>Selected Region:</b> <code>{draft['region']}</code>\n"
            f"🤖 <b>Squad Size:</b> <code>{draft['count']} Bot(s)</code> {'(Full Squad)' if draft['count'] == 4 else ''}\n"
            f"💎 <b>Total Cost:</b> <b>{total_cost} Credit(s)</b> ({cost_per} cr/bot)\n"
            f"💰 <b>Your Balance:</b> <b>{credits} Credit(s)</b> — {enough}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"1️⃣ Tap your <b>Region</b> & <b>Bot Count</b> below.\n"
            f"2️⃣ Tap <b>Enter Guild ID & Launch</b> to start!"
        )

    # ==================== ADMIN PANEL UI ====================
    def _admin_kb(self) -> dict:
        return {
            "inline_keyboard": [
                [
                    {"text": "📢 Force-Join Channels", "callback_data": "adm:fjoin"},
                    {"text": "🔓 User Access / Unlock", "callback_data": "adm:access"},
                ],
                [
                    {"text": "🎟️ Create Redeem Code", "callback_data": "adm:mkcoupon"},
                    {"text": "📋 Unused Codes", "callback_data": "adm:coupons"},
                ],
                [
                    {"text": "➕ Add Credits to User", "callback_data": "adm:addcr"},
                    {"text": "👥 Users List", "callback_data": "adm:users"},
                ],
                [
                    {"text": "🛡️ All Live Squads", "callback_data": "adm:squads"},
                    {"text": "📜 Recent Logs", "callback_data": "adm:logs"},
                ],
                [
                    {"text": "▶️ Resume All", "callback_data": "adm:bulk:resume_all"},
                    {"text": "⏸️ Pause All", "callback_data": "adm:bulk:pause_all"},
                    {"text": "🔄 Restart All", "callback_data": "adm:bulk:restart_all"},
                ],
                [
                    {"text": "📣 Broadcast Notice", "callback_data": "adm:broadcast"},
                    {"text": "⚙️ Bonus & Pricing", "callback_data": "adm:pricing"},
                ],
                [{"text": "⬅️ Back to Main Menu", "callback_data": "menu:home"}],
            ]
        }

    def _admin_home_text(self) -> str:
        st = self.cb["get_admin_stats"]()
        cfg = self.load_config()
        users = self.cb["load_users"]()
        locked_cnt = sum(1 for v in users.values() if v.get("access_revoked") or v.get("banned"))
        f_cnt = len(cfg.get("force_channels", []))
        return (
            f"👑 <b>r4advai MASTER ADMIN PANEL</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"👥 <b>Total Users:</b> {st['total_users']} | 🔒 <b>Locked/Revoked:</b> {locked_cnt}\n"
            f"💰 <b>Total User Credits:</b> {st['total_credits']}\n"
            f"🤖 <b>Bots Online:</b> {st['online_bots']} / {st['total_bots']}\n"
            f"🎮 <b>Live Matches:</b> {st['active_matches']} | 🏆 <b>Total Played:</b> {st['total_matches']}\n"
            f"🔥 <b>Live Weekly Glory:</b> {st['total_glory']:,}\n"
            f"📢 <b>Force-Join Channels:</b> {f_cnt} active (Lock on Leave: {'ON' if cfg.get('lock_on_leave', True) else 'OFF'})\n"
            f"🎟️ <b>Active Coupons:</b> {st['unused_coupons']} unused / {st['total_coupons']} total\n"
            f"🎁 <b>Start Bonus:</b> {cfg['start_bonus']} Cr | <b>Bot Cost:</b> {cfg['cost_per_bot']} Cr\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"Choose any master action below:"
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

        # Always let /id work so anyone (or admin) can find their Telegram UID
        if text.lower().split("@")[0] == "/id":
            await self.send_msg(token, chat_id, f"🆔 Your Telegram UID: <code>{tg_id}</code>")
            return

        # Enforce Force-Join & Access Gate!
        allowed, uname_key, u, just_claimed, bonus_amt = await self._enforce_access_gate(token, chat_id, from_user)
        if not allowed or not uname_key or u is None:
            return

        if text.lower() in ("/cancel", "cancel", "❌ cancel"):
            self.user_states.pop(tg_id, None)
            await self.send_msg(token, chat_id, "✅ Action cancelled.", reply_markup=self._main_menu_kb(tg_id))
            return

        if text.startswith("/"):
            self.user_states.pop(tg_id, None)
            parts = text.split(maxsplit=2)
            cmd = parts[0].lower().split("@")[0]

            if cmd == "/start":
                await self.send_msg(
                    token,
                    chat_id,
                    self._home_Text(from_user, uname_key, u, just_claimed, bonus_amt),
                    reply_markup=self._main_menu_kb(tg_id),
                )
                return

            if cmd == "/wallet":
                await self._send_wallet(token, chat_id, tg_id, uname_key, u)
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
                    token, chat_id, self._launch_text(tg_id, int(u.get("credits", 0))), reply_markup=self._launch_kb(tg_id)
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
                    "🎟️ <b>REDEEM COUPON CODE</b>\n\nSend your redeem code now (e.g. <code>r4advai-XXXX</code>):\n<i>Send /cancel to abort.</i>",
                )
                return

            if cmd == "/squads":
                await self._send_squads_list(token, chat_id, tg_id, uname_key, is_admin_all=False)
                return

            if cmd in ("/grant", "/unlock", "/revoke", "/ban") and self._is_admin(tg_id):
                if len(parts) < 2:
                    await self.send_msg(token, chat_id, f"Usage: <code>{cmd} telegram_uid_or_username</code>")
                    return
                mode = "grant" if cmd in ("/grant", "/unlock") else ("revoke" if cmd == "/revoke" else "ban")
                ok_m, res_m, target_tid = self.cb["set_user_access"](parts[1].strip(), mode)
                if ok_m and target_tid and mode == "grant":
                    await self.send_msg(token, target_tid, "✅ <b>Your bot access has been restored by Admin!</b> Send /start to continue.")
                await self.send_msg(token, chat_id, ("✅ " if ok_m else "❌ ") + self._esc(res_m), reply_markup=self._admin_kb())
                return

            if cmd == "/admin":
                if not self._is_admin(tg_id):
                    await self.send_msg(
                        token,
                        chat_id,
                        f"⛔ <b>Access Denied!</b>\nYour Telegram UID (<code>{tg_id}</code>) is not in Admin UID list.\nAdd <code>{tg_id}</code> in Web Admin Panel → Telegram Bot Settings.",
                    )
                    return
                await self.send_msg(token, chat_id, self._admin_home_text(), reply_markup=self._admin_kb())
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
                        "⚠️ Invalid Guild/Clan ID! Please send a valid numeric Free Fire Clan ID (e.g. <code>3101807266</code>), or /cancel:",
                    )
                    return
                self.user_states.pop(tg_id, None)
                draft = self.launch_drafts.get(tg_id, {"region": "BD", "count": 4})
                await self._execute_launch(token, chat_id, tg_id, uname_key, clan_id, draft["region"], draft["count"])
                return

            if act == "adm_set_fjoin" and self._is_admin(tg_id):
                self.user_states.pop(tg_id, None)
                if text.lower() in ("clear", "none", "off"):
                    self.save_config({"force_channels": []})
                    await self.send_msg(token, chat_id, "✅ Force-Join channels cleared (disabled).", reply_markup=self._admin_kb())
                    return
                cfg = self.save_config({"force_channels": text})
                cnt_ch = len(cfg["force_channels"])
                await self.send_msg(
                    token,
                    chat_id,
                    f"✅ Saved <b>{cnt_ch}</b> Force-Join Channel(s)!\n⚠️ <i>Remember: Make sure this Bot is promoted to <b>Admin</b> inside your channel so it can verify joins & detect leaves!</i>",
                    reply_markup=self._admin_kb(),
                )
                return

            if act == "adm_user_access" and self._is_admin(tg_id):
                self.user_states.pop(tg_id, None)
                pts = text.split()
                if len(pts) < 2:
                    await self.send_msg(
                        token,
                        chat_id,
                        "❌ Format: <code>grant UID</code> | <code>vip UID</code> | <code>revoke UID</code> | <code>ban UID</code>",
                        reply_markup=self._admin_kb(),
                    )
                    return
                mode_in, target_in = pts[0].lower().strip(), pts[1].strip()
                if mode_in not in ("grant", "unlock", "vip", "unvip", "revoke", "lock", "ban", "unban"):
                    await self.send_msg(token, chat_id, "❌ Unknown mode! Use: <code>grant</code>, <code>vip</code>, <code>revoke</code>, or <code>ban</code>.", reply_markup=self._admin_kb())
                    return
                norm_mode = {"unlock": "grant", "lock": "revoke"}.get(mode_in, mode_in)
                ok_a, msg_a, target_tid = self.cb["set_user_access"](target_in, norm_mode)
                if ok_a and target_tid and norm_mode in ("grant", "vip", "unban"):
                    await self.send_msg(token, target_tid, "✅ <b>Admin has granted/restored your Bot Access!</b> Tap /start to use the bot.")
                await self.send_msg(token, chat_id, ("✅ " if ok_a else "❌ ") + self._esc(msg_a), reply_markup=self._admin_kb())
                return

            if act == "adm_mkcoupon" and self._is_admin(tg_id):
                self.user_states.pop(tg_id, None)
                tokens_in = text.split()
                try:
                    cr = max(1, int(tokens_in[0]))
                    cnt = max(1, min(20, int(tokens_in[1]))) if len(tokens_in) >= 2 and tokens_in[1].isdigit() else 1
                    custom_code = tokens_in[2].strip() if len(tokens_in) >= 3 else (tokens_in[1].strip() if len(tokens_in) >= 2 and not tokens_in[1].isdigit() else "")
                except Exception:
                    await self.send_msg(token, chat_id, "❌ Invalid format! Try again from Admin Panel.", reply_markup=self._admin_kb())
                    return
                codes = self.cb["create_coupons"](cr, cnt, custom_code)
                codes_fmt = "\n".join(f"• <code>{self._esc(c)}</code> ({cr} Cr)" for c in codes)
                await self.send_msg(
                    token,
                    chat_id,
                    f"✅ <b>Created {len(codes)} Redeem Code(s):</b>\n\n{codes_fmt}",
                    reply_markup=self._admin_kb(),
                )
                return

            if act == "adm_addcr" and self._is_admin(tg_id):
                self.user_states.pop(tg_id, None)
                pts = text.split()
                if len(pts) < 2:
                    await self.send_msg(token, chat_id, "❌ Usage: <code>username_or_tguid amount</code>", reply_markup=self._admin_kb())
                    return
                target_raw, amt_raw = pts[0].strip(), pts[1].strip()
                try:
                    amt = int(amt_raw)
                except Exception:
                    await self.send_msg(token, chat_id, "❌ Invalid amount!", reply_markup=self._admin_kb())
                    return
                ok_add, res_msg = self.cb["add_credits_flexible"](target_raw, amt)
                await self.send_msg(
                    token,
                    chat_id,
                    ("✅ " if ok_add else "❌ ") + self._esc(res_msg),
                    reply_markup=self._admin_kb(),
                )
                return

            if act == "adm_pricing" and self._is_admin(tg_id):
                self.user_states.pop(tg_id, None)
                pts = text.split()
                if len(pts) < 2 or not pts[0].isdigit() or not pts[1].isdigit():
                    await self.send_msg(token, chat_id, "❌ Send two numbers: <code>start_bonus cost_per_bot</code> (e.g. <code>4 1</code>)", reply_markup=self._admin_kb())
                    return
                sb, cpb = int(pts[0]), max(1, int(pts[1]))
                self.save_config({"start_bonus": sb, "cost_per_bot": cpb})
                await self.send_msg(
                    token,
                    chat_id,
                    f"✅ Updated! Start Bonus = <b>{sb} Credits</b>, Cost Per Bot = <b>{cpb} Credit(s)</b>.",
                    reply_markup=self._admin_kb(),
                )
                return

            if act == "adm_broadcast" and self._is_admin(tg_id):
                self.user_states.pop(tg_id, None)
                sent = await self._broadcast_to_all(token, text)
                await self.send_msg(
                    token,
                    chat_id,
                    f"📢 Broadcast delivered to <b>{sent}</b> Telegram users (and posted to Web Notices)!",
                    reply_markup=self._admin_kb(),
                )
                return

        await self.send_msg(
            token,
            chat_id,
            self._home_Text(from_user, uname_key, u, just_claimed, bonus_amt),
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
            await self.answer_cb(token, cb_id, "✅ Channel Verified! Welcome to r4advai GLORY!")
            await self.edit_msg(
                token,
                chat_id,
                msg_id,
                self._home_Text(from_user, uname_key, u, just_claimed, bonus_amt),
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
                self._home_Text(from_user, uname_key, u, False, bonus_amt),
                reply_markup=self._main_menu_kb(tg_id),
            )
            return

        if data == "menu:launch":
            self.user_states.pop(tg_id, None)
            await self.answer_cb(token, cb_id)
            await self.edit_msg(
                token, chat_id, msg_id, self._launch_text(tg_id, int(u.get("credits", 0))), reply_markup=self._launch_kb(tg_id)
            )
            return

        if data.startswith("lreg:"):
            reg = data.split(":", 1)[1].upper()
            self.launch_drafts.setdefault(tg_id, {"region": "BD", "count": 4})["region"] = reg
            await self.answer_cb(token, cb_id, f"Region: {reg}")
            await self.edit_msg(
                token, chat_id, msg_id, self._launch_text(tg_id, int(u.get("credits", 0))), reply_markup=self._launch_kb(tg_id)
            )
            return

        if data.startswith("lcnt:"):
            cnt = max(1, min(4, int(data.split(":", 1)[1])))
            self.launch_drafts.setdefault(tg_id, {"region": "BD", "count": 4})["count"] = cnt
            await self.answer_cb(token, cb_id, f"Bots: {cnt}")
            await self.edit_msg(
                token, chat_id, msg_id, self._launch_text(tg_id, int(u.get("credits", 0))), reply_markup=self._launch_kb(tg_id)
            )
            return

        if data == "lgo:ask_clan":
            draft = self.launch_drafts.setdefault(tg_id, {"region": "BD", "count": 4})
            cfg = self.load_config()
            need = draft["count"] * int(cfg.get("cost_per_bot", 1))
            have = int(u.get("credits", 0))
            if have < need:
                await self.answer_cb(token, cb_id, f"Insufficient Credits! Need {need}, Have {have}.", alert=True)
                return
            self.user_states[tg_id] = {"action": "await_clan_id"}
            await self.answer_cb(token, cb_id)
            await self.send_msg(
                token,
                chat_id,
                f"🛡️ <b>ENTER GUILD / CLAN ID</b>\n\n"
                f"Region: <code>{draft['region']}</code> | Bots: <code>{draft['count']}</code> | Cost: <b>{need} Credits</b>\n\n"
                f"👉 Reply with your numeric Free Fire <b>Clan / Guild ID</b> now (e.g. <code>3101807266</code>):\n"
                f"<i>Send /cancel to abort.</i>",
            )
            return

        if data == "menu:redeem":
            self.user_states[tg_id] = {"action": "await_redeem"}
            await self.answer_cb(token, cb_id)
            await self.send_msg(
                token,
                chat_id,
                "🎟️ <b>REDEEM COUPON CODE</b>\n\nReply with your coupon code now (e.g. <code>r4advai-XXXX</code>):\n<i>Send /cancel to abort.</i>",
            )
            return

        if data == "menu:wallet":
            await self.answer_cb(token, cb_id)
            await self._send_wallet(token, chat_id, tg_id, uname_key, u, edit_mid=msg_id)
            return

        if data == "wallet:reset_pw":
            new_pw = "r4-" + secrets.token_hex(3)
            users = self.cb["load_users"]()
            if uname_key in users:
                users[uname_key]["password"] = self.cb["hash_password"](new_pw)
                users[uname_key]["web_plain_hint"] = new_pw
                self.cb["save_users"](users)
                u = users[uname_key]
            await self.answer_cb(token, cb_id, "New Web Password Generated!", alert=True)
            await self._send_wallet(token, chat_id, tg_id, uname_key, u, edit_mid=msg_id)
            return

        if data == "menu:history":
            await self.answer_cb(token, cb_id)
            guilds = list(u.get("guilds", []))[-12:]
            guilds.reverse()
            if not guilds:
                txt = "📜 <b>LAUNCH HISTORY</b>\n\nNo guild launches yet."
            else:
                lines = ["📜 <b>RECENT LAUNCH HISTORY</b>\n━━━━━━━━━━━━━━━━━━━━━━"]
                for g in guilds:
                    cid = self._esc(g.get("clan_id") or g.get("guild_id"))
                    reg = self._esc(g.get("region", "BD"))
                    cnt = int(g.get("count", 4))
                    ts = time.strftime("%d %b %H:%M", time.localtime(g.get("at", time.time())))
                    lines.append(f"• Guild <code>{cid}</code> ({reg}) — <b>{cnt} Bot(s)</b> · <i>{ts}</i>")
                txt = "\n".join(lines)
            await self.edit_msg(
                token,
                chat_id,
                msg_id,
                txt,
                reply_markup={"inline_keyboard": [[{"text": "⬅️ Back", "callback_data": "menu:home"}]]},
            )
            return

        if data == "menu:status":
            await self.answer_cb(token, cb_id, "Refreshed!")
            st = self.cb["get_admin_stats"]()
            txt = (
                f"📊 <b>r4advai LIVE ENGINE STATUS</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🟢 <b>Bots Online:</b> {st['online_bots']} / {st['total_bots']}\n"
                f"🎮 <b>Active Matches:</b> {st['active_matches']}\n"
                f"🏆 <b>Total Matches Completed:</b> {st['total_matches']}\n"
                f"🔥 <b>Tracked Weekly Glory:</b> {st['total_glory']:,}\n"
                f"⚡ <b>Engine Mode:</b> OB55 BR Ranked Squads"
            )
            await self.edit_msg(
                token,
                chat_id,
                msg_id,
                txt,
                reply_markup={
                    "inline_keyboard": [
                        [{"text": "🔄 Refresh", "callback_data": "menu:status"}],
                        [{"text": "⬅️ Back", "callback_data": "menu:home"}],
                    ]
                },
            )
            return

        if data == "menu:squads":
            await self.answer_cb(token, cb_id)
            await self._send_squads_list(token, chat_id, tg_id, uname_key, is_admin_all=False, edit_mid=msg_id)
            return

        if data.startswith("sq:view:"):
            gid = data.split(":", 2)[2]
            await self.answer_cb(token, cb_id)
            await self._send_squad_detail(token, chat_id, tg_id, uname_key, gid, edit_mid=msg_id)
            return

        if data.startswith("sq:act:"):
            _, _, action, gid = data.split(":", 3)
            ok_act, msg_act = await self.cb["squad_action"](uname_key, self._is_admin(tg_id), gid, action)
            await self.answer_cb(token, cb_id, msg_act, alert=not ok_act)
            if action == "delete" and ok_act:
                await self._send_squads_list(token, chat_id, tg_id, uname_key, is_admin_all=self._is_admin(tg_id), edit_mid=msg_id)
            else:
                await self._send_squad_detail(token, chat_id, tg_id, uname_key, gid, edit_mid=msg_id)
            return

        if data.startswith("sq:export:"):
            gid = data.split(":", 2)[2]
            ok_ex, fname, content = self.cb["export_squad"](uname_key, self._is_admin(tg_id), gid)
            if not ok_ex:
                await self.answer_cb(token, cb_id, content, alert=True)
                return
            await self.answer_cb(token, cb_id, "Sending squad credentials file...")
            await self.send_doc_bytes(token, chat_id, fname, content, caption=f"📄 <b>r4advai Squad Credentials</b> (<code>{self._esc(gid)}</code>)")
            return

        # ==================== ADMIN CALLBACKS ====================
        if data.startswith("adm:"):
            if not self._is_admin(tg_id):
                await self.answer_cb(token, cb_id, "Admin access required!", alert=True)
                return

            if data == "adm:home":
                self.user_states.pop(tg_id, None)
                await self.answer_cb(token, cb_id)
                await self.edit_msg(token, chat_id, msg_id, self._admin_home_text(), reply_markup=self._admin_kb())
                return

            if data == "adm:fjoin":
                cfg = self.load_config()
                f_chans = cfg.get("force_channels", [])
                ch_lines = "\n".join(
                    f"• <code>{self._esc(c['chat_id'])}</code> → {self._esc(c['invite_link'])}"
                    for c in f_chans
                ) or "<i>None configured (Force-Join is currently OFF)</i>"
                lock_st = "ON 🔒" if cfg.get("lock_on_leave", True) else "OFF 🔓"
                txt = (
                    f"📢 <b>FORCE-JOIN CHANNEL SETTINGS</b>\n"
                    f"━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"<b>Active Channel(s):</b>\n{ch_lines}\n\n"
                    f"<b>Lock User on Channel Leave:</b> {lock_st}\n"
                    f"━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"⚠️ <i>Make sure this Bot is added as an <b>Admin</b> in your channel so it can check members & auto-revoke leavers!</i>"
                )
                kb = {
                    "inline_keyboard": [
                        [{"text": "✏️ Set / Update Channel(s)", "callback_data": "adm:fjoin:set"}],
                        [
                            {"text": f"Toggle Lock-on-Leave ({lock_st})", "callback_data": "adm:fjoin:toggle_lock"},
                            {"text": "🗑️ Clear All", "callback_data": "adm:fjoin:clear"},
                        ],
                        [{"text": "⬅️ Admin Menu", "callback_data": "adm:home"}],
                    ]
                }
                await self.answer_cb(token, cb_id)
                await self.edit_msg(token, chat_id, msg_id, txt, reply_markup=kb)
                return

            if data == "adm:fjoin:toggle_lock":
                cfg = self.load_config()
                new_val = not cfg.get("lock_on_leave", True)
                self.save_config({"lock_on_leave": new_val})
                await self.answer_cb(token, cb_id, f"Lock on Leave: {'ON' if new_val else 'OFF'}")
                cq["data"] = "adm:fjoin"
                await self._on_callback(token, cq)
                return

            if data == "adm:fjoin:clear":
                self.save_config({"force_channels": []})
                await self.answer_cb(token, cb_id, "Force-Join cleared!")
                cq["data"] = "adm:fjoin"
                await self._on_callback(token, cq)
                return

            if data == "adm:fjoin:set":
                self.user_states[tg_id] = {"action": "adm_set_fjoin"}
                await self.answer_cb(token, cb_id)
                await self.send_msg(
                    token,
                    chat_id,
                    "📢 <b>SET FORCE-JOIN CHANNEL(S)</b>\n\n"
                    "Send your channel username or ID (one per line if multiple):\n"
                    "• Public channel: <code>@YourChannel</code>\n"
                    "• Private channel: <code>-1001234567890 | https://t.me/+InviteLink | My Channel</code>\n\n"
                    "<i>Send <code>clear</code> to turn off Force-Join, or /cancel to abort.</i>",
                )
                return

            if data == "adm:access":
                await self.answer_cb(token, cb_id)
                users = self.cb["load_users"]()
                revoked_list = [
                    (k, v) for k, v in users.items()
                    if v.get("access_revoked") or v.get("banned")
                ]
                lines = [f"🔓 <b>USER ACCESS & LOCKED ACCOUNTS ({len(revoked_list)})</b>\n━━━━━━━━━━━━━━━━━━━━━━"]
                btn_rows = []
                if not revoked_list:
                    lines.append("No locked or banned users right now.")
                else:
                    for k, v in revoked_list[:12]:
                        tid = v.get("tg_id") or k
                        st_lbl = "🚫 BANNED" if v.get("banned") else "🔒 LEFT CHANNEL"
                        lines.append(f"• <code>{self._esc(k)}</code> (UID: <code>{tid}</code>) — {st_lbl}")
                        btn_rows.append([{"text": f"✅ Restore Access: {k}", "callback_data": f"adm:qgrant:{k}"}])
                lines.append("\n💡 Tap a button to unlock immediately, or tap <b>Manual Grant / Revoke / VIP</b> to control any UID!")
                btn_rows.append([{"text": "🛠️ Manual Grant / Revoke / VIP by UID", "callback_data": "adm:access:manual"}])
                btn_rows.append([{"text": "⬅️ Admin Menu", "callback_data": "adm:home"}])
                await self.edit_msg(token, chat_id, msg_id, "\n".join(lines), reply_markup={"inline_keyboard": btn_rows})
                return

            if data.startswith("adm:qgrant:"):
                ukey = data.split(":", 2)[2]
                ok_g, msg_g, target_tid = self.cb["set_user_access"](ukey, "grant")
                if ok_g and target_tid:
                    await self.send_msg(token, target_tid, "✅ <b>Admin has restored your Bot Access!</b> Send /start to continue.")
                await self.answer_cb(token, cb_id, msg_g, alert=True)
                cq["data"] = "adm:access"
                await self._on_callback(token, cq)
                return

            if data == "adm:access:manual":
                self.user_states[tg_id] = {"action": "adm_user_access"}
                await self.answer_cb(token, cb_id)
                await self.send_msg(
                    token,
                    chat_id,
                    "🛠️ <b>MANAGE USER ACCESS BY UID / USERNAME</b>\n\n"
                    "Send one of these commands:\n"
                    "• <code>grant 6123456789</code> — Unlock & restore access (resumes paused bots)\n"
                    "• <code>vip 6123456789</code> — Grant VIP Force-Join Bypass (can use bot without channel)\n"
                    "• <code>revoke 6123456789</code> — Lock user's bot access & pause their bots\n"
                    "• <code>ban 6123456789</code> — Permanently ban user\n\n"
                    "<i>Send /cancel to abort.</i>",
                )
                return

            if data == "adm:mkcoupon":
                self.user_states[tg_id] = {"action": "adm_mkcoupon"}
                await self.answer_cb(token, cb_id)
                await self.send_msg(
                    token,
                    chat_id,
                    "🎟️ <b>CREATE REDEEM CODE(S)</b>\n\n"
                    "Send in any of these formats:\n"
                    "• <code>4</code> → 1 code worth 4 credits\n"
                    "• <code>4 5</code> → 5 codes worth 4 credits each\n"
                    "• <code>10 1 r4advai-VIP10</code> → Custom code worth 10 credits\n\n"
                    "<i>Send /cancel to abort.</i>",
                )
                return

            if data == "adm:coupons":
                await self.answer_cb(token, cb_id)
                coupons = self.cb["load_coupons"]()
                unused = [(k, v) for k, v in coupons.items() if not v.get("used_by")]
                unused.sort(key=lambda x: x[1].get("created", 0), reverse=True)
                if not unused:
                    txt = "🎟️ <b>UNUSED REDEEM CODES</b>\n\nNo unused codes right now."
                else:
                    lines = [f"🎟️ <b>UNUSED REDEEM CODES ({len(unused)})</b>\n━━━━━━━━━━━━━━━━━━━━━━"]
                    for k, v in unused[:25]:
                        lines.append(f"• <code>{self._esc(k)}</code> — <b>{v.get('credits', 0)} Cr</b>")
                    txt = "\n".join(lines)
                await self.edit_msg(
                    token,
                    chat_id,
                    msg_id,
                    txt,
                    reply_markup={
                        "inline_keyboard": [
                            [{"text": "➕ Generate Code", "callback_data": "adm:mkcoupon"}],
                            [{"text": "⬅️ Admin Menu", "callback_data": "adm:home"}],
                        ]
                    },
                )
                return

            if data == "adm:addcr":
                self.user_states[tg_id] = {"action": "adm_addcr"}
                await self.answer_cb(token, cb_id)
                await self.send_msg(
                    token,
                    chat_id,
                    "➕ <b>ADD / DEDUCT CREDITS</b>\n\n"
                    "Send: <code>username_or_telegram_uid amount</code>\n"
                    "Examples:\n"
                    "• <code>654321987 12</code> (adds 12 credits to Telegram UID)\n"
                    "• <code>tg_654321987 4</code> (adds 4 credits)\n\n"
                    "<i>Send /cancel to abort.</i>",
                )
                return

            if data == "adm:users":
                await self.answer_cb(token, cb_id)
                users = self.cb["load_users"]()
                items = sorted(users.items(), key=lambda kv: kv[1].get("created", 0), reverse=True)[:25]
                lines = [f"👥 <b>RECENT USERS ({len(users)} Total)</b>\n━━━━━━━━━━━━━━━━━━━━━━"]
                for k, v in items:
                    tgu = f" | TG: <code>{v['tg_id']}</code>" if v.get("tg_id") else ""
                    st_tag = " 🚫" if v.get("banned") else (" 🔒" if v.get("access_revoked") else (" 💎" if v.get("vip_bypass") else ""))
                    lines.append(f"• <code>{self._esc(k)}</code>{st_tag} — <b>{v.get('credits', 0)} Cr</b>{tgu}")
                await self.edit_msg(
                    token,
                    chat_id,
                    msg_id,
                    "\n".join(lines),
                    reply_markup={"inline_keyboard": [[{"text": "⬅️ Admin Menu", "callback_data": "adm:home"}]]},
                )
                return

            if data == "adm:squads":
                await self.answer_cb(token, cb_id)
                await self._send_squads_list(token, chat_id, tg_id, uname_key, is_admin_all=True, edit_mid=msg_id)
                return

            if data == "adm:logs":
                await self.answer_cb(token, cb_id)
                logs = self.cb["get_logs"](20)
                if not logs:
                    txt = "📜 <b>LIVE ENGINE LOGS</b>\n\nNo logs yet."
                else:
                    body = "\n".join(
                        f"<code>[{self._esc(l.get('time',''))}]</code> {self._esc(l.get('message') or l.get('msg') or '')[:90]}"
                        for l in logs
                    )
                    txt = f"📜 <b>LAST 20 ENGINE LOGS</b>\n━━━━━━━━━━━━━━━━━━━━━━\n{body}"
                await self.edit_msg(
                    token,
                    chat_id,
                    msg_id,
                    txt[:4000],
                    reply_markup={
                        "inline_keyboard": [
                            [{"text": "🔄 Refresh Logs", "callback_data": "adm:logs"}],
                            [{"text": "⬅️ Admin Menu", "callback_data": "adm:home"}],
                        ]
                    },
                )
                return

            if data.startswith("adm:bulk:"):
                b_act = data.split(":", 2)[2]
                res_txt = await self.cb["bulk_action"](b_act)
                await self.answer_cb(token, cb_id, res_txt, alert=True)
                await self.edit_msg(token, chat_id, msg_id, self._admin_home_text(), reply_markup=self._admin_kb())
                return

            if data == "adm:pricing":
                cfg = self.load_config()
                self.user_states[tg_id] = {"action": "adm_pricing"}
                await self.answer_cb(token, cb_id)
                await self.send_msg(
                    token,
                    chat_id,
                    f"⚙️ <b>BONUS & BOT PRICING</b>\n\n"
                    f"Current Start Bonus: <b>{cfg['start_bonus']} Credits</b>\n"
                    f"Current Cost Per Bot: <b>{cfg['cost_per_bot']} Credit(s)</b> (Full Squad = {cfg['cost_per_bot']*4} Cr)\n\n"
                    f"Send two numbers: <code>start_bonus cost_per_bot</code>\n"
                    f"Example: <code>4 1</code>\n<i>Send /cancel to abort.</i>",
                )
                return

            if data == "adm:broadcast":
                self.user_states[tg_id] = {"action": "adm_broadcast"}
                await self.answer_cb(token, cb_id)
                await self.send_msg(
                    token,
                    chat_id,
                    "📢 <b>GLOBAL BROADCAST</b>\n\nSend the announcement message now. It will be sent to all Telegram users and added to Web Dashboard Notices!\n<i>Send /cancel to abort.</i>",
                )
                return

    # ==================== FEATURE ACTIONS ====================
    async def _send_wallet(self, token: str, chat_id: int, tg_id: int, uname_key: str, u: dict, edit_mid: Optional[int] = None):
        cfg = self.load_config()
        cost = int(cfg.get("cost_per_bot", 1))
        pw_hint = u.get("web_plain_hint") or "Set via button below"
        txt = (
            f"💰 <b>WALLET & WEB DASHBOARD SYNC</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"👤 <b>Account Username:</b> <code>{self._esc(uname_key)}</code>\n"
            f"🔑 <b>Web Password:</b> <code>{self._esc(pw_hint)}</code>\n"
            f"🆔 <b>Telegram UID:</b> <code>{tg_id}</code>\n"
            f"💎 <b>Available Credits:</b> <b>{u.get('credits', 0)}</b> Credits\n"
            f"🤖 <b>Bot Rate:</b> {cost} Credit = 1 Bot | {cost * 4} Credits = Full 4-Bot Squad\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"💡 <i>You can log into the Web Dashboard using the Username & Web Password above — your credits and squads stay 100% synced!</i>"
        )
        kb = {
            "inline_keyboard": [
                [
                    {"text": "🎟️ Redeem Code", "callback_data": "menu:redeem"},
                    {"text": "🔑 Reset Web Password", "callback_data": "wallet:reset_pw"},
                ],
                [{"text": "⬅️ Back to Main Menu", "callback_data": "menu:home"}],
            ]
        }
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
            f"⚡ <b>LAUNCHING r4advai SQUAD...</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🛡️ <b>Clan ID:</b> <code>{self._esc(clan_id)}</code>\n"
            f"🌍 <b>Region:</b> <code>{region}</code> | 🤖 <b>Bots:</b> <code>{count}</code>\n"
            f"💎 <b>Deducted:</b> {total_cost} Credit(s) (Remaining: <b>{err_or_left}</b> Cr)\n"
            f"⏳ <i>Generating guest accounts & connecting to OB55 lobby...</i>",
        )

        async def _run_and_notify():
            accs = await self.cb["create_squad_async"](region, clan_id, count, uname_key)
            if accs:
                bot_lines = "\n".join(
                    f"  • <code>{self._esc(a.get('name') or a.get('nickname'))}</code> (UID: <code>{a.get('account_id') or a.get('uid')}</code>)"
                    for a in accs
                )
                done_txt = (
                    f"✅ <b>SQUAD LIVE & MATCHMAKING!</b>\n"
                    f"━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"🛡️ <b>Clan ID:</b> <code>{self._esc(clan_id)}</code> ({region})\n"
                    f"🤖 <b>Active Bots ({len(accs)}/{count}):</b>\n{bot_lines}\n"
                    f"━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"🔥 Bots are joining your guild & playing BR Ranked automatically!"
                )
            else:
                self.cb["add_credits_flexible"](uname_key, total_cost)
                done_txt = (
                    f"⚠️ <b>Account Generation Failed!</b>\n"
                    f"Your <b>{total_cost} Credit(s)</b> have been automatically refunded to your wallet. Please try again in a moment."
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

    async def _send_squads_list(self, token: str, chat_id: int, tg_id: int, uname_key: str, is_admin_all: bool = False, edit_mid: Optional[int] = None):
        squads = self.cb["get_user_squads"](uname_key, is_admin_all and self._is_admin(tg_id))
        title = "🛡️ <b>ALL LIVE SQUADS (ADMIN)</b>" if is_admin_all else "🛡️ <b>MY ACTIVE SQUADS</b>"
        if not squads:
            txt = f"{title}\n━━━━━━━━━━━━━━━━━━━━━━\nNo active squads found. Tap <b>🚀 Launch Guild</b> to start!"
            kb = {
                "inline_keyboard": [
                    [{"text": "🚀 Launch New Guild", "callback_data": "menu:launch"}],
                    [{"text": "⬅️ Back", "callback_data": "adm:home" if is_admin_all else "menu:home"}],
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
                    f"• <b>{cname}</b> (<code>{cid}</code> · {reg})\n"
                    f"  🤖 Bots: <b>{alive}/{total_b}</b> | 🎮 Played: <b>{played}</b> | 🔥 Glory: <b>{w_glory:,}</b>"
                )
                btn_rows.append([{"text": f"⚙️ Manage {cname[:18]} (#{gid})", "callback_data": f"sq:view:{gid}"}])
            btn_rows.append([
                {"text": "🔄 Refresh", "callback_data": "adm:squads" if is_admin_all else "menu:squads"},
                {"text": "⬅️ Back", "callback_data": "adm:home" if is_admin_all else "menu:home"},
            ])
            txt = "\n".join(lines)
            kb = {"inline_keyboard": btn_rows}

        if edit_mid:
            await self.edit_msg(token, chat_id, edit_mid, txt, reply_markup=kb)
        else:
            await self.send_msg(token, chat_id, txt, reply_markup=kb)

    async def _send_squad_detail(self, token: str, chat_id: int, tg_id: int, uname_key: str, gid: str, edit_mid: Optional[int] = None):
        s = self.cb["get_single_squad"](uname_key, self._is_admin(tg_id), gid)
        if not s:
            txt = "⚠️ Squad not found or stopped."
            kb = {"inline_keyboard": [[{"text": "⬅️ Back to Squads", "callback_data": "menu:squads"}]]}
            if edit_mid:
                await self.edit_msg(token, chat_id, edit_mid, txt, reply_markup=kb)
            else:
                await self.send_msg(token, chat_id, txt, reply_markup=kb)
            return

        bot_lines = []
        for b in s.get("bots", []):
            ic = "⏸️" if b["paused"] else ("🟢" if "MATCH" in b["status"] or "ONLINE" in b["status"] or "TEAM" in b["status"] else "🟡")
            bot_lines.append(
                f"{ic} <code>{self._esc(b['nickname'])}</code> | UID: <code>{b['uid']}</code> | <b>{self._esc(b['status'])}</b>"
            )
        bots_txt = "\n".join(bot_lines) or "No bots"

        txt = (
            f"⚙️ <b>SQUAD CONTROL — #{self._esc(gid)}</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🏰 <b>Guild:</b> {self._esc(s['clan_name'])} (<code>{s['clan_id']}</code>)\n"
            f"🌍 <b>Region:</b> {s['region']} | 🏆 <b>Matches Played:</b> {s['matches_played']}\n"
            f"🔥 <b>Weekly Glory:</b> {s['weekly_glory']:,} (+{s['weekly_gained']:,} gained)\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🤖 <b>Squad Bots:</b>\n{bots_txt}"
        )
        kb = {
            "inline_keyboard": [
                [
                    {"text": "⏯️ Pause / Resume", "callback_data": f"sq:act:toggle_pause:{gid}"},
                    {"text": "🔄 Restart Bots", "callback_data": f"sq:act:restart:{gid}"},
                ],
                [
                    {"text": "📄 Export Bots TXT", "callback_data": f"sq:export:{gid}"},
                    {"text": "🗑️ Delete Squad", "callback_data": f"sq:act:delete:{gid}"},
                ],
                [
                    {"text": "🔄 Refresh Status", "callback_data": f"sq:view:{gid}"},
                    {"text": "⬅️ Back", "callback_data": "menu:squads"},
                ],
            ]
        }
        if edit_mid:
            await self.edit_msg(token, chat_id, edit_mid, txt, reply_markup=kb)
        else:
            await self.send_msg(token, chat_id, txt, reply_markup=kb)

    async def _broadcast_to_all(self, token: str, message_text: str) -> int:
        try:
            self.cb["create_notice"]("Admin Broadcast", message_text)
        except Exception:
            pass
        users = self.cb["load_users"]()
        tg_ids = [int(v["tg_id"]) for v in users.values() if v.get("tg_id")]
        sent = 0
        for tid in tg_ids:
            res = await self.send_msg(
                token,
                tid,
                f"📢 <b>ANNOUNCEMENT — r4advai GLORY</b>\n━━━━━━━━━━━━━━━━━━━━━━\n{self._esc(message_text)}",
            )
            if res:
                sent += 1
            await asyncio.sleep(0.05)
        return sent
