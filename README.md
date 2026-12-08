# r4advai GLORY V3 — Web Control Center + Pure User Telegram Bot

Complete **Free Fire OB55 BR Rank Glory Automation** featuring a private **Web Admin & User Control Center** alongside a **100% Clean, User-Only Telegram Bot** (`app.py` + `tg_bot.py`).

## Key Highlights
- **100% Zero Web Link Exposure inside Telegram:** The Telegram Bot handles users only — it contains **no admin menus** and **never sends or reveals** any Web URL, Render link, Railway link, or server IP.
- **Independent Bot ON / OFF Power Switch:** Turn the Telegram Bot **ON** or **OFF** anytime from your Web `/admin-panel`. Turning the Telegram Bot OFF only disconnects Telegram polling — your **Web Server and all active Free Fire BR Squad Bots keep running 24/7 uninterrupted!**
- **Anti-Cheat Referral System (`/refer`):**
  - Users get a personal Telegram invite link (`https://t.me/YourBot?start=ref_UID`) and a 1-tap Telegram Share button.
  - Control **Referral ON/OFF** and **Credits Per Referral** live from the Web Admin Panel!
  - Anti-cheat protection: Referral credits are rewarded **only once per brand-new user**, and **only after** the invited friend joins your Force-Join channel(s).
- **Force-Join Channel & Auto-Revoke on Leave:**
  - Users must join your required Telegram channel(s) before using the bot or claiming the **4 Free Start Bonus Credits**.
  - Leaving the channel automatically revokes/locks their bot access (and pauses their active bots) until you click **Unlock** in your Web Admin Panel!
- **Redeem / Coupon System:** Generate custom or random redeem codes from `/admin-panel`; users redeem them directly inside Telegram (`/redeem`).

## Quick Start
```bash
pip install -r requirements.txt
python app.py
```

### Private Web Admin Access
- **Admin Panel Path:** `/admin-panel`
- **Default Admin Password:** `r4advai` (or set `ADMIN_PASSWORD` environment variable)
