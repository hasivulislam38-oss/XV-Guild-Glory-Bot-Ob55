# XV Guild Glory Bot OB55 — Deployment Guide

---

## 1. VPS Deployment (Ubuntu / Debian)

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y git python3 python3-pip python3-venv screen

git clone https://github.com/memevaiya2O/XV-Guild-Glory-Bot-Ob55.git
cd XV-Guild-Glory-Bot-Ob55

python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### Run (24/7 Background)

```bash
screen -S xvglory
source venv/bin/activate
python app.py
```

*(Detach screen: press `Ctrl + A`, then `D`. Re-attach anytime: `screen -r xvglory`)*

Open in browser: `http://YOUR_VPS_IP:20000`

*(If firewall is active, allow port `20000`: `sudo ufw allow 20000/tcp`)*

---

## 2. Railway Deployment

1. Log in to [Railway](https://railway.app) and click **New Project** → **Deploy from GitHub repo**.
2. Select **`memevaiya2O/XV-Guild-Glory-Bot-Ob55`**.
3. Open your service **Settings**:
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `python app.py`
4. Go to **Settings → Networking** and click **Generate Domain** (the app automatically binds to Railway's `$PORT` environment variable, or `20000` by default).
5. *(Recommended for persistent data across redeploys)* Go to **Volumes** → **Add Volume** and mount it at:
   ```text
   /app/data
   ```
6. Open your generated Railway URL in the browser and complete your one-time Admin Email & Password setup.

---

## 3. Termux Deployment (Android)

Install **Termux** (from F-Droid / GitHub release, not Play Store) and run:

```bash
pkg update && pkg upgrade -y
pkg install -y git python rust binutils clang openssl libffi build-essential

git clone https://github.com/memevaiya2O/XV-Guild-Glory-Bot-Ob55.git
cd XV-Guild-Glory-Bot-Ob55

pip install --upgrade pip setuptools wheel
pip install -r requirements.txt
```

### Run on Termux

```bash
termux-wake-lock
python app.py
```

Open in your phone browser: `http://127.0.0.1:20000`

### Gop Gop By t.me/ImagineCC 
