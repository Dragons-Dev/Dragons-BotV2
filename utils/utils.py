import functools
import logging
import re

logger = logging.getLogger(__name__)

_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)(?:\.(\d+))?(.*)$")


@functools.total_ordering
class VersionInfo:
    def __init__(self, major: int, minor: int, patch: int, release_level: str = ""):
        self.major = major
        self.minor = minor
        self.patch = patch
        self.release_level = release_level

    @property
    def mayor(self) -> int:
        """Deprecated alias for `major`, kept for backwards compatibility."""
        return self.major

    def _sort_key(self) -> tuple[int, int, int, int, str]:
        # Final releases (empty release_level) sort higher than prereleases (e.g., 3.2.0rc1 < 3.2.0)
        is_final = 1 if self.release_level == "" else 0
        return (self.major, self.minor, self.patch, is_final, self.release_level)

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}{self.release_level}"

    def __repr__(self) -> str:
        return f"VersionInfo(major={self.major}, minor={self.minor}, patch={self.patch}, release_level={self.release_level!r})"

    def __hash__(self) -> int:
        return hash(self._sort_key())

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, VersionInfo):
            return NotImplemented
        return self._sort_key() == other._sort_key()

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, VersionInfo):
            return NotImplemented
        return self._sort_key() < other._sort_key()

    @classmethod
    def from_str(cls, other: str) -> "VersionInfo":
        match = _VERSION_RE.match(other.strip().lower())
        if not match:
            logger.warning("Failed to parse VersionInfo from string: %r", other)
            return cls(-1, -1, -1, "")
        major_s, minor_s, patch_s, release_level = match.groups()
        patch = int(patch_s) if patch_s is not None else 0
        return cls(int(major_s), int(minor_s), patch, release_level.strip())


def sec_to_readable(time: int | float) -> str:
    """
    Takes a time in seconds as int or float.
    Args:
        time: the time in seconds

    Returns:
        str: formatted time in readable format (h) m s
    """
    hours, seconds = divmod(int(time), 60 * 60)
    minutes, seconds = divmod(seconds, 60)
    if not hours:
        return f"{minutes}m {seconds}s"
    return f"{hours}h {minutes}m {seconds}s"
