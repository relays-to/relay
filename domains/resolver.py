"""Authoritative DNS resolver backed by Domain models."""

import base64
import datetime as dt
from collections.abc import Iterator

from django.conf import settings
from django.db import DatabaseError
from dnslib import CNAME, MX, NS, RR, TXT, A, DNSLabel, DNSRecord
from dnslib.dns import QTYPE, RCODE, DNSError
from dnslib.server import BaseResolver

from abstract.signals import request_scope
from kms.models import SigningKey

from .models import Domain


def create_txt_record(value: str) -> TXT:
    """Create a TXT rdata. If a value is longer than 255 characters, split it into multiple strings."""
    if len(value) <= 255:
        return TXT(value)
    return TXT([value[start : start + 255] for start in range(0, len(value), 255)])


def dkim_record(key) -> str:
    """Render the DKIM public key record value for a signing key."""
    match key.algorithm:
        case SigningKey.Algorithm.ED25519:
            public_key_base64 = base64.b64encode(key.public_bytes_raw()).decode("ascii")
            return f"v=DKIM1; k=ed25519; t=s; h=sha256; p={public_key_base64};"
        case _:
            public_key_base64 = base64.b64encode(key.public_bytes_der()).decode("ascii")
            return f"v=DKIM1; k=rsa; t=s; h=sha256; p={public_key_base64};"


class DNSResolver(BaseResolver):
    """Resolve DNS queries."""

    MX_PRIORITY: int = 10
    NAMESERVER_TTL: dt.timedelta = dt.timedelta(hours=1)
    RECORD_TTL: dt.timedelta = dt.timedelta(hours=1)

    @property
    def nameserver_ttl_seconds(self) -> int:
        """Return the nameserver TTL in whole seconds for the DNS wire format."""
        return int(self.NAMESERVER_TTL.total_seconds())

    @property
    def record_ttl_seconds(self) -> int:
        """Return the record TTL in whole seconds for the DNS wire format."""
        return int(self.RECORD_TTL.total_seconds())

    def resolve(self, request: DNSRecord, handler) -> DNSRecord:
        """Return an authoritative DNS reply."""
        reply = request.reply(ra=0)

        try:
            with request_scope(type(self)):
                reply.add_answer(
                    *self.resolve_records(request.q.qname, request.q.qtype)
                )
        except DNSError, DatabaseError:
            reply.header.rcode = RCODE.SERVFAIL

        return reply

    def resolve_records(self, query_label: DNSLabel, query_type: int) -> list[RR]:
        """Return matching DNS records."""
        query_name = str(query_label).strip().rstrip(".").lower()
        match query_type:
            case QTYPE.A | QTYPE.ANY if query_name in (
                settings.SMTP_PUBLIC_HOSTNAME,
                *settings.DNS_MX_HOSTNAMES,
            ):
                return [
                    RR(
                        query_label,
                        QTYPE.A,
                        rdata=A(smtp_ip_address),
                        ttl=self.record_ttl_seconds,
                    )
                    for smtp_ip_address in settings.DNS_SMTP_IPS
                ]
            case _:
                try:
                    domain = Domain.objects.root_for(query_name, include_managed=True)
                except Domain.DoesNotExist:
                    return []
                return list(
                    self.resolve_domain_records(
                        query_label, query_type, query_name, domain
                    )
                )

    def resolve_domain_records(
        self,
        query_label: DNSLabel,
        query_type: int,
        query_name: str,
        domain: Domain,
    ) -> Iterator[RR]:
        """Return DNS records for a matched domain."""
        cname_records = list(self.resolve_cname(query_label, query_name, domain))
        if cname_records:
            yield from cname_records
            return

        match query_type:
            case QTYPE.A | QTYPE.ANY if query_name in (
                domain.sender_domain,
                f"mta-sts.{domain.sender_domain}",
            ):
                for smtp_ip_address in settings.DNS_SMTP_IPS:
                    yield RR(
                        query_label,
                        QTYPE.A,
                        rdata=A(smtp_ip_address),
                        ttl=self.record_ttl_seconds,
                    )
            case QTYPE.MX | QTYPE.ANY:
                for hostname in settings.DNS_MX_HOSTNAMES:
                    yield RR(
                        query_label,
                        QTYPE.MX,
                        rdata=MX(hostname, self.MX_PRIORITY),
                        ttl=self.record_ttl_seconds,
                    )
            case QTYPE.TXT | QTYPE.ANY:
                yield from self.resolve_txt(query_label, query_type, query_name, domain)
            case QTYPE.NS | QTYPE.ANY:
                for nameserver in settings.DNS_NS_NAMESERVERS:
                    yield RR(
                        query_label,
                        QTYPE.NS,
                        rdata=NS(DNSLabel(nameserver)),
                        ttl=self.nameserver_ttl_seconds,
                    )

    def resolve_txt(
        self,
        query_label: DNSLabel,
        query_type: int,
        query_name: str,
        domain: Domain,
    ) -> Iterator[RR]:
        """Return TXT records for SPF, DKIM, DMARC, MTA-STS, and TLS-RPT."""
        # Records served for all domains (managed and org-owned)
        match query_name:
            case name if name == domain.sender_domain:
                yield RR(
                    query_label,
                    QTYPE.TXT,
                    rdata=create_txt_record(domain.spf_record),
                    ttl=self.record_ttl_seconds,
                )
            case name if name == domain.dmarc_record_name:
                yield RR(
                    query_label,
                    QTYPE.TXT,
                    rdata=create_txt_record(domain.dmarc_record),
                    ttl=self.record_ttl_seconds,
                )
            case name if name in (
                domain.mta_sts_record_name,
                domain.mta_sts_record_cname_target,
            ):
                yield RR(
                    query_label,
                    QTYPE.TXT,
                    rdata=create_txt_record(domain.mta_sts_record),
                    ttl=self.record_ttl_seconds,
                )
            case name if name == domain.tls_rpt_record_cname_target:
                yield RR(
                    query_label,
                    QTYPE.TXT,
                    rdata=create_txt_record(domain.tls_rpt_record),
                    ttl=self.record_ttl_seconds,
                )

        yield from self.resolve_dkim_txt(query_label, query_name, domain)
        yield from self.resolve_apex_txt(query_label, query_name, domain)

    def resolve_dkim_txt(
        self,
        query_label: DNSLabel,
        query_name: str,
        domain: Domain,
    ) -> Iterator[RR]:
        """Return DKIM TXT records. Serve each cipher's public key at its selector."""
        for _field, selector, key in domain.dkim_ciphers:
            if key:
                dkim_record_names = [
                    f"{selector}._domainkey.{domain.sender_domain}",
                    f"{selector}._domainkey.{domain.name}",
                ]
                if query_name in dkim_record_names:
                    yield RR(
                        query_label,
                        QTYPE.TXT,
                        rdata=create_txt_record(dkim_record(key)),
                        ttl=self.record_ttl_seconds,
                    )

    def resolve_apex_txt(
        self,
        query_label: DNSLabel,
        query_name: str,
        domain: Domain,
    ) -> Iterator[RR]:
        """Return TXT records served at the domain apex."""
        match query_name:
            case name if name == domain.name:
                yield RR(
                    query_label,
                    QTYPE.TXT,
                    rdata=create_txt_record(domain.root_spf_record),
                    ttl=self.record_ttl_seconds,
                )
            case name if name == f"_dmarc.{domain.sender_domain}":
                yield RR(
                    query_label,
                    QTYPE.TXT,
                    rdata=create_txt_record(domain.sender_dmarc_record),
                    ttl=self.record_ttl_seconds,
                )
            case name if name == domain.tls_rpt_record_name:
                yield RR(
                    query_label,
                    QTYPE.TXT,
                    rdata=create_txt_record(domain.tls_rpt_record),
                    ttl=self.record_ttl_seconds,
                )

    def resolve_cname(
        self,
        query_label: DNSLabel,
        query_name: str,
        domain: Domain,
    ) -> Iterator[RR]:
        """Return CNAME records for MTA-STS."""
        match query_name:
            case name if name == domain.mta_sts_hostname:
                yield RR(
                    query_label,
                    QTYPE.CNAME,
                    rdata=CNAME(DNSLabel(domain.mta_sts_cname_target)),
                    ttl=self.record_ttl_seconds,
                )
