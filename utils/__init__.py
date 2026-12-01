import warnings

from .bot import Bot
from .checks import is_team
from .classes import CommandDisabledError, Event, InsufficientPermission
from .database import ShortTermStorage
from .enums import InfractionsEnum, SettingsEnum, StatTypeEnum, WebhookType
from .logger import CustomLogger, rem_log
from .orm_database import NON_EXTENSION_FILES, NON_EXTENSION_MODULES, BaseRepository, ORMDataBase, Settings
from .utils import VersionInfo, sec_to_readable
from .views import ButtonConfirm, ButtonInfo, CallbackButton, ContainerPaginator

__all__ = [
    "Bot",
    "is_team",
    "CommandDisabledError",
    "InsufficientPermission",
    "ShortTermStorage",
    "InfractionsEnum",
    "SettingsEnum",
    "StatTypeEnum",
    "WebhookType",
    "CustomLogger",
    "rem_log",
    "NON_EXTENSION_FILES",
    "NON_EXTENSION_MODULES",
    "BaseRepository",
    "ORMDataBase",
    "Settings",
    "VersionInfo",
    "sec_to_readable",
    "ButtonConfirm",
    "ButtonInfo",
    "ContainerPaginator",
    "Event",
    "CallbackButton",
]


def __getattr__(name: str) -> type[InfractionsEnum]:
    if name == "ModerationEnum":
        warnings.warn(
            "ModerationEnum is deprecated; use InfractionsEnum instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return InfractionsEnum
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
