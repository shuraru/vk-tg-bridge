import random
import time

import requests
import vk_api


def _api(token: str):
    return vk_api.VkApi(token=token).get_api()


def validate(token: str):
    """Возвращает имя пользователя или бросает исключение, если токен плохой."""
    api = _api(token)
    u = api.users.get()[0]
    return u


def list_dialogs(token: str):
    """Топ последних личных диалогов с именами."""
    api = _api(token)
    items = api.messages.getConversations(count=10, filter="all")["items"]
    dialogs, user_ids, chat_ids = [], [], []
    for it in items:
        peer = it["conversation"]["peer"]
        pid = peer["id"]
        if pid < 0:
            continue  # сообщества пропускаем
        dialogs.append({"peer": pid})
        if pid >= 2000000000:
            chat_ids.append(pid - 2000000000)
        else:
            user_ids.append(pid)

    if user_ids:
        for u in api.users.get(user_ids=",".join(map(str, user_ids))):
            for d in dialogs:
                if d["peer"] == u["id"]:
                    d["name"] = f"{u['first_name']} {u['last_name']}"

    if chat_ids:
        if len(chat_ids) == 1:
            chats = [api.messages.getChat(chat_id=chat_ids[0])]
        else:
            chats = api.messages.getChat(chat_ids=chat_ids)
        for c in chats:
            for d in dialogs:
                if d["peer"] == 2000000000 + c["id"]:
                    d["name"] = c.get("title", "Чат")

    return [d for d in dialogs if d.get("name")]


def send_text(token: str, peer: int, text: str):
    api = _api(token)
    kw = {"chat_id": peer - 2000000000} if peer >= 2000000000 else {"user_id": peer}
    kw["message"] = text
    kw["random_id"] = random.randint(1, 2 ** 31)
    api.messages.send(**kw)


def send_photo(token: str, peer: int, path: str):
    api = _api(token)
    up = api.photos.getMessagesUploadServer(peer_id=peer)
    with open(path, "rb") as f:
        r = requests.post(up["upload_url"], files={"photo": ("photo.jpg", f, "image/jpeg")}, timeout=60).json()
    saved = api.photos.saveMessagesPhoto(server=r["server"], photo=r["photo"], hash=r["hash"])[0]
    _send_with_attachment(api, peer, f"photo{saved['owner_id']}_{saved['id']}")


def send_file(token: str, peer: int, path: str, filename: str, is_voice: bool):
    api = _api(token)
    up_type = "audio_message" if is_voice else "doc"
    up = api.docs.getMessagesUploadServer(peer_id=peer, type=up_type)
    with open(path, "rb") as f:
        r = requests.post(up["upload_url"], files={"file": (filename, f)}, timeout=120).json()
    saved = api.docs.save(file=r["file"], title=filename)
    item = saved[0] if isinstance(saved, list) else saved.get("doc", saved)
    _send_with_attachment(api, peer, f"doc{item['owner_id']}_{item['id']}")


def _send_with_attachment(api, peer: int, attachment: str):
    kw = {"chat_id": peer - 2000000000} if peer >= 2000000000 else {"user_id": peer}
    kw["attachment"] = attachment
    kw["random_id"] = random.randint(1, 2 ** 31)
    api.messages.send(**kw)


def listen(tg_id: int, token: str, loop, q, stop):
    """Работает в отдельном потоке: ждёт новые сообщения ВК и кидает их в очередь."""
    try:
        vk = vk_api.VkApi(token=token)
        api = vk.get_api()
        srv = api.messages.getLongPollServer(need_pts=1, lp_version=3)
        ts, pts = srv["ts"], srv.get("pts")
        names = {}

        while not stop.is_set():
            url = (
                f"https://{srv['server']}?act=a_check&key={srv['key']}"
                f"&ts={ts}&wait=25&mode=2&version=3"
            )
            try:
                r = requests.get(url, timeout=35).json()
            except Exception:
                time.sleep(3)
                continue

            if r.get("failed") == 1:
                ts = r.get("ts", ts)
                continue
            if r.get("failed"):  # 2 или 3 — сервер сменился, переподключаемся
                srv = api.messages.getLongPollServer(need_pts=1, lp_version=3)
                ts, pts = srv["ts"], srv.get("pts")
                continue

            ts = r.get("ts", ts)
            if not r.get("updates"):
                continue

            data = api.messages.getLongPollHistory(ts=ts, pts=pts, msgs_limit=50)
            ts, pts = data["ts"], data.get("new_pts", pts)

            for p in data.get("profiles", []):
                names[p["id"]] = f"{p['first_name']} {p['last_name']}"
            for g in data.get("groups", []):
                names[-g["id"]] = g.get("name", "")

            while data.get("more"):  # догружаем, если сообщений было слишком много
                nxt = api.messages.getLongPollHistory(ts=ts, pts=pts, msgs_limit=50)
                ts, pts = nxt["ts"], nxt.get("new_pts", pts)
                data["messages"]["items"].extend(nxt["messages"]["items"])
                if not nxt.get("more"):
                    break

            for msg in data["messages"]["items"]:
                if msg.get("out"):
                    continue  # свои сообщения не пересылаем
                msg["_name"] = names.get(msg.get("from_id"), str(msg.get("from_id", "")))
                loop.call_soon_threadsafe(q.put_nowait, {"type": "message", "msg": msg})

    except vk_api.exceptions.VkApiError as e:
        loop.call_soon_threadsafe(q.put_nowait, {"type": "error", "text": str(e), "fatal": True})
    except Exception as e:
        loop.call_soon_threadsafe(q.put_nowait, {"type": "error", "text": f"{type(e).__name__}: {e}", "fatal": True})
