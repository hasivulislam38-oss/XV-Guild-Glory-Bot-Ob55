# -*- coding: utf-8 -*-
"""
r4advai GLORY — Full Async Telegram Bot Engine (Zero External Dependencies, Pure aiohttp)
Integrated directly with Web Dashboard, Admin Panel, Credit/Redeem System & BR Engine.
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
        self.cb = callbacks  # Bridge callbacks into app.py state & functions
        self.task: Optional[asyncio.Task] = None
        self.running: bool = False
        self.bot_info: Optional[dict] = None
        self.last_error: Optional[str] = None
        self.started_at: Optional[float] = None
        self.processed_updates: int = 0
        self.offset: int = 0

        # Conversational states per user_id: {"action": ..., "data": ...}
        self.user_states: Dict[int, dict] = {}
        # Launch draft per user_id: {"region": "BD", "count": 4}
        self.launch_drafts: Dict[int, dict] = {}

    # ==================== CONFIG PERSISTENCE ====================
    def load_config(self) -> dict:
        default_cfg = {
            "bot_token": os.environ.get("TG_BOT_TOKEN", ""),
            "admin_ids": [],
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
                # Normalize admin_ids to list of ints
                raw_ids = merged.get("admin_ids", [])
                clean_ids = []
                if isinstance(raw_ids, str):
                    raw_ids = [x.strip() for x in raw_ids.replace(";", ",").split(",") if x.strip()]
                if isinstance(raw_ids, list):
                    for x in raw_ids:
                        s = str(x).strip()
                        if s.lstrip("-").isdigit():
                            clean_ids.append(int(s))
                merged["admin_ids"] = list(dict.fromkeys(clean_ids))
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
            # Keep existing token if masked placeholder passed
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
        return {
            "running": bool(self.running and self.task and not self.task.done()),
            "bot_info": self.bot_info,
            "has_token": bool(tok),
            "masked_token": masked,
            "admin_ids": cfg.get("admin_ids", []),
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

        # Validate token with getMe
        ok, me_or_err = await self._api_call(token, "getMe", {})
        if not ok or not isinstance(me_or_err, dict):
            self.last_error = str(me_or_err or "Invalid Telegram Bot Token")
            return False, self.last_error

        # Clear any existing webhook so getUpdates works cleanly
        await self._api_call(token, "deleteWebhook", {"drop_pending_updates": False})

        # Set bot commands menu
        await self._api_call(token, "setMyCommands", {
            "commands": [
                {"command": "start", "description": "Start bot & claim 4 free bonus credits"},
                {"command": "launch", "description": "Launch BR Rank Glory Squad"},
                {"command": "squads", "description": "Manage live guilds & bots"},
                {"command": "redeem", "description": "Redeem coupon code for credits"},
                {"command": "wallet", "description": "Check credits balance & profile"},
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
            # Fallback plain text if HTML failed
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
                    {"offset": self.offset, "timeout": 25, "allowed_updates": ["message", "callback_query"]},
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
            if "message" in upd:
                await self._on_message(token, upd["message"])
            elif "callback_query" in upd:
                await self._on_callback(token, upd["callback_query"])
        except Exception as e:
            self._log(f"[TELEGRAM HANDLER ERR] {e}", "error")

    # ==================== USER & ADMIN HELPERS ====================
    def _is_admin(self, tg_id: int) -> bool:
        cfg = self.load_config()
        return int(tg_id) in cfg.get("admin_ids", [])

    def _ensure_tg_user(self, from_user: dict) -> Tuple[str, dict, bool, int]:
        """
        Ensures a unified user record exists in users.json for this Telegram user.
        Returns (username_key, user_dict, bonus_just_claimed, bonus_amount).
        """
        tg_id = int(from_user.get("id", 0))
        tg_uname = str(from_user.get("username") or "").strip()
        first_name = str(from_user.get("first_name") or "User").strip()

        users = self.cb["load_users"]()
        cfg = self.load_config()
        bonus_amt = int(cfg.get("start_bonus", 4))

        # Check if any existing user already linked this tg_id
        uname_key = None
        for k, v in users.items():
            if int(v.get("tg_id") or 0) == tg_id:
                uname_key = k
                break

        just_claimed = False
        if not uname_key:
            uname_key = f"tg_{tg_id}"
            raw_pw = "r4-" + secrets.token_hex(3)
            users[uname_key] = {
                "password": self.cb["hash_password"](raw_pw),
                "web_plain_hint": raw_pw,
                "is_admin": False,
                "credits": bonus_amt,
                "bonus_claimed": True,
                "tg_id": tg_id,
                "tg_username": tg_uname,
                "tg_name": first_name,
                "guilds": [],
                "created": time.time(),
            }
            just_claimed = True
            self.cb["save_users"](users)
            self._log(f"[TELEGRAM] New user {first_name} ({tg_id}) registered with +{bonus_amt} free bonus credits!", "info")
        else:
            u = users[uname_key]
            changed = False
            if u.get("tg_username") != tg_uname:
                u["tg_username"] = tg_uname
                changed = True
            if u.get("tg_name") != first_name:
                u["tg_name"] = first_name
                changed = True
            if not u.get("bonus_claimed"):
                u["credits"] = int(u.get("credits", 0)) + bonus_amt
                u["bonus_claimed"] = True
                just_claimed = True
                changed = True
            if changed:
                self.cb["save_users"](users)

        return uname_key, users[uname_key], just_claimed, bonus_amt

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
        role_badge = "👑 <b>ADMIN</b>" if self._is_admin(tg_id) else "⚡ <b>PRO MEMBER</b>"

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
                    {"text": "📢 Broadcast Notice", "callback_data": "adm:broadcast"},
                    {"text": "⚙️ Bonus & Pricing", "callback_data": "adm:pricing"},
                ],
                [{"text": "⬅️ Back to Main Menu", "callback_data": "menu:home"}],
            ]
        }

    def _admin_home_text(self) -> str:
        st = self.cb["get_admin_stats"]()
        cfg = self.load_config()
        return (
            f"👑 <b>r4advai MASTER ADMIN PANEL</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"👥 <b>Total Users:</b> {st['total_users']} | 💰 <b>User Credits:</b> {st['total_credits']}\n"
            f"🤖 <b>Bots Online:</b> {st['online_bots']} / {st['total_bots']}\n"
            f"🎮 <b>Live Matches:</b> {st['active_matches']} | 🏆 <b>Total Played:</b> {st['total_matches']}\n"
            f"🔥 <b>Live Weekly Glory:</b> {st['total_glory']:,}\n"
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

        uname_key, u, just_claimed, bonus_amt = self._ensure_tg_user(from_user)

        # Cancel any pending input on /cancel or commands
        if text.lower() in ("/cancel", "cancel", "❌ cancel"):
            self.user_states.pop(tg_id, None)
            await self.send_msg(token, chat_id, "✅ Action cancelled.", reply_markup=self._main_menu_kb(tg_id))
            return

        # Command shortcuts even if in state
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

            if cmd == "/id":
                await self.send_msg(token, chat_id, f"🆔 Your Telegram UID: <code>{tg_id}</code>")
                return

            if cmd == "/wallet":
                await self._send_wallet(token, chat_id, tg_id, uname_key, u)
                return

            if cmd == "/launch":
                # Support direct `/launch 3101807266 BD 4`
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

        # Handle conversational state inputs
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

            if act == "adm_mkcoupon" and self._is_admin(tg_id):
                # Expect: "<credits> [count] [custom_code]"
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

        # Default fallback -> show main menu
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

        uname_key, u, just_claimed, bonus_amt = self._ensure_tg_user(from_user)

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
            # sq:act:<action>:<gid>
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
                    lines.append(f"• <code>{self._esc(k)}</code> — <b>{v.get('credits', 0)} Cr</b>{tgu}")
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
                    body = "\n".join(f"<code>[{self._esc(l.get('time',''))}]</code> {self._esc(l.get('msg',''))[:90]}" for l in logs)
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
                # Refund credits automatically if generation completely failed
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
        squads = self.cb["get_user_squads"](uname_key, is_admin_all or self._is_admin(tg_id) and is_admin_all)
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
        # Also save as site-wide notice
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
