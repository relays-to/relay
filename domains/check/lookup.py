import dataclasses
import datetime as dt
import ipaddress
import time

import dns.exception
import dns.name
import dns.rdatatype
import dns.resolver
from django.conf import settings


@dataclasses.dataclass(frozen=True, slots=True)
class Answer:
    records: tuple[str, ...] = ()
    failed: bool = False
    ttl: dt.timedelta | None = None
    canonical_name: str | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class MxRecord:
    preference: int
    exchange: str


@dataclasses.dataclass(frozen=True, slots=True)
class MxLookup:
    records: tuple[MxRecord, ...] = ()
    failed: bool = False

    @property
    def exchanges(self) -> tuple[str, ...]:
        return tuple(record.exchange for record in self.records if record.exchange)

    @property
    def is_null(self) -> bool:
        return any(
            record.preference == 0 and not record.exchange for record in self.records
        )


@dataclasses.dataclass(frozen=True, slots=True)
class AsnRecord:
    asn: str
    country_code: str
    network_name: str = ""


class Lookup:
    """Resolve the DNS records one check needs through a cached resolver."""

    DNS_TIMEOUT = dt.timedelta(seconds=2)
    DNS_RETRIES = 3
    DNS_RETRY_DELAY = dt.timedelta(seconds=0.2)
    AUTHORITATIVE_TIMEOUT = dt.timedelta(seconds=3)
    AUTHORITATIVE_TRY_TIMEOUT = dt.timedelta(seconds=1)
    AUTHORITATIVE_TRIES = 2
    ASN_TIMEOUT = dt.timedelta(seconds=1)
    TRANSIENT_ERRORS = (
        dns.exception.Timeout,
        dns.resolver.NoNameservers,
    )

    def __init__(self) -> None:
        self._memo: dict[tuple[dns.rdatatype.RdataType, str], Answer] = {}
        self._asn_memo: dict[str, AsnRecord | None] = {}
        self._resolver = dns.resolver.Resolver()
        self._resolver.lifetime = self.DNS_TIMEOUT.total_seconds()
        self._resolver.cache = dns.resolver.Cache()
        self._public_resolver = dns.resolver.Resolver(configure=False)
        self._public_resolver.nameservers = settings.DNS_PUBLIC_RESOLVERS
        self._public_resolver.lifetime = self.DNS_TIMEOUT.total_seconds()

    @staticmethod
    def render_record(record, record_type: dns.rdatatype.RdataType) -> str:
        """Render one record as the text the checks compare."""
        match record_type:
            case dns.rdatatype.TXT:
                return b"".join(record.strings).decode("utf-8", "replace")
            case dns.rdatatype.MX:
                return f"{record.preference} {str(record.exchange).rstrip('.')}"
            case dns.rdatatype.A | dns.rdatatype.AAAA:
                return record.address
            case _:
                return str(record)

    def resolve(
        self,
        resolver: dns.resolver.Resolver,
        name: str,
        record_type: dns.rdatatype.RdataType,
        tries: int,
        lifetime: dt.timedelta | None = None,
    ) -> dns.resolver.Answer:
        deadline_at = (
            None if lifetime is None else time.monotonic() + lifetime.total_seconds()
        )
        for attempt in range(tries):
            remaining_seconds = (
                resolver.lifetime
                if deadline_at is None
                else deadline_at - time.monotonic()
            )
            if remaining_seconds <= 0:
                raise dns.exception.Timeout()
            try:
                return resolver.resolve(name, record_type, lifetime=remaining_seconds)
            except self.TRANSIENT_ERRORS:
                if attempt == tries - 1:
                    raise
                time.sleep((self.DNS_RETRY_DELAY * 2**attempt).total_seconds())
        raise dns.exception.Timeout()

    def query(
        self,
        name: str,
        record_type: dns.rdatatype.RdataType,
        lifetime: dt.timedelta | None = None,
        resolver: dns.resolver.Resolver | None = None,
    ) -> Answer:
        """Resolve one name and type, retrying transient resolver failures."""
        key = record_type, name.lower().rstrip(".")
        if (answer := self._memo.get(key)) is not None:
            return answer
        try:
            answers = self.resolve(
                resolver or self._resolver,
                name,
                record_type,
                self.DNS_RETRIES,
                lifetime,
            )
        except dns.resolver.NXDOMAIN, dns.resolver.NoAnswer:
            answer = Answer()
        except dns.exception.DNSException:
            answer = Answer(failed=True)
        else:
            answer = Answer(
                tuple(self.render_record(record, record_type) for record in answers),
                ttl=dt.timedelta(seconds=answers.rrset.ttl),
                canonical_name=str(answers.canonical_name).rstrip("."),
            )
        if not answer.failed or lifetime is None:
            self._memo[key] = answer
        return answer

    def text(self, name: str) -> tuple[str, ...] | None:
        answer = self.query(name, dns.rdatatype.TXT)
        return None if answer.failed else answer.records

    def addresses(self, host: str) -> tuple[str, ...]:
        return (
            self.query(host, dns.rdatatype.A).records
            + self.query(host, dns.rdatatype.AAAA).records
        )

    def resolve_zone(self, name: str) -> str | None:
        """Return the DNS zone apex that owns the name."""
        try:
            candidate = dns.name.from_text(name)
        except dns.exception.DNSException, ValueError:
            return None
        while len(candidate) > 2:
            answer = self.query(str(candidate), dns.rdatatype.SOA)
            if answer.records:
                return answer.canonical_name or str(candidate).rstrip(".")
            candidate = candidate.parent()
        return None

    def ttl(
        self, name: str, record_type: dns.rdatatype.RdataType
    ) -> dt.timedelta | None:
        answer = self.query(name, record_type)
        if answer.failed or not answer.records:
            return None
        published = self.authoritative_ttl(answer.canonical_name or name, record_type)
        if published is None:
            return None
        self._memo[record_type, name.lower().rstrip(".")] = dataclasses.replace(
            answer, ttl=published
        )
        return published

    def authoritative_nameservers(self, name: str):
        candidate = dns.name.from_text(name)
        deadline_at = time.monotonic() + self.AUTHORITATIVE_TIMEOUT.total_seconds()
        while (
            len(candidate) > 1
            and (remaining_seconds := deadline_at - time.monotonic()) > 0
        ):
            try:
                answer = self.resolve(
                    self._resolver,
                    str(candidate),
                    dns.rdatatype.NS,
                    self.DNS_RETRIES,
                    dt.timedelta(seconds=remaining_seconds / (len(candidate) - 1)),
                )
            except dns.exception.DNSException:
                pass
            else:
                return answer
            candidate = candidate.parent()
        return None

    def authoritative_ttl(
        self, name: str, record_type: dns.rdatatype.RdataType
    ) -> dt.timedelta | None:
        """Read the TTL the zone publishes, not the decayed one from a cache."""
        if nameservers := self.authoritative_nameservers(name):
            deadline_at = time.monotonic() + self.AUTHORITATIVE_TIMEOUT.total_seconds()
            addresses = (
                address
                for nameserver in list(nameservers)[: self.AUTHORITATIVE_TRIES]
                if (remaining_seconds := deadline_at - time.monotonic()) > 0
                for address in self.query(
                    str(nameserver.target),
                    dns.rdatatype.A,
                    dt.timedelta(seconds=remaining_seconds),
                ).records
                if (parsed_address := ipaddress.ip_address(address)).is_global
                and not parsed_address.is_multicast
            )
            authority = dns.resolver.Resolver(configure=False)
            authority.timeout = self.AUTHORITATIVE_TRY_TIMEOUT.total_seconds()
            for address in addresses:
                if (remaining_seconds := deadline_at - time.monotonic()) <= 0:
                    break
                authority.nameservers = [address]
                try:
                    answer = self.resolve(
                        authority,
                        name,
                        record_type,
                        self.AUTHORITATIVE_TRIES,
                        dt.timedelta(seconds=remaining_seconds),
                    )
                except dns.exception.DNSException:
                    pass
                else:
                    return dt.timedelta(seconds=answer.rrset.ttl)
        return None

    def ptr(self, address: str) -> tuple[str, ...] | None:
        answer = self.query(
            ipaddress.ip_address(address).reverse_pointer,
            dns.rdatatype.PTR,
            resolver=self._public_resolver,
        )
        if answer.failed:
            return None
        return tuple(name.rstrip(".") for name in answer.records)

    def mx(self, name: str) -> MxLookup:
        answer = self.query(name, dns.rdatatype.MX)
        if answer.failed:
            return MxLookup(failed=True)
        records = (
            MxRecord(int(preference), exchange)
            for preference, _, exchange in (
                record.partition(" ") for record in answer.records
            )
        )
        return MxLookup(
            records=tuple(sorted(records, key=lambda record: record.preference))
        )

    def fetch_txt_fields(self, query_name: str) -> list[str] | None:
        try:
            answer = self.resolve(
                self._resolver,
                query_name,
                dns.rdatatype.TXT,
                1,
                self.ASN_TIMEOUT,
            )
        except dns.exception.DNSException:
            pass
        else:
            for record in answer:
                fields = [
                    field.strip()
                    for field in self.render_record(record, dns.rdatatype.TXT).split(
                        "|"
                    )
                ]
                if len(fields) >= 2:
                    return fields
        return None

    def fetch_asn(self, address: str) -> AsnRecord | None:
        record = self._asn_memo.get(address)
        if address not in self._asn_memo:
            try:
                parsed_address = ipaddress.ip_address(address)
            except ValueError:
                pass
            else:
                if isinstance(parsed_address, ipaddress.IPv6Address):
                    nibbles = parsed_address.exploded.replace(":", "")
                    query_name = ".".join(reversed(nibbles)) + ".origin6.asn.cymru.com"
                else:
                    query_name = (
                        ".".join(reversed(str(parsed_address).split(".")))
                        + ".origin.asn.cymru.com"
                    )
                origin_fields = self.fetch_txt_fields(query_name)
                if origin_fields and (asn_tokens := origin_fields[0].split()):
                    asn = asn_tokens[0]
                    origin_country_code = (
                        origin_fields[2] if len(origin_fields) > 2 else ""
                    )
                    asn_fields = self.fetch_txt_fields(f"AS{asn}.asn.cymru.com")
                    country_code = (
                        asn_fields[1] if asn_fields and len(asn_fields) > 1 else ""
                    ).upper() or origin_country_code.upper()
                    network_name = (
                        asn_fields[4].split(" - ", 1)[-1].rsplit(",", 1)[0].strip()
                        if asn_fields and len(asn_fields) > 4
                        else ""
                    )
                    record = AsnRecord(
                        asn=asn,
                        country_code=country_code,
                        network_name=network_name,
                    )
            self._asn_memo[address] = record
        return record
