import datetime as dt
import ipaddress
import smtplib
import socket
import ssl

import dns.exception
import dns.name
import dns.rdatatype
import dns.resolver
import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, mldsa, rsa
from django.core.cache import cache

from abstract.blocklists import (
    PUBLIC_ADDRESS_PROVIDERS,
    REFUSAL_NETWORK,
    BlocklistProvider,
    reverse_pointer,
)
from abstract.templatetags.abstract import render_markdown
from domains.check import evaluation
from domains.check.evaluation import (
    BlocklistAnswer,
    BlocklistsCheck,
    Check,
    CheckResult,
    DmarcCheck,
    MtaStsCheck,
    MxCheck,
    SecurityPolicyCheck,
    SpfCheck,
    SpfLookup,
    SubCheck,
    TlsRptCheck,
)
from domains.check.lookup import Lookup, MxLookup, MxRecord
from domains.models import DomainCheck

CONNECTION_REFUSED = "connection refused"
INVALID_URL = "bad url"


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()


@pytest.fixture(autouse=True)
def no_zone(monkeypatch):
    def zone_for_name(name, resolver=None):
        raise dns.exception.DNSException()

    monkeypatch.setattr(dns.resolver, "zone_for_name", zone_for_name)


@pytest.fixture
def lookup(dns_resolver):
    return Lookup()


@pytest.fixture
def http(monkeypatch):
    def install(handler):
        transport = httpx.MockTransport(handler)
        real_client = httpx.Client

        def client(**kwargs):
            return real_client(transport=transport, **kwargs)

        monkeypatch.setattr(evaluation.httpx, "Client", client)

    return install


class TtlLookup:
    def __init__(self, ttl):
        self._ttl = ttl

    def ttl(self, name, record_type):
        return self._ttl


class StubSocket:
    """Stand in for the TCP socket the probe connects, duplicates and closes."""

    def __init__(self):
        self.duplicates = []
        self.shutdowns = []

    def dup(self):
        duplicate = StubSocket()
        self.duplicates.append(duplicate)
        return duplicate

    def shutdown(self, how):
        self.shutdowns.append(how)

    def close(self):
        pass


class StubTlsSession:
    """Stand in for the TLS session smtplib returns after the STARTTLS upgrade."""

    def __init__(
        self, *, version="TLSv1.3", group="x25519", certificate=None, chain=None
    ):
        self._version = version
        self._group = group
        self._certificate = certificate
        self._chain = chain

    def version(self):
        return self._version

    def group(self):
        return self._group

    def getpeercert(self, binary_form=False):
        return self._certificate

    def get_verified_chain(self):
        if self._chain is not None:
            return list(self._chain)
        return [self._certificate] if self._certificate else []


class StubSmtpServer:
    """Serve one scripted SMTP dialogue and TLS upgrade to the probe."""

    def __init__(self, *, greeting=220, error=None, session=None, connect_errors=()):
        self.sock = StubSocket()
        self.greeting = greeting
        self.error = error
        self.session = StubTlsSession() if session is None else session
        self.connect_errors = list(connect_errors)
        self.connects = []
        self.closed = False

    def connect(self, address, timeout):
        self.connects.append((address, timeout))
        if self.connect_errors:
            raise self.connect_errors.pop(0)
        return self.sock

    def getreply(self):
        return self.greeting, b""

    def starttls(self, *, context=None):
        if self.error is not None:
            raise self.error
        self.sock = self.session
        return 220, b"Ready to start TLS"

    def close(self):
        self.closed = True


def create_certificate(key, algorithm, name="mx.example.com", organization=None):
    """Return a self-signed certificate for the key, encoded as DER."""
    attributes = [x509.NameAttribute(x509.NameOID.COMMON_NAME, name)]
    if organization:
        attributes.insert(
            0, x509.NameAttribute(x509.NameOID.ORGANIZATION_NAME, organization)
        )
    subject = x509.Name(attributes)
    issued_at = dt.datetime.now(dt.UTC)
    return (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(issued_at - dt.timedelta(minutes=1))
        .not_valid_after(issued_at + dt.timedelta(days=1))
        .sign(key, algorithm)
    ).public_bytes(serialization.Encoding.DER)


@pytest.fixture(scope="module")
def rsa_certificate():
    """Return an RSA certificate the probe describes as `RSA 2048`."""
    return create_certificate(
        rsa.generate_private_key(public_exponent=65537, key_size=2048),
        hashes.SHA256(),
    )


@pytest.fixture(scope="module")
def p384_certificate():
    """Return an ECDSA P-384 certificate the probe grades as secure."""
    return create_certificate(ec.generate_private_key(ec.SECP384R1()), hashes.SHA384())


@pytest.fixture
def smtp_server(monkeypatch):
    """Route the STARTTLS probe to a scripted SMTP server."""

    def install(**kwargs):
        server = StubSmtpServer(**kwargs)
        monkeypatch.setattr(evaluation.smtplib, "SMTP", lambda **init: server)
        monkeypatch.setattr(evaluation.socket, "create_connection", server.connect)
        return server

    return install


@pytest.fixture
def timeout_watchdog(monkeypatch):
    """Fire the probe's deadline watchdog at once, as an exhausted budget would."""

    class ImmediateTimer:
        def __init__(self, interval, function):
            self._function = function

        def start(self):
            self._function()

        def cancel(self):
            pass

    monkeypatch.setattr("domains.check.evaluation.threading.Timer", ImmediateTimer)


class TestCheckResultStatus:
    def test_status__fail_for_a_broken_failure(self):
        result = CheckResult("k", "L", "d", (SubCheck("a", "fail", ""),))

        assert result.status == "fail"

    def test_status__partial_for_only_weak_failures(self):
        result = CheckResult(
            "k", "L", "d", (SubCheck("a", "fail", "", severity="weak"),)
        )

        assert result.status == "partial"

    def test_status__pass_for_a_pass_without_failures(self):
        result = CheckResult("k", "L", "d", (SubCheck("a", "pass", ""),))

        assert result.status == "pass"

    def test_status__partial_when_every_subcheck_is_skipped(self):
        result = CheckResult("k", "L", "d", (SubCheck("a", "skip", ""),))

        assert result.status == "partial"


class TestCheck:
    def test_run__is_abstract(self):
        with pytest.raises(NotImplementedError):
            Check.run("example.com", None)

    def test_hint__returns_the_ttl_hint_for_a_ttl_label(self):
        assert Check.hint("MX TTL") == Check.TTL_HINT

    def test_hint__returns_the_check_hint(self):
        assert MxCheck.hint("MX record") == MxCheck.HINTS["MX record"]

    def test_hint__returns_an_empty_string_for_an_unknown_label(self):
        assert MxCheck.hint("Unknown") == ""

    def test_hint__returns_a_specific_tls_fix(self):
        hint = MtaStsCheck.hint("TLS")

        assert "post-quantum" in hint
        assert "X25519MLKEM768" in hint
        assert "STARTTLS" not in hint
        assert "nsa.gov/resources/cnsa-suite" in hint

    def test_hint__keeps_the_advisory_out_of_unrelated_fixes(self):
        hint = MtaStsCheck.hint("MX connection")

        assert "cnsa-suite" not in hint

    def test_hint__renders_the_security_policy_fix(self):
        rendered = render_markdown(SecurityPolicyCheck.hint("Domain"))

        assert "security policy" in rendered
        assert "datatracker.ietf.org/doc/html/rfc9116" in rendered

    def test_evaluate__yields_every_check_in_order(self, dns_resolver):
        results = list(Check.evaluate("example.com"))

        assert [result.key for result in results] == list(Check.order())
        assert all(isinstance(result, CheckResult) for result in results)

    def test_by_key__finds_a_check(self):
        assert Check.by_key("mx") is MxCheck

    def test_by_key__returns_none_for_an_unknown_key(self):
        assert Check.by_key("unknown") is None

    def test_order__lists_every_key(self):
        assert Check.order() == (
            "mx",
            "spf",
            "dmarc",
            "mta_sts",
            "tls_rpt",
            "security_policy",
            "blocklists",
        )

    def test_slugs__maps_every_check(self):
        assert Check.slugs() == {
            "mx": "mx",
            "spf": "spf",
            "dmarc": "dmarc",
            "mta_sts": "mta-sts",
            "tls_rpt": "tls-rpt",
            "blocklists": "blocklists",
        }

    def test_hint_for__returns_the_check_hint(self):
        assert Check.hint_for("mx", "MX record") == MxCheck.HINTS["MX record"]

    def test_hint_for__returns_an_empty_string_for_an_unknown_check(self):
        assert Check.hint_for("unknown", "MX record") == ""

    def test_result__summarizes_the_subchecks(self):
        result = MxCheck.result(
            [SubCheck("one", "pass", "1"), SubCheck("two", "fail", "2")]
        )

        assert result.detail == "one: 1; two: 2."

    def test_result__keeps_an_explicit_detail(self):
        result = MxCheck.result([SubCheck("one", "pass", "1")], detail="custom")

        assert result.detail == "custom"


class TestTtlSubcheck:
    def test_ttl_subcheck__skips_a_missing_ttl(self):
        subcheck = Check.ttl_subcheck(
            "MX TTL", "example.com", dns.rdatatype.MX, TtlLookup(None)
        )

        assert subcheck == SubCheck("MX TTL", "skip", "No TTL reported")

    def test_ttl_subcheck__bumps_a_record_one_second_short(self):
        subcheck = Check.ttl_subcheck(
            "MX TTL",
            "example.com",
            dns.rdatatype.MX,
            TtlLookup(dt.timedelta(seconds=1799)),
        )

        assert subcheck.status == "pass"

    def test_ttl_subcheck__passes_within_the_tolerance(self):
        subcheck = Check.ttl_subcheck(
            "MX TTL",
            "example.com",
            dns.rdatatype.MX,
            TtlLookup(dt.timedelta(minutes=25)),
        )

        assert subcheck.status == "pass"

    def test_ttl_subcheck__fails_below_the_tolerance_as_weak(self):
        subcheck = Check.ttl_subcheck(
            "MX TTL",
            "example.com",
            dns.rdatatype.MX,
            TtlLookup(dt.timedelta(minutes=24)),
        )

        assert subcheck.status == "fail"
        assert subcheck.severity == "weak"


class TestIsGlobalAddress:
    def test_is_global_address__rejects_a_non_address(self):
        assert not Check.is_global_address("not an address")

    def test_is_global_address__accepts_a_global_address(self):
        assert Check.is_global_address("8.8.8.8")

    def test_is_global_address__rejects_a_private_address(self):
        assert not Check.is_global_address("192.168.0.1")

    def test_is_global_address__rejects_an_ipv4_mapped_address(self):
        assert not Check.is_global_address("::ffff:8.8.8.8")

    @pytest.mark.parametrize(
        "address",
        ["64:ff9b::808:808", "64:ff9b:1::808:808", "2002:808:808::1", "2001::1"],
    )
    def test_is_global_address__rejects_a_transition_address(self, address):
        assert not Check.is_global_address(address)

    def test_is_global_address__accepts_a_global_ipv6_address(self):
        assert Check.is_global_address("2001:4860:4860::8888")


class TestMxCheck:
    def test_run__skips_a_failed_lookup(self, lookup, dns_resolver):
        dns_resolver.fail("example.com", "MX", dns.exception.DNSException())

        result = MxCheck.run("example.com", lookup)

        assert result.subchecks == (SubCheck("MX record", "skip", "Lookup failed"),)
        assert result.status == "partial"

    def test_run__passes_a_null_mx(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "MX", "0 .")

        result = MxCheck.run("example.com", lookup)

        assert result.subchecks[0].status == "pass"
        assert result.subchecks[0].detail == "Null MX, no mail is received"
        assert result.subchecks[1].label == "MX TTL"

    def test_run__fails_without_an_mx_record(self, lookup):
        result = MxCheck.run("example.com", lookup)

        assert result.subchecks == (
            SubCheck("MX record", "fail", "No MX record", severity="blocking"),
        )
        assert result.status == "fail"

    def test_run__lists_the_exchanges(self, lookup, dns_resolver):
        dns_resolver.add(
            "example.com", "MX", "10 mx1.example.com.", "20 mx2.example.com."
        )

        result = MxCheck.run("example.com", lookup)

        assert result.subchecks[0].status == "pass"
        assert set(result.subchecks[0].detail.split(", ")) == {
            "mx1.example.com",
            "mx2.example.com",
        }

    def test_run__counts_the_exchanges_it_hides(self, lookup, dns_resolver):
        dns_resolver.add(
            "example.com",
            "MX",
            *(f"{index} mx{index}.example.com." for index in range(1, 8)),
        )

        result = MxCheck.run("example.com", lookup)

        assert result.subchecks[0].detail.endswith(" (+2 more)")

    def test_run__passes_the_current_google_workspace_mx(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "MX", "1 smtp.google.com.")

        result = MxCheck.run("example.com", lookup)

        assert result.subchecks[2] == SubCheck(
            "Google Workspace", "pass", "smtp.google.com, priority 1"
        )

    def test_run__flags_the_legacy_google_workspace_mx(self, lookup, dns_resolver):
        dns_resolver.add(
            "example.com",
            "MX",
            "1 aspmx.l.google.com.",
            "10 aspmx2.googlemail.com.",
            "20 alt1.aspmx.l.google.com.",
        )

        result = MxCheck.run("example.com", lookup)

        assert result.subchecks[2] == SubCheck(
            "Google Workspace",
            "fail",
            "Legacy MX records: aspmx.l.google.com, aspmx2.googlemail.com, "
            "alt1.aspmx.l.google.com",
            severity="weak",
        )
        assert result.status == "partial"

    def test_run__skips_the_google_subcheck_for_other_providers(
        self, lookup, dns_resolver
    ):
        dns_resolver.add("example.com", "MX", "10 mx1.example.com.")

        result = MxCheck.run("example.com", lookup)

        assert all(
            subcheck.label != "Google Workspace" for subcheck in result.subchecks
        )


class TestSpfQualifier:
    @pytest.mark.parametrize(
        ("record", "qualifier"),
        [
            ("v=spf1 -all", "-"),
            ("v=spf1 ~all", "~"),
            ("v=spf1 ?all", "?"),
            ("v=spf1 +all", "+"),
            ("v=spf1 all", "+"),
            ("v=spf1 -mx", ""),
        ],
    )
    def test_qualifier__reads_the_all_mechanism(self, record, qualifier):
        assert SpfCheck.qualifier(record) == qualifier


class TestSpfResolve:
    def test_resolve__reports_a_failed_lookup(self, lookup, dns_resolver):
        dns_resolver.fail("example.com", "TXT", dns.exception.DNSException())

        assert SpfCheck.resolve("example.com", lookup).error

    def test_resolve__returns_no_records_without_spf(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"hello"')

        assert SpfCheck.resolve("example.com", lookup).records == ()

    def test_resolve__returns_every_spf_record(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 -all"', '"v=spf1 ~all"')

        assert set(SpfCheck.resolve("example.com", lookup).records) == {
            "v=spf1 -all",
            "v=spf1 ~all",
        }

    def test_resolve__walks_an_include(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 include:_spf.example.com -all"')
        dns_resolver.add(
            "_spf.example.com", "TXT", '"v=spf1 ip4:8.8.8.8 ip4:192.0.2.1 -all"'
        )

        spf = SpfCheck.resolve("example.com", lookup)

        assert spf.lookups == 1
        assert spf.addresses == ("8.8.8.8",)
        assert spf.exact == ("8.8.8.8",)

    def test_resolve__walks_an_include_only_once(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 include:example.com -all"')

        spf = SpfCheck.resolve("example.com", lookup)

        assert spf.lookups == 1
        assert spf.addresses == ()

    def test_resolve__skips_an_include_with_several_records(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 include:_spf.example.com -all"')
        dns_resolver.add("_spf.example.com", "TXT", '"v=spf1 -all"', '"v=spf1 ~all"')

        assert SpfCheck.resolve("example.com", lookup).addresses == ()

    def test_resolve__skips_an_include_without_an_spf_record(
        self, lookup, dns_resolver
    ):
        dns_resolver.add("example.com", "TXT", '"v=spf1 include:_spf.example.com -all"')
        dns_resolver.add("_spf.example.com", "TXT", '"hello"')

        assert SpfCheck.resolve("example.com", lookup).addresses == ()

    def test_resolve__skips_a_failed_include_lookup(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 include:_spf.example.com -all"')
        dns_resolver.fail("_spf.example.com", "TXT", dns.exception.DNSException())

        assert SpfCheck.resolve("example.com", lookup).addresses == ()

    def test_resolve__walks_an_a_mechanism(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 a -all"')
        dns_resolver.add("example.com", "A", "8.8.8.8")

        spf = SpfCheck.resolve("example.com", lookup)

        assert spf.addresses == ("8.8.8.8",)
        assert spf.exact == ("8.8.8.8",)

    def test_resolve__walks_an_a_mechanism_with_a_host(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 a:mail.example.com -all"')
        dns_resolver.add("mail.example.com", "A", "8.8.8.8")

        assert SpfCheck.resolve("example.com", lookup).addresses == ("8.8.8.8",)

    def test_resolve__walks_an_mx_mechanism(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 mx -all"')
        dns_resolver.add("example.com", "MX", "10 mx.example.com.")
        dns_resolver.add("mx.example.com", "A", "8.8.8.8")

        assert SpfCheck.resolve("example.com", lookup).addresses == ("8.8.8.8",)

    def test_resolve__samples_an_a_mechanism_network(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 a:example.com/24 -all"')
        dns_resolver.add("example.com", "A", "8.8.8.0")

        spf = SpfCheck.resolve("example.com", lookup)

        assert spf.addresses == ("8.8.8.1",)
        assert spf.sampled == 1

    def test_resolve__samples_a_dual_stack_network(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 a:example.com/24//64 -all"')
        dns_resolver.add("example.com", "A", "8.8.8.0")
        dns_resolver.add("example.com", "AAAA", "2001:4860::")

        spf = SpfCheck.resolve("example.com", lookup)

        assert "8.8.8.1" in spf.addresses
        assert "2001:4860::1" in spf.addresses
        assert spf.sampled == 2

    def test_resolve__keeps_a_single_ip4_exact(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 ip4:8.8.8.8 -all"')

        spf = SpfCheck.resolve("example.com", lookup)

        assert spf.addresses == ("8.8.8.8",)
        assert spf.exact == ("8.8.8.8",)
        assert spf.sampled == 0

    def test_resolve__samples_an_ip4_network(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 ip4:8.8.8.0/24 -all"')

        spf = SpfCheck.resolve("example.com", lookup)

        assert spf.addresses == ("8.8.8.1",)
        assert spf.exact == ()
        assert spf.sampled == 1

    def test_resolve__keeps_a_single_ip6_exact(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 ip6:2001:4860::1 -all"')

        assert SpfCheck.resolve("example.com", lookup).exact == ("2001:4860::1",)

    def test_resolve__samples_an_ip6_network(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 ip6:2001:4860::/32 -all"')

        spf = SpfCheck.resolve("example.com", lookup)

        assert spf.addresses == ("2001:4860::1",)
        assert spf.sampled == 1

    def test_resolve__keeps_a_single_host_network_exact(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 ip4:8.8.8.8/32 -all"')

        spf = SpfCheck.resolve("example.com", lookup)

        assert spf.addresses == ("8.8.8.8",)
        assert spf.exact == ("8.8.8.8",)
        assert spf.sampled == 0

    def test_resolve__ignores_an_invalid_network(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 ip4:999.1.1.1/24 -all"')

        assert SpfCheck.resolve("example.com", lookup).addresses == ()

    @pytest.mark.parametrize(
        "record", ['"v=spf1 a:%{d} -all"', '"v=spf1 ip4:%{d} -all"']
    )
    def test_resolve__skips_a_macro_mechanism(self, lookup, dns_resolver, record):
        dns_resolver.add("example.com", "TXT", record)

        assert SpfCheck.resolve("example.com", lookup).addresses == ()

    def test_resolve__exhausts_the_lookup_budget(self, lookup, dns_resolver):
        terms = " ".join("exists:a" for _ in range(11))
        dns_resolver.add("example.com", "TXT", f'"v=spf1 {terms} -all"')

        spf = SpfCheck.resolve("example.com", lookup)

        assert spf.exhausted is True
        assert spf.lookups == 11

    def test_resolve__counts_every_lookup_term(self, lookup, dns_resolver):
        dns_resolver.add(
            "example.com",
            "TXT",
            '"v=spf1 include:a.example.com a mx ptr exists:b.example.com '
            'redirect=c.example.com -all"',
        )

        spf = SpfCheck.resolve("example.com", lookup)

        assert spf.lookups == 6


class TestSpfReverseDns:
    def test_reverse_dns__skips_without_an_address(self, lookup):
        assert SpfCheck.reverse_dns(SpfLookup(), lookup) == SubCheck(
            "Reverse DNS", "skip", "No SPF address", severity="weak"
        )

    def test_reverse_dns__skips_a_range_only_record(self, lookup):
        spf = SpfLookup(addresses=("8.8.8.1",))

        assert SpfCheck.reverse_dns(spf, lookup) == SubCheck(
            "Reverse DNS", "skip", "SPF covers ranges only", severity="weak"
        )

    def test_reverse_dns__skips_without_any_answer(self, lookup, dns_resolver):
        dns_resolver.fail("8.8.8.8.in-addr.arpa", "PTR", dns.exception.DNSException())
        spf = SpfLookup(addresses=("8.8.8.8",), exact=("8.8.8.8",))

        assert SpfCheck.reverse_dns(spf, lookup).detail == "No reverse DNS answer"

    def test_reverse_dns__passes_when_every_name_resolves_back(
        self, lookup, dns_resolver
    ):
        dns_resolver.add("8.8.8.8.in-addr.arpa", "PTR", "dns.google.")
        dns_resolver.add("dns.google", "A", "8.8.8.8")
        spf = SpfLookup(addresses=("8.8.8.8",), exact=("8.8.8.8",))

        result = SpfCheck.reverse_dns(spf, lookup)

        assert result.status == "pass"
        assert (
            result.detail == "1 of 1 addresses point at a hostname that resolves back"
        )

    def test_reverse_dns__lists_the_mismatched_addresses(self, lookup, dns_resolver):
        dns_resolver.add("8.8.8.8.in-addr.arpa", "PTR", "host.example.com.")
        dns_resolver.add("host.example.com", "A", "8.8.4.4")
        spf = SpfLookup(addresses=("8.8.8.8",), exact=("8.8.8.8",))

        result = SpfCheck.reverse_dns(spf, lookup)

        assert result.status == "fail"
        assert result.severity == "weak"
        assert result.addresses == ("8.8.8.8",)

    def test_has_matching_reverse_dns__returns_none_without_an_answer(
        self, lookup, dns_resolver
    ):
        dns_resolver.fail("8.8.8.8.in-addr.arpa", "PTR", dns.exception.DNSException())

        assert SpfCheck.has_matching_reverse_dns("8.8.8.8", lookup) is None

    def test_has_matching_reverse_dns__returns_false_for_a_forward_mismatch(
        self, lookup, dns_resolver
    ):
        dns_resolver.add("8.8.8.8.in-addr.arpa", "PTR", "host.example.com.")
        dns_resolver.add("host.example.com", "A", "8.8.4.4")

        assert SpfCheck.has_matching_reverse_dns("8.8.8.8", lookup) is False

    def test_has_matching_reverse_dns__returns_true_for_a_match(
        self, lookup, dns_resolver
    ):
        dns_resolver.add("8.8.8.8.in-addr.arpa", "PTR", "dns.google.")
        dns_resolver.add("dns.google", "A", "8.8.8.8")

        assert SpfCheck.has_matching_reverse_dns("8.8.8.8", lookup) is True


class TestSpfRun:
    def test_run__skips_a_failed_lookup(self, lookup, dns_resolver):
        dns_resolver.fail("example.com", "TXT", dns.exception.DNSException())

        result = SpfCheck.run("example.com", lookup)

        assert result.subchecks == (SubCheck("SPF record", "skip", "Lookup failed"),)
        assert result.detail == "Lookup failed."

    def test_run__fails_without_a_record(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"hello"')

        result = SpfCheck.run("example.com", lookup)

        assert result.subchecks == (SubCheck("SPF record", "fail", "No SPF record"),)
        assert result.detail == "No SPF record."

    def test_run__fails_on_several_records(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 -all"', '"v=spf1 ~all"')

        result = SpfCheck.run("example.com", lookup)

        assert result.subchecks == (
            SubCheck(
                "SPF record", "fail", "2 SPF records (permerror).", severity="blocking"
            ),
        )
        assert result.detail == "2 SPF records (permerror)."

    def test_run__grades_the_record(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 ip4:8.8.8.8 ~all"')

        result = SpfCheck.run("example.com", lookup)

        labels = [subcheck.label for subcheck in result.subchecks]
        assert labels == [
            "SPF record",
            "Lookup limit",
            "Strict all",
            "Reverse DNS",
            "SPF TTL",
        ]
        assert result.subchecks[0] == SubCheck("SPF record", "pass", "1 record")
        assert result.subchecks[1].detail == "0 DNS lookups (limit 10)"
        assert result.subchecks[2] == SubCheck(
            "Strict all", "fail", "~all", severity="weak"
        )

    def test_run__spells_out_a_single_lookup(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 include:_spf.example.com -all"')
        dns_resolver.add("_spf.example.com", "TXT", '"v=spf1 -all"')

        result = SpfCheck.run("example.com", lookup)

        assert result.subchecks[1].detail == "1 DNS lookup (limit 10)"

    def test_run__reports_an_exhausted_budget_as_blocking(self, lookup, dns_resolver):
        terms = " ".join("exists:a" for _ in range(11))
        dns_resolver.add("example.com", "TXT", f'"v=spf1 {terms} -all"')

        result = SpfCheck.run("example.com", lookup)

        assert result.subchecks[1].status == "fail"
        assert result.subchecks[1].severity == "blocking"

    def test_run__passes_a_strict_all(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 -all"')

        result = SpfCheck.run("example.com", lookup)

        assert result.subchecks[2] == SubCheck(
            "Strict all", "pass", "-all", severity="weak"
        )

    def test_run__reports_a_missing_all_mechanism(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 -mx"')

        result = SpfCheck.run("example.com", lookup)

        assert result.subchecks[2] == SubCheck(
            "Strict all", "fail", "No all mechanism", severity="weak"
        )

    def test_run__matches_an_include_host_against_the_provider_list(
        self, lookup, dns_resolver
    ):
        dns_resolver.add("example.com", "TXT", '"v=spf1 include:spf.brevo.com -all"')
        dns_resolver.add("spf.brevo.com", "TXT", '"v=spf1 ip4:51.15.0.0/16 -all"')

        result = SpfCheck.run("example.com", lookup)

        assert result.metadata["jurisdiction"]["providers"] == [
            {"provider_name": "Brevo", "country_code": "FR", "host": "spf.brevo.com"}
        ]
        assert result.metadata["jurisdiction"]["country_codes"] == ["FR"]


class TestDmarcCheck:
    def test_run__skips_a_failed_lookup(self, lookup, dns_resolver):
        dns_resolver.fail("_dmarc.example.com", "TXT", dns.exception.DNSException())

        result = DmarcCheck.run("example.com", lookup)

        assert result.subchecks == (SubCheck("DMARC record", "skip", "Lookup failed"),)
        assert result.detail == "DMARC lookup failed."

    def test_run__fails_without_a_record(self, lookup):
        result = DmarcCheck.run("example.com", lookup)

        assert result.subchecks == (
            SubCheck("DMARC record", "fail", "No DMARC record", severity="blocking"),
        )
        assert result.detail == "No DMARC record."

    def test_run__fails_on_several_records(self, lookup, dns_resolver):
        dns_resolver.add(
            "_dmarc.example.com", "TXT", '"v=DMARC1; p=reject"', '"v=DMARC1; p=none"'
        )

        result = DmarcCheck.run("example.com", lookup)

        assert result.subchecks == (
            SubCheck(
                "DMARC record",
                "fail",
                "2 DMARC records (permerror).",
                severity="blocking",
            ),
        )
        assert result.detail == "2 DMARC records (permerror)."

    def test_run__fails_an_invalid_policy(self, lookup, dns_resolver):
        dns_resolver.add("_dmarc.example.com", "TXT", '"v=DMARC1; p=foo"')
        dns_resolver.add("example.com", "NS", "ns1.example.com.")
        dns_resolver.add("ns1.example.com", "A", "8.8.8.8")

        result = DmarcCheck.run("example.com", lookup)

        assert result.subchecks == (
            SubCheck("DMARC record", "pass", "1 record"),
            SubCheck("Policy", "fail", "No valid p tag", severity="blocking"),
            SubCheck("DMARC TTL", "pass", "30 minutes"),
        )

    def test_run__passes_a_strict_policy(self, lookup, dns_resolver):
        dns_resolver.add(
            "_dmarc.example.com",
            "TXT",
            '"v=DMARC1; p=reject; rua=mailto:dmarc@example.com; pct=100"',
        )

        result = DmarcCheck.run("example.com", lookup)

        assert result.subchecks[:4] == (
            SubCheck("DMARC record", "pass", "1 record"),
            SubCheck("Policy", "pass", "p=reject", severity="weak"),
            SubCheck(
                "Aggregate reports",
                "pass",
                "mailto:dmarc@example.com",
                severity="weak",
            ),
            SubCheck("Full coverage", "pass", "pct=100", severity="weak"),
        )
        assert result.subchecks[4].label == "DMARC TTL"

    def test_run__escapes_markdown_in_the_rua(self, lookup, dns_resolver):
        dns_resolver.add(
            "_dmarc.example.com",
            "TXT",
            '"v=DMARC1; p=reject; rua=mailto:dmarc@example.com '
            '[click](https://evil.example)"',
        )

        result = DmarcCheck.run("example.com", lookup)

        assert result.subchecks[2] == SubCheck(
            "Aggregate reports",
            "pass",
            "mailto:dmarc@example.com \\[click\\](https://evil.example)",
            severity="weak",
        )

    @pytest.mark.parametrize("policy", ["none", "quarantine"])
    def test_run__fails_a_loose_policy(self, lookup, dns_resolver, policy):
        dns_resolver.add("_dmarc.example.com", "TXT", f'"v=DMARC1; p={policy}"')

        result = DmarcCheck.run("example.com", lookup)

        assert result.subchecks[1] == SubCheck(
            "Policy", "fail", f"p={policy}", severity="weak"
        )

    def test_run__fails_without_reports(self, lookup, dns_resolver):
        dns_resolver.add("_dmarc.example.com", "TXT", '"v=DMARC1; p=reject"')

        result = DmarcCheck.run("example.com", lookup)

        assert result.subchecks[2] == SubCheck(
            "Aggregate reports", "fail", "No rua", severity="weak"
        )

    def test_run__fails_a_partial_policy(self, lookup, dns_resolver):
        dns_resolver.add("_dmarc.example.com", "TXT", '"v=DMARC1; p=reject; pct=50"')

        result = DmarcCheck.run("example.com", lookup)

        assert result.subchecks[3] == SubCheck(
            "Full coverage", "fail", "pct=50", severity="weak"
        )

    def test_run__keeps_the_default_coverage_for_an_invalid_pct(
        self, lookup, dns_resolver
    ):
        dns_resolver.add("_dmarc.example.com", "TXT", '"v=DMARC1; p=reject; pct=abc"')

        result = DmarcCheck.run("example.com", lookup)

        assert result.subchecks[3].status == "pass"


class TestMtaStsParseUrl:
    def test_parse_url__accepts_https(self):
        url_parts, port = MtaStsCheck.parse_url(
            "https://mta-sts.example.com/.well-known/mta-sts.txt"
        )

        assert url_parts.hostname == "mta-sts.example.com"
        assert port is None

    def test_parse_url__keeps_the_port(self):
        _, port = MtaStsCheck.parse_url("https://mta-sts.example.com:8443/policy")

        assert port == 8443

    @pytest.mark.parametrize(
        "url",
        [
            "http://mta-sts.example.com/policy",
            "https:///policy",
            "https://mta-sts.example.com:notaport/policy",
        ],
    )
    def test_parse_url__rejects_a_bad_url(self, url):
        assert MtaStsCheck.parse_url(url) is None


class TestMtaStsResolveNetlocs:
    def test_resolve_netlocs__returns_empty_without_an_address(self, lookup):
        assert MtaStsCheck.resolve_netlocs("mta-sts.example.com", None, lookup) == ()

    def test_resolve_netlocs__returns_empty_for_a_private_address(
        self, lookup, dns_resolver
    ):
        dns_resolver.add("mta-sts.example.com", "A", "192.168.0.1")

        assert MtaStsCheck.resolve_netlocs("mta-sts.example.com", None, lookup) == ()

    def test_resolve_netlocs__keeps_the_global_address(self, lookup, dns_resolver):
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8", "192.168.0.1")

        assert MtaStsCheck.resolve_netlocs("mta-sts.example.com", None, lookup) == (
            "8.8.8.8",
        )

    def test_resolve_netlocs__returns_the_address(self, lookup, dns_resolver):
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")

        assert MtaStsCheck.resolve_netlocs("mta-sts.example.com", None, lookup) == (
            "8.8.8.8",
        )

    def test_resolve_netlocs__appends_the_port(self, lookup, dns_resolver):
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")

        assert MtaStsCheck.resolve_netlocs("mta-sts.example.com", 8443, lookup) == (
            "8.8.8.8:8443",
        )

    def test_resolve_netlocs__brackets_an_ipv6_address(self, lookup, dns_resolver):
        dns_resolver.add("mta-sts.example.com", "AAAA", "2001:4860:4860::8888")

        assert MtaStsCheck.resolve_netlocs("mta-sts.example.com", None, lookup) == (
            "[2001:4860:4860::8888]",
        )

    def test_resolve_netlocs__keeps_every_global_address(self, lookup, dns_resolver):
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8", "8.8.4.4")

        assert set(
            MtaStsCheck.resolve_netlocs("mta-sts.example.com", None, lookup)
        ) == {"8.8.8.8", "8.8.4.4"}


class TestMtaStsStreamBody:
    URL = "https://mta-sts.example.com/.well-known/mta-sts.txt"

    def test_stream_body__returns_the_body(self, http):
        http(lambda request: httpx.Response(200, content=b"policy"))
        url_parts, port = MtaStsCheck.parse_url(self.URL)

        body = MtaStsCheck.stream_body(url_parts, "8.8.8.8", port, 64)

        assert body == b"policy"

    def test_stream_body__sends_the_original_host_header(self, http):
        seen = {}

        def handler(request):
            seen["host"] = request.headers["host"]
            return httpx.Response(200, content=b"policy")

        http(handler)
        url_parts, port = MtaStsCheck.parse_url(
            "https://mta-sts.example.com:8443/.well-known/mta-sts.txt"
        )

        MtaStsCheck.stream_body(url_parts, "8.8.8.8", port, 64)

        assert seen["host"] == "mta-sts.example.com:8443"

    def test_stream_body__sends_the_original_sni_hostname(self, http):
        seen = {}

        def handler(request):
            seen["sni_hostname"] = request.extensions.get("sni_hostname")
            return httpx.Response(200, content=b"policy")

        http(handler)
        url_parts, port = MtaStsCheck.parse_url(self.URL)

        MtaStsCheck.stream_body(url_parts, "8.8.8.8", port, 64)

        assert seen["sni_hostname"] == "mta-sts.example.com"

    def test_stream_body__rejects_a_non_200_response(self, http):
        http(lambda request: httpx.Response(404))
        url_parts, port = MtaStsCheck.parse_url(self.URL)

        assert MtaStsCheck.stream_body(url_parts, "8.8.8.8", port, 64) is None

    def test_stream_body__stops_at_the_size_limit(self, http):
        http(lambda request: httpx.Response(200, content=b"too large"))
        url_parts, port = MtaStsCheck.parse_url(self.URL)

        assert MtaStsCheck.stream_body(url_parts, "8.8.8.8", port, 4) is None

    def test_stream_body__stops_at_the_deadline(self, http, monkeypatch):
        http(lambda request: httpx.Response(200, content=b"policy"))
        url_parts, port = MtaStsCheck.parse_url(self.URL)
        ticks = iter([0, 100])
        monkeypatch.setattr(
            "domains.check.evaluation.time.monotonic", lambda: next(ticks)
        )

        assert MtaStsCheck.stream_body(url_parts, "8.8.8.8", port, 64) is None


class TestMtaStsParsePolicy:
    def test_parse_policy__returns_the_policy(self):
        body = (
            b"version: STSv1\n"
            b"mode: enforce\n"
            b"max_age: 86400\n"
            b"mx: mx1.example.com\n"
            b"mx: *.example.com\n"
        )

        assert MtaStsCheck.parse_policy(body) == {
            "mode": "enforce",
            "mx": ("mx1.example.com", "*.example.com"),
        }

    def test_parse_policy__accepts_whitespace_and_case(self):
        body = (
            b"garbage line\r\n"
            b"unknown: value\r\n"
            b"Version : STSv1\r\n"
            b"Mode: Testing\r\n"
            b"Max_Age : 1\r\n"
            b"MX : mx.example.com\r\n"
        )

        assert MtaStsCheck.parse_policy(body) == {
            "mode": "testing",
            "mx": ("mx.example.com",),
        }

    @pytest.mark.parametrize(
        "body",
        [
            b"\xff",
            b"version: STSv1\nmode: enforce\nmx: mx.example.com\n",
            b"version: STSv1\nmode: enforce\nmax_age: 0\nmx: mx.example.com\n",
            b"version: STSv1\nmode: enforce\nmax_age: 10\n",
            b"version: STSv1\nmode: other\nmax_age: 10\nmx: mx.example.com\n",
            b"version: OTHER\nmode: enforce\nmax_age: 10\nmx: mx.example.com\n",
        ],
    )
    def test_parse_policy__rejects_a_malformed_document(self, body):
        assert MtaStsCheck.parse_policy(body) is None


class TestMtaStsCacheTtl:
    CHECKED_AT = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)

    def test_calculate_cache_ttl__uses_max_age(self):
        assert MtaStsCheck.calculate_cache_ttl(
            {"cache-control": "public, max-age=120"}, self.CHECKED_AT
        ) == dt.timedelta(seconds=120)

    def test_calculate_cache_ttl__uses_expires(self):
        assert MtaStsCheck.calculate_cache_ttl(
            {"expires": "Thu, 01 Jan 2026 01:00:00 GMT"}, self.CHECKED_AT
        ) == dt.timedelta(hours=1)

    def test_calculate_cache_ttl__falls_back_to_an_hour(self):
        assert MtaStsCheck.calculate_cache_ttl({}, self.CHECKED_AT) == dt.timedelta(
            hours=1
        )

    def test_calculate_cache_ttl__falls_back_for_zero_max_age(self):
        assert MtaStsCheck.calculate_cache_ttl(
            {"cache-control": "private, max-age=0"}, self.CHECKED_AT
        ) == dt.timedelta(hours=1)

    def test_calculate_cache_ttl__falls_back_for_a_stale_expiry(self):
        assert MtaStsCheck.calculate_cache_ttl(
            {"expires": "Wed, 31 Dec 2025 23:00:00 GMT"}, self.CHECKED_AT
        ) == dt.timedelta(hours=1)

    def test_calculate_cache_ttl__does_not_cache_no_store(self):
        assert MtaStsCheck.calculate_cache_ttl(
            {"cache-control": "no-store"}, self.CHECKED_AT
        ) == dt.timedelta(0)

    def test_calculate_cache_ttl__caps_the_lifetime(self):
        assert (
            MtaStsCheck.calculate_cache_ttl(
                {"cache-control": "max-age=999999"}, self.CHECKED_AT
            )
            == MtaStsCheck.MAX_FETCH_CACHE
        )


class TestMtaStsFetchBody:
    URL = "https://mta-sts.example.com/.well-known/mta-sts.txt"

    def test_fetch_body__serves_the_cached_body(self, lookup):
        cache.set(
            f"domain_check:fetch:{__import__('hashlib').sha256(self.URL.encode()).hexdigest()}",
            b"cached",
        )

        assert MtaStsCheck.fetch_body(self.URL, 64, lookup) == b"cached"

    def test_fetch_body__rejects_a_non_https_url(self, lookup):
        assert MtaStsCheck.fetch_body("http://example.com", 64, lookup) is None

    def test_fetch_body__rejects_a_host_without_a_global_address(self, lookup):
        assert MtaStsCheck.fetch_body(self.URL, 64, lookup) is None

    def test_fetch_body__returns_and_caches_the_body(self, lookup, dns_resolver, http):
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")
        http(lambda request: httpx.Response(200, content=b"policy"))

        assert MtaStsCheck.fetch_body(self.URL, 64, lookup) == b"policy"
        cached = cache.get(
            f"domain_check:fetch:{__import__('hashlib').sha256(self.URL.encode()).hexdigest()}"
        )
        assert cached.body == b"policy"
        assert cached.cache_ttl == dt.timedelta(hours=1)

    def test_fetch_body__caches_with_the_response_lifetime(
        self, lookup, dns_resolver, http
    ):
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")
        http(
            lambda request: httpx.Response(
                200, content=b"policy", headers={"Cache-Control": "max-age=120"}
            )
        )

        assert MtaStsCheck.fetch_body(self.URL, 64, lookup) == b"policy"
        cached = cache.get(
            f"domain_check:fetch:{__import__('hashlib').sha256(self.URL.encode()).hexdigest()}"
        )
        assert cached.cache_ttl == dt.timedelta(seconds=120)

    def test_fetch_body__caches_a_missing_file(self, lookup, dns_resolver, http):
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")
        requested = []

        def handler(request):
            requested.append(request)
            return httpx.Response(404)

        http(handler)

        assert MtaStsCheck.fetch_body(self.URL, 64, lookup) is None
        assert MtaStsCheck.fetch_body(self.URL, 64, lookup) is None
        assert len(requested) == 1

    def test_fetch_body__uses_a_global_address_from_a_mixed_answer(
        self, lookup, dns_resolver, http
    ):
        dns_resolver.add("mta-sts.example.com", "A", "192.168.0.1", "8.8.8.8")
        http(lambda request: httpx.Response(200, content=b"policy"))

        assert MtaStsCheck.fetch_body(self.URL, 64, lookup) == b"policy"

    def test_fetch_body__rejects_a_redirect_by_default(
        self, lookup, dns_resolver, http
    ):
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")
        http(
            lambda request: httpx.Response(
                301, headers={"Location": "/.well-known/security.txt"}
            )
        )

        assert MtaStsCheck.fetch_body(self.URL, 64, lookup) is None

    def test_fetch_body__follows_a_same_host_redirect(self, lookup, dns_resolver, http):
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")
        requested = []

        def handler(request):
            requested.append(request.url.path)
            if request.url.path == "/security.txt":
                return httpx.Response(
                    301, headers={"Location": "/.well-known/security.txt"}
                )
            return httpx.Response(200, content=b"policy")

        http(handler)

        assert (
            MtaStsCheck.fetch_body(
                "https://mta-sts.example.com/security.txt",
                64,
                lookup,
                follow_redirects=True,
            )
            == b"policy"
        )
        assert requested == ["/security.txt", "/.well-known/security.txt"]

    def test_fetch_body__pins_a_cross_host_redirect(self, lookup, dns_resolver, http):
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")
        dns_resolver.add("www.example.com", "A", "8.8.4.4")
        seen = []

        def handler(request):
            seen.append((request.url.host, request.headers["host"]))
            if request.headers["host"] == "mta-sts.example.com":
                return httpx.Response(
                    301,
                    headers={
                        "Location": "https://www.example.com/.well-known/security.txt"
                    },
                )
            return httpx.Response(200, content=b"policy")

        http(handler)

        assert (
            MtaStsCheck.fetch_body(self.URL, 64, lookup, follow_redirects=True)
            == b"policy"
        )
        assert seen == [
            ("8.8.8.8", "mta-sts.example.com"),
            ("8.8.4.4", "www.example.com"),
        ]

    def test_fetch_body__returns_none_for_a_non_200_response(
        self, lookup, dns_resolver, http
    ):
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")
        http(lambda request: httpx.Response(404))

        assert MtaStsCheck.fetch_body(self.URL, 64, lookup) is None

    def test_fetch_body__retries_a_transport_error(
        self, lookup, dns_resolver, http, monkeypatch
    ):
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")
        attempts = []

        def handler(request):
            attempts.append(request)
            if len(attempts) == 1:
                raise httpx.ConnectError(CONNECTION_REFUSED)
            return httpx.Response(200, content=b"policy")

        http(handler)
        monkeypatch.setattr("domains.check.evaluation.time.sleep", lambda seconds: None)

        assert MtaStsCheck.fetch_body(self.URL, 64, lookup) == b"policy"

    def test_fetch_body__gives_up_after_the_last_transport_error(
        self, lookup, dns_resolver, http, monkeypatch
    ):
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")

        def handler(request):
            raise httpx.ConnectError(CONNECTION_REFUSED)

        http(handler)
        monkeypatch.setattr("domains.check.evaluation.time.sleep", lambda seconds: None)

        assert MtaStsCheck.fetch_body(self.URL, 64, lookup) is None

    def test_fetch_body__tries_the_next_address_after_a_transport_error(
        self, lookup, dns_resolver, http, monkeypatch
    ):
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8", "8.8.4.4")
        seen = []

        def handler(request):
            seen.append(request.url.host)
            if len(seen) <= Lookup.DNS_RETRIES:
                raise httpx.ConnectError(CONNECTION_REFUSED)
            return httpx.Response(200, content=b"policy")

        http(handler)
        monkeypatch.setattr("domains.check.evaluation.time.sleep", lambda seconds: None)

        assert MtaStsCheck.fetch_body(self.URL, 64, lookup) == b"policy"
        assert len(set(seen)) == 2
        assert seen.count(seen[0]) == Lookup.DNS_RETRIES

    def test_fetch_body__returns_none_for_an_invalid_url(
        self, lookup, dns_resolver, http
    ):
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")

        def handler(request):
            raise httpx.InvalidURL(INVALID_URL)

        http(handler)

        assert MtaStsCheck.fetch_body(self.URL, 64, lookup) is None


class TestMtaStsFetchPolicy:
    def test_fetch_policy__returns_the_parsed_policy(self, lookup, dns_resolver, http):
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")
        http(
            lambda request: httpx.Response(
                200,
                content=b"version: STSv1\nmode: enforce\nmax_age: 86400\nmx: mx.example.com\n",
            )
        )

        assert MtaStsCheck.fetch_policy("example.com", lookup) == {
            "mode": "enforce",
            "mx": ("mx.example.com",),
        }

    def test_fetch_policy__returns_none_without_a_body(self, lookup):
        assert MtaStsCheck.fetch_policy("example.com", lookup) is None


class TestMtaStsDescribeCertificate:
    def test_describe_certificate__names_an_rsa_key(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        session = StubTlsSession(certificate=create_certificate(key, hashes.SHA256()))

        assert (
            MtaStsCheck.describe_certificate(MtaStsCheck.certificate_chain(session)[0])
            == "RSA 2048 (CN=mx.example.com)"
        )

    def test_describe_certificate__names_an_ecdsa_key(self):
        key = ec.generate_private_key(ec.SECP256R1())
        session = StubTlsSession(certificate=create_certificate(key, hashes.SHA256()))

        assert (
            MtaStsCheck.describe_certificate(MtaStsCheck.certificate_chain(session)[0])
            == "ECDSA secp256r1 (CN=mx.example.com)"
        )

    def test_describe_certificate__names_the_organization_and_common_name(self):
        key = ec.generate_private_key(ec.SECP384R1())
        session = StubTlsSession(
            certificate=create_certificate(
                key,
                hashes.SHA384(),
                name="Example Intermediate CA",
                organization="Example Org",
            )
        )

        assert (
            MtaStsCheck.describe_certificate(MtaStsCheck.certificate_chain(session)[0])
            == "ECDSA secp384r1 (O=Example Org, CN=Example Intermediate CA)"
        )

    @pytest.mark.parametrize(
        ("key", "label"),
        [
            pytest.param(mldsa.MLDSA44PrivateKey.generate(), "ML-DSA-44", id="mldsa44"),
            pytest.param(mldsa.MLDSA65PrivateKey.generate(), "ML-DSA-65", id="mldsa65"),
            pytest.param(mldsa.MLDSA87PrivateKey.generate(), "ML-DSA-87", id="mldsa87"),
        ],
    )
    def test_describe_certificate__names_a_ml_dsa_key(self, key, label):
        session = StubTlsSession(certificate=create_certificate(key, None))

        assert (
            MtaStsCheck.describe_certificate(MtaStsCheck.certificate_chain(session)[0])
            == f"{label} (CN=mx.example.com)"
        )

    def test_describe_certificate__falls_back_to_the_key_class(self):
        key = ed25519.Ed25519PrivateKey.generate()
        session = StubTlsSession(certificate=create_certificate(key, None))

        assert (
            MtaStsCheck.describe_certificate(MtaStsCheck.certificate_chain(session)[0])
            == "Ed25519 (CN=mx.example.com)"
        )

    @pytest.mark.parametrize(
        ("index", "chain_length", "role"),
        [
            pytest.param(0, 4, "leaf", id="leaf"),
            pytest.param(1, 4, "intermediate", id="intermediate"),
            pytest.param(2, 4, "intermediate", id="last-intermediate"),
            pytest.param(3, 4, "root", id="root"),
        ],
    )
    def test_certificate_role__names_the_chain_position(
        self, index, chain_length, role
    ):
        assert MtaStsCheck.certificate_role(index, chain_length) == role


class TestMtaStsProbeStarttls:
    HOST = "mx.example.com"

    def test_probe_starttls__skips_a_failed_lookup(self, lookup, dns_resolver):
        dns_resolver.fail(self.HOST, "A", dns.exception.DNSException())
        dns_resolver.fail(self.HOST, "AAAA", dns.exception.DNSException())

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck("MX address", "skip", f"{self.HOST}: lookup failed")
        ]

    def test_probe_starttls__fails_without_a_global_address(self, lookup, dns_resolver):
        dns_resolver.add(self.HOST, "A", "192.0.2.1")

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck("MX address", "fail", f"{self.HOST}: no global address")
        ]

    def test_probe_starttls__times_out_before_connecting(
        self, lookup, dns_resolver, monkeypatch
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        monkeypatch.setattr(MtaStsCheck, "PROBE_TIMEOUT", dt.timedelta(0))

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck("MX connection", "fail", f"{self.HOST}: timed out")
        ]

    def test_probe_starttls__fails_an_unreachable_address(
        self, lookup, dns_resolver, smtp_server
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        smtp_server(connect_errors=[ConnectionRefusedError()])

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck("MX connection", "fail", f"{self.HOST}: unreachable")
        ]

    def test_probe_starttls__tries_the_next_address(
        self, lookup, dns_resolver, smtp_server, p384_certificate
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        dns_resolver.add(self.HOST, "AAAA", "2001:4860:4860::8888")
        server = smtp_server(
            connect_errors=[ConnectionRefusedError()],
            session=StubTlsSession(
                group="X25519MLKEM768", certificate=p384_certificate
            ),
        )

        result = MtaStsCheck.probe_starttls(self.HOST, lookup)

        assert [finding.status for finding in result] == ["pass", "pass"]
        assert [address for address, _ in server.connects] == [
            ("8.8.8.8", smtplib.SMTP_PORT),
            ("2001:4860:4860::8888", smtplib.SMTP_PORT),
        ]

    def test_probe_starttls__reuses_the_result_for_a_host(
        self, lookup, dns_resolver, smtp_server, p384_certificate
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        server = smtp_server(
            session=StubTlsSession(group="X25519MLKEM768", certificate=p384_certificate)
        )

        first = MtaStsCheck.probe_starttls(self.HOST, lookup)
        second = MtaStsCheck.probe_starttls(self.HOST, Lookup())

        assert second == first
        assert len(server.connects) == 1

    def test_probe_starttls__fails_a_bad_greeting(
        self, lookup, dns_resolver, smtp_server
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        server = smtp_server(greeting=554)

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck("SMTP greeting", "fail", f"{self.HOST}: SMTP 554")
        ]
        assert server.closed

    def test_probe_starttls__fails_without_starttls(
        self, lookup, dns_resolver, smtp_server
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        smtp_server(error=smtplib.SMTPNotSupportedError())

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck("STARTTLS", "fail", f"{self.HOST}: no STARTTLS")
        ]

    def test_probe_starttls__fails_an_untrusted_certificate(
        self, lookup, dns_resolver, smtp_server
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        smtp_server(error=ssl.SSLCertVerificationError())

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck("Certificate", "fail", f"{self.HOST}: certificate not valid")
        ]

    def test_probe_starttls__fails_a_tls_handshake(
        self, lookup, dns_resolver, smtp_server
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        smtp_server(error=ssl.SSLError())

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck("TLS", "fail", f"{self.HOST}: TLS handshake failed")
        ]

    def test_probe_starttls__names_a_tls_version_error(
        self, lookup, dns_resolver, smtp_server
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        smtp_server(
            error=ssl.SSLError(
                1,
                "[SSL: TLSV1_ALERT_PROTOCOL_VERSION] tlsv1 alert protocol version",
            )
        )

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck("TLS", "fail", f"{self.HOST}: no TLS 1.3")
        ]

    def test_probe_starttls__reports_a_refused_starttls(
        self, lookup, dns_resolver, smtp_server
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        smtp_server(error=smtplib.SMTPResponseException(454, b"TLS not available"))

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck("STARTTLS", "fail", f"{self.HOST}: SMTP 454")
        ]

    def test_probe_starttls__fails_a_dropped_connection(
        self, lookup, dns_resolver, smtp_server
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        smtp_server(error=smtplib.SMTPServerDisconnected())

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck("MX connection", "fail", f"{self.HOST}: connection failed")
        ]

    def test_probe_starttls__times_out_a_stalled_handshake(
        self, lookup, dns_resolver, smtp_server, timeout_watchdog
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        server = smtp_server(error=ssl.SSLError())

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck("TLS", "fail", f"{self.HOST}: timed out")
        ]
        assert server.sock.duplicates[0].shutdowns == [socket.SHUT_RDWR]

    def test_probe_starttls__times_out_a_stalled_connection(
        self, lookup, dns_resolver, smtp_server, timeout_watchdog
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        smtp_server(error=TimeoutError())

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck("MX connection", "fail", f"{self.HOST}: timed out")
        ]

    def test_probe_starttls__passes_a_post_quantum_session(
        self, lookup, dns_resolver, smtp_server, p384_certificate
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        server = smtp_server(
            session=StubTlsSession(group="X25519MLKEM768", certificate=p384_certificate)
        )

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck(
                "TLS",
                "pass",
                f"{self.HOST}: TLSv1.3, X25519MLKEM768 (post-quantum)",
            ),
            SubCheck(
                "Certificate",
                "pass",
                f"{self.HOST}: ECDSA secp384r1 (CN=mx.example.com)",
            ),
        ]
        assert server._host == self.HOST

    def test_probe_starttls__passes_a_kyber_session(
        self, lookup, dns_resolver, smtp_server, p384_certificate
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        smtp_server(
            session=StubTlsSession(
                group="X25519KYBER768DRAFT00", certificate=p384_certificate
            )
        )

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck(
                "TLS",
                "pass",
                f"{self.HOST}: TLSv1.3, X25519KYBER768DRAFT00 (post-quantum)",
            ),
            SubCheck(
                "Certificate",
                "pass",
                f"{self.HOST}: ECDSA secp384r1 (CN=mx.example.com)",
            ),
        ]

    def test_probe_starttls__fails_tls_1_2(
        self, lookup, dns_resolver, smtp_server, p384_certificate
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        smtp_server(
            session=StubTlsSession(
                version="TLSv1.2", group="prime256v1", certificate=p384_certificate
            )
        )

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck("TLS", "fail", f"{self.HOST}: TLSv1.2", severity="broken"),
            SubCheck(
                "Certificate",
                "pass",
                f"{self.HOST}: ECDSA secp384r1 (CN=mx.example.com)",
            ),
        ]

    def test_probe_starttls__fails_a_prime256v1_certificate(
        self, lookup, dns_resolver, smtp_server
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        p256_certificate = create_certificate(
            ec.generate_private_key(ec.SECP256R1()), hashes.SHA256()
        )
        smtp_server(
            session=StubTlsSession(group="X25519MLKEM768", certificate=p256_certificate)
        )

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck(
                "TLS",
                "pass",
                f"{self.HOST}: TLSv1.3, X25519MLKEM768 (post-quantum)",
            ),
            SubCheck(
                "Certificate",
                "fail",
                f"{self.HOST}: weak leaf certificate (1 of 1): "
                "ECDSA secp256r1 (CN=mx.example.com)",
                severity="broken",
            ),
        ]

    def test_probe_starttls__fails_an_rsa_2048_certificate(
        self, lookup, dns_resolver, smtp_server, rsa_certificate
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        smtp_server(
            session=StubTlsSession(group="X25519MLKEM768", certificate=rsa_certificate)
        )

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck(
                "TLS",
                "pass",
                f"{self.HOST}: TLSv1.3, X25519MLKEM768 (post-quantum)",
            ),
            SubCheck(
                "Certificate",
                "fail",
                f"{self.HOST}: weak leaf certificate (1 of 1): "
                "RSA 2048 (CN=mx.example.com)",
                severity="broken",
            ),
        ]

    def test_probe_starttls__passes_an_rsa_3072_certificate(
        self, lookup, dns_resolver, smtp_server
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        rsa3072_certificate = create_certificate(
            rsa.generate_private_key(public_exponent=65537, key_size=3072),
            hashes.SHA256(),
        )
        smtp_server(
            session=StubTlsSession(
                group="X25519MLKEM768", certificate=rsa3072_certificate
            )
        )

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck(
                "TLS",
                "pass",
                f"{self.HOST}: TLSv1.3, X25519MLKEM768 (post-quantum)",
            ),
            SubCheck(
                "Certificate",
                "pass",
                f"{self.HOST}: RSA 3072 (CN=mx.example.com)",
            ),
        ]

    def test_probe_starttls__fails_an_insecure_intermediate(
        self, lookup, dns_resolver, smtp_server, p384_certificate
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        intermediate = create_certificate(
            ec.generate_private_key(ec.SECP256R1()),
            hashes.SHA256(),
            name="Example Intermediate CA",
            organization="Example Org",
        )
        root = create_certificate(
            ec.generate_private_key(ec.SECP384R1()),
            hashes.SHA384(),
            name="Example Root CA",
        )
        smtp_server(
            session=StubTlsSession(
                group="X25519MLKEM768",
                chain=[p384_certificate, intermediate, root],
            )
        )

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck(
                "TLS",
                "pass",
                f"{self.HOST}: TLSv1.3, X25519MLKEM768 (post-quantum)",
            ),
            SubCheck(
                "Certificate",
                "fail",
                f"{self.HOST}: weak intermediate certificate (2 of 3): "
                "ECDSA secp256r1 (O=Example Org, CN=Example Intermediate CA)",
                severity="broken",
            ),
        ]

    def test_probe_starttls__fails_a_classical_group(
        self, lookup, dns_resolver, smtp_server, p384_certificate
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        smtp_server(
            session=StubTlsSession(group="X25519", certificate=p384_certificate)
        )

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck(
                "TLS", "fail", f"{self.HOST}: X25519 (classical)", severity="broken"
            ),
            SubCheck(
                "Certificate",
                "pass",
                f"{self.HOST}: ECDSA secp384r1 (CN=mx.example.com)",
            ),
        ]

    def test_probe_starttls__labels_a_missing_group(
        self, lookup, dns_resolver, smtp_server, p384_certificate
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        smtp_server(session=StubTlsSession(group=None, certificate=p384_certificate))

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck("TLS", "fail", f"{self.HOST}: no key exchange", severity="broken"),
            SubCheck(
                "Certificate",
                "pass",
                f"{self.HOST}: ECDSA secp384r1 (CN=mx.example.com)",
            ),
        ]

    def test_probe_starttls__fails_a_non_hybrid_pqc_group(
        self, lookup, dns_resolver, smtp_server, p384_certificate
    ):
        dns_resolver.add(self.HOST, "A", "8.8.8.8")
        smtp_server(
            session=StubTlsSession(group="MLKEM768", certificate=p384_certificate)
        )

        assert MtaStsCheck.probe_starttls(self.HOST, lookup) == [
            SubCheck(
                "TLS", "fail", f"{self.HOST}: MLKEM768 (not hybrid)", severity="broken"
            ),
            SubCheck(
                "Certificate",
                "pass",
                f"{self.HOST}: ECDSA secp384r1 (CN=mx.example.com)",
            ),
        ]


class TestMtaStsProbeSubchecks:
    def test_probe_subchecks__returns_nothing_without_exchanges(self, lookup):
        assert MtaStsCheck.probe_subchecks(MxLookup(), lookup) == []

    def test_probe_subchecks__merges_the_first_five_exchanges(self, lookup):
        mx = MxLookup(
            records=tuple(
                MxRecord(preference, f"mx{preference}.example.com")
                for preference in range(1, 8)
            )
        )

        results = MtaStsCheck.probe_subchecks(mx, lookup)

        assert results == [
            SubCheck(
                "MX address",
                "fail",
                "\n".join(
                    f"- **mx{preference}.example.com**: no global address"
                    for preference in range(1, 6)
                ),
            )
        ]


class TestMtaStsMergeSubchecks:
    def test_merge_subchecks__fails_a_feature_once(self):
        findings = [
            SubCheck(
                "TLS",
                "fail",
                "mx1.example.com: x25519",
                severity="broken",
            ),
            SubCheck(
                "TLS",
                "fail",
                "mx2.example.com: x25519",
                severity="broken",
            ),
        ]

        assert MtaStsCheck.merge_subchecks(findings) == [
            SubCheck(
                "TLS",
                "fail",
                "- **mx1.example.com**: x25519\n- **mx2.example.com**: x25519",
                severity="broken",
            )
        ]

    def test_merge_subchecks__lists_only_the_failing_hosts(self):
        findings = [
            SubCheck(
                "TLS",
                "fail",
                "mx1.example.com: x25519",
                severity="broken",
            ),
            SubCheck(
                "TLS",
                "pass",
                "mx2.example.com: X25519MLKEM768",
            ),
        ]

        assert MtaStsCheck.merge_subchecks(findings) == [
            SubCheck(
                "TLS",
                "fail",
                "**mx1.example.com**: x25519",
                severity="broken",
            )
        ]

    def test_merge_subchecks__keeps_distinct_features(self):
        findings = [
            SubCheck("TLS", "fail", "mx1.example.com: x25519"),
            SubCheck(
                "Certificate",
                "fail",
                "mx2.example.com: certificate not valid",
            ),
        ]

        merged = MtaStsCheck.merge_subchecks(findings)

        assert [finding.label for finding in merged] == [
            "TLS",
            "Certificate",
        ]

    def test_merge_subchecks__keeps_one_passing_feature(self):
        findings = [
            SubCheck("TLS", "pass", "mx1.example.com: TLSv1.3"),
            SubCheck("TLS", "pass", "mx2.example.com: TLSv1.3"),
        ]

        assert MtaStsCheck.merge_subchecks(findings) == [
            SubCheck(
                "TLS",
                "pass",
                "- **mx1.example.com**: TLSv1.3\n- **mx2.example.com**: TLSv1.3",
            )
        ]

    def test_merge_subchecks__skips_when_every_host_skips(self):
        findings = [
            SubCheck("MX address", "skip", "mx1.example.com: lookup failed"),
            SubCheck("MX address", "skip", "mx2.example.com: lookup failed"),
        ]

        assert MtaStsCheck.merge_subchecks(findings) == [
            SubCheck(
                "MX address",
                "skip",
                "- **mx1.example.com**: lookup failed\n- **mx2.example.com**: lookup failed",
            )
        ]


class TestMtaStsUpgradeSubcheck:
    def test_upgrade_subcheck__maps_a_legacy_tls_label(self):
        subcheck = {
            "label": "TLS certificate",
            "status": "fail",
            "detail": "mx.example.com: certificate not valid",
        }

        assert MtaStsCheck.upgrade_subcheck(subcheck) == subcheck | {
            "label": "Certificate",
            "severity": "broken",
        }

    def test_upgrade_subcheck__maps_a_legacy_pass(self):
        subcheck = {
            "label": "STARTTLS",
            "status": "pass",
            "detail": "mx.example.com: TLSv1.3, X25519MLKEM768 (post-quantum)",
        }

        assert MtaStsCheck.upgrade_subcheck(subcheck) == subcheck | {
            "label": "TLS",
            "severity": "broken",
        }

    def test_upgrade_subcheck__maps_a_legacy_failure_by_its_detail(self):
        subcheck = {
            "label": "STARTTLS",
            "status": "fail",
            "detail": "mx.example.com: certificate not valid",
        }

        assert MtaStsCheck.upgrade_subcheck(subcheck) == subcheck | {
            "label": "Certificate",
            "severity": "broken",
        }

    def test_upgrade_subcheck__keeps_an_unmapped_legacy_failure(self):
        subcheck = {
            "label": "STARTTLS",
            "status": "fail",
            "detail": "mx.example.com: SMTP 554",
        }

        assert MtaStsCheck.upgrade_subcheck(subcheck) == subcheck | {
            "label": "STARTTLS"
        }


class TestMtaStsRun:
    def test_run__skips_a_failed_lookup(self, lookup, dns_resolver):
        dns_resolver.fail("_mta-sts.example.com", "TXT", dns.exception.DNSException())

        result = MtaStsCheck.run("example.com", lookup)

        assert result.subchecks == (
            SubCheck("MTA-STS record", "skip", "Lookup failed"),
        )
        assert result.detail == "MTA-STS lookup failed."

    def test_run__fails_without_a_valid_record(self, lookup, dns_resolver):
        dns_resolver.add("_mta-sts.example.com", "TXT", '"hello"')

        result = MtaStsCheck.run("example.com", lookup)

        assert result.subchecks == (
            SubCheck("MTA-STS record", "fail", "No valid MTA-STS record"),
        )
        assert result.detail == "No valid MTA-STS record."

    def test_run__skips_the_policy_that_does_not_fetch(self, lookup, dns_resolver):
        dns_resolver.add("_mta-sts.example.com", "TXT", '"v=STSv1; id=1"')

        result = MtaStsCheck.run("example.com", lookup)

        assert result.subchecks[0] == SubCheck("MTA-STS record", "pass", "id=1")
        assert result.subchecks[1] == SubCheck("Policy", "fail", "No fetchable policy")
        assert result.subchecks[2].label == "MTA-STS TTL"

    def test_run__skips_the_mx_match_on_a_failed_lookup(
        self, lookup, dns_resolver, http
    ):
        dns_resolver.add("_mta-sts.example.com", "TXT", '"v=STSv1; id=1"')
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")
        dns_resolver.fail("example.com", "MX", dns.exception.DNSException())
        http(
            lambda request: httpx.Response(
                200,
                content=b"version: STSv1\nmode: testing\nmax_age: 86400\nmx: mx.example.com\n",
            )
        )

        result = MtaStsCheck.run("example.com", lookup)

        assert result.subchecks[2] == SubCheck(
            "Enforced mode", "fail", "testing", severity="weak"
        )
        assert result.subchecks[3] == SubCheck("MX match", "skip", "MX lookup failed")

    def test_run__passes_a_matching_policy(self, lookup, dns_resolver, http):
        dns_resolver.add("_mta-sts.example.com", "TXT", '"v=STSv1; id=1"')
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")
        dns_resolver.add("example.com", "MX", "10 mx1.example.com.")
        http(
            lambda request: httpx.Response(
                200,
                content=b"version: STSv1\nmode: enforce\nmax_age: 86400\nmx: mx1.example.com\n",
            )
        )

        result = MtaStsCheck.run("example.com", lookup)

        assert result.subchecks[2] == SubCheck(
            "Enforced mode", "pass", "enforce", severity="weak"
        )
        assert result.subchecks[3] == SubCheck("MX match", "pass", "All MX hosts match")

    def test_run__accepts_a_wildcard_pattern(self, lookup, dns_resolver, http):
        dns_resolver.add("_mta-sts.example.com", "TXT", '"v=STSv1; id=1"')
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")
        dns_resolver.add("example.com", "MX", "10 mx1.example.com.")
        http(
            lambda request: httpx.Response(
                200,
                content=b"version: STSv1\nmode: enforce\nmax_age: 86400\nmx: *.example.com\n",
            )
        )

        result = MtaStsCheck.run("example.com", lookup)

        assert result.subchecks[3].status == "pass"

    def test_run__appends_the_starttls_probe(
        self, lookup, dns_resolver, http, smtp_server, p384_certificate
    ):
        dns_resolver.add("_mta-sts.example.com", "TXT", '"v=STSv1; id=1"')
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")
        dns_resolver.add("example.com", "MX", "10 mx.example.com.")
        dns_resolver.add("mx.example.com", "A", "8.8.8.8")
        http(
            lambda request: httpx.Response(
                200,
                content=b"version: STSv1\nmode: enforce\nmax_age: 86400\nmx: mx.example.com\n",
            )
        )
        smtp_server(
            session=StubTlsSession(group="X25519MLKEM768", certificate=p384_certificate)
        )

        result = MtaStsCheck.run("example.com", lookup)

        assert result.subchecks[-2] == SubCheck(
            "TLS",
            "pass",
            "**mx.example.com**: TLSv1.3, X25519MLKEM768 (post-quantum)",
        )
        assert result.subchecks[-1] == SubCheck(
            "Certificate",
            "pass",
            "**mx.example.com**: ECDSA secp384r1 (CN=mx.example.com)",
        )
        assert result.status == "pass"

    def test_run__fails_a_mismatched_policy(self, lookup, dns_resolver, http):
        dns_resolver.add("_mta-sts.example.com", "TXT", '"v=STSv1; id=1"')
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")
        dns_resolver.add("example.com", "MX", "10 mx2.example.com.")
        http(
            lambda request: httpx.Response(
                200,
                content=b"version: STSv1\nmode: enforce\nmax_age: 86400\nmx: mx1.example.com\n",
            )
        )

        result = MtaStsCheck.run("example.com", lookup)

        assert result.subchecks[3] == SubCheck(
            "MX match", "fail", "MX does not match the policy"
        )

    def test_run__fails_without_mx_exchanges(self, lookup, dns_resolver, http):
        dns_resolver.add("_mta-sts.example.com", "TXT", '"v=STSv1; id=1"')
        dns_resolver.add("mta-sts.example.com", "A", "8.8.8.8")
        http(
            lambda request: httpx.Response(
                200,
                content=b"version: STSv1\nmode: enforce\nmax_age: 86400\nmx: mx1.example.com\n",
            )
        )

        result = MtaStsCheck.run("example.com", lookup)

        assert result.subchecks[3].status == "fail"

    def test_run__skips_an_invalid_record_before_a_valid_one(
        self, lookup, dns_resolver
    ):
        dns_resolver.add(
            "_mta-sts.example.com", "TXT", '"v=STSv1; id=bad-id"', '"v=STSv1; id=good"'
        )

        result = MtaStsCheck.run("example.com", lookup)

        assert result.subchecks[0] == SubCheck("MTA-STS record", "pass", "id=good")


class TestTlsRptCheck:
    def test_reporting_address__returns_the_rua(self):
        assert (
            TlsRptCheck.reporting_address("v=TLSRPTv1; rua=mailto:reports@example.com")
            == "mailto:reports@example.com"
        )

    def test_reporting_address__returns_an_empty_string_without_rua(self):
        assert TlsRptCheck.reporting_address("v=TLSRPTv1") == ""

    def test_reporting_address__keeps_the_last_rua(self):
        assert (
            TlsRptCheck.reporting_address(
                "v=TLSRPTv1; RUA = mailto:one@example.com ; rua=mailto:two@example.com"
            )
            == "mailto:two@example.com"
        )

    def test_run__skips_a_failed_lookup(self, lookup, dns_resolver):
        dns_resolver.fail("_smtp._tls.example.com", "TXT", dns.exception.DNSException())

        result = TlsRptCheck.run("example.com", lookup)

        assert result.subchecks == (
            SubCheck("TLS-RPT record", "skip", "Lookup failed"),
        )
        assert result.detail == "TLS-RPT lookup failed."

    def test_run__fails_without_a_record(self, lookup):
        result = TlsRptCheck.run("example.com", lookup)

        assert result.subchecks == (
            SubCheck("TLS-RPT record", "fail", "No TLS-RPT record"),
        )
        assert result.detail == "No TLS-RPT record."

    def test_run__passes_a_record_with_rua(self, lookup, dns_resolver):
        dns_resolver.add(
            "_smtp._tls.example.com",
            "TXT",
            '"v=TLSRPTv1; rua=mailto:reports@example.com"',
        )

        result = TlsRptCheck.run("example.com", lookup)

        assert result.subchecks[:2] == (
            SubCheck("TLS-RPT record", "pass", "1 record"),
            SubCheck(
                "Reporting address",
                "pass",
                "mailto:reports@example.com",
            ),
        )
        assert result.subchecks[2].label == "TLS-RPT TTL"
        assert result.detail == "Record with rua."

    def test_run__fails_a_record_without_rua(self, lookup, dns_resolver):
        dns_resolver.add("_smtp._tls.example.com", "TXT", '"v=TLSRPTv1"')

        result = TlsRptCheck.run("example.com", lookup)

        assert result.subchecks[1] == SubCheck("Reporting address", "fail", "No rua")
        assert result.detail == "Record without rua."


class TestSecurityPolicyValidate:
    CHECKED_AT = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)

    def test_validate__accepts_contact_and_a_future_expiry(self):
        body = b"Contact: mailto:security@example.com\nExpires: 2027-01-01T00:00:00Z\n"

        assert SecurityPolicyCheck.validate(body, self.CHECKED_AT) is None

    def test_validate__rejects_a_missing_contact(self):
        body = b"Expires: 2027-01-01T00:00:00Z\n"

        assert SecurityPolicyCheck.validate(body, self.CHECKED_AT) == "no valid Contact"

    def test_validate__rejects_a_web_contact_over_http(self):
        body = b"Contact: http://example.com/security\nExpires: 2027-01-01T00:00:00Z\n"

        assert SecurityPolicyCheck.validate(body, self.CHECKED_AT) == "no valid Contact"

    def test_validate__accepts_a_telephone_contact(self):
        body = b"Contact: tel:+1-201-555-0123\nExpires: 2027-01-01T00:00:00Z\n"

        assert SecurityPolicyCheck.validate(body, self.CHECKED_AT) is None

    def test_validate__rejects_a_missing_expiry(self):
        body = b"Contact: mailto:security@example.com\n"

        assert SecurityPolicyCheck.validate(body, self.CHECKED_AT) == "no Expires"

    def test_validate__rejects_multiple_expiries(self):
        body = (
            b"Contact: mailto:security@example.com\n"
            b"Expires: 2027-01-01T00:00:00Z\n"
            b"Expires: 2028-01-01T00:00:00Z\n"
        )

        assert SecurityPolicyCheck.validate(body, self.CHECKED_AT) == "multiple Expires"

    def test_validate__rejects_a_stale_file(self):
        body = b"Contact: mailto:security@example.com\nExpires: 2025-01-01T00:00:00Z\n"

        assert SecurityPolicyCheck.validate(body, self.CHECKED_AT) == "expired"

    def test_validate__rejects_an_expiry_without_an_offset(self):
        body = b"Contact: mailto:security@example.com\nExpires: 2027-01-01T00:00:00\n"

        assert SecurityPolicyCheck.validate(body, self.CHECKED_AT) == "invalid Expires"

    def test_validate__accepts_a_lowercase_zulu_offset(self):
        body = b"Contact: mailto:security@example.com\nExpires: 2027-01-01T00:00:00z\n"

        assert SecurityPolicyCheck.validate(body, self.CHECKED_AT) is None

    def test_validate__rejects_a_policy_over_http(self):
        body = (
            b"Contact: mailto:security@example.com\n"
            b"Expires: 2027-01-01T00:00:00Z\n"
            b"Policy: http://example.com/policy\n"
        )

        assert SecurityPolicyCheck.validate(body, self.CHECKED_AT) == "invalid Policy"

    def test_validate__rejects_a_binary_file(self):
        assert SecurityPolicyCheck.validate(b"\xff", self.CHECKED_AT) == "not UTF-8"

    def test_validate__ignores_comments_and_unknown_fields(self):
        body = (
            b"# comment\n"
            b"X-Custom: value\n"
            b"Contact: mailto:security@example.com\n"
            b"Expires: 2027-01-01T00:00:00Z\n"
        )

        assert SecurityPolicyCheck.validate(body, self.CHECKED_AT) is None


class TestSecurityPolicyApex:
    SOA = "ns.example.net. hostmaster.example.net. 1 3600 600 86400 60"

    def test_match_provider_domain__returns_the_provider_apex(self):
        assert (
            SecurityPolicyCheck.match_provider_domain("aspmx.l.google.com")
            == "google.com"
        )

    def test_match_provider_domain__prefers_the_shortest_apex(self):
        assert (
            SecurityPolicyCheck.match_provider_domain("smtp.google.com") == "google.com"
        )

    def test_match_provider_domain__returns_the_primary_domain(self):
        assert (
            SecurityPolicyCheck.match_provider_domain("amazonses.com")
            == "aws.amazon.com"
        )
        assert (
            SecurityPolicyCheck.match_provider_domain("googlemail.com") == "google.com"
        )
        assert SecurityPolicyCheck.match_provider_domain("protonmail.ch") == "proton.me"

    def test_match_provider_domain__normalizes_the_host(self):
        assert (
            SecurityPolicyCheck.match_provider_domain("ASPMX.L.GOOGLE.COM.")
            == "google.com"
        )

    def test_match_provider_domain__returns_none_for_an_unknown_host(self):
        assert SecurityPolicyCheck.match_provider_domain("mail.example.net") is None

    def test_resolve_apex__drops_hosts_below_the_domain(self, lookup):
        assert (
            SecurityPolicyCheck.resolve_apex("mail.example.com", "example.com", lookup)
            is None
        )

    def test_resolve_apex__returns_the_provider_apex(self, lookup):
        assert (
            SecurityPolicyCheck.resolve_apex(
                "aspmx.l.google.com", "example.com", lookup
            )
            == "google.com"
        )

    def test_resolve_apex__returns_the_dns_zone(self, lookup, dns_resolver):
        dns_resolver.add("example.net", "SOA", self.SOA)

        assert (
            SecurityPolicyCheck.resolve_apex("spf.example.net", "example.com", lookup)
            == "example.net"
        )


@pytest.fixture
def security_policy_body():
    return b"Contact: mailto:security@example.com\nExpires: 2099-01-01T00:00:00Z\n"


class TestSecurityPolicyFetchProblem:
    def test_fetch_problem__prefers_the_well_known_path(
        self, lookup, dns_resolver, http, security_policy_body
    ):
        dns_resolver.add("example.com", "A", "8.8.8.8")
        requested = []

        def handler(request):
            requested.append(request.url.path)
            return httpx.Response(200, content=security_policy_body)

        http(handler)

        assert SecurityPolicyCheck.fetch_problem("example.com", lookup) is None
        assert requested == ["/.well-known/security.txt"]

    def test_fetch_problem__falls_back_to_the_legacy_path(
        self, lookup, dns_resolver, http, security_policy_body
    ):
        dns_resolver.add("example.com", "A", "8.8.8.8")
        requested = []

        def handler(request):
            requested.append(request.url.path)
            if request.url.path == "/.well-known/security.txt":
                return httpx.Response(404)
            return httpx.Response(200, content=security_policy_body)

        http(handler)

        assert SecurityPolicyCheck.fetch_problem("example.com", lookup) is None
        assert requested == ["/.well-known/security.txt", "/security.txt"]

    def test_fetch_problem__reports_a_missing_file(self, lookup, dns_resolver, http):
        dns_resolver.add("example.com", "A", "8.8.8.8")
        http(lambda request: httpx.Response(404))

        assert SecurityPolicyCheck.fetch_problem("example.com", lookup) == "no file"


class TestSecurityPolicyRun:
    SOA = "ns.example.net. hostmaster.example.net. 1 3600 600 86400 60"

    def serve(self, http, body, statuses=None):
        statuses = statuses or {}

        def handler(request):
            status = statuses.get(request.headers["host"], 200)
            if status != 200:
                return httpx.Response(status)
            return httpx.Response(200, content=body)

        http(handler)

    def add_mail_hosts(self, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 include:spf.example.net -all"')
        dns_resolver.add("spf.example.net", "TXT", '"v=spf1 -all"')
        dns_resolver.add("example.com", "MX", "10 mx.example.net.")
        dns_resolver.add("example.net", "SOA", self.SOA)
        dns_resolver.add("example.net", "A", "8.8.8.8")
        dns_resolver.add("example.com", "A", "8.8.8.8")

    def test_run__passes_every_sending_and_receiving_host(
        self, lookup, dns_resolver, http, security_policy_body
    ):
        self.add_mail_hosts(dns_resolver)
        self.serve(http, security_policy_body)

        result = SecurityPolicyCheck.run("example.com", lookup)

        assert result.subchecks == (
            SubCheck("Domain", "pass", "Valid policy"),
            SubCheck("SPF hosts", "pass", "Valid policy"),
            SubCheck("MX hosts", "pass", "Valid policy"),
        )

    def test_run__checks_the_provider_apex(
        self, lookup, dns_resolver, http, security_policy_body
    ):
        dns_resolver.add("example.com", "TXT", '"v=spf1 include:_spf.google.com -all"')
        dns_resolver.add("_spf.google.com", "TXT", '"v=spf1 -all"')
        dns_resolver.add("example.com", "MX", "10 aspmx.l.google.com.")
        dns_resolver.add("example.com", "A", "8.8.8.8")
        dns_resolver.add("google.com", "A", "8.8.4.4")
        seen = []

        def handler(request):
            seen.append(request.headers["host"])
            return httpx.Response(200, content=security_policy_body)

        http(handler)

        result = SecurityPolicyCheck.run("example.com", lookup)

        assert result.subchecks == (
            SubCheck("Domain", "pass", "Valid policy"),
            SubCheck("SPF hosts", "pass", "Valid policy"),
            SubCheck("MX hosts", "pass", "Valid policy"),
        )
        assert set(seen) == {"example.com", "google.com"}

    def test_run__skips_hosts_below_the_domain(
        self, lookup, dns_resolver, http, security_policy_body
    ):
        dns_resolver.add("example.com", "TXT", '"v=spf1 include:mail.example.com -all"')
        dns_resolver.add("mail.example.com", "TXT", '"v=spf1 -all"')
        dns_resolver.add("example.com", "A", "8.8.8.8")
        http(lambda request: httpx.Response(200, content=security_policy_body))

        result = SecurityPolicyCheck.run("example.com", lookup)

        assert result.subchecks[1] == SubCheck(
            "SPF hosts", "skip", "Covered by the domain"
        )

    def test_run__fails_a_receiving_host_without_a_file(
        self, lookup, dns_resolver, http, security_policy_body
    ):
        self.add_mail_hosts(dns_resolver)
        self.serve(http, security_policy_body, {"example.net": 404})

        result = SecurityPolicyCheck.run("example.com", lookup)

        assert result.subchecks[2] == SubCheck(
            "MX hosts",
            "fail",
            "example.net (no file)",
            severity="weak",
        )

    def test_run__skips_the_mx_hosts_of_a_null_mx(
        self, lookup, dns_resolver, http, security_policy_body
    ):
        dns_resolver.add("example.com", "TXT", '"v=spf1 -all"')
        dns_resolver.add("example.com", "MX", "0 .")
        dns_resolver.add("example.com", "A", "8.8.8.8")
        self.serve(http, security_policy_body)

        result = SecurityPolicyCheck.run("example.com", lookup)

        assert result.subchecks[1] == SubCheck("SPF hosts", "skip", "No SPF host")
        assert result.subchecks[2] == SubCheck("MX hosts", "skip", "No MX host")

    def test_run__skips_the_spf_hosts_of_a_failed_lookup(
        self, lookup, dns_resolver, http, security_policy_body
    ):
        dns_resolver.fail("example.com", "TXT", dns.exception.DNSException())
        dns_resolver.add("example.com", "MX", "10 mx.example.net.")
        dns_resolver.add("example.net", "SOA", self.SOA)
        dns_resolver.add("example.net", "A", "8.8.8.8")
        dns_resolver.add("example.com", "A", "8.8.8.8")
        self.serve(http, security_policy_body)

        result = SecurityPolicyCheck.run("example.com", lookup)

        assert result.subchecks[1] == SubCheck("SPF hosts", "skip", "Lookup failed")

    def test_run__reports_an_invalid_domain_file(
        self, lookup, dns_resolver, http, security_policy_body
    ):
        self.add_mail_hosts(dns_resolver)
        http(
            lambda request: httpx.Response(
                200,
                content=(
                    b"Contact: mailto:security@example.com\n"
                    b"Expires: 2020-01-01T00:00:00Z\n"
                )
                if request.headers["host"] == "example.com"
                else security_policy_body,
            )
        )

        result = SecurityPolicyCheck.run("example.com", lookup)

        assert result.subchecks[0] == SubCheck(
            "Domain",
            "fail",
            "example.com (expired)",
            severity="weak",
        )


SPF_ADDRESS = "8.8.8.8"


def refuse_all_address_providers(dns_resolver, address=SPF_ADDRESS):
    for provider in PUBLIC_ADDRESS_PROVIDERS:
        dns_resolver.add(
            f"{reverse_pointer(address)}.{provider.zone}", "A", "127.255.255.1"
        )


class TestBlocklistAnswer:
    def test_problem__reports_a_refusal(self):
        assert BlocklistAnswer(refused=True).problem == "refused the query"

    def test_problem__reports_a_failure(self):
        assert BlocklistAnswer(failed=True).problem == "did not answer"

    def test_problem__is_empty_without_a_problem(self):
        assert BlocklistAnswer().problem == ""


class TestBlocklistsZone:
    def test_zone__uses_the_keyed_zone(self, settings):
        settings.SPAMHAUS_KEY = "abc"
        provider = BlocklistProvider(
            "Spamhaus DBL", "dbl.spamhaus.org", keyed_zone="{key}.dbl.dq.spamhaus.net"
        )

        assert BlocklistsCheck.zone(provider) == "abc.dbl.dq.spamhaus.net"

    def test_zone__keeps_the_plain_zone_without_a_key(self, settings):
        settings.SPAMHAUS_KEY = ""
        provider = BlocklistProvider(
            "Spamhaus DBL", "dbl.spamhaus.org", keyed_zone="{key}.dbl.dq.spamhaus.net"
        )

        assert BlocklistsCheck.zone(provider) == "dbl.spamhaus.org"

    def test_zone__keeps_the_plain_zone_without_a_keyed_zone(self, settings):
        settings.SPAMHAUS_KEY = "abc"

        assert (
            BlocklistsCheck.zone(BlocklistProvider("SpamCop", "bl.spamcop.net"))
            == "bl.spamcop.net"
        )


class TestBlocklistsResolveCodes:
    def test_resolve_codes__returns_codes(self, lookup, dns_resolver):
        dns_resolver.add("query.example.com", "A", "127.0.0.2")

        assert BlocklistsCheck.resolve_codes("query.example.com", lookup) == (
            BlocklistAnswer(codes=("127.0.0.2",))
        )

    def test_resolve_codes__reports_a_refusal(self, lookup, dns_resolver):
        dns_resolver.add("query.example.com", "A", "127.255.255.1")

        answer = BlocklistsCheck.resolve_codes("query.example.com", lookup)

        assert answer.refused is True
        assert ipaddress.ip_address("127.255.255.1") in REFUSAL_NETWORK

    def test_resolve_codes__reports_a_failed_lookup(self, lookup, dns_resolver):
        dns_resolver.fail("query.example.com", "A", dns.exception.DNSException())

        assert BlocklistsCheck.resolve_codes("query.example.com", lookup) == (
            BlocklistAnswer(failed=True)
        )

    def test_resolve_codes__reports_an_unlisted_query(self, lookup):
        assert BlocklistsCheck.resolve_codes("query.example.com", lookup) == (
            BlocklistAnswer()
        )


class TestBlocklistsDomainListing:
    def test_domain_listing__lists_the_domain(self, lookup, dns_resolver):
        dns_resolver.add("example.com.dbl.spamhaus.org", "A", "127.0.0.2")

        assert BlocklistsCheck.domain_listing("example.com", lookup) == (
            ["Spamhaus DBL (127.0.0.2)"],
            [],
        )

    def test_domain_listing__reports_a_refusal(self, lookup, dns_resolver):
        dns_resolver.add("example.com.dbl.spamhaus.org", "A", "127.255.255.1")

        assert BlocklistsCheck.domain_listing("example.com", lookup) == (
            [],
            ["Spamhaus DBL refused the query"],
        )

    def test_domain_listing__reports_a_failure(self, lookup, dns_resolver):
        dns_resolver.fail(
            "example.com.dbl.spamhaus.org", "A", dns.exception.DNSException()
        )

        assert BlocklistsCheck.domain_listing("example.com", lookup) == (
            [],
            ["Spamhaus DBL did not answer"],
        )


class TestBlocklistsAddressListing:
    def test_address_listing__lists_the_address(self, lookup, dns_resolver):
        dns_resolver.add("8.8.8.8.zen.spamhaus.org", "A", "127.0.0.5")

        listed, problems = BlocklistsCheck.address_listing(SPF_ADDRESS, lookup)

        assert "Spamhaus ZEN (8.8.8.8)" in listed
        assert problems == []

    def test_address_listing__reports_a_refusal(self, lookup, dns_resolver):
        dns_resolver.add("8.8.8.8.zen.spamhaus.org", "A", "127.255.255.1")

        listed, problems = BlocklistsCheck.address_listing(SPF_ADDRESS, lookup)

        assert listed == []
        assert "Spamhaus ZEN refused the query" in problems

    def test_address_listing__reports_a_failure(self, lookup, dns_resolver):
        dns_resolver.fail("8.8.8.8.zen.spamhaus.org", "A", dns.exception.DNSException())
        dns_resolver.fail("8.8.8.8.bl.spamcop.net", "A", dns.exception.DNSException())

        listed, problems = BlocklistsCheck.address_listing(SPF_ADDRESS, lookup)

        assert listed == []
        assert "Spamhaus ZEN did not answer" in problems
        assert "SpamCop did not answer" in problems


class TestBlocklistsRun:
    def test_run__lists_the_domain(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 ip4:8.8.8.8 -all"')
        dns_resolver.add("example.com.dbl.spamhaus.org", "A", "127.0.0.2")

        result = BlocklistsCheck.run("example.com", lookup)

        assert result.subchecks[0] == SubCheck(
            "Domain blocklists",
            "fail",
            "Listed on Spamhaus DBL (127.0.0.2)",
        )
        assert result.subchecks[1].status == "pass"
        assert "Domain listed on spamhaus dbl (127.0.0.2)" in result.detail
        assert result.status == "fail"

    def test_run__skips_a_domain_without_a_blocklist(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 ip4:8.8.8.8 -all"')
        dns_resolver.fail(
            "example.com.dbl.spamhaus.org", "A", dns.exception.DNSException()
        )

        result = BlocklistsCheck.run("example.com", lookup)

        assert result.subchecks[0] == SubCheck(
            "Domain blocklists", "skip", "Spamhaus DBL did not answer"
        )
        assert "Domain blocklist lookup unavailable" in result.detail
        assert result.status == "pass"

    def test_run__skips_when_every_address_query_is_refused(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 ip4:8.8.8.8 -all"')
        refuse_all_address_providers(dns_resolver)

        result = BlocklistsCheck.run("example.com", lookup)

        assert result.subchecks[1].status == "skip"
        assert "SPF address blocklist lookup unavailable" in result.detail
        assert "unavailable:" in result.detail

    def test_run__passes_with_a_single_refused_provider(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 ip4:8.8.8.8 -all"')
        dns_resolver.add("8.8.8.8.zen.spamhaus.org", "A", "127.255.255.1")

        result = BlocklistsCheck.run("example.com", lookup)

        assert result.subchecks[1] == SubCheck(
            "SPF address blocklists",
            "pass",
            "1 address not listed (Spamhaus ZEN refused the query)",
        )

    def test_run__lists_an_address(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 ip4:8.8.8.8 -all"')
        dns_resolver.add("8.8.8.8.zen.spamhaus.org", "A", "127.0.0.2")

        result = BlocklistsCheck.run("example.com", lookup)

        assert result.subchecks[1] == SubCheck(
            "SPF address blocklists",
            "fail",
            "Listed on Spamhaus ZEN (8.8.8.8)",
        )
        assert "SPF address listed on spamhaus zen (8.8.8.8)" in result.detail

    def test_run__charges_two_points_per_listing(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 ip4:8.8.8.8 ip4:8.8.4.4 -all"')
        dns_resolver.add("example.com.dbl.spamhaus.org", "A", "127.0.0.2")
        dns_resolver.add("8.8.8.8.zen.spamhaus.org", "A", "127.0.0.2")
        dns_resolver.add("4.4.8.8.zen.spamhaus.org", "A", "127.0.0.2")

        result = BlocklistsCheck.run("example.com", lookup)

        assert DomainCheck.penalty_for([DomainCheck.serialize_result(result)]) == 6

    def test_run__counts_a_range_once_per_list(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 ip4:8.8.8.0/24 -all"')
        dns_resolver.add("1.8.8.8.zen.spamhaus.org", "A", "127.0.0.2")

        result = BlocklistsCheck.run("example.com", lookup)

        assert DomainCheck.penalty_for([DomainCheck.serialize_result(result)]) == 2

    def test_run__skips_without_an_spf_address(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 -all"')

        result = BlocklistsCheck.run("example.com", lookup)

        assert result.subchecks[1] == SubCheck(
            "SPF address blocklists", "skip", "No SPF address"
        )
        assert "SPF address not checked" in result.detail

    def test_run__reports_sampled_ranges(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 ip4:8.8.8.0/24 -all"')

        result = BlocklistsCheck.run("example.com", lookup)

        assert "sampled 1 network ranges" in result.detail

    def test_run__combines_the_unavailable_providers(self, lookup, dns_resolver):
        dns_resolver.add("example.com", "TXT", '"v=spf1 ip4:8.8.8.8 -all"')
        dns_resolver.fail(
            "example.com.dbl.spamhaus.org", "A", dns.exception.DNSException()
        )
        dns_resolver.add("8.8.8.8.zen.spamhaus.org", "A", "127.255.255.1")

        result = BlocklistsCheck.run("example.com", lookup)

        assert (
            "unavailable: Spamhaus DBL did not answer, Spamhaus ZEN refused the query"
            in result.detail
        )
