"""Entrypoint for the persistent UNTRACED Telegram bot worker."""
from services.telegram_bot import run_from_environment


if __name__ == "__main__":
    run_from_environment()
