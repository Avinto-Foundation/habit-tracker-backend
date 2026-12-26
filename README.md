# Social Habit Tracker: Backend

A web app where friends build habits together. Users track daily habits, keep their streaks alive, see their squad's check-ins live, react to them and nudge friends who are slipping. Friends can also join challenges with optional money pledges (test mode only).

This repo is the **Django REST API**. The web app lives in [habit-tracker-frontend](https://github.com/Avinto-Foundation/habit-tracker-frontend).

> **Status:** 🚧 Sprint 2 done (accounts, habits & streaks, profile, friends, Docker). Sprint 3 (squads & social) in progress. Items marked *(planned)* are not built yet.

AMPW Capstone Project · 28 Oct 2026 to 4 Jan 2027 · Student: Samikshya Adhikari · Supervisor: Prayusha Giri

## Features

**Done**
- [x] Sign up & login (email + password, JWT with "Remember me"), Google sign-in, password reset by email
- [x] Habits with flexible schedules (every day / specific days / times per week), archive and delete
- [x] Check-ins for today or yesterday with notes; time-zone-aware streaks, completion rate and month calendar
- [x] Today overview (everything for the home page in one request)
- [x] Profile: bio, profile photo (resized, location data removed), change password
- [x] Friends: search people, friend requests, friends list, unfriend
- [x] Privacy: per-habit visibility (friends / only me); friends see each other's shared habits and streaks
- [x] Squads: private groups of 2–10 friends, invites (accept / decline), members' shared habits and streaks
- [x] Personal invite links: people who sign up through your link get a friend request from you
- [x] Activity feed: check-ins and streak milestones from you, your friends and squad mates
- [x] Reactions on feed items (🔥 👏 💪 ❤️) and nudges to friends / squad mates who haven't finished today
- [x] Live updates over WebSockets: new check-ins, reactions and nudges appear without reloading
- [x] Docker: database + API + web app with one command
- [x] In-app notifications (friend requests, squad invites, reactions, nudges)
- [x] Daily reminder emails and inviting friends by email
- [x] Browser push notifications (Web Push) for notifications and reminders
- [x] Squad challenges with a live leaderboard and results
- [x] Money pledges on challenges with eSewa (**test mode only**: sandbox, no real money)
- [x] GitHub integration: a habit checks itself in when you push to GitHub
- [x] Points, levels and badges
- [x] Roles (member / moderator / admin), reporting, and an admin area (reports, users, stats)

**Planned**
- [x] Premium (eSewa **test mode only**): monthly / yearly, removes the free limits
- [ ] Deployment *(Sprint 4)*

## Tech stack

| Area | Tool |
|---|---|
| Language | Python 3.12+ |
| Framework | [Django](https://www.djangoproject.com) + [Django REST Framework](https://www.django-rest-framework.org) |
| Database | [PostgreSQL](https://www.postgresql.org) |
| Auth | JWT (`djangorestframework-simplejwt`), Google ID token verification (`google-auth`) |
| API docs | Swagger / OpenAPI (`drf-spectacular`) |
| CORS | `django-cors-headers` |
| Config | `python-dotenv` |
| Images | [Pillow](https://python-pillow.org) (profile photos) |
| Containers | [Docker](https://www.docker.com) + Docker Compose |
| Real-time | [Django Channels](https://channels.readthedocs.io) + Daphne (ASGI), Redis in Docker (`channels-redis`) |
| Testing | [pytest](https://pytest.org) + `pytest-django` |

## Prerequisites

- Python **3.12 or newer** (check with `python --version`)
- PostgreSQL **15 or newer** running locally (check with `psql --version`)
- Git

## Getting started

```bash
# 1. Clone the repo
git clone https://github.com/Avinto-Foundation/habit-tracker-backend.git
cd habit-tracker-backend

# 2. Create and activate a virtual environment
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # macOS / Linux

# 3. Install dependencies
pip install -r requirements.txt

# 4. Create the database (in psql or pgAdmin)
#    CREATE DATABASE habit_tracker;

# 5. Create your environment file and fill in the values
copy .env.example .env         # macOS / Linux: cp .env.example .env

# 6. Run migrations and create an admin user
python manage.py migrate
python manage.py createsuperuser

# 7. Start the server
python manage.py runserver
```

| URL | What |
|---|---|
| http://localhost:8000/api/health/ | Health check (no login needed) |
| http://localhost:8000/api/docs/ | **Swagger UI** (interactive API docs) |
| http://localhost:8000/api/schema/ | OpenAPI schema (YAML) |
| http://localhost:8000/admin/ | Django admin |

## Run with Docker

Runs the database, this API and the React app together, with no local Python,
Node or PostgreSQL needed. You need [Docker Desktop](https://www.docker.com/products/docker-desktop/).

The frontend repo must be cloned **next to** this one:

```
Habit_Tracker/
  habit-tracker-backend/     <- run the commands here
  habit-tracker-frontend/
```

```bash
# 1. Create .env from .env.example and set at least SECRET_KEY and DB_PASSWORD
#    (DB_HOST/DB_PORT are set to the Docker database automatically).
#    Optional: habit-tracker-frontend/.env for VITE_GOOGLE_CLIENT_ID.

# 2. Build and start everything (first time takes a few minutes)
docker compose up --build

# 3. Create an admin user (in a second terminal)
docker compose exec backend python manage.py createsuperuser
```

| Service | Address |
|---|---|
| React app | http://localhost:5173 |
| API + Swagger | http://localhost:8000/api/docs/ |
| PostgreSQL (Docker) | `localhost:5433` (5433, so it doesn't clash with a local PostgreSQL on 5432) |
| Reminders, challenge results & GitHub | the `scheduler` service runs `send_reminders`, `check_pledges`, `check_premium`, `finish_challenges` and `sync_github` every 15 minutes (emails appear in `docker compose logs -f scheduler` unless SMTP is set in `.env`) |
| Redis (Docker) | inside Docker only, for live updates and the cache |

| Task | Command |
|---|---|
| Stop | `Ctrl+C`, or `docker compose down` |
| Run the backend tests | `docker compose run --rm backend pytest` |
| See the logs of one part | `docker compose logs -f backend` |
| Start again after changing code | `docker compose up --build` |
| Delete the Docker database too | `docker compose down -v` (removes all data in it) |

Notes:
- Ports 8000 and 5173 must be free: stop a local `runserver` / `npm run dev` first.
- The code is copied into the images, so after changing code run `up --build` again. For day-to-day coding, the normal setup above (venv + `runserver`) is quicker.
- The Docker database is separate from your local PostgreSQL: accounts made in one don't exist in the other.
- Don't use `$` in `.env` values: Docker Compose treats `$...` as a variable.

## Environment variables

Create a `.env` file in the project root. Never commit `.env`; only commit `.env.example`.

| Variable | Description | Example |
|---|---|---|
| `SECRET_KEY` | Django secret key (long random string) | `change-me` |
| `DEBUG` | Debug mode, `True` only in development | `True` |
| `ALLOWED_HOSTS` | Comma-separated hostnames | `localhost,127.0.0.1` |
| `DB_NAME` | PostgreSQL database name | `habit_tracker` |
| `DB_USER` | PostgreSQL user | `postgres` |
| `DB_PASSWORD` | PostgreSQL password | `your-password` |
| `DB_HOST` | Database host | `localhost` |
| `DB_PORT` | Database port | `5432` |
| `DATABASE_URL` | *(deployed)* One database address instead of the `DB_*` values, e.g. from Neon | `postgresql://user:pass@host/db?sslmode=require` |
| `CSRF_TRUSTED_ORIGINS` | *(deployed)* The backend's own https address, for the admin's login form | `https://api.example.com` |
| `RESEND_API_KEY` | *(optional)* Send emails through Resend's web API (use this when deployed: hosts block SMTP) | `re_…` |
| `MEDIA_STORAGE` | *(optional)* `files` (default, the `media/` folder) or `database` (photos kept in the database, for hosts that wipe their disk) | `database` |
| `JOBS_SECRET` | *(deployed)* Secret for `POST /api/jobs/run/`, which an outside scheduler calls. Empty = that address is off | a long random string |
| `CORS_ALLOWED_ORIGINS` | Frontend URL(s) allowed to call the API and open the live updates WebSocket | `http://localhost:5173` |
| `REDIS_URL` | *(optional)* Redis for live updates and the cache; empty keeps them in memory (Docker sets it) | `redis://localhost:6379/0` |
| `GOOGLE_CLIENT_ID` | OAuth Client ID from Google Cloud Console (same as frontend) | `1234-abc.apps.googleusercontent.com` |
| `FRONTEND_URL` | Frontend address, used for links in emails | `http://localhost:5173` |
| `EMAIL_BACKEND` | *(optional)* How emails are sent. Default prints them in the runserver terminal | `django.core.mail.backends.smtp.EmailBackend` |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | *(optional)* SMTP login, e.g. a Gmail address + App Password | `you@gmail.com` |
| `DEFAULT_FROM_EMAIL` | *(optional)* Sender shown on emails | `HabitSquad <you@gmail.com>` |
| `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` | *(optional)* Keys for push notifications, from `python manage.py generate_vapid_keys`. Empty = push off | `BHQx…` / `Wpn2…` |
| `VAPID_SUBJECT` | *(optional)* Contact for push services (`mailto:` or a URL) | `mailto:you@example.com` |
| `ESEWA_PRODUCT_CODE` / `ESEWA_SECRET_KEY` | *(optional)* eSewa test merchant. Default: eSewa's public sandbox values | `EPAYTEST` |
| `ESEWA_FORM_URL` / `ESEWA_STATUS_URL` | *(optional)* eSewa addresses; **must** be the sandbox (checked at start-up) | the sandbox defaults |
| `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` | *(optional)* A GitHub OAuth App's keys. Empty = connecting GitHub off | `Ov23li…` / `3f9a…` |
| `GITHUB_REDIRECT_URI` | *(optional)* The OAuth App's callback URL. Default: `FRONTEND_URL` + `/github/callback` | `http://localhost:5173/github/callback` |

**Emails in development:** by default nothing is really sent; emails (like password reset links) are printed in the terminal where `python manage.py runserver` is running. See `.env.example` to send real emails with Gmail.

## Deploying (free)

The live app runs on free plans: **Render** (this backend), **Neon** (PostgreSQL), **Resend** (email), **cron-job.org** (the regular jobs) and **Netlify** (the frontend, see its README). Every merge to `main` is deployed automatically.

| Part | Where | Why |
|---|---|---|
| Backend | Render free web service (`render.yaml`) | Runs Daphne: the API and live updates |
| Database | Neon free (1 GB, doesn't expire) | Render's free database is deleted after 30 days |
| Redis | not needed | One server process: live updates and the cache stay in its memory |
| Profile photos | the database (`MEDIA_STORAGE=database`) | Render's free disk is wiped on every deploy |
| Email | Resend's web API (`RESEND_API_KEY`) | Render blocks SMTP ports |
| Regular jobs | cron-job.org → `POST /api/jobs/run/` every 10 minutes | Free plans have no scheduler; the calls also keep the free server awake |

**1. Database (Neon).** Create a project (region: Singapore), copy its **connection string** (`postgresql://…?sslmode=require`).

**2. Backend (Render).** New → **Blueprint** → this repository. Render reads `render.yaml` and asks for the settings marked `sync: false`:

| Setting | Value |
|---|---|
| `DATABASE_URL` | Neon's connection string |
| `FRONTEND_URL`, `CORS_ALLOWED_ORIGINS` | The frontend's address, e.g. `https://habitsquad.example.com` |
| `ALLOWED_HOSTS` | The backend's own domain, if you add one (e.g. `api.example.com`); the `onrender.com` one is allowed already |
| `CSRF_TRUSTED_ORIGINS` | The backend's https address(es), e.g. `https://habitsquad-api.onrender.com` |
| `RESEND_API_KEY`, `DEFAULT_FROM_EMAIL` | From Resend, with a sender on your verified domain |
| `GOOGLE_CLIENT_ID`, `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `VAPID_*` | As in local development |

`SECRET_KEY` and `JOBS_SECRET` are made up by Render. The start command applies migrations, then starts Daphne. Create an admin with Render's **Shell**: `python manage.py createsuperuser`.

**3. Regular jobs (cron-job.org).** New cronjob: URL `https://<backend>/api/jobs/run/`, every **10 minutes**, method **POST**, header `Authorization: Bearer <JOBS_SECRET>` (copy it from Render → Environment). It runs `send_reminders`, `check_pledges`, `check_premium`, `finish_challenges` and `sync_github`; each only does what's due, so running often is safe.

**4. Outside services.** Add the frontend's address to Google's **Authorized JavaScript origins**, and set the GitHub OAuth App's homepage and callback (`<frontend>/github/callback`). eSewa stays in test mode (`ESEWA_MODE=sandbox`).

**Limits of the free plans:** if the jobs calls stop, Render puts the backend to sleep after 15 minutes and the next visit waits about a minute; Neon holds 1 GB; one small server, fine for a demo, not for many users.

## API documentation

Every endpoint is documented with Swagger/OpenAPI, including request body, responses and errors. Open **http://localhost:8000/api/docs/** while the server is running.

### Auth endpoints

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/auth/register/` | Create an account (optional `invite_code` from a friend's invite link) |
| POST | `/api/auth/login/` | Log in with email + password (+ optional `remember_me`), returns access + refresh tokens and the user |
| POST | `/api/auth/token/refresh/` | Get a new access token (and a new refresh token) |
| POST | `/api/auth/logout/` | Log out (blacklist refresh token) |
| POST | `/api/auth/google/` | Sign in / sign up with a Google ID token (201 if a new account was made, 200 if it already existed) |
| GET | `/api/auth/me/` | Get the logged-in user (needs an access token) |
| PATCH | `/api/auth/me/` | Update your own full name, username, time zone or bio |
| PUT | `/api/auth/me/avatar/` | Upload a profile photo (multipart, JPG/PNG/WebP, max 2 MB; saved as a 512 px WebP without hidden data) |
| DELETE | `/api/auth/me/avatar/` | Remove your profile photo |
| POST | `/api/auth/me/password/` | Change your password (needs the current one; logs out other devices) |
| POST | `/api/auth/password-reset/` | Email a one-time reset link (same answer whether or not the email exists; 5 per hour) |
| POST | `/api/auth/password-reset/confirm/` | Set a new password with the link's `uid` + `token`; logs out everywhere |

**Using tokens:** send the access token on every request as `Authorization: Bearer <access>`. Access tokens last 15 minutes; refresh tokens last 1 day (7 days with `remember_me`). Each refresh returns a new refresh token and blocks the old one. In Swagger, click **Authorize** and paste an access token.

### Habits & check-ins endpoints

All days are in **your profile's time zone**. You only ever see your own habits; someone else's habit id gives 404.

| Method | URL | What it does |
|---|---|---|
| GET | `/api/habits/` | Your active habits (`?archived=true` for archived ones) |
| POST | `/api/habits/` | Create a habit (only `name` is required) |
| GET | `/api/habits/<id>/` | One habit |
| PATCH | `/api/habits/<id>/` | Edit, archive (`{"archived": true}`) or change `visibility` |
| DELETE | `/api/habits/<id>/` | Delete for good, with its history |
| GET | `/api/habits/today/` | Everything for the Today page: habits due today, progress, streaks |
| GET | `/api/habits/<id>/stats/?month=YYYY-MM` | Current / longest streak, last-30-days %, total, week progress, month calendar |
| GET | `/api/habits/<id>/checkins/?from=&to=` | Check-ins (dates inclusive) |
| POST | `/api/habits/<id>/checkins/` | Check in for today, or yesterday with `{"date": "YYYY-MM-DD"}`. Safe to send twice (201 new, 200 already done) |
| PATCH | `/api/habits/<id>/checkins/<date>/` | Edit the note |
| DELETE | `/api/habits/<id>/checkins/<date>/` | Undo (today or yesterday only); also clears that day's count |
| POST | `/api/habits/<id>/count/` | One more `{"change": 1}` or one less `{"change": -1}` (today, or yesterday with `date`), for habits done several times a day. Returns `count`, `daily_goal`, `done` |

**Streak rules:** days the habit isn't scheduled don't count; weekly habits count weeks that met the goal; today isn't "missed" until it's over.

**Times a day:** a habit's `daily_goal` (1–50, default 1) says how many times a day it takes, with an optional `unit`, e.g. 8 `glasses` of water. Each tap on `/count/` adds one; the day is **checked in once the goal is reached** (and undone if it drops below), so streaks, challenges, points, reminders and the feed only count finished days, and the feed gets one post, not one per glass. Ticking it off in one go (or by GitHub) counts as the full goal. Habits with goal 1 work as before. The Today page shows each habit's `count`; stats show `count_today`.

### Friends endpoints

| Method | URL | What it does |
|---|---|---|
| GET | `/api/users/search/?q=` | Find people by username or name (min 2 characters; never by email). Each result says how you relate: `none`, `request_sent`, `request_received`, `friends` |
| GET | `/api/users/<username>/` | Someone's profile: their card and how you relate; **friends** also get `habits` (shared habits with streaks), others get `habits: null` |
| GET | `/api/friends/requests/` | Your pending requests: `incoming` and `outgoing` |
| POST | `/api/friends/requests/` | Send a request (`{"username": "..."}`); if they already asked you, you become friends at once. Max 20 per hour |
| POST | `/api/friends/requests/<id>/accept/` | Accept a request sent to you |
| POST | `/api/friends/requests/<id>/decline/` | Decline a request sent to you (silently deleted) |
| DELETE | `/api/friends/requests/<id>/` | Cancel a request you sent |
| GET | `/api/friends/` | Your friends, sorted by name |
| DELETE | `/api/friends/<id>/` | Unfriend (either person can; silent) |

Other people are only ever shown as a "card": name, @username, photo and bio. Emails are never shown.

### Invite links

Bring friends who aren't on HabitSquad yet. Nobody becomes friends without saying yes: signing up through a link (email or Google, with `invite_code`) gives the new user a **friend request** from the inviter to accept or decline.

| Method | URL | What it does |
|---|---|---|
| GET | `/api/invite-link/` | Your personal link (`code` + `url`), made the first time |
| POST | `/api/invite-link/reset/` | Make a new link; the old one stops working |
| POST | `/api/invite-link/email/` | Email your link to someone (`{"email"}`). Same answer whether or not they have an account; not your own email. Max 10 per hour |
| GET | `/api/invites/<code>/` | **No login needed:** whose link it is (their card). Logged in, also how you relate (`self`, `none`, `request_sent`, `request_received`, `friends`). Max 60 per hour |
| POST | `/api/invites/<code>/accept/` | Become friends with the inviter (any pending request between you turns into the friendship) |
| POST | `/api/invites/<code>/decline/` | Say no: removes their pending request to you (silent; never unfriends) |

### Squads endpoints

Private groups of 2–10 people. Only members can see a squad (anyone else gets 404). You can be in as many squads as you like.

| Method | URL | What it does |
|---|---|---|
| GET | `/api/squads/` | Your squads, with member count and your role (`owner` / `member`) |
| POST | `/api/squads/` | Create a squad (`name`, optional `icon`, `description`); you become the owner |
| GET | `/api/squads/<id>/` | The squad page: members with their shared habits, streaks and done-today; pending invites |
| PATCH | `/api/squads/<id>/` | Edit (owner only) |
| DELETE | `/api/squads/<id>/` | Delete for everyone (owner only) |
| POST | `/api/squads/<id>/invites/` | Invite a **friend** (`{"username": "..."}`, owner only, max 30 per hour). Members + pending invites can't go over 10 |
| DELETE | `/api/squads/<id>/invites/<invite_id>/` | Cancel an invite (owner only) |
| GET | `/api/squads/invites/` | Squad invites sent to you |
| POST | `/api/squads/invites/<id>/accept/` | Join the squad |
| POST | `/api/squads/invites/<id>/decline/` | Say no (silently) |
| POST | `/api/squads/<id>/leave/` | Leave. If the owner leaves, the longest member takes over; the last one out deletes the squad |
| DELETE | `/api/squads/<id>/members/<username>/` | Remove a member (owner only, silent) |

### Activity feed

| Method | URL | What it does |
|---|---|---|
| GET | `/api/feed/` | Newest first, 20 at a time (follow `next`): check-ins from you, your friends and squad mates, with the streak after each and a `milestone` at 7 / 30 / 100 / 365 days (4 / 12 / 52 weeks) |
| GET | `/api/feed/?squad=<id>` | Only that squad's members (404 if you're not in it) |

Checking in adds an item; undoing the check-in removes it. Only shared (`friends`) habits that aren't archived appear, and notes are never shown. Making a habit private later hides its past activity too.

### Reactions & nudges

| Method | URL | What it does |
|---|---|---|
| PUT | `/api/feed/<id>/reaction/` | React with `fire` 🔥, `clap` 👏, `strong` 💪 or `heart` ❤️ (one per person per item; a new emoji replaces yours). Returns the new counts. Max 120/hour |
| DELETE | `/api/feed/<id>/reaction/` | Remove my reaction |
| GET | `/api/feed/<id>/reactions/` | Who reacted, with which emoji |
| POST | `/api/nudges/` | `{"username", "message"}` with `keep_going` / `you_got_this` / `dont_break_streak`. Max 30/hour |
| GET | `/api/nudges/` | Nudges I received in the last 7 days |

Each feed item has `reactions` (count per emoji) and `my_reaction`. You can't react to your own check-ins, or to items you can't see in your feed.

You can nudge **friends and squad mates** once per person per day (their day, in their time zone), and only while they still have a **shared habit due today that isn't done**. Private habits never count. Profiles and squad members have `can_nudge` and `nudged_today` for the Nudge button.

### Live updates (WebSockets)

| Method | URL | What it does |
|---|---|---|
| POST | `/api/ws-ticket/` | A one-time ticket (works once, within 30 seconds). Max 120/hour |
| WebSocket | `ws://localhost:8000/ws/?ticket=<ticket>` | Live updates for the logged-in person |

The app asks for a ticket and then opens the socket. The login token is never put in the address (addresses end up in logs). A missing, used or expired ticket closes the socket with code `4401`; only the frontend's address (`CORS_ALLOWED_ORIGINS`) may connect.

Messages are JSON `{"type": ..., "data": ...}`, sent only after the change is saved:

| Type | Data | Who gets it |
|---|---|---|
| `feed.created` | a feed item | the person, their friends and squad mates (shared habits only) |
| `feed.deleted` | `{"id"}` | the same people (a check-in was undone) |
| `reactions.updated` | `{"id", "reactions"}` | everyone who can see the item |
| `nudge.received` | a nudge | only the person nudged |
| `notification.created` | a notification | only the person it's for |
| `notification.deleted` | `{"id", "read"}` | the same (e.g. a request was cancelled or a reaction removed) |
| `notifications.read` | `{"ids"}` | the same (so their other tabs update) |
| `challenge.progress` | `{"challenge", "username", "progress"}` | the challenge's squad members (someone's days done changed) |

Send `{"type": "ping"}` to check the connection (answer: `{"type": "pong"}`).

`manage.py runserver` serves WebSockets too (through Daphne). Without `REDIS_URL` live updates stay in that one process's memory, which is fine for development; Docker uses Redis. If sending fails, the request still succeeds: people just see the change on their next reload.

### Notifications

| Method | URL | What it does |
|---|---|---|
| GET | `/api/notifications/` | My notifications from the last 30 days, newest first, 20 at a time (cursor) |
| GET | `/api/notifications/unread-count/` | `{"count": n}` for the bell |
| POST | `/api/notifications/<id>/read/` | Mark one as read |
| POST | `/api/notifications/read-all/` | Mark all as read |

Types: `friend_request`, `friend_accepted`, `squad_invite`, `reaction`, `nudge`, `challenge_created`, `challenge_ended`, `badge_earned`. `actor` is `null` when the notification comes from the app itself (a challenge result, a badge). Each comes with ready-made `text` (e.g. "Aarav Shrestha reacted 🔥 to your check-in: Run") and a `link` (a page of the app, e.g. `/friends`). A notification is linked to what it's about, so it disappears with it: cancelled, declined or accepted requests and invites, removed reactions, undone check-ins. Declines, removals, unfriending and leaving never make a notification. Run `python manage.py delete_old_notifications` once a day (e.g. cron) to delete ones older than 30 days; until then they're just hidden.

### Points, levels and badges

| Method | URL | What it does |
|---|---|---|
| GET | `/api/badges/` | My `points`, `level`, `level_points` (where it started), `next_level_points` (`null` at level 10) and every badge with `earned` / `earned_at` |

**Points:** 10 per check-in (by hand or from GitHub) and 50 per completed challenge. They're worked out from history, so undoing a check-in takes its points away. **Levels:** 1 = 0 · 2 = 100 · 3 = 250 · 4 = 500 · 5 = 1,000 · 6 = 2,000 · 7 = 3,500 · 8 = 5,000 · 9 = 7,500 · 10 = 10,000 points.

**Badges** (earned once and kept, each with a `badge_earned` notification): 🌱 First step (first check-in) · 🔥 On fire / ⚡ Unstoppable / 💯 Century (7 / 30 / 100-day streak on a habit) · 📅 Week warrior (a "times per week" goal met 4 weeks in a row) · 🏗️ Habit builder (50 check-ins) · 🤝 Friendly (first friend) · 👥 Squad up (create or join a squad) · 📣 Cheerleader (10 reactions) · 🏆 Challenger (complete a challenge) · 💻 Coder (a check-in from GitHub). The list lives in `badges/catalog.py`.

Profiles (`GET /api/users/<username>/`) include `achievements` (points, level, earned badges) for friends, squad mates and yourself, `null` for others, like `habits`. After deploying, run `python manage.py award_badges` once: it gives existing users the badges their history already earned, without notifications (safe to run again).

### Challenges

| Method | URL | What it does |
|---|---|---|
| GET | `/api/squads/<id>/challenges/` | A squad's challenges, newest start first, with `status` and `me` (my place) |
| POST | `/api/squads/<id>/challenges/` | Start one: `{"name", "start_date", "days", "goal_days"?, "habit"?}`. Any member; the others get a notification. Max 5 going at once per squad, 20 new per hour |
| GET | `/api/challenges/<id>/` | One challenge with its leaderboard and `can_join` / `can_leave` / `can_cancel` |
| DELETE | `/api/challenges/<id>/` | Cancel it (whoever started it, before the start) |
| POST | `/api/challenges/<id>/join/` | Join with one of my habits: `{"habit": id}` (until the end of the start day) |
| POST | `/api/challenges/<id>/leave/` | Leave (before the start) |
| GET | `/api/challenges/mine/` | My challenges going on (first) or coming up, for the Today page |

A challenge is a goal over fixed dates in a squad: it starts today or up to 30 days ahead, lasts 3–60 days, and the goal is a number of those days (default: all). Each person joins with **one of their own habits**; their progress is the number of challenge days with a check-in on it. Dates are each person's own days (their time zone), so `status` (`upcoming` / `active` / `finished`) is for whoever is looking. On the leaderboard a **private** habit's name is hidden from others. Leaving or being removed from the squad drops you from its challenges that haven't started.

**Results:** `python manage.py finish_challenges` (every 15 minutes, like reminders) decides each person's result once the day **after** the last day is over for them (the last day can still be ticked off then, like any "yesterday"): `completed` if they reached the goal, with the days done. Results are then fixed, and each person gets a `challenge_ended` notification (and push). Only members of the squad can see its challenges (404 for anyone else).

### Pledges (eSewa, test mode only)

| Method | URL | What it does |
|---|---|---|
| POST | `/api/challenges/<id>/pledge/` | Pledge `{"amount"}` (Rs 100–5,000) once you've joined, until the end of the start day. Returns a pending pledge and the eSewa form to send. Max 20 per hour |
| GET | `/api/challenges/<id>/pledge/` | My latest pledge on it, or `null` |
| POST | `/api/pledges/esewa/verify/` | `{"transaction_uuid", "data"?}` when eSewa sends the person back: the payment counts only if **eSewa's status check** says it's complete for the right amount. Max 60 per hour |

Challenges also show `cause` (chosen when starting it: `education`, `clean_water`, `animals`, `trees`), `total_pledged` (pledges of the people in it), each person's `pledged`, and my `my_pledge` / `can_pledge`.

**The money:** paid up front. Complete the challenge, leave it before the start, or have it cancelled (or its squad deleted) → **refund due**: eSewa's sandbox has no refund API, so an admin pays it back and marks it (Admin → Pledges → "I've paid these back"). **Leave and join again before the start** → a refund-due pledge is **paid** (in play) again; once an admin has paid it back, you can't rejoin that challenge. Don't complete it → **forfeited** to the cause (recorded only). Statuses: `pending`, `paid`, `failed`, `refund_due`, `refunded`, `forfeited`. The result notification says what happens to the money. `python manage.py check_pledges` (every 15 minutes) asks eSewa about payments still waiting, e.g. when the tab was closed after paying; after 2 days they count as not paid.

**Test mode only:** the server refuses to start unless both eSewa addresses are eSewa's sandbox. The sandbox values are the defaults, so nothing needs setting up. To pay on eSewa's test page use a test eSewa ID `9806800001` (to `9806800005`) with password `Nepal@123`; if it asks for a code, use the one the sandbox shows (MPIN `1122` is for eSewa's app). These come from eSewa's developer docs (developer.esewa.com.np): check there if they stop working.

### Premium (eSewa, test mode only)

| Method | URL | What it does |
|---|---|---|
| GET | `/api/premium/` | My plan: `is_premium`, `premium_until`, `limits` (what I use; `limit` is `null` with Premium), `free_limits` and the `plans` |
| POST | `/api/premium/buy/` | Buy `{"plan": "monthly" \| "yearly"}`: returns a pending payment and the eSewa form to send. Max 20 per hour |
| POST | `/api/premium/esewa/verify/` | `{"transaction_uuid", "data"?}` when eSewa sends the person back (to `/premium/<uuid>/done` or `/failed` in the frontend): counts only if **eSewa's status check** says it's complete for the right amount. Max 60 per hour |

**Plans:** Monthly Rs 150 (30 days), Yearly Rs 1,500 (365 days). Paid once, no auto-renew (eSewa has no subscriptions); buying again **adds** the days to the current end date. A `premium_started` notification confirms it.

**Free plan:** up to **5 active habits** and **2 squads you create**. Over the limit, creating a habit, un-archiving one or creating a squad answers **403** with `{"detail", "code": "premium_required"}`. Nothing is taken away: people who already have more keep them, and when Premium ends nothing is deleted.

`/me` and the login response include `is_premium` and `premium_until`; profiles include `is_premium` (a ⭐ in the app). `python manage.py check_premium` (every 15 minutes, like `check_pledges`) asks eSewa about payments still waiting.

### Testing payments without eSewa (`ESEWA_MODE=local`)

eSewa's sandbox is sometimes down (it was from 14 Dec 2026). For development, set `ESEWA_MODE=local` in `.env` (needs `DEBUG=True`; the server refuses to start otherwise) and restart. The payment form then goes to **our stand-in page** (`/api/payments/test-esewa/`), which checks the form's signature like eSewa, shows **Pay** / **Cancel**, and sends you back with eSewa-style signed `data`. The status check then reads our own `TestPayment` table instead of asking eSewa. Everything else is the real flow. Set it back to `sandbox` (the default) to use eSewa's test servers.

It works for **pledges and Premium** alike. Tests always start in sandbox mode, whatever `.env` says.

**Trying a pledge by hand (local mode):**
1. Two friends in a squad; one starts a challenge that starts **tomorrow** (pick a cause) and both join it.
2. Each pledges an amount → the test page shows it → **Pay** → back on "Pledge paid".
3. To see the result without waiting, in the admin (Challenges) set the start date to a past day so it has ended, add enough check-ins for one person (admin → Check-ins, on the challenge's days), then run `python manage.py finish_challenges`: the one who completed it gets **refund due**, the other **forfeited** to the cause, and both get a notification saying so.
4. Admin → Pledges → select the refund-due one → "I've paid these back" → **refunded**.
5. Also try: **Cancel** on the test page (not paid, pledging again works); paying then closing the tab before coming back (`python manage.py check_pledges` finds it); leaving the challenge before it starts (refund due).

### GitHub (habits that check themselves in)

| Method | URL | What it does |
|---|---|---|
| GET | `/api/github/` | My connection: `available` (server set up), `connected`, `login`, `last_synced_at`, `last_sync_error`, and the linked `habits` |
| POST | `/api/github/connect/` | Start connecting: returns the GitHub `authorize_url` to send the browser to (503 if the server has no GitHub app) |
| POST | `/api/github/connect/finish/` | `{"code", "state"}` from GitHub's return address (`/github/callback` in the frontend), within 10 minutes. One GitHub account per HabitSquad account. Max 20 per hour |
| DELETE | `/api/github/` | Disconnect: unlinks habits (check-ins stay) and cancels the app's access on GitHub |
| PUT / DELETE | `/api/habits/<id>/github/` | Link a habit `{"repo"}` (`"owner/name"` or a github.com link; empty = any repository), or unlink it |
| POST | `/api/github/sync/` | Sync now: `{"created", "status"}`. Max 30 per hour |

**How it works:** a **push** to GitHub ticks a linked habit off for that day (in your time zone). Habits linked to **one repository** read that repository's **commits** by you, which GitHub lists as soon as they're pushed, so push → **Sync now** works straight away; habits linked to **any repository** use GitHub's activity list, which can take from seconds to hours to show a push. Only today and yesterday count, the same as ticking it off by hand, and never days before the habit was created. Automatic check-ins have `source: "github"` (others `"manual"`), note `Pushed to owner/repo`, and show in the feed and challenges like any check-in. Each commit / push is used once, so undoing an automatic check-in sticks. A repository that's private or doesn't exist is reported in `last_sync_error`. `python manage.py sync_github` runs every 15 minutes (Docker's `scheduler`).

**Privacy:** the app asks GitHub for **no permissions**, so it reads public activity only (pushes to private repositories don't count) and can't change anything. The token is stored encrypted with a key made from `SECRET_KEY` and is never shown, not even in the admin.

**Set up:** GitHub → Settings → Developer settings → OAuth Apps → New, with Homepage URL `http://localhost:5173` and Authorization callback URL `http://localhost:5173/github/callback`. Put its Client ID and a new client secret in `.env` (`GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`).

**Habit privacy:** each habit has `visibility`: `friends` (default: friends **and squad mates** see it and its streak) or `private` (only you). Archived habits and check-in notes are never shown to others. The usernames `search`, `admin`, `me` and `api` are reserved because they're words in URLs.

### Reports and the admin area

Everyone has a `role` (in `/me` and the login response): `member` (default), `moderator` or `admin`. Superusers always count as admins. Each role can do everything the one before it can.

| Method | Endpoint | Who | What |
|---|---|---|---|
| POST | `/api/reports/` | anyone logged in | Report a person (`username`) or a feed item (`feed_item`) with a `reason` (`spam`, `harassment`, `inappropriate`, `other`) and an optional `note`. One open report per person or item; max 10 an hour |
| GET | `/api/admin/reports/` | moderators | Reports, newest first, 20 a page. `?status=open` (default), `resolved`, `dismissed`, `all` |
| POST | `/api/admin/reports/<id>/resolve/` | moderators | `action`: `dismiss`, `remove_content` (deletes the feed item; the check-in stays) or `deactivate_user`, plus an optional `note`. Also closes other open reports about the same item or person |
| GET | `/api/admin/users/` | moderators | Users with role, `is_active`, habit and open-report counts. `?search=`, `?role=`, `?active=true\|false` |
| PATCH | `/api/admin/users/<id>/` | moderators | `is_active` (deactivate / reactivate) and, admins only, `role` |
| GET | `/api/admin/stats/` | admins | Users, check-ins, squads, challenges, open reports, pledges by status |

**Deactivating** switches an account off without deleting anything: they're logged out everywhere, can't log in, and disappear from search, feeds, friends lists and squad members until reactivated. Moderators can only deactivate members; admins can also deactivate moderators. Nobody changes their own account here, and admins can't be deactivated here (use the Django admin). Giving someone the `admin` role also gives them `is_staff` (the Django admin login). To make the first admin: `python manage.py createsuperuser`, or set `role` in the Django admin.

### Reminders

| Method | URL | What it does |
|---|---|---|
| GET / PATCH | `/api/auth/me/reminders/` | My daily reminder email: `{"enabled", "time"}` (`"HH:MM"` in my time zone, on the hour or :15/:30/:45). New accounts: on, at `20:00` |
| POST | `/api/reminders/unsubscribe/<token>/` | **No login needed:** the link in every reminder email turns reminders off. Max 30 per hour |

At the chosen time, if you still have habits due today that aren't done (private ones too, since it's your own email), you get **one** email listing them. Nothing is sent when everything is done or nothing is due, and at most one a day. It may go out up to an hour late if a run was missed.

`python manage.py send_reminders` sends whatever is due **now**. Run it every 15 minutes: Docker's `scheduler` service does this; after deployment use cron (`*/15 * * * *`). Emails are printed in the terminal unless `EMAIL_BACKEND` is set to SMTP in `.env` (any email service works, e.g. a Gmail App Password).

### Push notifications

| Method | URL | What it does |
|---|---|---|
| GET | `/api/push/public-key/` | `{"enabled", "public_key"}`: whether push is on, and the key for the browser's `pushManager.subscribe()` |
| POST | `/api/push/subscriptions/` | Turn push on for this device: send the browser's `subscription.toJSON()`. Saving again updates it; a browser belongs to whoever turned push on last. Max 30 per hour |
| DELETE | `/api/push/subscriptions/` | Turn push off for this device: `{"endpoint": …}` (only your own) |

Every new notification is pushed to all your devices (same text and link as in the app), after it's saved and on a background thread, so requests never wait. The daily reminder is pushed too, after its email. Devices the push service no longer knows (404/410) are deleted; any other failure is logged and changes nothing.

**Setup:** run `python manage.py generate_vapid_keys`, copy the two lines into `.env` and restart. Without keys push is off (`enabled: false`, saving a device gives 503) and everything else works. Make the keys once and keep them: new keys mean every device has to turn push on again.

## Testing

Every API endpoint has pytest tests (project guideline).

```bash
pytest                 # run all tests
pytest -v              # verbose
pytest tests/test_friends_api.py   # one file
pytest --cov           # with coverage (pip install pytest-cov first)
```

The API docs are checked too: `python manage.py spectacular --validate --fail-on-warn --file schema.yml` must finish without warnings.

## Project structure

```
habit-tracker-backend/
├── config/            # Django settings, urls, asgi/wsgi
├── accounts/          # Custom user, auth, Google sign-in, password reset, profile photo
├── habits/            # Habits, check-ins, streaks & stats (streaks.py), user time zones (dates.py)
├── friends/           # Friend requests, friendships, search, someone's profile, invite links
├── tests/             # pytest tests, one file per area
├── squads/            # Squads, members, squad invites
├── feed/              # Activity feed, reactions, nudges
├── live/              # Live updates: WebSocket tickets, consumer, events
├── notifications/     # In-app notifications (the bell), sent live too
├── reminders/         # Daily reminder emails, their settings, unsubscribe links
├── push/              # Browser push notifications: devices, sending, VAPID keys
├── challenges/        # Squad challenges, leaderboard, results
├── pledges/           # Money pledges with eSewa (sandbox / test mode only)
├── integrations/      # GitHub: connect, link a habit to a repo, sync pushes
├── badges/            # Points, levels and badges
├── reports/           # Reporting people and feed items; handling reports
├── staff/             # Admin area: users, roles, deactivating, stats
├── Dockerfile
├── docker-compose.yml # database + API + web app
├── manage.py
├── requirements.txt
├── pytest.ini
└── .env.example
```

## Contributing / Git workflow

- Never commit directly to `main`.
- One issue → one branch → one pull request.
- Branch names: `<name>/<type>/<short-description>`, e.g. `samikshya/feat/register-api`
  (types: `feat`, `fix`, `docs`, `test`, `chore`, `refactor`)
- Commit messages: `feat: add register endpoint`
- PR description must link the issue: `Closes #12`
- Tasks are tracked on the GitHub Projects board (Backlog → In Progress → Review → Done).

## Related

- Frontend repo: https://github.com/Avinto-Foundation/habit-tracker-frontend
- Project board: *link coming soon*
