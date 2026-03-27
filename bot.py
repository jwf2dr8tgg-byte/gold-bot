import json
import os
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes


def load_env_file():
    env_file = Path(__file__).with_name(".env")
    if not env_file.exists():
        return

    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()

        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


load_env_file()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHANNEL_ID = os.getenv("CHANNEL_ID", "").strip()
GOLD_API_URL = "https://api.gold-api.com/price/XAU"
STATE_FILE = Path(os.getenv("STATE_FILE", str(Path(__file__).with_name("bot_state.json"))))
REQUEST_TIMEOUT = 10

# Change this if you want the scheduled times in a different timezone.
BOT_TIMEZONE_NAME = os.getenv("BOT_TIMEZONE_NAME", "Asia/Dubai")
BOT_TIMEZONE = ZoneInfo(BOT_TIMEZONE_NAME)

SCHEDULES = [
    ("الصباح", time(hour=9, minute=0, tzinfo=BOT_TIMEZONE)),
    ("الظهر", time(hour=13, minute=0, tzinfo=BOT_TIMEZONE)),
    ("المساء", time(hour=18, minute=0, tzinfo=BOT_TIMEZONE)),
]


def load_state():
    default_state = {"last_price": None}

    if not STATE_FILE.exists():
        return default_state

    try:
        with STATE_FILE.open("r", encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, json.JSONDecodeError):
        return default_state

    last_price = data.get("last_price")
    try:
        last_price = float(last_price) if last_price is not None else None
    except (TypeError, ValueError):
        last_price = None

    return {"last_price": last_price}


def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with STATE_FILE.open("w", encoding="utf-8") as file:
        json.dump(state, file, indent=2)


def fetch_gold_price():
    try:
        response = requests.get(GOLD_API_URL, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        data = response.json()
        price = data.get("price")

        if price is None:
            raise ValueError("الحقل price غير موجود في استجابة API.")

        return float(price), data.get("updatedAt")
    except requests.RequestException as error:
        raise RuntimeError(f"فشل الطلب: {error}") from error
    except (ValueError, TypeError) as error:
        raise RuntimeError(f"استجابة API غير صالحة: {error}") from error


def get_trend(current_price, previous_price):
    if previous_price is None:
        return "لا توجد قيمة سابقة بعد"
    if current_price > previous_price:
        return "صاعد ▲"
    if current_price < previous_price:
        return "هابط ▼"
    return "ثابت •"


def build_gold_message(title="تحديث سعر الذهب"):
    state = load_state()
    previous_price = state["last_price"]
    current_price, updated_at = fetch_gold_price()

    state["last_price"] = current_price
    save_state(state)

    lines = [
        title,
        f"السعر: ${current_price:,.2f} للأونصة",
        f"الاتجاه: {get_trend(current_price, previous_price)}",
    ]

    if updated_at:
        lines.append(f"آخر تحديث: {updated_at}")

    return "\n".join(lines)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = (
        "أهلاً بك.\n"
        "استخدم /gold لمعرفة أحدث سعر للذهب.\n"
        "استخدم /postnow لإرسال تحديث فوري إلى القناة.\n"
        f"التحديثات التلقائية تعمل يومياً الساعة 09:00 و13:00 و18:00 ({BOT_TIMEZONE_NAME}).\n"
        "تأكد أن البوت مضاف كمسؤول في القناة."
    )

    if update.message:
        await update.message.reply_text(message)


async def gold(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        message = build_gold_message("سعر الذهب الحالي")
    except RuntimeError as error:
        print(error)
        message = "تعذر جلب سعر الذهب الآن. حاول مرة أخرى لاحقاً."

    if update.message:
        await update.message.reply_text(message)


async def postnow(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        message = build_gold_message("تحديث يدوي لسعر الذهب")
        await context.bot.send_message(chat_id=CHANNEL_ID, text=message)
        reply = f"تم إرسال أحدث تحديث للذهب إلى القناة {CHANNEL_ID}."
    except RuntimeError as error:
        print(error)
        reply = "تعذر جلب سعر الذهب الآن. حاول مرة أخرى لاحقاً."
    except Exception as error:
        print(f"تعذر إرسال التحديث اليدوي إلى القناة {CHANNEL_ID}: {error}")
        reply = "تعذر النشر في القناة. تأكد أن البوت مسؤول في القناة."

    if update.message:
        await update.message.reply_text(reply)


async def scheduled_gold(context: ContextTypes.DEFAULT_TYPE):
    title = "تحديث مجدول لسعر الذهب"
    if context.job and context.job.data:
        title = f"تحديث {context.job.data} لسعر الذهب"

    try:
        message = build_gold_message(title)
    except RuntimeError as error:
        print(error)
        message = f"{title}\nتعذر جلب سعر الذهب الآن."

    try:
        await context.bot.send_message(chat_id=CHANNEL_ID, text=message)
    except Exception as error:
        print(f"تعذر إرسال التحديث إلى القناة {CHANNEL_ID}: {error}")


def main():
    if not BOT_TOKEN:
        raise ValueError("أضف BOT_TOKEN كمتغير بيئة قبل تشغيل البوت.")

    if not CHANNEL_ID:
        raise ValueError("أضف CHANNEL_ID كمتغير بيئة قبل تشغيل البوت.")

    application = ApplicationBuilder().token(BOT_TOKEN).build()

    if application.job_queue is None:
        raise RuntimeError(
            "JobQueue غير متاح. ثبّت python-telegram-bot مع دعم job queue."
        )

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("gold", gold))
    application.add_handler(CommandHandler("postnow", postnow))

    for label, schedule_time in SCHEDULES:
        application.job_queue.run_daily(
            scheduled_gold,
            time=schedule_time,
            data=label,
            name=f"{label.lower()}_gold_update",
        )

    print("البوت يعمل الآن...")
    application.run_polling()


if __name__ == "__main__":
    main()
