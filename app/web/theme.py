"""The look of the web app: colours, fonts, park photos, and small HTML pieces (banner, progress
steps, ticket cards, date legend).

Every function here returns an HTML string, so tests can check it without Streamlit. Anything
that came from a user, an email or the API is passed through `esc()` first: only this file's own
fixed markup is ever raw HTML.

Photos: public-domain National Park Service photos on Wikimedia Commons, loaded by the viewer's
browser (nothing is stored in the repo). Credits are shown on each banner.
"""

from __future__ import annotations

import base64
import html
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from app.web.format import nice_date, nights, status_label


def esc(text: object) -> str:
    return html.escape(str(text), quote=True)


# ---- photos ------------------------------------------------------------------------------
@dataclass(frozen=True)
class Photo:
    file: str  # the Wikimedia Commons file name (public domain, NPS)
    credit: str

    def url(self, width: int = 1600) -> str:
        return (
            "https://commons.wikimedia.org/wiki/Special:FilePath/"
            f"{quote(self.file)}?width={width}"
        )


PHOTOS: dict[str, Photo] = {
    "yose": Photo(
        "Half dome at sunset in Yosemite National Park. NPS-Damon Joyce (18657742316).jpg",
        "Half Dome at sunset · NPS / Damon Joyce · public domain",
    ),
    "yose_winter": Photo(
        "Yosemite National Park YOSE8123.jpg",
        "Yosemite Valley in winter · NPS · public domain",
    ),
    "yose_forest": Photo(
        "Yosemite National Park YOSE3441.jpg",
        "Yosemite high country · NPS · public domain",
    ),
    "acad": Photo(
        "Acadia National Park, Jordan Pond and the Bubbles.jpg",
        "Jordan Pond and the Bubbles · NPS / Victoria Stauffenberg · public domain",
    ),
    "acad_coast": Photo(
        "Acadia National Park ACAD0224.jpg",
        "Acadia's rocky coast · NPS · public domain",
    ),
}
PARK_NAMES = {"yose": "Yosemite", "acad": "Acadia"}


def photo_for(park: str | None, variant: str = "") -> Photo:
    key = f"{park}_{variant}" if variant else (park or "yose")
    return PHOTOS.get(key) or PHOTOS.get(park or "yose") or PHOTOS["yose"]


# ---- page style --------------------------------------------------------------------------
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:opsz,wght@9..40,400;9..40,500;9..40,700&family=DM+Serif+Display&display=swap');
:root {
  --tm-forest: #2E6B4F; --tm-pine: #1F3B2D; --tm-moss: #8FB996; --tm-sand: #F6F1E7;
  --tm-sunset: #E07A3F; --tm-sky: #3A7CA5; --tm-ink: #1E2A24; --tm-mist: #E9EFEA;
}
html, body, .stApp, .stMarkdown p, .stMarkdown li, button p, label, input, textarea { font-family: 'DM Sans', sans-serif; }
[data-testid="stIconMaterial"], span[class*="material-symbols"] { font-family: 'Material Symbols Rounded' !important; }
.stApp { background: var(--tm-sand); }
[data-testid="stHeader"] { background: transparent; }
h1, h2, h3 { font-family: 'DM Serif Display', serif !important; color: var(--tm-pine); letter-spacing: .2px; }
.block-container { padding-top: 2.2rem; max-width: 980px; }

/* sidebar */
[data-testid="stSidebar"] { background: var(--tm-pine); }
[data-testid="stSidebar"] * { color: #F1F5F2 !important; }
[data-testid="stSidebar"] button { background: transparent; border: 1px solid rgba(255,255,255,.25); border-radius: 12px; }
[data-testid="stSidebar"] button:hover { background: rgba(255,255,255,.08); border-color: var(--tm-moss); }

/* buttons and inputs */
.stButton button, .stFormSubmitButton button, .stLinkButton a { border-radius: 12px; font-weight: 600; }
.stButton button[kind="primary"], .stFormSubmitButton button[kind="primaryFormSubmit"], .stLinkButton a[kind="primary"] {
  background: var(--tm-forest); border-color: var(--tm-forest);
}
.stButton button[kind="primary"]:hover, .stFormSubmitButton button[kind="primaryFormSubmit"]:hover { background: var(--tm-pine); }
[data-testid="stForm"], [data-testid="stVerticalBlockBorderWrapper"] { background: #fff; border-radius: 16px; }
[data-testid="stChatMessage"] { background: #fff; border-radius: 16px; padding: 14px 18px; box-shadow: 0 1px 3px rgba(0,0,0,.06); }
[data-testid="stMetricValue"] { font-family: 'DM Serif Display', serif; color: var(--tm-pine); }

/* banner */
.tm-hero { position: relative; min-height: 240px; border-radius: 22px; overflow: hidden; margin: 0 0 18px;
  background-size: cover; background-position: center; display: flex; align-items: flex-end;
  box-shadow: 0 10px 30px rgba(31,59,45,.25); }
.tm-hero.tm-tall { min-height: 360px; }
.tm-hero .tm-shade { position: absolute; inset: 0; background: linear-gradient(180deg, rgba(10,25,18,.05) 20%, rgba(10,25,18,.78)); }
.tm-hero .tm-text { position: relative; padding: 26px 30px; color: #fff; }
.tm-hero .tm-kicker { text-transform: uppercase; letter-spacing: 2px; font-size: 12px; opacity: .85; }
.tm-hero .tm-title { font-family: 'DM Serif Display', serif; font-size: 40px; line-height: 1.1; margin: 4px 0 6px; }
.tm-hero .tm-sub { font-size: 16px; opacity: .92; }
.tm-hero .tm-lockup { display: flex; align-items: flex-end; gap: 16px; margin: 8px 0 10px; }
.tm-hero .tm-lockup .tm-logo { background: rgba(255,255,255,.92); border-radius: 50%; padding: 5px; }
.tm-brand { display: flex; align-items: center; gap: 10px; font-family: 'DM Serif Display', serif; font-size: 30px; color: #fff; margin-bottom: 4px; }
.tm-brand .tm-logo { background: #f4efe3; border-radius: 50%; padding: 3px; }
.tm-hero .tm-credit { position: absolute; right: 12px; bottom: 8px; font-size: 10px; color: rgba(255,255,255,.7); }

/* status badge */
.tm-badge { display: inline-block; padding: 4px 12px; border-radius: 999px; font-size: 13px; font-weight: 600;
  background: rgba(255,255,255,.18); border: 1px solid rgba(255,255,255,.4); color: #fff; }
.tm-badge.tm-light { background: var(--tm-mist); border-color: transparent; color: var(--tm-pine); }
.tm-badge.tm-warn { background: #FDE7D9; color: #9A4316; border-color: transparent; }
.tm-badge.tm-bad { background: #FBDADA; color: #8E1F1F; border-color: transparent; }
.tm-badge.tm-good { background: #DDF0E3; color: #1E5B3B; border-color: transparent; }

/* progress steps */
.tm-steps { display: flex; gap: 0; margin: 4px 0 22px; overflow-x: auto; }
.tm-step { flex: 1; min-width: 86px; text-align: center; position: relative; font-size: 12px; color: #7B8A82; }
.tm-step::before { content: ""; position: absolute; top: 13px; left: -50%; width: 100%; height: 3px; background: #D6DED8; z-index: 0; }
.tm-step:first-child::before { display: none; }
.tm-step .tm-dot { position: relative; z-index: 1; width: 28px; height: 28px; margin: 0 auto 6px; border-radius: 50%;
  background: #fff; border: 3px solid #D6DED8; line-height: 22px; font-weight: 700; color: #9AA8A0; }
.tm-step.tm-done .tm-dot { background: var(--tm-forest); border-color: var(--tm-forest); color: #fff; }
.tm-step.tm-done::before, .tm-step.tm-now::before { background: var(--tm-forest); }
.tm-step.tm-now .tm-dot { border-color: var(--tm-sunset); color: var(--tm-sunset); box-shadow: 0 0 0 5px rgba(224,122,63,.18); }
.tm-step.tm-now { color: var(--tm-ink); font-weight: 700; }

/* ticket */
.tm-ticket { display: grid; grid-template-columns: 1fr auto 1fr auto; align-items: center; gap: 18px;
  background: #fff; border-radius: 18px; padding: 20px 24px; margin: 6px 0 18px; position: relative;
  border-left: 8px solid var(--tm-forest); box-shadow: 0 4px 16px rgba(31,59,45,.12); }
.tm-ticket .tm-label { font-size: 11px; letter-spacing: 1.6px; text-transform: uppercase; color: #7B8A82; }
.tm-ticket .tm-big { font-family: 'DM Serif Display', serif; font-size: 28px; color: var(--tm-pine); line-height: 1.1; }
.tm-ticket .tm-small { font-size: 13px; color: #55645C; }
.tm-ticket .tm-arrow { text-align: center; color: var(--tm-sunset); font-size: 13px; font-weight: 700; }
.tm-ticket .tm-arrow .tm-line { display: block; width: 110px; border-top: 2px dashed var(--tm-sunset); margin: 6px auto; }
.tm-ticket .tm-stub { border-left: 2px dashed #D6DED8; padding-left: 20px; }
.tm-ticket .tm-head { grid-column: 1 / -1; display: flex; justify-content: space-between; align-items: baseline;
  border-bottom: 1px solid var(--tm-mist); padding-bottom: 10px; }
.tm-ticket .tm-place { font-weight: 700; font-size: 18px; color: var(--tm-ink); }
@media (max-width: 640px) { .tm-ticket { grid-template-columns: 1fr; } .tm-ticket .tm-stub { border-left: 0; padding-left: 0; } }

/* date legend */
.tm-legend { display: flex; gap: 18px; flex-wrap: wrap; font-size: 13px; color: #55645C; margin: 4px 0 10px; }
.tm-legend span::before { content: ""; display: inline-block; width: 11px; height: 11px; border-radius: 3px; margin-right: 6px; vertical-align: -1px; }
.tm-legend .tm-l-arrive::before { background: var(--tm-forest); }
.tm-legend .tm-l-stay::before { background: var(--tm-moss); }
.tm-legend .tm-l-leave::before { background: var(--tm-sunset); }

/* trip card */
.tm-card { display: flex; gap: 0; background: #fff; border-radius: 18px; overflow: hidden; margin-bottom: 6px;
  box-shadow: 0 3px 12px rgba(31,59,45,.10); }
.tm-card .tm-thumb { width: 170px; min-height: 120px; background-size: cover; background-position: center; flex-shrink: 0; }
.tm-card .tm-body { padding: 16px 20px; }
.tm-card .tm-name { font-family: 'DM Serif Display', serif; font-size: 22px; color: var(--tm-pine); margin-bottom: 6px; }
.tm-card .tm-meta { font-size: 13px; color: #7B8A82; margin-top: 8px; }

/* feature list on the sign-in page */
.tm-features { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin: 6px 0 22px; }
.tm-feature { background: #fff; border-radius: 16px; padding: 16px; box-shadow: 0 2px 8px rgba(31,59,45,.08); }
.tm-feature b { display: block; color: var(--tm-pine); margin-bottom: 4px; }
.tm-feature span { font-size: 13px; color: #55645C; }
@media (max-width: 640px) { .tm-features { grid-template-columns: 1fr; } }
</style>
"""


# ---- pieces ------------------------------------------------------------------------------
LOGO_SVG = Path(__file__).resolve().parent / "static" / "kaeru-logo.svg"
LOGO_PNG = LOGO_SVG.with_suffix(".png")


WORDMARK_SVG = LOGO_SVG.parent / "kaeru-wordmark.svg"
WORDMARK_LIGHT_SVG = LOGO_SVG.parent / "kaeru-wordmark-light.svg"


@lru_cache
def _data_uri(path: Path) -> str:
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    return "data:image/svg+xml;base64," + base64.b64encode(data).decode("ascii")


def logo(size: int = 56) -> str:
    """The Kaeru frog, drawn from our own SVG file (no outside request)."""
    uri = _data_uri(LOGO_SVG)
    return (
        f'<img class="tm-logo" src="{uri}" width="{int(size)}" height="{int(size)}" alt="Kaeru frog">'
        if uri
        else ""
    )


def wordmark(height: int = 48, light: bool = True) -> str:
    """The Kaeru name with its mountain ridge. `light` is for dark backgrounds."""
    uri = _data_uri(WORDMARK_LIGHT_SVG if light else WORDMARK_SVG)
    if not uri:
        return '<span class="tm-wordtext">Kaeru</span>'
    return f'<img class="tm-wordmark" src="{uri}" height="{int(height)}" alt="Kaeru">'


def brand(size: int = 44) -> str:
    """Frog and name, side by side: the sidebar's top."""
    return f'<div class="tm-brand">{logo(size)}{wordmark(size - 4)}</div>'


def hero(
    title: str,
    subtitle: str = "",
    kicker: str = "",
    photo: Photo | None = None,
    badge: str = "",
    tall: bool = False,
    with_logo: bool = False,
) -> str:
    p = photo or PHOTOS["yose"]
    return (
        f'<div class="tm-hero{" tm-tall" if tall else ""}" '
        f"style=\"background-image:url('{esc(p.url())}')\">"
        '<div class="tm-shade"></div><div class="tm-text">'
        + (f'<div class="tm-kicker">{esc(kicker)}</div>' if kicker else "")
        + (
            f'<div class="tm-title tm-lockup">{logo(84)}{wordmark(78)}</div>'
            if with_logo
            else f'<div class="tm-title">{esc(title)}</div>'
        )
        + (f'<div class="tm-sub">{esc(subtitle)}</div>' if subtitle else "")
        + (
            f'<div style="margin-top:10px"><span class="tm-badge">{esc(badge)}</span></div>'
            if badge
            else ""
        )
        + f'</div><div class="tm-credit">{esc(p.credit)}</div></div>'
    )


STEPS = ("Questions", "Watching", "Booked", "Check details", "Plan", "Hiking", "Home")
_STEP_OF = {
    "intake": 0,
    "watching": 1,
    "opening_found": 1,
    "awaiting_booking": 1,
    "reading_email": 2,
    "awaiting_confirmation": 3,
    "confirmed": 4,
    "planning": 4,
    "safety_check": 4,
    "review": 4,
    "plan_ready": 4,
    "hike_active": 5,
    "overdue": 5,
    "completed": 7,  # every step done
}


def steps(status: str) -> str:
    """The trip's journey, like a parcel tracker. Escalated and cancelled trips show no current
    step (the badge says why)."""
    now = _STEP_OF.get(status, -1)
    out = []
    for i, name in enumerate(STEPS):
        cls = "tm-done" if i < now else "tm-now" if i == now else ""
        mark = "✓" if i < now else str(i + 1)
        out.append(
            f'<div class="tm-step {cls}"><div class="tm-dot">{mark}</div>{esc(name)}</div>'
        )
    return f'<div class="tm-steps">{"".join(out)}</div>'


def badge_class(status: str) -> str:
    if status in ("overdue", "escalated", "cancelled"):
        return "tm-bad" if status == "overdue" else "tm-warn"
    if status in ("plan_ready", "completed", "awaiting_booking"):
        return "tm-good"
    return "tm-light"


def status_badge(status: str) -> str:
    return f'<span class="tm-badge {badge_class(status)}">{esc(status_label(status))}</span>'


def ticket(
    place: str,
    arrive: str | None,
    leave: str | None,
    n_nights: object = None,
    tag: str = "",
    extra: list[tuple[str, str]] | None = None,
) -> str:
    """A boarding-pass card: where, ARRIVE → LEAVE, and a stub with the details."""
    stub = "".join(
        f'<div class="tm-label">{esc(k)}</div><div class="tm-small" style="margin-bottom:6px">{esc(v)}</div>'
        for k, v in (extra or [])
    )
    middle = esc(nights(n_nights)) if n_nights not in (None, "") else ""
    return (
        '<div class="tm-ticket">'
        f'<div class="tm-head"><span class="tm-place">{esc(place)}</span>'
        + (f'<span class="tm-badge tm-light">{esc(tag)}</span>' if tag else "")
        + "</div>"
        f'<div><div class="tm-label">Arrive</div><div class="tm-big">{esc(_short(arrive))}</div>'
        f'<div class="tm-small">{esc(nice_date(arrive))}</div></div>'
        f'<div class="tm-arrow">{middle}<span class="tm-line"></span>⛺</div>'
        f'<div><div class="tm-label">Leave</div><div class="tm-big">{esc(_short(leave))}</div>'
        f'<div class="tm-small">{esc(nice_date(leave))}</div></div>'
        f'<div class="tm-stub">{stub}</div>'
        "</div>"
    )


def date_legend() -> str:
    return (
        '<div class="tm-legend"><span class="tm-l-arrive">Arrive</span>'
        '<span class="tm-l-stay">Nights at the campsite</span>'
        '<span class="tm-l-leave">Leave</span></div>'
    )


def trip_card(
    title: str, status: str, photo: Photo, when: str = "", meta: str = ""
) -> str:
    return (
        '<div class="tm-card">'
        f'<div class="tm-thumb" style="background-image:url(\'{esc(photo.url(600))}\')"></div>'
        f'<div class="tm-body"><div class="tm-name">{esc(title)}</div>{status_badge(status)}'
        + (f'<div class="tm-meta">{esc(when)}</div>' if when else "")
        + (f'<div class="tm-meta">{esc(meta)}</div>' if meta else "")
        + "</div></div>"
    )


FEATURES = (
    (
        "Finds a campsite",
        "Watches Recreation.gov for cancellations and tells you the moment one opens.",
    ),
    (
        "Plans safe hikes",
        "Two or three hikes a day that fit your fitness, the weather and the daylight.",
    ),
    (
        "Watches your back",
        "Tap Start hike. If you're not back in time, your emergency contact is told.",
    ),
)


def features() -> str:
    return (
        '<div class="tm-features">'
        + "".join(
            f'<div class="tm-feature"><b>{esc(t)}</b><span>{esc(d)}</span></div>'
            for t, d in FEATURES
        )
        + "</div>"
    )


def _short(day: str | None) -> str:
    """'2027-06-11' -> 'Jun 11'."""
    if not day:
        return "-"
    parts = nice_date(day).split(" ")  # 'Fri Jun 11, 2027'
    return " ".join(parts[1:3]).rstrip(",") if len(parts) >= 3 else day
