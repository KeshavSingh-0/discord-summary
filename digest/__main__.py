from dotenv import load_dotenv

from .bot import DigestBot
from .config import load_config

if __name__ == "__main__":
    load_dotenv()
    config = load_config()
    DigestBot(config).run(config.discord_token, root_logger=True)
