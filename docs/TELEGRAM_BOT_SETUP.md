# UNTRACED Telegram Remote Control

The Telegram bot runs as a separate, persistent worker. Do not start long
polling inside Streamlit's rerun loop: Streamlit reruns pages, sleeps idle apps,
and may start more than one process. The bot worker must stay running
independently and use the same repository code and project storage.

## Features in this first phase

- Private bot access using an explicit numeric Telegram user-ID allowlist.
- /story topic | English | 8 or /script topic | Marathi | 10.
- Plain text messages are treated as story/topic requests.
- Generates a 7–10 minute script with the existing Gemini script service.
- Creates a normal UNTRACED project and saves scripts/narration.txt plus
  script metadata in project.json.
- Sends the complete script back to Telegram, split safely across messages.
- Inline Approve, Regenerate and Reject actions.
- /status reports the latest project created in the current bot-worker session.

Approval records the script state. It does not yet start narration, images,
video rendering or YouTube publishing; those are later workflow integrations.

## Required worker environment variables

Set these as private environment variables on the machine/service running the
bot. Never commit them to GitHub or send them in chat.

- TELEGRAM_BOT_TOKEN: token from Telegram @BotFather.
- TELEGRAM_ALLOWED_USER_IDS: your numeric Telegram user ID (comma-separated
  if you later authorize more than one user).
- GOOGLE_API_KEY: the same Google AI Studio API key used for Gemini.

Optional:
- GEMINI_TEXT_MODEL: defaults to the model configured by
  services/gemini_script.py.
- LOG_LEVEL: defaults to INFO.

## Run locally

Install requirements, then run:

    pip install -r requirements.txt
    python telegram_bot_runner.py

Keep this process running. If it stops, the bot will not receive new messages.
For reliable always-on use, deploy it as a separate worker service (not as a
Streamlit web process). The worker needs outbound HTTPS access to
api.telegram.org and Google Gemini, and persistent writable project storage.

## Get your Telegram numeric user ID

Open Telegram and message a trusted user-ID lookup bot such as @userinfobot,
then copy only the numeric ID into the worker's private
TELEGRAM_ALLOWED_USER_IDS setting. Do not use a username as the access
control value.

## Create the bot

1. Open Telegram and start a chat with @BotFather.
2. Send /newbot, choose a display name and unique username.
3. Copy the token into the worker's private TELEGRAM_BOT_TOKEN setting.
4. Start the worker, then open your new bot and send /start.

Treat the token like a password. If it is exposed, revoke it with BotFather
and issue a replacement.

## Example messages

    /story The room that wasn't there | English | 8
    /story आईची भावनिक गोष्ट | Marathi | 7
    Make a suspense horror story about an abandoned railway station.

The worker currently saves project files on its own disk. To make projects
available to the Streamlit app and preserve them across redeployments, a later
integration must connect the worker to shared durable storage (Google Drive or
the configured background storage). Do not assume the Streamlit app's local
filesystem and the worker's filesystem are shared.
