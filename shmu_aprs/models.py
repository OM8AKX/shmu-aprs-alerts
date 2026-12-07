"""Dátové modely výstrah."""

from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from enum import IntEnum
from typing import List, Optional, Tuple
from zoneinfo import ZoneInfo


def strip_diacritics(text: str) -> str:
    """Odstráni diakritiku (ú → u, š → s, …) pre APRS komentáre."""
    if not text:
        return ""
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


class AlertLevel(IntEnum):
    NONE = 0
    YELLOW = 1
    ORANGE = 2
    RED = 3

    @property
    def color_sk(self) -> str:
        return {0: "žiadna", 1: "žltá", 2: "oranžová", 3: "červená"}.get(self.value, "?")

    @property
    def color_en(self) -> str:
        return {0: "none", 1: "yellow", 2: "orange", 3: "red"}.get(self.value, "?")

    @property
    def degree_sk(self) -> str:
        return {0: "bez výstrahy", 1: "1. stupňa", 2: "2. stupňa", 3: "3. stupňa"}.get(self.value, "?")

    @property
    def degree_short(self) -> str:
        return {0: "-", 1: "1.st.", 2: "2.st.", 3: "3.st."}.get(self.value, "?")


_EVENT_SYMBOLS: dict[str, Tuple[str, str]] = {
    "búrka": ("\\", "T"), "búrk": ("\\", "T"), "thunderstorm": ("\\", "T"),
    # blesky – vždy overlay table \ + J
    "blesky": ("\\", "J"), "blesk": ("\\",", "J"), "lightning": ("\\", "J"),
    # SPA / povodeň – vždy \N
    "spa": ("\\", "N"), "povod": ("\\", "N"), "flood": ("\\", "N"),
    "vietor": ("\\", "<"), "wind": ("\\", "<"), "víchr": ("\\", "<"),
    "dážď": ("\\", "`"), "rain": ("\\", "`"), "lejak": ("\\", "`"),
    "hmla": ("\\", "H"), "fog": ("\\", "H"),
    "sneženie": ("\\", "*"), "sneh": ("\\", "*"), "snow": ("\\", "*"), "záveje": ("\\", "*"),
    "poľadovica": ("\\", "F"), "mráz": ("\\", "F"), "ľad": ("\\", "F"),
    "horúčava": ("\\", "U"), "vysoké teploty": ("\\", "U"), "nízke teploty": ("\\", "F"),
}


def _symbol_for_event(event: str) -> Optional[Tuple[str, str]]:
    low = (event or "").lower()
    for key, sym in _EVENT_SYMBOLS.items():
        if key in low:
            return sym
    return None


@dataclass
class Alert:
    identifier: str
    event: str
    level: AlertLevel
    headline: str
    description: str
    instruction: str = ""
    areas: List[str] = field(default_factory=list)
    regions: List[str] = field(default_factory=list)
    effective: Optional[datetime] = None
    expires: Optional[datetime] = None
    sent: Optional[datetime] = None
    urgency: str = ""
    severity: str = ""
    certainty: str = ""
    source: str = "SHMU"

    def is_active(self, now: Optional[datetime] = None, lead_hours: float = 0.0) -> bool:
        now = now or datetime.now(timezone.utc)
        if self.expires and now > self.expires:
            return False
        if self.effective:
            start = self.effective - timedelta(hours=lead_hours)
            if now < start:
                return False
        return True

    def aprs_symbol(self) -> Tuple[str, str]:
        # SPA / hydro – výhradne \N
        if self.identifier.startswith("HYDRO-") or self.source == "SHMU-HYDRO":
            return "\\", "N"
        low = (self.event or "").lower()
        if "spa" in low or "povod" in low or "flood" in low:
            return "\\", "N"

        # blesky – výhradne \J
        if self.identifier.startswith("LGT-") or self.source == "LIGHTNING":
            return "\\", "J"
        if "blesk" in low or "lightning" in low:
            return "\\", "J"

        by_event = _symbol_for_event(self.event)
        if by_event:
            table, code = by_event
            if self.level == AlertLevel.RED and code not in ("T", "!", "J", "N"):
                return "\\", "!"
            return table, code
        if self.level == AlertLevel.RED:
            return "\\", "!"
        if self.level == AlertLevel.ORANGE:
            return "\\", "W"
        return "\\", "<"

    def short_comment(self, max_len: int = 67, district: str = "") -> str:
        if self.identifier.startswith("LGT-") or (self.event or "").lower().startswith("blesk"):
            base = self.headline or self.description or "Blesky"
            return strip_diacritics(base)[:max_len]
        if self.identifier.startswith("HYDRO-") or self.source == "SHMU-HYDRO":
            base = self.headline or self.description or "SPA"
            return strip_diacritics(base)[:max_len]
        degree = self.level.degree_short
        place = district or (",".join(self.areas[:2]) if self.areas else "SK")
        validity = ""
        if self.effective or self.expires:
            try:
                tz = ZoneInfo("Europe/Bratislava")
            except Exception:
                tz = None

            def _loc(dt):
                return dt.astimezone(tz) if tz else dt.astimezone()

            eff = _loc(self.effective) if self.effective else None
            exp = _loc(self.expires) if self.expires else None
            if eff and exp:
                validity = f"{eff.strftime('%d.%m %H:%M')}-{exp.strftime('%d.%m %H:%M')}"
            elif exp:
                validity = f"do {exp.strftime('%d.%m %H:%M')}"
            elif eff:
                validity = f"od {eff.strftime('%d.%m %H:%M')}"

        head = f"Vystraha {degree} {place}"
        if validity:
            reserved = len(head) + 1 + len(validity) + 1
            room = max_len - reserved
            event = (self.event or "").strip()
            if room < 1 or not event:
                base = f"{head} {validity}".strip()
            elif len(event) > room:
                event = event[: max(room - 1, 1)] + "..."
                base = f"{head} {event} {validity}"
            else:
                base = f"{head} {event} {validity}"
        else:
            event = (self.event or "").strip()
            base = f"{head} {event}".strip()
            if len(base) > max_len:
                base = base[: max_len - 1] + "..."
        return strip_diacritics(base)[:max_len]

    def full_text(self) -> str:
        parts = [f"SHMU vystraha {self.level.degree_sk}", self.event]
        if self.areas:
            parts.append(" / ".join(self.areas[:4]))
        if self.effective and self.expires:
            try:
                tz = ZoneInfo("Europe/Bratislava")
                eff = self.effective.astimezone(tz)
                exp = self.expires.astimezone(tz)
            except Exception:
                eff = self.effective.astimezone()
                exp = self.expires.astimezone()
            parts.append(f"{eff.strftime('%d.%m.%Y %H:%M')}-{exp.strftime('%d.%m.%Y %H:%M')}")
        elif self.expires:
            parts.append(f"do {self.expires.astimezone().strftime('%d.%m %H:%M')}")
        return strip_diacritics(" | ".join(parts))

    def object_name(self, district_code: str = "") -> str:
        code = (district_code or "SK")[:3].upper()
        raw = f"{self.identifier}|{self.event}"
        h = hashlib.md5(raw.encode("utf-8")).hexdigest().upper()
        rest = 9 - 2 - len(code)
        name = f"SH{code}{h[:rest]}"
        return name[:9].ljust(9)


@dataclass
class ActiveObject:
    alert: Alert
    object_name: str
    last_sent: datetime
    kill_sent: bool = False
    lat: float = 48.67
    lon: float = 19.70
    slot: int = 0
