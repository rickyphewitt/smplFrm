"""Sorts a frame's User-Agent into one of five device types.

``ua-parser`` names the browser, OS and device family but has no phone,
tablet or TV classes, so the mapping below is our own. The rules run in
order and the first match wins:

1. empty User-Agent: unknown
2. a TV marker, or a Fire TV model code such as ``AFTMM``: tv
3. iPad, Android without ``Mobile``, or a known tablet family: tablet
4. iPhone or iPod, Android with ``Mobile``, or Windows Phone: phone
5. a desktop OS: desktop
6. anything else: unknown

Fire TV sends an Android User-Agent without ``Mobile``, so rule 2 must run
before rule 3 or it would read as a tablet. iPad Safari in its default
desktop mode sends a Mac User-Agent, so it reads as desktop. The type does
not change any frame setting yet.
"""

import re

import ua_parser

from smplfrm.models import Frame

_TV_MARKERS = (
    "SMART-TV",
    "SmartTV",
    "Tizen",
    "Web0S",
    "BRAVIA",
    "Android TV",
    "GoogleTV",
    "CrKey",
    "AppleTV",
)
# Fire TV model codes start with AFT, for example AFTMM or AFTKA.
_FIRE_TV_MODEL = re.compile(r"\bAFT[A-Z0-9]+\b")
_TABLET_FAMILIES = frozenset({"iPad", "Kindle", "Nexus 7", "Nexus 9", "Nexus 10"})
_PHONE_FAMILIES = frozenset({"iPhone", "iPod"})
_DESKTOP_OS = frozenset({"Windows", "Mac OS X", "Linux", "Chrome OS", "Ubuntu"})


def device_type_from_user_agent(user_agent: str) -> str:
    """Returns ``phone``, ``tablet``, ``desktop``, ``tv`` or ``unknown``."""
    if not user_agent:
        return Frame.DEVICE_UNKNOWN
    if any(marker in user_agent for marker in _TV_MARKERS) or _FIRE_TV_MODEL.search(
        user_agent
    ):
        return Frame.DEVICE_TV

    parsed = ua_parser.parse(user_agent)
    device = parsed.device.family if parsed.device else None
    os_family = parsed.os.family if parsed.os else None
    mobile = "Mobile" in user_agent

    if device in _TABLET_FAMILIES or (os_family == "Android" and not mobile):
        return Frame.DEVICE_TABLET
    if device in _PHONE_FAMILIES or os_family == "Windows Phone":
        return Frame.DEVICE_PHONE
    if os_family == "Android" and mobile:
        return Frame.DEVICE_PHONE
    if os_family in _DESKTOP_OS:
        return Frame.DEVICE_DESKTOP
    return Frame.DEVICE_UNKNOWN


def browser_name(user_agent: str) -> str:
    """The browser family, such as ``Safari`` or ``Chrome``, or ``Browser``."""
    if not user_agent:
        return "Browser"
    parsed = ua_parser.parse(user_agent)
    family = parsed.user_agent.family if parsed.user_agent else None
    if not family or family == "Other":
        return "Browser"
    return family[:40]
