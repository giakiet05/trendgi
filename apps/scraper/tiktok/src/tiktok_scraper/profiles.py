"""Tell a profile that is gone, private or renamed from one that merely showed no videos."""

from collections.abc import Iterable
from dataclasses import asdict, dataclass

from playwright.sync_api import Page

# Account states in the profile page's own data. 10222 is the private state yt-dlp also relies on; 10202 (no
# such account) and 10221 (banned or deleted) are reported by other clients and not confirmed live here. The
# observed number is logged with every failed profile, so a wrong or missing code shows up there.
PRIVATE_STATUS_CODES = frozenset({10222})
MISSING_STATUS_CODES = frozenset({10202, 10221})
PROFILE_PROBE_TIMEOUT_SECONDS = 1.0

# Only three facts leave the page: numbers and a flag, never names, text or tokens.
_PROFILE_STATE = """() => {
    const data = document.getElementById('__UNIVERSAL_DATA_FOR_REHYDRATION__');
    const detail = JSON.parse(data.textContent)['__DEFAULT_SCOPE__']['webapp.user-detail'];
    return {status_code: detail.statusCode ?? null, private: detail.userInfo?.user?.privateAccount ?? null,
            video_count: detail.userInfo?.stats?.videoCount ?? null};
}"""


@dataclass(frozen=True, slots=True)
class ProfileObservation:
    """Hold what a profile page said about its account; None means it was not stated."""

    status_code: int | None = None
    private: bool | None = None
    video_count: int | None = None
    renamed: bool = False

    @property
    def unavailable(self) -> bool:
        """Report whether the account itself explains the missing videos, so TikTok did not block the visit."""

        return (self.renamed or self.private is True or self.status_code in PRIVATE_STATUS_CODES
                or self.status_code in MISSING_STATUS_CODES)

    def diagnostic(self) -> dict[str, int | bool | None]:
        """Return the observation as safe log fields."""

        return asdict(self)


def observe_profile(page: Page, username: str, items: Iterable[dict]) -> ProfileObservation:
    """Read the state of a profile that showed none of its videos, without another request.

    Args:
        page: The profile page as it stands after the failed discovery.
        username: Requested handle.
        items: Video items TikTok returned for this profile.
    Returns:
        The stated account state. `renamed` means TikTok did return videos, all under another handle. An
        unreadable page yields an empty observation, which never counts as an unavailable account.
    """

    handles = {item["author"].get("uniqueId") for item in items if isinstance(item.get("author"), dict)}
    renamed = bool(handles) and all(isinstance(handle, str) and handle.casefold() != username.casefold() for handle in handles)
    try:
        state = page.locator("html").evaluate(_PROFILE_STATE, timeout=PROFILE_PROBE_TIMEOUT_SECONDS * 1000)
    except Exception:  # The probe explains an earlier failure and must not replace it.
        state = None
    if not isinstance(state, dict):
        return ProfileObservation(renamed=renamed)
    status_code, private, video_count = (state.get(name) for name in ("status_code", "private", "video_count"))
    return ProfileObservation(
        status_code=status_code if type(status_code) is int else None,
        private=private if type(private) is bool else None,
        video_count=video_count if type(video_count) is int else None, renamed=renamed)
