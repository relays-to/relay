import dataclasses
import ipaddress
import logging
import re
from contextlib import suppress
from email import message_from_bytes
from enum import StrEnum

import dkim
import dns.exception
import dns.resolver

logger = logging.getLogger(__name__)


class Alignment(StrEnum):
    PASS = "pass"  # noqa: S105
    FAIL = "fail"


class AuthResult(StrEnum):
    PASS = "pass"  # noqa: S105
    FAIL = "fail"
    NEUTRAL = "neutral"
    NONE = "none"
    PERMERROR = "permerror"
    TEMPERROR = "temperror"


class Disposition(StrEnum):
    NONE = "none"
    QUARANTINE = "quarantine"
    REJECT = "reject"


@dataclasses.dataclass(frozen=True, slots=True)
class DmarcPolicy:
    p: str = ""
    sp: str = "none"
    adkim: str = "r"
    aspf: str = "r"
    rua: str = ""
    ruf: str = ""
    pct: int = 100
    is_published: bool = False
    temperror: bool = False
    record_count: int = 0

    @classmethod
    def lookup(cls, domain):
        try:
            resolver = dns.resolver.Resolver()
            resolver.lifetime = 2.0
            records = resolver.resolve(f"_dmarc.{domain}", "TXT")
        except dns.resolver.NXDOMAIN, dns.resolver.NoAnswer:
            return cls()
        except dns.exception.Timeout, dns.resolver.NoNameservers:
            logger.warning("DMARC DNS lookup failed for %r", domain, exc_info=True)
            return cls(temperror=True)
        except dns.exception.DNSException:
            logger.warning(
                "DMARC DNS lookup failed for malformed domain %r",
                domain,
                exc_info=True,
            )
            return cls()
        return cls.from_records(records)

    @staticmethod
    def get_text(record) -> str:
        """Return a TXT record as plain text."""
        if isinstance(record, str):
            return record
        return "".join(
            chunk.decode() if isinstance(chunk, bytes) else chunk
            for chunk in record.strings
        )

    @classmethod
    def from_records(cls, records):
        matching_records = [
            text
            for record in records
            if (text := cls.get_text(record)).lower().startswith("v=dmarc1")
        ]
        tags = {}
        for part in matching_records[0].split(";") if matching_records else ():
            part = part.strip()
            if "=" in part:
                tag_name, tag_value = (
                    component.strip() for component in part.split("=", 1)
                )
                if tag_name in {"p", "sp", "adkim", "aspf", "rua", "ruf"}:
                    tags[tag_name] = tag_value
                elif tag_name == "pct":
                    with suppress(ValueError):
                        tags[tag_name] = int(tag_value)
        return cls(
            **tags,
            is_published=bool(matching_records),
            record_count=len(matching_records),
        )

    @property
    def rua_address(self):
        return self.extract_mailto_address(self.rua)

    @property
    def ruf_address(self):
        return self.extract_mailto_address(self.ruf)

    def calculate_disposition(self, dkim_authenticated: bool, spf_authenticated: bool):
        """Return the policy disposition for mechanisms that passed and aligned."""
        if dkim_authenticated or spf_authenticated:
            return Disposition.NONE
        match self.p:
            case Disposition.QUARANTINE:
                return Disposition.QUARANTINE
            case Disposition.REJECT:
                return Disposition.REJECT
            case _:
                return Disposition.NONE

    @staticmethod
    def extract_mailto_address(value):
        if not value:
            return ""
        for part in value.split(","):
            part = part.strip()
            if part.startswith("mailto:"):
                return part.removeprefix("mailto:").strip()
        return ""


@dataclasses.dataclass(frozen=True, slots=True)
class DmarcEvaluation:
    RECEIVED_IP_PATTERN = re.compile(r"\[(\d+\.\d+\.\d+\.\d+)\]|\[([0-9a-fA-F:]+)\]")
    EMAIL_DOMAIN_PATTERN = re.compile(r"@([\w.-]+)")

    source_ip_address: str | None
    header_from: str
    envelope_from: str
    dkim_domain: str
    dkim_result: AuthResult
    dkim_alignment: Alignment
    spf_domain: str
    spf_result: AuthResult
    spf_alignment: Alignment
    disposition: Disposition
    dmarc_policy_is_published: bool = False
    dmarc_policy_temperror: bool = False

    @property
    def dmarc_authenticated(self) -> bool:
        """Return whether DMARC passed: a mechanism passed and is aligned (RFC 7489 §6.6.2)."""
        return self.is_authenticated(
            self.dkim_result, self.dkim_alignment
        ) or self.is_authenticated(self.spf_result, self.spf_alignment)

    @staticmethod
    def is_authenticated(result: AuthResult, alignment: Alignment) -> bool:
        """Return whether an authentication mechanism passed and is aligned."""
        return result is AuthResult.PASS and alignment is Alignment.PASS

    @classmethod
    def from_message(cls, incoming_message):
        """Return DMARC evaluation results for an incoming message."""
        return cls.from_bytes(
            incoming_message.raw_body.read(),
            incoming_message.mail_from,
        )

    @classmethod
    def from_bytes(cls, raw_bytes, mail_from, client_ip: str = ""):
        """
        Evaluate DMARC for a message from raw bytes.

        SPF is evaluated against client_ip, the SMTP session's connecting
        address, so forged Received headers cannot authenticate a sender.
        Callers without a session address fall back to the Received headers.
        """
        message = message_from_bytes(raw_bytes)
        header_from_domain = cls.extract_domain(message.get("From", ""))
        envelope_from_domain = cls.extract_domain(mail_from)
        source_ip = client_ip or cls.extract_source_ip(message)
        policy = DmarcPolicy.lookup(header_from_domain)
        dkim_result, dkim_domain = cls.verify_dkim(raw_bytes)
        spf_result, spf_domain = cls.check_spf(source_ip, envelope_from_domain)
        dkim_alignment = (
            Alignment.PASS
            if cls.check_alignment(dkim_domain, header_from_domain, policy.adkim)
            else Alignment.FAIL
        )
        spf_alignment = (
            Alignment.PASS
            if cls.check_alignment(spf_domain, header_from_domain, policy.aspf)
            else Alignment.FAIL
        )
        return cls(
            source_ip_address=source_ip,
            header_from=header_from_domain,
            envelope_from=envelope_from_domain,
            dkim_domain=dkim_domain,
            dkim_result=dkim_result,
            dkim_alignment=dkim_alignment,
            spf_domain=spf_domain,
            spf_result=spf_result,
            spf_alignment=spf_alignment,
            disposition=policy.calculate_disposition(
                cls.is_authenticated(dkim_result, dkim_alignment),
                cls.is_authenticated(spf_result, spf_alignment),
            ),
            dmarc_policy_is_published=policy.is_published,
            dmarc_policy_temperror=policy.temperror,
        )

    @classmethod
    def extract_domain(cls, email_or_header):
        if match := cls.EMAIL_DOMAIN_PATTERN.search(email_or_header):
            return match.group(1).lower()
        return email_or_header.lower().strip()

    @classmethod
    def extract_source_ip(cls, message):
        for header in message.get_all("Received", []):
            if match := cls.RECEIVED_IP_PATTERN.search(header):
                ip_address = match.group(1) or match.group(2)
                with suppress(ValueError):
                    ipaddress.ip_address(ip_address)
                    return ip_address
        return None

    @staticmethod
    def verify_dkim(raw_bytes):
        try:
            verified = dkim.verify(raw_bytes)
        except dkim.DKIMException, IndexError:
            logger.warning("DKIM verification failed", exc_info=True)
            return AuthResult.PERMERROR, ""
        if verified:
            message = message_from_bytes(raw_bytes)
            for key, value in message.items():
                if key.lower() == "dkim-signature":
                    parameters = dict(
                        part.strip().split("=", 1)
                        for part in value.split(";")
                        if "=" in part.strip()
                    )
                    return AuthResult.PASS, parameters.get("d", "")
            return AuthResult.PASS, ""
        return AuthResult.FAIL, ""

    @staticmethod
    def check_spf(source_ip, domain):
        if not (source_ip and domain):
            return AuthResult.NONE, domain
        try:
            resolver = dns.resolver.Resolver()
            resolver.lifetime = 2.0
            records = resolver.resolve(domain, "TXT")
        except dns.resolver.NXDOMAIN, dns.resolver.NoAnswer:
            return AuthResult.NONE, domain
        except dns.exception.Timeout, dns.resolver.NoNameservers:
            logger.warning("SPF DNS lookup failed for %r", domain, exc_info=True)
            return AuthResult.TEMPERROR, domain
        except dns.exception.DNSException:
            logger.warning(
                "SPF DNS lookup failed for malformed domain %r",
                domain,
                exc_info=True,
            )
            return AuthResult.NONE, domain
        return DmarcEvaluation.calculate_spf_result(records, source_ip, domain)

    @staticmethod
    def calculate_spf_result(records, source_ip, domain):
        """Return the SPF result for the domain's TXT records."""
        for record in records:
            record_text = "".join(
                string.decode() if isinstance(string, bytes) else string
                for string in record.strings
            )
            if record_text.startswith("v=spf1"):
                for mechanism in record_text.split():
                    if (
                        mechanism == "a"
                        or mechanism == "mx"
                        or mechanism == f"ip4:{source_ip}"
                    ):
                        return AuthResult.PASS, domain
                    if mechanism in ("~all", "-all"):
                        return AuthResult.FAIL, domain
                    if mechanism in ("+all", "?all"):
                        return AuthResult.NEUTRAL, domain
                return AuthResult.NEUTRAL, domain
        return AuthResult.NONE, domain

    @staticmethod
    def check_alignment(authenticated_domain, header_from_domain, policy):
        if authenticated_domain and header_from_domain:
            mode = policy if isinstance(policy, str) else "r"
            authenticated = authenticated_domain.lower()
            header = header_from_domain.lower()
            match mode:
                case "s":
                    return authenticated == header
                case _:
                    return (
                        authenticated == header
                        or authenticated.endswith(f".{header}")
                        or header.endswith(f".{authenticated}")
                    )
        return False
