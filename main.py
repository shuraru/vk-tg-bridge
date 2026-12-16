import asyncio
import logging
import os
import queue
import re
import threading

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
                           KeyboardButton, Message, ReplyKeyboardMarkup)

import db
import vk_worker
from config import load_config, oauth_url

cfg = load_config()
bot = Bot(cfg.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

workers = {}  # tg_id -> {"stop": Event}

TOKEN_RE = re.compile(r"(vk1\\.a\\.[A-Za-z0-9_\\-]+|[0-9a-f]{60,})", re.I)

MENU = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="Диалоги")], [KeyboardButton(text="Отключить ВК")]],
    resize_keyboard=True,
)


def start_worker(tg_id: int, token: str):
    stop = threading.Event()
    q = queue.Queue()
    loop = asyncio.get_running_loop()
    threading.Thread(
        target=vk_worker.listen, args=(tg_id, token, loop, q, stop), daemon=True
    ).start()
    asyncio.create_task(consume(tg_id, q))
    workers[tg_id] = {"stop": stop}


def stop_worker(tg_id: int):
    w = workers.pop(tg_id, None)
    if w:
        w["stop"].set()


async def consume(tg_id: int, q: queue.Queue):
    loop = asyncio.get_running_loop()
    while True:
        item = await loop.run_in_executor(None, q.get)
        if item["type"] == "error":
            await bot.send_message(tg_id, f"⚠️ ВКонтакте: {item['text']}")
            if item.get("fatal"):
                stop_worker(tg_id)
            continue
        msg = item["msg"]
        if db.get_active(tg_id) != msg["peer_id"]:
            continue  # пересылаем только активный диалог
        await deliver(tg_id, msg)


async def deliver(tg_id: int, msg: dict):
    header = f"💬 {msg.get('_name', '')}"
    for att in msg.get("attachments", []):
        try:
            if att["type"] == "photo":
                sizes = att["photo"].get("sizes", [])
                if sizes:
                    await bot.send_photo(tg_id, photo=sizes[-1]["url"], caption=header)
                    header = ""
            elif att["type"] == "audio_message" and att["audio_message"].get("link_ogg"):
                await bot.send_voice(tg_id, voice=att["audio_message"]["link_ogg"], caption=header)
                header = ""
            elif att["type"] == "doc" and att["doc"].get("url"):
                await bot.send_document(tg_id, document=att["doc"]["url"], caption=header)
                header = ""
        except Exception:
            await bot.send_message(tg_id, f"{header}\n(вложение не удалось отправить)")
            header = ""
    text = msg.get("text", "").strip()
    if text:
        await bot.send_message(tg_id, f"{header}\n{text}".strip() if header else text)


def auth_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Войти через ВКонтакте", url=oauth_url(cfg.vk_app_id))]
    ])


AUTH_INSTRUCTION = (
    "1. Нажми кнопку ниже и войди в свой аккаунт ВК.\n"
    "2. Нажми «Разрешить».\n"
    "3. В адресной строке появится адрес вида\n"
    "<code>https://oauth.vk.com/blank.html#access_token=...&expires_in=0&user_id=...</code>\n"
    "4. Скопируй <b>значение access_token</b> и пришли его сюда одним сообщением."
)


@dp.message(CommandStart())
async def start(m: Message):
    if db.get_token(m.from_user.id):
        await m.answer("Токен уже привязан. Выбери диалог кнопкой ниже.", reply_markup=MENU)
    else:
        await m.answer("Привет! Это мост ВК ↔ Telegram.\n\n" + AUTH_INSTRUCTION, reply_markup=auth_kb())


@dp.message(Command("dialogs"))
async def dialogs_cmd(m: Message):
    await show_dialogs(m)


async def show_dialogs(target):
    tg_id = target.from_user.id
    token = db.get_token(tg_id)
    if not token:
        await bot.send_message(tg_id, "Сначала привяжи ВК: /start")
        return
    dialogs = await asyncio.to_thread(vk_worker.list_dialogs, token)
    if not dialogs:
        await bot.send_message(tg_id, "Диалогов не нашлось.")
        return
    rows = [[InlineKeyboardButton(text=d["name"], callback_data=f"peer:{d['peer']}")] for d in dialogs]
    await bot.send_message(tg_id, "Выбери диалог для пересылки:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.message(Command("unlink"))
async def unlink_cmd(m: Message):
    tg_id = m.from_user.id
    stop_worker(tg_id)
    db.delete_user(tg_id)
    await m.answer("Токен отвязан. Привязать заново: /start")


@dp.callback_query(F.data.startswith("peer:"))
async def pick_peer(cb: CallbackQuery):
    peer = int(cb.data.split(":", 1)[1])
    db.set_active(cb.from_user.id, peer)
    await cb.message.answer("Диалог выбран. Сообщения оттуда будут приходить сюда, а всё, что ты пишешь мне, — уйдёт туда.")
    await cb.answer()


@dp.message(F.photo)
async def photo_in(m: Message):
    tg_id = m.from_user.id
    token = db.get_token(tg_id)
    peer = db.get_active(tg_id)
    if not (token and peer):
        await m.answer("Сначала привяжи ВК (/start) и выбери диалог.")
        return
    file = await bot.get_file(m.photo[-1].file_id)
    path = f"tg_{m.photo[-1].file_id}.jpg"
    await bot.download_file(file.file_path, destination=path)
    try:
        await asyncio.to_thread(vk_worker.send_photo, token, peer, path)
        await m.answer("✅ Отправлено в ВК")
    except Exception as e:
        await m.answer(f"Ошибка отправки: {e}")
    finally:
        if os.path.exists(path):
            os.remove(path)


@dp.message(F.voice)
async def voice_in(m: Message):
    tg_id = m.from_user.id
    token = db.get_token(tg_id)
    peer = db.get_active(tg_id)
    if not (token and peer):
        await m.answer("Сначала привяжи ВК (/start) и выбери диалог.")
        return
    file = await bot.get_file(m.voice.file_id)
    path = f"tg_{m.voice.file_id}.ogg"
    await bot.download_file(file.file_path, destination=path)
    try:
        await asyncio.to_thread(vk_worker.send_file, token, peer, path, "voice.ogg", True)
        await m.answer("✅ Голосовое отправлено")
    except Exception as e:
        await m.answer(f"Ошибка отправки: {e}")
    finally:
        if os.path.exists(path):
            os.remove(path)


@dp.message(F.text)
async def text_in(m: Message):
    tg_id = m.from_user.id
    text = (m.text or "").strip()

    if text == "Диалоги":
        await show_dialogs(m)
        return
    if text == "Отключить ВК":
        stop_worker(tg_id)
        db.delete_user(tg_id)
        await m.answer("Токен отвязан. Привязать заново: /start")
        return
    if text.startswith("/"):
        if text == "/dialogs":
            await show_dialogs(m)
        return

    tok = extract_token(text)
    if tok:
        await bind_token(m, tok)
        return

    token = db.get_token(tg_id)
    if not token:
        await m.answer("Сначала привяжи ВК: /start", reply_markup=auth_kb())
        return
    peer = db.get_active(tg_id)
    if not peer:
        await m.answer("Выбери диалог кнопкой «Диалоги».")
        return
    try:
        await asyncio.to_thread(vk_worker.send_text, token, peer, text)
        await m.answer("✅ Отправлено в ВК")
    except Exception as e:
        await m.answer(f"Ошибка отправки: {e}")


def extract_token(text: str):
    if "access_token=" in text:
        m = re.search(r"access_token=([A-Za-z0-9_\\-\\.]+)", text)
        if m:
            return m.group(1)
    mm = TOKEN_RE.search(text)
    return mm.group(1) if mm else None


async def bind_token(m: Message, token: str):
    tg_id = m.from_user.id
    try:
        user = await asyncio.to_thread(vk_worker.validate, token)
    except Exception:
        await m.answer("❌ Токен не подходит или устарел. Попробуй авторизоваться заново: /start", reply_markup=auth_kb())
        return
    stop_worker(tg_id)
    db.save_token(tg_id, token)
    start_worker(tg_id, token)
    await m.answer(
        f"✅ Привязан ВК-аккаунт: {user['first_name']} {user['last_name']}.\n"
        "Выбери диалог кнопкой ниже — и мост заработает.",
        reply_markup=MENU,
    )


async def main():
    logging.basicConfig(level=logging.INFO)
    db.init(cfg.db_path)
    await bot.delete_webhook(drop_pending_updates=True)
    for tg_id, token in db.all_tokens():
        start_worker(tg_id, token)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
