"""rspamd spam-detection client."""

import dataclasses
from enum import StrEnum

import httpx
from django.conf import settings


class SpamAction(StrEnum):
    NO_ACTION = "no action"
    GREYLIST = "greylist"
    ADD_HEADER = "add header"
    REWRITE_SUBJECT = "rewrite subject"
    SOFT_REJECT = "soft reject"
    REJECT = "reject"


class VirusAction(StrEnum):
    CLEAN = "clean"
    INFECTED = "infected"
    ENCRYPTED = "encrypted"
    MACRO = "macro"
    LIMITS = "limits"


class ScannerUnavailableError(Exception):
    """ClamAV did not complete a scan, so the message is still unscanned."""


@dataclasses.dataclass(frozen=True, slots=True)
class SpamResult:
    """Outcome of a rspamd scan."""

    # rspamd reuses `soft reject` for greylisting and rate limiting, so the failure
    # symbol is the only signal that a scan did not complete.
    SCANNER_FAILURE_SYMBOL = "CLAM_VIRUS_FAIL"
    VIRUS_SYMBOL = "CLAM_VIRUS"
    VIRUS_ENCRYPTED_SYMBOL = "CLAM_VIRUS_ENCRYPTED"
    VIRUS_MACRO_SYMBOL = "CLAM_VIRUS_MACRO"
    VIRUS_LIMITS_SYMBOL = "CLAM_VIRUS_LIMITS"
    # rspamd derives every antivirus symbol from the main one, and adds none of
    # them when a scan comes back clean.
    ANTIVIRUS_SYMBOL_PREFIX = VIRUS_SYMBOL
    # A detection outranks an uninspectable part, which outranks a scanner limit.
    VIRUS_SYMBOL_VERDICTS = (
        (VIRUS_SYMBOL, VirusAction.INFECTED),
        (VIRUS_ENCRYPTED_SYMBOL, VirusAction.ENCRYPTED),
        (VIRUS_MACRO_SYMBOL, VirusAction.MACRO),
        (VIRUS_LIMITS_SYMBOL, VirusAction.LIMITS),
    )

    score: float = 0.0
    action: SpamAction = SpamAction.NO_ACTION
    virus_action: VirusAction = VirusAction.CLEAN
    virus_name: str = ""
    virus_symbols: dict[str, dict] = dataclasses.field(default_factory=dict)
    scan_ms: float | None = None
    antivirus_ms: float | None = None
    profile_ms: dict[str, float] = dataclasses.field(default_factory=dict)

    @classmethod
    def from_response(cls, payload: dict) -> SpamResult:
        """Create a SpamResult from a rspamd /checkv2 JSON response."""
        symbols = {
            name: symbol
            for name, symbol in payload["symbols"].items()
            # The failure symbol raises in check_message, so it gets no verdict.
            if name.startswith(cls.ANTIVIRUS_SYMBOL_PREFIX)
            and name != cls.SCANNER_FAILURE_SYMBOL
        }
        virus_action = VirusAction.CLEAN
        for symbol, verdict in cls.VIRUS_SYMBOL_VERDICTS:
            if symbol in symbols:
                virus_action = verdict
                break
        virus_options = symbols.get(cls.VIRUS_SYMBOL, {}).get("options") or []
        score = float(payload.get("score") or 0.0)
        try:
            action = SpamAction(payload.get("action", "no action"))
        except ValueError:
            action = SpamAction.NO_ACTION
        # rspamd profiles a sample of tasks, so the map is usually empty. A
        # reported zero is a cached scan, so it counts as measured.
        profile_ms = {
            name: round(float(timing), 1)
            for name, timing in (payload.get("profile") or {}).items()
        }
        antivirus_timings = [
            timing
            for name, timing in profile_ms.items()
            if name.startswith(cls.ANTIVIRUS_SYMBOL_PREFIX)
        ]
        antivirus_ms = round(sum(antivirus_timings), 1) if antivirus_timings else None
        time_real_secs = payload.get("time_real")
        scan_ms = (
            None if time_real_secs is None else round(float(time_real_secs) * 1000, 1)
        )
        return cls(
            score=score,
            action=action,
            virus_action=virus_action,
            virus_name=str(virus_options[0]) if virus_options else "",
            virus_symbols=symbols,
            scan_ms=scan_ms,
            antivirus_ms=antivirus_ms,
            profile_ms=profile_ms,
        )


async def check_message(raw_bytes: bytes, client_ip: str) -> SpamResult:
    """Return the rspamd score and action for a raw message."""
    headers = {
        "Password": settings.RSPAMD_PASSWORD,
        # Symbol timings come back only for profiled tasks, see
        # https://docs.rspamd.com/developers/protocol/
        "Profile": "yes",
    }
    if client_ip:
        headers["Ip"] = client_ip
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.post(
            f"{settings.RSPAMD_URL.rstrip('/')}/checkv2",
            content=raw_bytes,
            headers=headers,
        )
        response.raise_for_status()
    payload = response.json()
    if SpamResult.SCANNER_FAILURE_SYMBOL in payload["symbols"]:
        raise ScannerUnavailableError
    return SpamResult.from_response(payload)
