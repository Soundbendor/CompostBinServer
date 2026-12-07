import os

from starlette.config import Config
from starlette.datastructures import Secret

APP_VERSION = "0.2.0"
APP_NAME = "Binsight API"
API_PREFIX = "/api"

_SECRET_CONFIG_PATH = "/run/secrets/fastAPIConfig"
config = (
    Config(_SECRET_CONFIG_PATH) if os.path.exists(_SECRET_CONFIG_PATH) else Config()
)

DEVICE_API_KEYS: Secret = config("API_KEYS", cast=Secret, default=Secret(""))
IS_DEBUG: bool = config("IS_DEBUG", cast=bool, default=False)

DEFAULT_MODEL_PATH: str = config("DEFAULT_MODEL_PATH", default="")

BALENA_API_URL: str = config("BALENA_API_URL", default="https://api.compostsense.com")
BALENA_API_TIMEOUT_SECONDS: float = config(
    "BALENA_API_TIMEOUT_SECONDS", cast=float, default=10.0
)
API_KEY_CACHE_TTL_SECONDS: float = config(
    "API_KEY_CACHE_TTL_SECONDS", cast=float, default=30.0
)
BALENA_READ_API_KEY: Secret = config(
    "BALENA_READ_API_KEY", cast=Secret, default=Secret("")
)
BALENA_FLEET_CACHE_TTL_SECONDS: float = config(
    "BALENA_FLEET_CACHE_TTL_SECONDS", cast=float, default=60.0
)
