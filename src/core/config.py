from starlette.config import Config
from starlette.datastructures import Secret

APP_VERSION = "0.2.0"
APP_NAME = "Binsight API"
API_PREFIX = "/api"

config = Config("/run/secrets/fastAPIConfig")

DEVICE_API_KEYS: Secret = config("DEVICE_API_KEYS", cast=Secret)
GITHUB_API_KEYS: Secret = config("GITHUB_API_KEYS", cast=Secret)
IS_DEBUG: bool = config("IS_DEBUG", cast=bool, default=False)

DEFAULT_MODEL_PATH: str = config("DEFAULT_MODEL_PATH")
