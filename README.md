# r4advai GLORY V3 — Web Dashboard + Telegram Bot Automation System

Complete **Free Fire OB55 BR Rank Glory Automation** with both a **Modern Web Dashboard** and a **Full-Featured Telegram Bot** running side-by-side in a single Python server (`app.py`).

## Key Features
- **Unified Web + Telegram System:** Both the Web Dashboard and Telegram Bot share the same live engine, user credits, redeem codes, and active squads.
- **Force-Join Channel & Auto-Revocation:** Require users to join one or more Telegram channels before using the bot or claiming the free 4-credit bonus. If a user leaves the channel later, the bot automatically revokes/locks their access (and pauses their active bots) until an Admin restores their access via Web Admin or Telegram `/admin`!
- **Free Start Bonus (`4 Credits`):** When any user joins the required channel(s) and starts the Telegram Bot (`/start`) or registers on Web, they automatically receive **4 Free Bonus Credits** (enough for 1 Full Squad of 4 Bots).
- **Flexible Squad Pricing:** `1 Credit = 1 Bot` (`4 Credits = Full 4-Bot Squad`), customizable anytime from Web Admin or Telegram Admin.
- **Redeem / Coupon System:** Generate random or custom redeem codes (e.g., `r4advai-VIP100`) from the Web Admin Panel or Telegram `/admin` menu; redeemable in both Telegram (`/redeem`) and Web Dashboard.
- **Live Bot Connection from Web Admin:** Connect or change your `@BotFather` token and set **Admin Telegram UID(s)** directly inside `/admin-panel` — no server restart needed!
- **Full Control inside Telegram:**
  - **Users:** Launch Guilds (1–4 bots, all regions), view live guild glory, pause/resume/restart/delete squads, export bot credentials `.txt`, redeem codes, and view Web Dashboard login credentials (`/wallet`).
  - **Admins (by Telegram UID):** `/admin` opens the Master Control Center to create redeem codes, add/deduct user credits by Telegram UID or username, view all live squads, pause/resume/restart all bots, read live logs, broadcast notices, and tune bonus/pricing.

## Quick Start
```bash
pip install -r requirements.txt
python app.py
```

### Default Web Access
- **User Dashboard / Login:** `http://localhost:20000/`
- **Master Admin Panel:** `http://localhost:20000/admin-panel`
- **Default Admin Username:** `admin`
- **Default Admin Password:** `r4advai` (or set `ADMIN_PASSWORD` env var)

### Connecting Telegram Bot
1. Open `/admin-panel` and log in with password `r4advai`.
2. In **Telegram Bot Connection & Admin UID Setup**:
   - Paste your **Bot Token** from `@BotFather`.
   - Enter your numeric **Telegram UID** (send `/id` to the bot to check your UID).
   - Click **Save & Connect Bot** — the bot goes **ONLINE** immediately!
