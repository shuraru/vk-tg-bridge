import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    bot_token: str
    vk_app_id: int
    db_path: str


def load_config() -> Config:
    return Config(
        bot_token=os.getenv("BOT_TOKEN", ""),
        vk_app_id=int(os.getenv("VK_APP_ID", "0")),
        db_path=os.getenv("DB_PATH", "bridge.db"),
    )


def oauth_url(app_id: int) -> str:
    return (
        "https://oauth.vk.com/authorize?client_id=%d&display=page"
        "&redirect_uri=https://oauth.vk.com/blank.html"
        "&scope=messages%%2Cphotos%%2Cdocs%%2Coffline&response_type=token&v=5.131" % app_id
    )
