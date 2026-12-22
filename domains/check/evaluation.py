import concurrent.futures
import contextlib
import dataclasses
import datetime as dt
import functools
import hashlib
import ipaddress
import re
import smtplib
import socket
import ssl
import threading
import time
import typing
from collections.abc import Iterable, Iterator, Mapping
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit, urlunsplit

import dns.rdatatype
import httpx
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec, ed448, mldsa, rsa
from cryptography.hazmat.primitives.asymmetric.types import PublicKeyTypes
from django.conf import settings
from django.core.cache import cache

from abstract.blocklists import (
    PUBLIC_ADDRESS_PROVIDERS,
    REFUSAL_NETWORK,
    BlocklistProvider,
    reverse_pointer,
)
from abstract.templatetags.abstract import human_duration
from domains.mailauth import DmarcPolicy
from domains.mta_sts import MtaStsRecord

from .jurisdictions import match_provider
from .lookup import Lookup, MxLookup


@dataclasses.dataclass(frozen=True, slots=True)
class SubCheck:
    label: str
    status: str
    detail: str
    severity: str = "broken"
    addresses: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True, slots=True)
class CheckResult:
    key: str
    label: str
    detail: str
    subchecks: tuple[SubCheck, ...] = ()
    metadata: Mapping[str, typing.Any] = dataclasses.field(default_factory=dict)

    @property
    def status(self) -> str:
        if any(
            subcheck.status == "fail" and subcheck.severity != "weak"
            for subcheck in self.subchecks
        ):
            return "fail"
        if any(subcheck.status == "fail" for subcheck in self.subchecks):
            return "partial"
        if any(subcheck.status == "pass" for subcheck in self.subchecks):
            return "pass"
        return "partial"


class Check:
    """Grade one aspect of a domain's mail configuration."""

    KEY: typing.ClassVar[str]
    LABEL: typing.ClassVar[str]
    SLUG: typing.ClassVar[str | None] = None
    HINTS: typing.ClassVar[Mapping[str, str]] = {}
    CHECKS: typing.ClassVar[tuple[type[Check], ...]] = ()
    TTL_MIN = dt.timedelta(minutes=30)
    # Resolvers return the remaining TTL, so a record can answer with minutes
    # left. Absorb that countdown before calling a record too short-lived.
    TTL_TOLERANCE = dt.timedelta(minutes=5)
    TTL_HINT = f"Raise the record's TTL to at least {human_duration(TTL_MIN)}."
    MAX_LISTED_ADDRESSES = 5
    TRANSITION_NETWORKS = (
        ipaddress.ip_network("64:ff9b::/96"),
        ipaddress.ip_network("64:ff9b:1::/48"),
        ipaddress.ip_network("2002::/16"),
        ipaddress.ip_network("2001::/32"),
    )

    @classmethod
    def run(cls, name: str, lookup: Lookup) -> CheckResult:
        """Grade the domain and return the result of this check."""
        raise NotImplementedError

    @staticmethod
    def escape_markdown(value: str) -> str:
        """Neutralize Markdown syntax in remote text that reaches a detail."""
        return re.sub(r"([\\`*_~\[\]])", r"\\\1", " ".join(value.split()))

    @classmethod
    def hint(cls, label: str) -> str:
        """Return the remediation hint for a subcheck label."""
        if label.endswith("TTL"):
            return cls.TTL_HINT
        return cls.HINTS.get(label, "")

    @classmethod
    def upgrade_subcheck(cls, subcheck: dict[str, typing.Any]) -> dict[str, typing.Any]:
        """Map a stored subcheck from an older check version to the current label."""
        return subcheck

    @classmethod
    def evaluate(cls, name: str) -> Iterator[CheckResult]:
        lookup = Lookup()
        for check in cls.CHECKS:
            yield check.run(name, lookup)

    @classmethod
    def by_key(cls, key: str) -> type[Check] | None:
        return next((check for check in cls.CHECKS if key == check.KEY), None)

    @classmethod
    def order(cls) -> tuple[str, ...]:
        return tuple(check.KEY for check in cls.CHECKS)

    @classmethod
    def slugs(cls) -> dict[str, str]:
        return {check.KEY: check.SLUG for check in cls.CHECKS if check.SLUG}

    @classmethod
    def hint_for(cls, key: str, label: str) -> str:
        check = cls.by_key(key)
        return check.hint(label) if check is not None else ""

    @classmethod
    def result(
        cls,
        subchecks: Iterable[SubCheck],
        detail: str | None = None,
        metadata: Mapping[str, typing.Any] | None = None,
    ) -> CheckResult:
        """Collect the subchecks into a result that summarizes them by default."""
        subchecks = tuple(subchecks)
        if detail is None:
            detail = (
                "; ".join(
                    f"{subcheck.label}: {subcheck.detail}" for subcheck in subchecks
                )
                + "."
            )
        return CheckResult(cls.KEY, cls.LABEL, detail, subchecks, metadata or {})

    @classmethod
    def ttl_subcheck(
        cls,
        label: str,
        name: str,
        record_type: dns.rdatatype.RdataType,
        lookup: Lookup,
    ) -> SubCheck:
        """Grade a record's TTL against the shared minimum."""
        ttl = lookup.ttl(name, record_type)
        if ttl is None:
            return SubCheck(label, "skip", "No TTL reported")
        if ttl % dt.timedelta(minutes=1) == dt.timedelta(seconds=59):
            # Some providers answer one second short of the published value.
            ttl += dt.timedelta(seconds=1)
        detail = human_duration(ttl)
        if ttl + cls.TTL_TOLERANCE >= cls.TTL_MIN:
            return SubCheck(label, "pass", detail)
        return SubCheck(label, "fail", detail, severity="weak")

    @classmethod
    def is_global_address(cls, address: str) -> bool:
        """Reject addresses that are private or belong to a transition range."""
        try:
            parsed_address = ipaddress.ip_address(address)
        except ValueError:
            return False
        return parsed_address.is_global and not (
            isinstance(parsed_address, ipaddress.IPv6Address)
            and (
                parsed_address.ipv4_mapped is not None
                or any(parsed_address in network for network in cls.TRANSITION_NETWORKS)
            )
        )


class MxCheck(Check):
    """Grade the MX records and their TTL."""

    KEY = "mx"
    LABEL = "MX"
    SLUG = "mx"
    HINTS = {
        "MX record": "Publish an MX record that points at the server that receives mail for this domain.",
        "Google Workspace": (
            "Google Workspace now uses smtp.google.com, priority 1. "
            "[Update the MX records]"
            "(https://knowledge.workspace.google.com/admin/domains/"
            "set-up-mx-records-for-google-workspace)"
        ),
    }
    MAX_MX_EXCHANGES = 5
    GOOGLE_WORKSPACE_EXCHANGE = "smtp.google.com"
    GOOGLE_LEGACY_EXCHANGES = ("aspmx.l.google.com", "googlemail.com")

    @classmethod
    def is_legacy_google_exchange(cls, exchange: str) -> bool:
        exchange = exchange.lower()
        return any(
            exchange == legacy or exchange.endswith(f".{legacy}")
            for legacy in cls.GOOGLE_LEGACY_EXCHANGES
        )

    @classmethod
    def google_subcheck(cls, mx: MxLookup) -> SubCheck | None:
        legacy = [
            exchange
            for exchange in mx.exchanges
            if cls.is_legacy_google_exchange(exchange)
        ]
        if legacy:
            detail = ", ".join(legacy[: cls.MAX_MX_EXCHANGES])
            if len(legacy) > cls.MAX_MX_EXCHANGES:
                detail += f" (+{len(legacy) - cls.MAX_MX_EXCHANGES} more)"
            return SubCheck(
                "Google Workspace",
                "fail",
                f"Legacy MX records: {detail}",
                severity="weak",
            )
        current = next(
            (
                record
                for record in mx.records
                if record.exchange.lower() == cls.GOOGLE_WORKSPACE_EXCHANGE
            ),
            None,
        )
        if current is not None:
            return SubCheck(
                "Google Workspace",
                "pass",
                f"{current.exchange}, priority {current.preference}",
            )
        return None

    @classmethod
    def calculate_jurisdiction(cls, mx: MxLookup, lookup: Lookup) -> dict:
        providers = []
        networks = []
        country_codes = []
        seen = set()
        for exchange in mx.exchanges[: cls.MAX_MX_EXCHANGES]:
            if exchange not in seen:
                seen.add(exchange)
                if provider := match_provider(exchange):
                    providers.append(
                        {
                            "provider_name": provider["name"],
                            "country_code": provider["country_code"],
                            "exchange": exchange,
                        }
                    )
                    if provider["country_code"] not in country_codes:
                        country_codes.append(provider["country_code"])
                addresses = list(
                    dict.fromkeys(
                        address
                        for address in lookup.addresses(exchange)
                        if cls.is_global_address(address)
                    )
                )
                if addresses:
                    asn = lookup.fetch_asn(addresses[0])
                    if asn is not None:
                        networks.append(
                            {
                                "asn": asn.asn,
                                "network_name": asn.network_name,
                                "country_code": asn.country_code,
                                "address": addresses[0],
                            }
                        )
                        if asn.country_code and asn.country_code not in country_codes:
                            country_codes.append(asn.country_code)
        return {
            "providers": providers,
            "networks": networks,
            "country_codes": country_codes,
        }

    @classmethod
    def run(cls, name: str, lookup: Lookup) -> CheckResult:
        mx = lookup.mx(name)
        if mx.failed:
            record = SubCheck("MX record", "skip", "Lookup failed")
        elif mx.is_null:
            record = SubCheck("MX record", "pass", "Null MX, no mail is received")
        elif not mx.exchanges:
            record = SubCheck("MX record", "fail", "No MX record", severity="blocking")
        else:
            exchanges = mx.exchanges[: cls.MAX_MX_EXCHANGES]
            detail = ", ".join(exchanges)
            if len(mx.exchanges) > cls.MAX_MX_EXCHANGES:
                detail += f" (+{len(mx.exchanges) - cls.MAX_MX_EXCHANGES} more)"
            record = SubCheck("MX record", "pass", detail)
        subchecks = [record]
        if record.status == "pass":
            subchecks.append(cls.ttl_subcheck("MX TTL", name, dns.rdatatype.MX, lookup))
            if google := cls.google_subcheck(mx):
                subchecks.append(google)
        result = cls.result(subchecks)
        if mx.failed or mx.is_null or not mx.exchanges:
            return result
        return dataclasses.replace(
            result,
            metadata={"jurisdiction": cls.calculate_jurisdiction(mx, lookup)},
        )


@dataclasses.dataclass(frozen=True, slots=True)
class SpfLookup:
    records: tuple[str, ...] = ()
    addresses: tuple[str, ...] = ()
    exact: tuple[str, ...] = ()
    hosts: tuple[str, ...] = ()
    lookups: int = 0
    sampled: int = 0
    exhausted: bool = False
    error: bool = False


@dataclasses.dataclass(slots=True)
class SpfWalk:
    """Follow an SPF record graph and collect the addresses it authorizes."""

    lookup: Lookup
    visited: set[str] = dataclasses.field(default_factory=set)
    addresses: list[str] = dataclasses.field(default_factory=list)
    exact: list[str] = dataclasses.field(default_factory=list)
    hosts: list[str] = dataclasses.field(default_factory=list)
    lookups: int = 0
    sampled: int = 0
    exhausted: bool = False

    def walk_record(self, domain: str, record: str) -> None:
        """Walk one SPF record and count the DNS lookups it needs."""
        # Every term that triggers a query counts against the RFC 7208 limit.
        self.lookups += sum(
            token.lstrip("+-~?").split(":", 1)[0].split("=", 1)[0].lower()
            in SpfCheck.SPF_LOOKUP_TERMS
            for token in record.split()[1:]
        )
        if self.lookups > SpfCheck.SPF_MAX_LOOKUPS:
            self.exhausted = True
        else:
            for token in record.split()[1:]:
                self.walk_token(domain, token)

    def walk_token(self, domain: str, token: str) -> None:
        """Walk one SPF term."""
        token = token.lstrip("+-~?")
        if token.startswith("redirect="):
            self.follow(token.removeprefix("redirect="))
        else:
            self.walk_mechanism(domain, token)

    def walk_mechanism(self, domain: str, token: str) -> None:
        """Walk a mechanism that carries a host, a prefix, or a nested SPF record."""
        mechanism, _, argument = token.partition(":")
        match mechanism:
            case "include":
                self.follow(argument)
            case "a" | "mx" if "%" not in argument:
                host, _, prefix = argument.partition("/")
                self.add_mechanism_addresses(mechanism, host, prefix, domain)
            case "ip4" | "ip6" if "%" not in argument:
                host, slash, prefix = argument.partition("/")
                if slash:
                    self.add_network(host, prefix)
                else:
                    self.addresses.append(host)
                    self.exact.append(host)

    def follow(self, name: str) -> None:
        """Walk a nested SPF record once per name."""
        key = name.lower()
        if key not in self.visited:
            self.visited.add(key)
            records = self.lookup.text(name)
            spf_records = tuple(
                record
                for record in records or ()
                if record.lower().startswith("v=spf1")
            )
            if len(spf_records) == 1:
                self.hosts.append(name)
                self.walk_record(name, spf_records[0])

    def add_mechanism_addresses(
        self, mechanism: str, host: str, prefix: str, domain: str
    ) -> None:
        """Collect the addresses behind an a or mx mechanism."""
        names = (
            (host or domain,)
            if mechanism == "a"
            else self.lookup.mx(host or domain).exchanges
        )
        self.hosts.extend(names)
        ipv4_prefix, _, ipv6_prefix = prefix.partition("/")
        ipv4_prefix = ipv4_prefix or "32"
        ipv6_prefix = ipv6_prefix.lstrip("/") or "128"
        for name in names:
            if prefix:
                for address in self.lookup.query(name, dns.rdatatype.A).records:
                    self.add_network(address, ipv4_prefix)
                for address in self.lookup.query(name, dns.rdatatype.AAAA).records:
                    self.add_network(address, ipv6_prefix)
            else:
                resolved = self.lookup.addresses(name)
                self.addresses.extend(resolved)
                self.exact.extend(resolved)

    def add_network(self, address: str, prefix: str) -> None:
        """Collect the first host of a network and sample its range."""
        try:
            network = ipaddress.ip_network(f"{address}/{prefix}", strict=False)
        except ValueError:
            network = None
        if network is not None:
            host = network.network_address
            if network.num_addresses > 1:
                # Skip the network and broadcast addresses; the first host comes next.
                host += 1
                self.sampled += 1
            else:
                self.exact.append(str(host))
            self.addresses.append(str(host))


class SpfCheck(Check):
    """Grade the SPF record, its lookup budget, and the addresses it authorizes."""

    KEY = "spf"
    LABEL = "SPF"
    SLUG = "spf"
    HINTS = {
        "SPF record": "Publish exactly one TXT record at the domain root that starts with v=spf1.",
        "Lookup limit": "Cut include:, a:, and mx: terms until the record needs at most 10 DNS lookups.",
        "Strict all": "End the SPF record with -all instead of ~all.",
        "Reverse DNS": "Point each sender address's PTR record at a hostname that resolves back to the same address.",
    }
    SPF_MAX_LOOKUPS = 10
    SPF_LOOKUP_TERMS = frozenset({"include", "a", "mx", "ptr", "exists", "redirect"})
    REVERSE_DNS_WORKERS = 16
    MAX_JURISDICTION_ADDRESSES = 5

    @classmethod
    def resolve(cls, name: str, lookup: Lookup) -> SpfLookup:
        """Collect the SPF records and the addresses they authorize."""
        records = lookup.text(name)
        if records is None:
            return SpfLookup(error=True)
        spf_records = tuple(
            record for record in records if record.lower().startswith("v=spf1")
        )
        if len(spf_records) != 1:
            return SpfLookup(records=spf_records)
        walk = SpfWalk(lookup, visited={name.lower()})
        walk.walk_record(name, spf_records[0])
        return SpfLookup(
            records=spf_records,
            addresses=tuple(
                address
                for address in dict.fromkeys(walk.addresses)
                if cls.is_global_address(address)
            ),
            exact=tuple(
                address
                for address in dict.fromkeys(walk.exact)
                if cls.is_global_address(address)
            ),
            hosts=tuple(dict.fromkeys(name.lower().rstrip(".") for name in walk.hosts)),
            lookups=walk.lookups,
            sampled=walk.sampled,
            exhausted=walk.exhausted,
        )

    @classmethod
    def qualifier(cls, record: str) -> str:
        """Return the qualifier of the all mechanism."""
        token = next(
            (
                item
                for item in record.split()[1:]
                if item.lstrip("+-~?").lower() == "all"
            ),
            None,
        )
        if token is None:
            return ""
        return token[0] if token[0] in "+-~?" else "+"

    @classmethod
    def reverse_dns(cls, spf: SpfLookup, lookup: Lookup) -> SubCheck:
        """Grade the reverse DNS of every exact SPF address."""
        if not spf.addresses:
            return SubCheck("Reverse DNS", "skip", "No SPF address", severity="weak")
        if not spf.exact:
            return SubCheck(
                "Reverse DNS", "skip", "SPF covers ranges only", severity="weak"
            )
        addresses = spf.exact
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=cls.REVERSE_DNS_WORKERS
        ) as executor:
            matches = list(
                executor.map(
                    functools.partial(cls.has_matching_reverse_dns, lookup=lookup),
                    addresses,
                )
            )
        checked = [
            address
            for address, matched in zip(addresses, matches)
            if matched is not None
        ]
        if not checked:
            return SubCheck(
                "Reverse DNS", "skip", "No reverse DNS answer", severity="weak"
            )
        mismatched = [
            address for address, matched in zip(addresses, matches) if matched is False
        ]
        detail = (
            f"{len(checked) - len(mismatched)} of {len(checked)} "
            "addresses point at a hostname that resolves back"
        )
        return SubCheck(
            "Reverse DNS",
            "fail" if mismatched else "pass",
            detail,
            severity="weak",
            addresses=tuple(mismatched[: cls.MAX_LISTED_ADDRESSES]),
        )

    @classmethod
    def has_matching_reverse_dns(cls, address: str, lookup: Lookup) -> bool | None:
        """Report whether a PTR name resolves back to the address."""
        names = lookup.ptr(address)
        if names is None:
            return None
        target = ipaddress.ip_address(address)
        return any(
            target in map(ipaddress.ip_address, lookup.addresses(name))
            for name in names
        )

    @classmethod
    def run(cls, name: str, lookup: Lookup) -> CheckResult:
        spf = cls.resolve(name, lookup)
        if spf.error:
            return cls.result(
                [SubCheck("SPF record", "skip", "Lookup failed")],
                detail="Lookup failed.",
            )
        # DKIM alone can satisfy DMARC, so a missing SPF record costs tiers but
        # does not pin the domain to F.
        if not spf.records:
            detail = "No SPF record"
            return cls.result(
                [SubCheck("SPF record", "fail", detail)],
                detail=f"{detail}.",
            )
        if len(spf.records) > 1:
            detail = f"{len(spf.records)} SPF records (permerror)."
            return cls.result(
                [SubCheck("SPF record", "fail", detail, severity="blocking")],
                detail=detail,
            )
        record = spf.records[0]
        qualifier = cls.qualifier(record)
        subchecks = (
            SubCheck("SPF record", "pass", "1 record"),
            SubCheck(
                "Lookup limit",
                "fail" if spf.exhausted else "pass",
                f"{spf.lookups} DNS lookup{'s' if spf.lookups != 1 else ''} (limit {cls.SPF_MAX_LOOKUPS})",
                severity="blocking",
            ),
            SubCheck(
                "Strict all",
                "pass" if qualifier == "-" else "fail",
                f"{qualifier}all" if qualifier else "No all mechanism",
                severity="weak",
            ),
            cls.reverse_dns(spf, lookup),
            cls.ttl_subcheck("SPF TTL", name, dns.rdatatype.TXT, lookup),
        )
        result = cls.result(subchecks)
        if not spf.addresses:
            return result
        return dataclasses.replace(
            result,
            metadata={"jurisdiction": cls.calculate_jurisdiction(spf, lookup)},
        )

    @classmethod
    def calculate_jurisdiction(cls, spf: SpfLookup, lookup: Lookup) -> dict:
        providers = []
        networks = []
        country_codes = []
        seen = set()
        # An include, a, or mx term names the host that sends the mail, so the
        # provider list answers the ownership question without an address lookup.
        for host in spf.hosts:
            if provider := match_provider(host):
                providers.append(
                    {
                        "provider_name": provider["name"],
                        "country_code": provider["country_code"],
                        "host": host,
                    }
                )
                if provider["country_code"] not in country_codes:
                    country_codes.append(provider["country_code"])
        for address in spf.addresses[: cls.MAX_JURISDICTION_ADDRESSES]:
            asn = lookup.fetch_asn(address)
            if asn is not None and asn.asn not in seen:
                seen.add(asn.asn)
                networks.append(
                    {
                        "asn": asn.asn,
                        "network_name": asn.network_name,
                        "country_code": asn.country_code,
                        "address": address,
                    }
                )
                if asn.country_code and asn.country_code not in country_codes:
                    country_codes.append(asn.country_code)
        return {
            "providers": providers,
            "networks": networks,
            "country_codes": country_codes,
        }


class DmarcCheck(Check):
    """Grade the DMARC record and the policy it publishes."""

    KEY = "dmarc"
    LABEL = "DMARC"
    SLUG = "dmarc"
    HINTS = {
        "DMARC record": "Publish a TXT record at _dmarc.<domain> that starts with v=DMARC1.",
        "Policy": "Set p=reject in the _dmarc record so receivers reject unauthenticated mail.",
        "Aggregate reports": "Add rua=mailto:<address> so receivers send aggregate reports.",
        "Full coverage": "Drop pct= or set pct=100 so the policy applies to every message.",
    }

    @classmethod
    def run(cls, name: str, lookup: Lookup) -> CheckResult:
        records = lookup.text(f"_dmarc.{name}")
        policy = (
            DmarcPolicy.from_records(records)
            if records is not None
            else DmarcPolicy(temperror=True)
        )
        if policy.temperror:
            return cls.result(
                [SubCheck("DMARC record", "skip", "Lookup failed")],
                detail="DMARC lookup failed.",
            )
        if not policy.is_published:
            return cls.result(
                [
                    SubCheck(
                        "DMARC record",
                        "fail",
                        "No DMARC record",
                        severity="blocking",
                    )
                ],
                detail="No DMARC record.",
            )
        if policy.record_count > 1:
            detail = f"{policy.record_count} DMARC records (permerror)."
            return cls.result(
                [SubCheck("DMARC record", "fail", detail, severity="blocking")],
                detail=detail,
            )
        policy_value = policy.p.lower()
        if policy_value not in {"none", "quarantine", "reject"}:
            subchecks = (
                SubCheck("DMARC record", "pass", "1 record"),
                SubCheck("Policy", "fail", "No valid p tag", severity="blocking"),
                cls.ttl_subcheck(
                    "DMARC TTL", f"_dmarc.{name}", dns.rdatatype.TXT, lookup
                ),
            )
            return cls.result(subchecks)
        subchecks = (
            SubCheck("DMARC record", "pass", "1 record"),
            SubCheck(
                "Policy",
                "pass" if policy_value == "reject" else "fail",
                f"p={policy_value}",
                severity="weak",
            ),
            SubCheck(
                "Aggregate reports",
                "pass" if policy.rua else "fail",
                cls.escape_markdown(policy.rua) or "No rua",
                severity="weak",
            ),
            SubCheck(
                "Full coverage",
                "pass" if policy.pct == 100 else "fail",
                f"pct={policy.pct}",
                severity="weak",
            ),
            cls.ttl_subcheck("DMARC TTL", f"_dmarc.{name}", dns.rdatatype.TXT, lookup),
        )
        return cls.result(subchecks)


@dataclasses.dataclass(frozen=True, slots=True)
class StreamedBody:
    body: bytes | None = None
    location: str | None = None
    cache_ttl: dt.timedelta | None = None


class MtaStsCheck(Check):
    """Grade the record, policy, and every MX host's STARTTLS handshake."""

    KEY = "mta_sts"
    LABEL = "MTA-STS"
    SLUG = "mta-sts"
    MIN_RSA_KEY_SIZE = 3072
    MIN_EC_KEY_SIZE = 384
    HINTS = {
        "MTA-STS record": "Publish a TXT record at _mta-sts.<domain> that starts with v=STSv1.",
        "Policy": "Serve the policy at https://mta-sts.<domain>/.well-known/mta-sts.txt.",
        "Enforced mode": "Set mode: enforce in the MTA-STS policy.",
        "MX match": "List every MX host in the policy's mx: lines.",
        "MX address": "Publish a global IPv4 or IPv6 address for the MX host.",
        "MX connection": "Make sure that the MX host accepts connections on port 25.",
        "SMTP greeting": "Make sure that the MX host answers with SMTP code 220.",
        "STARTTLS": "Enable STARTTLS on the MX host.",
        "TLS": (
            "Enable TLS 1.3 with a hybrid post-quantum ML-KEM group such as "
            "X25519MLKEM768 on every MX host. "
            "See the [CNSA 2.0 suite](https://www.nsa.gov/resources/cnsa-suite/)."
        ),
        "Certificate": (
            "Use a certificate chain that is valid for the MX host name and "
            "uses ECDSA P-384, RSA 3072, or stronger keys. "
            "See the [CNSA 2.0 suite](https://www.nsa.gov/resources/cnsa-suite/)."
        ),
    }
    LEGACY_LABELS = {
        "certificate not valid": "Certificate",
        "connection failed": "MX connection",
        "timed out": "MX connection",
        "unreachable": "MX connection",
        "no global address": "MX address",
        "lookup failed": "MX address",
    }
    TLS_LABELS = frozenset(
        {
            "TLS version",
            "TLS handshake",
            "Post-quantum key exchange",
        }
    )
    TLS_VERSION_ERRORS = (
        "NO_PROTOCOLS_AVAILABLE",
        "PROTOCOL_VERSION",
        "UNSUPPORTED_PROTOCOL",
        "VERSION_TOO_LOW",
    )
    PROBE_LABELS = (
        "MX address",
        "MX connection",
        "SMTP greeting",
        "STARTTLS",
        "TLS",
        "Certificate",
    )
    FETCH_TIMEOUT = dt.timedelta(seconds=30)
    PROBE_TIMEOUT = dt.timedelta(seconds=30)
    FETCH_CACHE = dt.timedelta(hours=1)
    MAX_FETCH_CACHE = dt.timedelta(days=1)
    PROBE_CACHE = dt.timedelta(hours=1)
    POLICY_LIMIT_BYTES = 64 * 1024
    MAX_FETCH_ADDRESSES = 5
    MAX_REDIRECTS = 3

    @classmethod
    def upgrade_subcheck(cls, subcheck: dict[str, typing.Any]) -> dict[str, typing.Any]:
        """Map a stored TLS finding to the current TLS or Certificate label."""
        label = subcheck["label"]
        reason = subcheck.get("detail", "").rsplit(": ", 1)[-1]
        match label:
            case "TLS certificate":
                target = "Certificate"
            case _ if label in cls.TLS_LABELS:
                target = "TLS"
            case "STARTTLS":
                if subcheck.get("status") != "pass" and (
                    reason == "no STARTTLS" or reason.startswith("SMTP")
                ):
                    return subcheck
                target = cls.LEGACY_LABELS.get(reason, "TLS")
            case _:
                return subcheck
        detail = subcheck.get("detail", "").removesuffix(", no PQ key exchange")
        return subcheck | {"label": target, "detail": detail, "severity": "broken"}

    @classmethod
    def fetch_policy(cls, name: str, lookup: Lookup) -> dict | None:
        """Fetch and parse the policy document for the domain."""
        body = cls.fetch_body(
            f"https://mta-sts.{name}/.well-known/mta-sts.txt",
            cls.POLICY_LIMIT_BYTES,
            lookup,
        )
        return cls.parse_policy(body) if body is not None else None

    @staticmethod
    def parse_url(url: str):
        """Split the policy URL, rejecting anything that is not HTTPS."""
        try:
            url_parts = urlsplit(url)
            port = url_parts.port
        except ValueError:
            return None
        if url_parts.scheme != "https" or not url_parts.hostname:
            return None
        return url_parts, port

    @classmethod
    def resolve_netlocs(
        cls,
        hostname: str,
        port: int | None,
        lookup: Lookup,
        max_addresses: int | None = None,
    ) -> tuple[str, ...]:
        """Return the verified addresses and ports to fetch the document from."""
        if max_addresses is None:
            max_addresses = cls.MAX_FETCH_ADDRESSES
        addresses = [
            address
            for address in dict.fromkeys(lookup.addresses(hostname))
            if cls.is_global_address(address)
        ][:max_addresses]
        netlocs = []
        for address in addresses:
            host = f"[{address}]" if ":" in address else address
            netlocs.append(f"{host}:{port}" if port else host)
        return tuple(netlocs)

    @classmethod
    def stream_with_retries(
        cls,
        url_parts,
        port: int | None,
        netlocs: tuple[str, ...],
        limit_bytes: int,
        timeout: dt.timedelta,
        retries: int,
    ) -> StreamedBody | None:
        """Try each address until one answers without a transport error."""
        for netloc in netlocs:
            for attempt in range(retries):
                try:
                    return cls.stream_response(
                        url_parts, netloc, port, limit_bytes, timeout
                    )
                except httpx.TransportError:
                    if attempt == retries - 1:
                        break
                    time.sleep((Lookup.DNS_RETRY_DELAY * 2**attempt).total_seconds())
                except httpx.HTTPError, httpx.InvalidURL:
                    return None
        return None

    @staticmethod
    def cache_and_return(cache_key: str, streamed: StreamedBody) -> bytes | None:
        """Cache a response under the requested URL and return its body."""
        if streamed.cache_ttl:
            cache.set(cache_key, streamed, streamed.cache_ttl.total_seconds())
        return streamed.body

    @staticmethod
    def parse_cache_control(headers: Mapping[str, str]) -> dict[str, str]:
        """Parse the Cache-Control header into its directives."""
        directives = {}
        for directive in headers.get("cache-control", "").split(","):
            key, _, value = directive.partition("=")
            if key.strip():
                directives[key.strip().lower()] = value.strip().strip('"')
        return directives

    @staticmethod
    def calculate_expires_ttl(
        value: str, checked_at: dt.datetime
    ) -> dt.timedelta | None:
        """Return the lifetime of an Expires header, or None when invalid."""
        try:
            expires_at = parsedate_to_datetime(value)
        except TypeError, ValueError:
            return None
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=dt.UTC)
        return expires_at - checked_at

    @classmethod
    def calculate_cache_ttl(
        cls, headers: Mapping[str, str], checked_at: dt.datetime
    ) -> dt.timedelta:
        """Return the cache lifetime from the HTTP response headers."""
        normalized = {key.lower(): value for key, value in headers.items()}
        directives = cls.parse_cache_control(normalized)
        if directives.keys() & {"no-store", "no-cache"}:
            return dt.timedelta(0)
        if "max-age" in directives:
            try:
                max_age_seconds = int(directives["max-age"])
            except ValueError:
                pass
            else:
                if max_age_seconds > 0:
                    return min(
                        dt.timedelta(seconds=max_age_seconds), cls.MAX_FETCH_CACHE
                    )
        expires = normalized.get("expires")
        expires_ttl = (
            cls.calculate_expires_ttl(expires, checked_at) if expires else None
        )
        if expires_ttl is not None and expires_ttl > dt.timedelta(0):
            return min(expires_ttl, cls.MAX_FETCH_CACHE)
        return cls.FETCH_CACHE

    @classmethod
    def fetch_body(
        cls,
        url: str,
        limit_bytes: int,
        lookup: Lookup,
        *,
        follow_redirects: bool = False,
        timeout: dt.timedelta | None = None,
        retries: int | None = None,
        max_addresses: int | None = None,
    ) -> bytes | None:
        """Fetch a policy document over HTTPS from a global address."""
        if timeout is None:
            timeout = cls.FETCH_TIMEOUT
        if retries is None:
            retries = Lookup.DNS_RETRIES
        cache_key = f"domain_check:fetch:{hashlib.sha256(url.encode()).hexdigest()}"
        cached = cache.get(cache_key)
        if cached is not None:
            return cached.body if isinstance(cached, StreamedBody) else cached
        current_url = url
        for _ in range(cls.MAX_REDIRECTS if follow_redirects else 1):
            parsed_url = cls.parse_url(current_url)
            if parsed_url is None:
                return None
            url_parts, port = parsed_url
            netlocs = cls.resolve_netlocs(
                url_parts.hostname, port, lookup, max_addresses
            )
            streamed = cls.stream_with_retries(
                url_parts, port, netlocs, limit_bytes, timeout, retries
            )
            if streamed is None:
                return None
            if streamed.location is None:
                return cls.cache_and_return(cache_key, streamed)
            if not follow_redirects:
                return cls.cache_and_return(
                    cache_key, StreamedBody(cache_ttl=streamed.cache_ttl)
                )
            current_url = urljoin(current_url, streamed.location)
            if cls.parse_url(current_url) is None:
                return cls.cache_and_return(
                    cache_key, StreamedBody(cache_ttl=streamed.cache_ttl)
                )
        return None

    @classmethod
    def stream_body(
        cls, url_parts, netloc: str, port: int | None, limit_bytes: int
    ) -> bytes | None:
        """Stream a policy body, stopping at the size limit or the deadline."""
        return cls.stream_response(url_parts, netloc, port, limit_bytes).body

    @classmethod
    def stream_response(
        cls,
        url_parts,
        netloc: str,
        port: int | None,
        limit_bytes: int,
        timeout: dt.timedelta | None = None,
    ) -> StreamedBody:
        """Stream one response, returning a redirect target or the body."""
        if timeout is None:
            timeout = cls.FETCH_TIMEOUT
        deadline_at = time.monotonic() + timeout.total_seconds()
        # Connect to the resolved address so DNS cannot rebind to an internal
        # host. The Host header and SNI keep virtual hosting and certificate
        # verification on the original name.
        headers = {
            "Host": f"{url_parts.hostname}:{port}" if port else url_parts.hostname
        }
        with (
            httpx.Client(
                trust_env=False,
                follow_redirects=False,
                timeout=timeout.total_seconds(),
            ) as client,
            client.stream(
                "GET",
                urlunsplit(
                    (
                        url_parts.scheme,
                        netloc,
                        url_parts.path or "/",
                        url_parts.query,
                        "",
                    )
                ),
                headers=headers,
                extensions={"sni_hostname": url_parts.hostname},
            ) as response,
        ):
            if response.status_code in {301, 302, 303, 307, 308}:
                checked_at = dt.datetime.now(dt.UTC)
                return StreamedBody(
                    location=response.headers.get("Location"),
                    cache_ttl=cls.calculate_cache_ttl(response.headers, checked_at),
                )
            checked_at = dt.datetime.now(dt.UTC)
            cache_ttl = cls.calculate_cache_ttl(response.headers, checked_at)
            if response.status_code != 200:
                return StreamedBody(cache_ttl=cache_ttl)
            chunks = []
            size_bytes = 0
            for chunk in response.iter_bytes():
                if time.monotonic() > deadline_at:
                    return StreamedBody(cache_ttl=cache_ttl)
                size_bytes += len(chunk)
                if size_bytes > limit_bytes:
                    return StreamedBody(cache_ttl=cache_ttl)
                chunks.append(chunk)
            return StreamedBody(body=b"".join(chunks), cache_ttl=cache_ttl)

    @staticmethod
    def parse_policy(body: bytes) -> dict | None:
        """Parse an MTA-STS policy document."""
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            return None
        fields = {}
        patterns = []
        for line in text.splitlines():
            key, separator, value = line.partition(":")
            if separator:
                key = key.strip().lower()
                value = value.strip()
                if key == "mx":
                    patterns.append(value)
                elif key in {"version", "mode", "max_age"}:
                    fields[key] = value
        try:
            max_age = int(fields.get("max_age", ""))
        except ValueError:
            return None
        mode = fields.get("mode", "").lower()
        if (
            fields.get("version") != "STSv1"
            or max_age <= 0
            or not patterns
            or mode not in {"enforce", "testing", "none"}
        ):
            return None
        return {"mode": mode, "mx": tuple(patterns)}

    @staticmethod
    def certificate_chain(session: ssl.SSLSocket) -> tuple[x509.Certificate, ...]:
        """Return the verified certificate chain the peer presented, leaf first."""
        return tuple(
            x509.load_der_x509_certificate(der) for der in session.get_verified_chain()
        )

    @staticmethod
    def describe_public_key(key: PublicKeyTypes) -> str:
        """Name the algorithm and strength of one certificate key."""
        match key:
            case rsa.RSAPublicKey():
                return f"RSA {key.key_size}"
            case ec.EllipticCurvePublicKey():
                return f"ECDSA {key.curve.name}"
            case _:
                name = type(key).__name__.removesuffix("PublicKey")
                return name.replace("MLDSA", "ML-DSA-")

    @staticmethod
    def certificate_identity(certificate: x509.Certificate) -> str:
        """Return the certificate's organization and common name."""
        identity = []
        for identifier, label in (
            (x509.NameOID.ORGANIZATION_NAME, "O"),
            (x509.NameOID.COMMON_NAME, "CN"),
        ):
            values = certificate.subject.get_attributes_for_oid(identifier)
            if values:
                identity.append(f"{label}={Check.escape_markdown(values[0].value)}")
        return ", ".join(identity) or "no organization or common name"

    @staticmethod
    def certificate_role(index: int, chain_length: int) -> str:
        """Return the chain role of a certificate at an index."""
        if index == 0:
            return "leaf"
        if index == chain_length - 1:
            return "root"
        return "intermediate"

    @classmethod
    def describe_certificate(cls, certificate: x509.Certificate) -> str:
        """Name one certificate by key strength and common name."""
        return (
            f"{cls.describe_public_key(certificate.public_key())} "
            f"({cls.certificate_identity(certificate)})"
        )

    @classmethod
    def describe_certificates(cls, chain: tuple[x509.Certificate, ...]) -> str:
        """Name each weak certificate by role, position, key, and common name."""
        weak = [
            (
                cls.certificate_role(index, len(chain)),
                f"({index + 1} of {len(chain)})",
                cls.describe_certificate(certificate),
            )
            for index, certificate in enumerate(chain)
            if not cls.is_secure_key(certificate.public_key())
        ]
        if not weak:
            return cls.describe_certificate(chain[0]) if chain else "no certificate"
        if len(weak) == 1:
            role, position, description = weak[0]
            return f"weak {role} certificate {position}: {description}"
        return "weak certificates: " + ", ".join(
            f"{role} {position}: {description}" for role, position, description in weak
        )

    @classmethod
    def is_secure_key(cls, key: PublicKeyTypes) -> bool:
        """Return whether a key meets the P-384 security baseline."""
        match key:
            case rsa.RSAPublicKey():
                return key.key_size >= cls.MIN_RSA_KEY_SIZE
            case ec.EllipticCurvePublicKey():
                return key.key_size >= cls.MIN_EC_KEY_SIZE
            case mldsa.MLDSA65PublicKey() | mldsa.MLDSA87PublicKey():
                return True
            case ed448.Ed448PublicKey():
                return True
            case _:
                return False

    @classmethod
    def grade_session(cls, host: str, session: ssl.SSLSocket) -> list[SubCheck]:
        """Score the TLS channel and certificate chain of an MX host."""
        version = session.version() or ""
        group = session.group() or ""
        name = group.upper()
        post_quantum = "MLKEM" in name or "KYBER" in name
        hybrid = post_quantum and any(
            marker in name for marker in ("X25519", "SECP", "P256", "P384")
        )
        if not group:
            group_label = "no key exchange"
        elif hybrid:
            group_label = f"{group} (post-quantum)"
        elif post_quantum:
            group_label = f"{group} (not hybrid)"
        else:
            group_label = f"{group} (classical)"
        if version != "TLSv1.3":
            tls = SubCheck("TLS", "fail", f"{host}: {version or 'no version'}")
        elif not hybrid:
            tls = SubCheck("TLS", "fail", f"{host}: {group_label}")
        else:
            tls = SubCheck("TLS", "pass", f"{host}: {version}, {group_label}")
        chain = cls.certificate_chain(session)
        weak = tuple(
            certificate
            for certificate in chain
            if not cls.is_secure_key(certificate.public_key())
        )
        certificate = SubCheck(
            "Certificate",
            "fail" if not chain or weak else "pass",
            f"{host}: {cls.describe_certificates(chain)}",
        )
        return [tls, certificate]

    @classmethod
    def is_version_error(cls, error: ssl.SSLError) -> bool:
        """Return whether OpenSSL rejected the protocol version."""
        message = str(error).upper()
        return any(name in message for name in cls.TLS_VERSION_ERRORS)

    @classmethod
    def failure_subcheck(
        cls, host: str, error: OSError, timed_out: threading.Event
    ) -> SubCheck:
        """Turn a probe error into a failing finding with a specific label."""
        match error:
            case smtplib.SMTPNotSupportedError():
                label, detail = "STARTTLS", "no STARTTLS"
            case smtplib.SMTPResponseException(smtp_code=code):
                label, detail = "STARTTLS", f"SMTP {code}"
            case ssl.SSLCertVerificationError():
                label, detail = "Certificate", "certificate not valid"
            case ssl.SSLError() if timed_out.is_set():
                label, detail = "TLS", "timed out"
            case ssl.SSLError() if cls.is_version_error(error):
                label, detail = "TLS", "no TLS 1.3"
            case ssl.SSLError():
                label, detail = "TLS", "TLS handshake failed"
            case _ if timed_out.is_set():
                label, detail = "MX connection", "timed out"
            case _:
                label, detail = "MX connection", "connection failed"
        return SubCheck(label, "fail", f"{host}: {detail}")

    @classmethod
    def probe_address(
        cls, host: str, address: str, deadline_at: float
    ) -> list[SubCheck] | None:
        """
        Test one candidate for STARTTLS within the deadline.

        Return `None` when the candidate refuses the connection, so the caller
        can try the next one.
        """
        remaining_seconds = deadline_at - time.monotonic()
        smtp = smtplib.SMTP(
            local_hostname=settings.SMTP_PUBLIC_HOSTNAME,
            timeout=remaining_seconds,
        )
        try:
            smtp.sock = socket.create_connection(
                (address, smtplib.SMTP_PORT), remaining_seconds
            )
        except OSError:
            return None
        guard = smtp.sock.dup()
        timed_out = threading.Event()

        def expire() -> None:
            timed_out.set()
            with contextlib.suppress(OSError):
                guard.shutdown(socket.SHUT_RDWR)

        watchdog = threading.Timer(max(deadline_at - time.monotonic(), 0), expire)
        try:
            watchdog.start()
            smtp._host = host
            if (code := smtp.getreply()[0]) != 220:
                return [SubCheck("SMTP greeting", "fail", f"{host}: SMTP {code}")]
            smtp.starttls(context=ssl.create_default_context())
        except OSError as error:
            return [cls.failure_subcheck(host, error, timed_out)]
        else:
            return cls.grade_session(host, smtp.sock)
        finally:
            watchdog.cancel()
            guard.close()
            smtp.close()

    @classmethod
    def probe_starttls(cls, host: str, lookup: Lookup) -> list[SubCheck]:
        """Test an MX host for a TLS upgrade and cache the result per host."""
        cache_key = f"domain_check:starttls:v5:{host.lower().rstrip('.')}"
        if (result := cache.get(cache_key)) is None:
            result = cls.probe_host(host, lookup)
            cache.set(cache_key, result, cls.PROBE_CACHE.total_seconds())
        return result

    @classmethod
    def probe_host(cls, host: str, lookup: Lookup) -> list[SubCheck]:
        """Score the TLS channel of the host's first reachable address."""
        addresses = tuple(filter(cls.is_global_address, lookup.addresses(host)))
        if not addresses:
            if all(
                lookup.query(host, record_type).failed
                for record_type in (dns.rdatatype.A, dns.rdatatype.AAAA)
            ):
                return [SubCheck("MX address", "skip", f"{host}: lookup failed")]
            return [SubCheck("MX address", "fail", f"{host}: no global address")]
        deadline_at = time.monotonic() + cls.PROBE_TIMEOUT.total_seconds()
        for address in addresses:
            if deadline_at <= time.monotonic():
                return [SubCheck("MX connection", "fail", f"{host}: timed out")]
            if (result := cls.probe_address(host, address, deadline_at)) is not None:
                return result
        return [SubCheck("MX connection", "fail", f"{host}: unreachable")]

    @classmethod
    def join_details(cls, findings: Iterable[SubCheck]) -> str:
        """Join host details, using Markdown bullets when several hosts fail."""
        details = []
        for finding in findings:
            host, separator, detail = finding.detail.partition(": ")
            if separator:
                details.append(f"**{cls.escape_markdown(host)}**: {detail}")
            else:
                details.append(finding.detail)
        if len(details) == 1:
            return details[0]
        return "\n".join(f"- {detail}" for detail in details)

    @classmethod
    def merge_subchecks(cls, findings: Iterable[SubCheck]) -> list[SubCheck]:
        """Collapse one finding per MX host into one finding per feature."""
        groups: dict[str, list[SubCheck]] = {}
        for finding in findings:
            groups.setdefault(finding.label, []).append(finding)
        labels = [label for label in cls.PROBE_LABELS if label in groups]
        merged = []
        for label in labels:
            group = groups[label]
            failures = [finding for finding in group if finding.status == "fail"]
            if failures:
                merged.append(SubCheck(label, "fail", cls.join_details(failures)))
                continue
            status = (
                "pass" if any(finding.status == "pass" for finding in group) else "skip"
            )
            merged.append(
                SubCheck(
                    label,
                    status,
                    cls.join_details(group),
                )
            )
        return merged

    @classmethod
    def probe_subchecks(cls, mx: MxLookup, lookup: Lookup) -> list[SubCheck]:
        """Collect one finding per TLS feature across every MX exchange."""
        probe = functools.partial(cls.probe_starttls, lookup=lookup)
        with concurrent.futures.ThreadPoolExecutor(MxCheck.MAX_MX_EXCHANGES) as pool:
            host_findings = pool.map(probe, mx.exchanges[: MxCheck.MAX_MX_EXCHANGES])
            findings = [*group for group in host_findings]
        return cls.merge_subchecks(findings)

    @classmethod
    def run(cls, name: str, lookup: Lookup) -> CheckResult:
        records = lookup.text(f"_mta-sts.{name}")
        if records is None:
            return cls.result(
                [SubCheck("MTA-STS record", "skip", "Lookup failed")],
                detail="MTA-STS lookup failed.",
            )
        tags = next(
            (
                record_tags
                for record in records
                if record.lower().startswith("v=stsv1")
                and (record_tags := MtaStsRecord.parse(record))
            ),
            None,
        )
        if tags is None:
            return cls.result(
                [SubCheck("MTA-STS record", "fail", "No valid MTA-STS record")],
                detail="No valid MTA-STS record.",
            )
        subchecks = [SubCheck("MTA-STS record", "pass", f"id={tags['id']}")]
        mx = lookup.mx(name)
        policy = cls.fetch_policy(name, lookup)
        if policy is None:
            subchecks.append(SubCheck("Policy", "fail", "No fetchable policy"))
        else:
            subchecks.append(SubCheck("Policy", "pass", "Fetched"))
            enforced = policy["mode"] == "enforce"
            subchecks.append(
                SubCheck(
                    "Enforced mode",
                    "pass" if enforced else "fail",
                    policy["mode"],
                    severity="weak",
                )
            )
            if mx.failed:
                subchecks.append(SubCheck("MX match", "skip", "MX lookup failed"))
            else:
                matched = bool(mx.exchanges) and all(
                    any(
                        pattern == "*" or MtaStsRecord.matches(exchange, pattern)
                        for pattern in policy["mx"]
                    )
                    for exchange in mx.exchanges
                )
                detail = (
                    "All MX hosts match" if matched else "MX does not match the policy"
                )
                subchecks.append(
                    SubCheck("MX match", "pass" if matched else "fail", detail)
                )
        subchecks.append(
            cls.ttl_subcheck(
                "MTA-STS TTL", f"_mta-sts.{name}", dns.rdatatype.TXT, lookup
            )
        )
        subchecks.extend(cls.probe_subchecks(mx, lookup))
        return cls.result(subchecks)


class TlsRptCheck(Check):
    """Grade the TLS-RPT record and its reporting address."""

    KEY = "tls_rpt"
    LABEL = "TLS-RPT"
    SLUG = "tls-rpt"
    HINTS = {
        "TLS-RPT record": "Publish a TXT record at _smtp._tls.<domain> that starts with v=TLSRPTv1.",
        "Reporting address": "Add rua=mailto:<address> to the TLS-RPT record.",
    }

    @classmethod
    def reporting_address(cls, record: str) -> str:
        """Return the rua value of a TLS-RPT record."""
        rua = ""
        for part in record.split(";"):
            key, separator, value = part.partition("=")
            if separator and key.strip().lower() == "rua":
                rua = value.strip()
        return rua

    @classmethod
    def run(cls, name: str, lookup: Lookup) -> CheckResult:
        records = lookup.text(f"_smtp._tls.{name}")
        if records is None:
            return cls.result(
                [SubCheck("TLS-RPT record", "skip", "Lookup failed")],
                detail="TLS-RPT lookup failed.",
            )
        record = next(
            (item for item in records if item.lower().startswith("v=tlsrptv1")),
            None,
        )
        if record is None:
            return cls.result(
                [SubCheck("TLS-RPT record", "fail", "No TLS-RPT record")],
                detail="No TLS-RPT record.",
            )
        address = cls.reporting_address(record)
        subchecks = (
            SubCheck("TLS-RPT record", "pass", "1 record"),
            SubCheck(
                "Reporting address",
                "pass" if address else "fail",
                cls.escape_markdown(address) or "No rua",
            ),
            cls.ttl_subcheck(
                "TLS-RPT TTL", f"_smtp._tls.{name}", dns.rdatatype.TXT, lookup
            ),
        )
        return cls.result(
            subchecks,
            detail="Record with rua." if address else "Record without rua.",
        )


class SecurityPolicyCheck(Check):
    """Grade the security policy of the domain and its mail hosts."""

    KEY = "security_policy"
    LABEL = "Security policy"
    HINTS = {
        "Domain": (
            "Publish a valid security policy with a Contact field and a "
            "future Expires field. "
            "See [RFC 9116](https://datatracker.ietf.org/doc/html/rfc9116)."
        ),
        "SPF hosts": (
            "Serve a valid security policy with a Contact field and a future "
            "Expires field at the primary domain for each host in the SPF "
            "record."
        ),
        "MX hosts": (
            "Serve a valid security policy with a Contact field and a future "
            "Expires field at the primary domain for each MX host."
        ),
    }
    WELL_KNOWN_PATH = "/.well-known/security.txt"
    LEGACY_PATH = "/security.txt"
    LIMIT_BYTES = 64 * 1024
    FETCH_TIMEOUT = dt.timedelta(seconds=5)
    FETCH_RETRIES = 1
    MAX_FETCH_ADDRESSES = 2
    HOST_WORKERS = 8
    MAX_SPF_HOSTS = 10
    MAX_LISTED_HOSTS = 5

    @staticmethod
    def is_uri(value: str, *, https_only: bool = False) -> bool:
        """Return whether a field value is a URI, and HTTPS for web links."""
        if not value or any(character.isspace() for character in value):
            return False
        try:
            url_parts = urlsplit(value)
        except ValueError:
            return False
        if https_only:
            return url_parts.scheme == "https" and bool(url_parts.netloc)
        if url_parts.scheme in {"http", "https"}:
            return url_parts.scheme == "https" and bool(url_parts.netloc)
        return bool(url_parts.scheme)

    @staticmethod
    def parse_timestamp(value: str) -> dt.datetime | None:
        """Parse an RFC 3339 timestamp and require an explicit offset."""
        try:
            parsed_at = dt.datetime.fromisoformat(value.replace("z", "Z"))
        except ValueError:
            return None
        if parsed_at.tzinfo is None:
            return None
        return parsed_at.astimezone(dt.UTC)

    @classmethod
    def parse_fields(cls, body: bytes) -> dict[str, list[str]] | None:
        """Parse the field lines of an RFC 9116 file."""
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            return None
        fields: dict[str, list[str]] = {}
        for line in text.splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                name, separator, value = line.partition(":")
                if separator:
                    fields.setdefault(name.strip().lower(), []).append(value.strip())
        return fields

    @classmethod
    def validate_expires(cls, values: list[str], checked_at: dt.datetime) -> str | None:
        """Validate the mandatory Expires field."""
        if not values:
            return "no Expires"
        if len(values) > 1:
            return "multiple Expires"
        expires_at = cls.parse_timestamp(values[0])
        if expires_at is None:
            return "invalid Expires"
        if expires_at <= checked_at:
            return "expired"
        return None

    @classmethod
    def validate(cls, body: bytes, checked_at: dt.datetime) -> str | None:
        """Return the first RFC 9116 problem, or None for a usable file."""
        fields = cls.parse_fields(body)
        if fields is None:
            return "not UTF-8"
        contacts = fields.get("contact", ())
        if not contacts or not all(cls.is_uri(value) for value in contacts):
            return "no valid Contact"
        if problem := cls.validate_expires(fields.get("expires", []), checked_at):
            return problem
        for name, label in (
            ("acknowledgments", "Acknowledgments"),
            ("canonical", "Canonical"),
            ("hiring", "Hiring"),
            ("policy", "Policy"),
        ):
            if not all(
                cls.is_uri(value, https_only=True) for value in fields.get(name, ())
            ):
                return f"invalid {label}"
        if not all(cls.is_uri(value) for value in fields.get("encryption", ())):
            return "invalid Encryption"
        return None

    @staticmethod
    def match_provider_domain(host: str) -> str | None:
        """Return the provider's primary domain that matches the host."""
        host = host.lower().rstrip(".")
        provider = match_provider(host)
        if provider is None:
            return None
        if security_domain := provider.get("security_domain"):
            return security_domain
        matching_suffixes = (
            suffix
            for suffix in provider["suffixes"]
            if host == suffix or host.endswith(f".{suffix}")
        )
        return min(
            matching_suffixes, key=lambda suffix: (suffix.count("."), len(suffix))
        )

    @classmethod
    def resolve_apex(cls, host: str, name: str, lookup: Lookup) -> str | None:
        """Return the apex domain to check, or None when the domain covers it."""
        host = host.lower().rstrip(".")
        if host == name or host.endswith(f".{name}"):
            return None
        if provider_domain := cls.match_provider_domain(host):
            if provider_domain == name or provider_domain.endswith(f".{name}"):
                return None
            return provider_domain
        zone = lookup.resolve_zone(host)
        if zone is None or zone == name or zone.endswith(f".{name}"):
            return None
        return zone

    @classmethod
    def resolve_apexes(
        cls, hosts: tuple[str, ...], name: str, lookup: Lookup
    ) -> tuple[str, ...]:
        """Map hosts to unique apex domains, dropping the checked domain."""
        apexes = (
            apex for host in hosts if (apex := cls.resolve_apex(host, name, lookup))
        )
        return tuple(dict.fromkeys(apexes))

    @classmethod
    def fetch_problem(cls, host: str, lookup: Lookup) -> str | None:
        """Fetch the host's security policy and return the first problem."""
        checked_at = dt.datetime.now(dt.UTC)
        for path in (cls.WELL_KNOWN_PATH, cls.LEGACY_PATH):
            body = MtaStsCheck.fetch_body(
                f"https://{host}{path}",
                cls.LIMIT_BYTES,
                lookup,
                follow_redirects=True,
                timeout=cls.FETCH_TIMEOUT,
                retries=cls.FETCH_RETRIES,
                max_addresses=cls.MAX_FETCH_ADDRESSES,
            )
            if body is not None:
                return cls.validate(body, checked_at)
        return "no file"

    @classmethod
    def grade_hosts(
        cls,
        label: str,
        hosts: tuple[str, ...],
        problems: Mapping[str, str | None],
        empty_detail: str,
    ) -> SubCheck:
        """Grade one group of hosts by the findings their policy files return."""
        if not hosts:
            return SubCheck(label, "skip", empty_detail)
        failures = [(host, problems[host]) for host in hosts if problems[host]]
        if not failures:
            if len(hosts) == 1:
                return SubCheck(label, "pass", "Valid policy")
            return SubCheck(label, "pass", f"{len(hosts)} hosts publish a valid policy")
        listed = ", ".join(
            f"{host} ({problem})" for host, problem in failures[: cls.MAX_LISTED_HOSTS]
        )
        hidden_count = len(failures) - cls.MAX_LISTED_HOSTS
        if hidden_count > 0:
            listed += f" (+{hidden_count} more)"
        return SubCheck(label, "fail", listed, severity="weak")

    @classmethod
    def run(cls, name: str, lookup: Lookup) -> CheckResult:
        spf = SpfCheck.resolve(name, lookup)
        mx = lookup.mx(name)
        spf_hosts = (
            tuple(host for host in spf.hosts if host != name.lower())
            if not spf.error and len(spf.records) == 1
            else ()
        )[: cls.MAX_SPF_HOSTS]
        mx_hosts = (
            () if mx.failed or mx.is_null else mx.exchanges[: MxCheck.MAX_MX_EXCHANGES]
        )
        spf_apexes = cls.resolve_apexes(spf_hosts, name, lookup)
        mx_apexes = cls.resolve_apexes(mx_hosts, name, lookup)
        hosts = tuple(dict.fromkeys((name, *spf_apexes, *mx_apexes)))
        with concurrent.futures.ThreadPoolExecutor(cls.HOST_WORKERS) as pool:
            host_problems = list(
                pool.map(
                    functools.partial(cls.fetch_problem, lookup=lookup),
                    hosts,
                )
            )
        problems = dict(zip(hosts, host_problems))
        subchecks = [cls.grade_hosts("Domain", (name,), problems, "")]
        if spf.error:
            subchecks.append(SubCheck("SPF hosts", "skip", "Lookup failed"))
        elif not spf.records:
            subchecks.append(SubCheck("SPF hosts", "skip", "No SPF record"))
        elif len(spf.records) > 1:
            subchecks.append(SubCheck("SPF hosts", "skip", "No valid SPF record"))
        else:
            subchecks.append(
                cls.grade_hosts(
                    "SPF hosts",
                    spf_apexes,
                    problems,
                    "No SPF host" if not spf_hosts else "Covered by the domain",
                )
            )
        if mx.failed:
            subchecks.append(SubCheck("MX hosts", "skip", "Lookup failed"))
        elif mx.is_null or not mx.exchanges:
            subchecks.append(SubCheck("MX hosts", "skip", "No MX host"))
        else:
            subchecks.append(
                cls.grade_hosts(
                    "MX hosts",
                    mx_apexes,
                    problems,
                    "No MX host" if not mx_hosts else "Covered by the domain",
                )
            )
        return cls.result(subchecks)


@dataclasses.dataclass(frozen=True, slots=True)
class BlocklistAnswer:
    codes: tuple[str, ...] = ()
    failed: bool = False
    refused: bool = False

    @property
    def problem(self) -> str:
        if self.refused:
            return "refused the query"
        if self.failed:
            return "did not answer"
        return ""


class BlocklistsCheck(Check):
    """Grade the domain and its SPF addresses against DNS blocklists."""

    KEY = "blocklists"
    LABEL = "Blocklists"
    SLUG = "blocklists"
    HINTS = {
        "Domain blocklists": "Ask the operator to delist the domain, then fix the sending behavior that caused it.",
        "SPF address blocklists": "Ask the operator to delist the address, then fix the sending behavior that caused it.",
    }
    BLOCKLIST_WORKERS = 16
    DOMAIN_PROVIDERS = (
        BlocklistProvider(
            "Spamhaus DBL",
            "dbl.spamhaus.org",
            keyed_zone="{key}.dbl.dq.spamhaus.net",
        ),
    )
    ADDRESS_PROVIDERS = PUBLIC_ADDRESS_PROVIDERS

    @staticmethod
    def zone(provider: BlocklistProvider) -> str:
        """Return the query zone, keyed when a Spamhaus key is configured."""
        if provider.keyed_zone and settings.SPAMHAUS_KEY:
            return provider.keyed_zone.format(key=settings.SPAMHAUS_KEY)
        return provider.zone

    @staticmethod
    def resolve_codes(query_name: str, lookup: Lookup) -> BlocklistAnswer:
        """Resolve a blocklist query and classify the answer."""
        answer = lookup.query(query_name, dns.rdatatype.A)
        if answer.failed:
            return BlocklistAnswer(failed=True)
        if any(
            ipaddress.ip_address(code) in REFUSAL_NETWORK for code in answer.records
        ):
            return BlocklistAnswer(refused=True)
        return BlocklistAnswer(codes=answer.records)

    @classmethod
    def domain_listing(cls, name: str, lookup: Lookup) -> tuple[list[str], list[str]]:
        """Query every domain blocklist for the domain."""
        listed = []
        problems = []
        for provider in cls.DOMAIN_PROVIDERS:
            answer = cls.resolve_codes(f"{name}.{cls.zone(provider)}", lookup)
            if answer.problem:
                problems.append(f"{provider.name} {answer.problem}")
            elif answer.codes:
                listed.append(f"{provider.name} ({', '.join(answer.codes)})")
        return listed, problems

    @classmethod
    def address_listing(
        cls, address: str, lookup: Lookup
    ) -> tuple[list[str], list[str]]:
        """Query every address blocklist for one SPF address."""
        listed = []
        problems = []
        pointer = reverse_pointer(address)
        for provider in cls.ADDRESS_PROVIDERS:
            answer = cls.resolve_codes(f"{pointer}.{cls.zone(provider)}", lookup)
            if answer.problem:
                problems.append(f"{provider.name} {answer.problem}")
            elif answer.codes:
                listed.append(f"{provider.name} ({address})")
        return listed, problems

    @classmethod
    def run(cls, name: str, lookup: Lookup) -> CheckResult:
        spf = SpfCheck.resolve(name, lookup)
        addresses = spf.addresses
        details = []
        subchecks = []
        domain_listed, domain_problems = cls.domain_listing(name, lookup)
        if domain_listed:
            detail = f"Listed on {', '.join(domain_listed)}"
            details.append(f"Domain {detail.lower()}")
            subchecks.extend(
                SubCheck("Domain blocklists", "fail", f"Listed on {entry}")
                for entry in domain_listed
            )
        elif len(domain_problems) == len(cls.DOMAIN_PROVIDERS):
            details.append("Domain blocklist lookup unavailable")
            subchecks.append(
                SubCheck("Domain blocklists", "skip", ", ".join(domain_problems))
            )
        else:
            details.append("Domain not listed")
            subchecks.append(SubCheck("Domain blocklists", "pass", "Not listed"))
        if spf.sampled:
            details.append(f"sampled {spf.sampled} network ranges")
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=cls.BLOCKLIST_WORKERS
        ) as executor:
            listings = list(
                executor.map(
                    functools.partial(cls.address_listing, lookup=lookup), addresses
                )
            )
        address_listed = [*entries for entries, _ in listings]
        address_problems = [*entries for _, entries in listings]
        query_count = len(addresses) * len(cls.ADDRESS_PROVIDERS)
        if address_listed:
            detail = f"Listed on {', '.join(address_listed)}"
            details.append(f"SPF address {detail.lower()}")
            # A sampled network range answers one query, so each entry counts
            # once per list.
            subchecks.extend(
                SubCheck("SPF address blocklists", "fail", f"Listed on {entry}")
                for entry in dict.fromkeys(address_listed)
            )
        elif not addresses:
            details.append("SPF address not checked")
            subchecks.append(
                SubCheck("SPF address blocklists", "skip", "No SPF address")
            )
        elif len(address_problems) == query_count:
            details.append("SPF address blocklist lookup unavailable")
            subchecks.append(
                SubCheck(
                    "SPF address blocklists",
                    "skip",
                    ", ".join(dict.fromkeys(address_problems)),
                )
            )
        else:
            details.append("SPF address not listed")
            count = len(addresses)
            detail = f"{count} address{'es' if count != 1 else ''} not listed"
            refused = ", ".join(dict.fromkeys(address_problems))
            if refused:
                detail += f" ({refused})"
            subchecks.append(SubCheck("SPF address blocklists", "pass", detail))
        domain_problems.extend(address_problems)
        if domain_problems:
            details.append(f"unavailable: {', '.join(dict.fromkeys(domain_problems))}")
        return cls.result(subchecks, detail=", ".join(details) + ".")


Check.CHECKS = (
    MxCheck,
    SpfCheck,
    DmarcCheck,
    MtaStsCheck,
    TlsRptCheck,
    SecurityPolicyCheck,
    BlocklistsCheck,
)
