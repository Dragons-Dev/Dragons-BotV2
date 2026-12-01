from enum import Enum
import warnings


class SettingsEnum(Enum):
    """
    An enum class for the database and the settings command.
    Naming convention:
        Roles: [Any] Role
        Channel: [Any] Channel
    else the "extensions/administration/settings.py" won't recognize it
    """

    TeamRole = "Team Role"
    VerifiedRole = "Verified Role"
    ModLogChannel = "Mod Log Channel"
    ModmailChannel = "Modmail Channel"
    VerificationChannel = "Verification Channel"
    Join2CreateChannel = "Join2Create Channel"
    AuditLogChannel = "Audit-Log Channel"
    TagesschauChannel = "Tagesschau Channel"
    FeedbackChannel = "Feedback Channel"


class InfractionsEnum(Enum):
    Timeout = "Timeout"
    Kick = "Kick"
    Ban = "Ban"
    Warn = "Warn"


class StatTypeEnum(Enum):
    MessagesSent = "MessagesSent"
    CommandsUsed = "CommandsUsed"
    VoiceTime = "VoiceTime"


class WebhookType(Enum):
    Tagesschau = "Tagesschau"
    Modmail = "Modmail"


def __getattr__(name: str) -> type[InfractionsEnum]:
    if name == "ModerationEnum":
        warnings.warn(
            "ModerationEnum is deprecated; use InfractionsEnum instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return InfractionsEnum
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
