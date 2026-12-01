# ECMT College Attendance Automation — Template

Automatically tracks your `ecmt.fedena.com` attendance every morning (~5:20 AM IST), calculates exact 75% recovery plans and safe-to-skip days (including **Today's Verdict**), sends a daily Telegram report, and updates an AES-256-GCM encrypted mobile dashboard on Vercel — **100% free, zero laptop or Termux required.**

Works automatically for **any ECMT Fedena student** (auto-discovers your Student ID, subjects, timetable CSV, calendar holidays, and notices).

## 5-Minute Setup (Phone Browser Only)

### 1. Create Your Own Private Repo
Tap **Use this template → Create a new repository**, name it `college-attendance-tracker`, and set visibility to **Private** (important so your personal attendance data stays private).

### 2. Create Your Telegram Bot
1. In Telegram, search **`@BotFather`** (verified blue check), tap **Start**, and send `/newbot`.
2. Copy your **Bot Token**, open your new bot's link, and tap **Start** (send `hi`).
3. Open `https://api.telegram.org/bot<YOUR_BOT_TOKEN>/getUpdates` in your browser and copy the `"id"` number inside `"chat":{"id":...}`.

### 3. Add 5 GitHub Secrets
In your new **Private** repo, go to **Settings → Secrets and variables → Actions → New repository secret** and add:
- `FEDENA_USERNAME` — Your ECMT Fedena username
- `FEDENA_PASSWORD` — Your ECMT Fedena password
- `TELEGRAM_BOT_TOKEN` — Token from `@BotFather`
- `TELEGRAM_CHAT_ID` — Your Telegram chat ID number
- `DASHBOARD_PASSPHRASE` — Any private password you choose to unlock your dashboard

### 4. Run Once & Deploy Dashboard
1. Go to **Actions → Daily College Attendance Tracker → Run workflow**. Your first Telegram report arrives in ~45 seconds.
2. Go to **vercel.com** → Sign in with GitHub → **Add New Project** → import your private repo → set **Root Directory** to `dashboard` → **Deploy**.
3. Open your Vercel link, enter your `DASHBOARD_PASSPHRASE`, and tap **Add to Home Screen**.
