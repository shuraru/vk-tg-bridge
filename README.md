# VK–Telegram Bridge

Личный мост: сообщения из выбранного диалога ВКонтакте приходят в Telegram,
ответы из Telegram уходят обратно в ВК. Поддерживает текст, фото и голосовые.

## Авторизация
Единственный способ получить доступ — OAuth ВКонтакте:
1. /start → кнопка «Войти через ВКонтакте».
2. Разрешить доступ на странице ВК.
3. Скопировать access_token из адресной строки и вставить боту.
Токены хранятся локально в SQLite и никогда не покидают сервер.

## Запуск
```
pip install -r requirements.txt
cp .env.example .env   # заполнить BOT_TOKEN и VK_APP_ID
python main.py
```

## Автозапуск (systemd)
Файл `/etc/systemd/system/vkbridge.service`:
```
[Unit]
Description=VK-TG Bridge
After=network.target

[Service]
WorkingDirectory=/home/USER/vk-tg-bridge
ExecStart=/home/USER/vk-tg-bridge/venv/bin/python main.py
Restart=always
User=USER

[Install]
WantedBy=multi-user.target
```
Потом: `sudo systemctl enable --now vkbridge`, логи: `journalctl -u vkbridge -f`.
