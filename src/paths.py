import os

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(ROOT_DIR, "src")
WEB_DIR = os.path.join(SRC_DIR, "web")
TEMPLATES_DIR = os.path.join(WEB_DIR, "templates")
ASSETS_DIR = os.path.join(WEB_DIR, "assets")
DATA_DIR = os.path.join(ROOT_DIR, "data")
TEAMS_DIR = os.path.join(DATA_DIR, "teams")

ACCOUNTS_FILE = os.path.join(DATA_DIR, "accounts.json")
TOKEN_CACHE_FILE = os.path.join(DATA_DIR, "token_cache.json")
DEVICES_FILE = os.path.join(DATA_DIR, "devices.json")
GLORY_FILE = os.path.join(DATA_DIR, "glory.json")
CLAN_HISTORY_FILE = os.path.join(DATA_DIR, "clan_history.json")
CLAN_STATE_FILE = os.path.join(DATA_DIR, "clan_state.json")
ADMIN_AUTH_FILE = os.path.join(DATA_DIR, "admin_auth.json")

for _d in (DATA_DIR, TEAMS_DIR, TEMPLATES_DIR, ASSETS_DIR):
    os.makedirs(_d, exist_ok=True)
