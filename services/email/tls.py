"""Load TLS certificates and create server contexts for the mail servers."""

import datetime as dt
import logging
import ssl
import time
from collections.abc import Iterator
from pathlib import Path

from cryptography import x509

logger = logging.getLogger(__name__)


class MissingTlsCertificateError(ValueError):
    """Implicit TLS ports are configured but no certificate paths are set."""

    def __init__(self):
        super().__init__("Implicit TLS ports require a TLS certificate")


class CertificateLoadTimeoutError(TimeoutError):
    """The TLS certificate and key files did not load within the timeout."""

    def __init__(self, certificate_path, key_path, timeout):
        super().__init__(
            f"TLS certificate ({certificate_path}) and key ({key_path}) "
            f"did not load within {timeout}."
        )


class MismatchedTlsPathCountsError(ValueError):
    """The certificate and key path lists have different lengths."""

    def __init__(self):
        super().__init__("Got different numbers of certificate and key paths")


def create_tls_context(
    certificate_path: str | list[str], key_path: str | list[str]
) -> ssl.SSLContext | None:
    """
    Return a TLS server context, or None when no certificate is configured.

    Accept one path pair, or one pair per MX hostname, served by SNI.
    Raises when configured paths cannot be loaded.
    """
    if not certificate_path or not key_path:
        return None
    certificate_paths = (
        [certificate_path] if isinstance(certificate_path, str) else certificate_path
    )
    key_paths = [key_path] if isinstance(key_path, str) else key_path
    if len(certificate_paths) != len(key_paths):
        raise MismatchedTlsPathCountsError
    contexts = {}
    for certificate_file, key_file in zip(certificate_paths, key_paths, strict=True):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate_file, key_file)
        for hostname in get_certificate_hostnames(certificate_file):
            contexts[hostname] = context
    primary = next(iter(contexts.values()))
    if len(contexts) > 1:

        def serve_certificate_by_sni(ssl_socket, server_name, tls_context):
            if server_name:
                context = contexts.get(server_name.lower())
                if context is not None:
                    ssl_socket.context = context

        primary.sni_callback = serve_certificate_by_sni
    return primary


def get_certificate_hostnames(certificate_path: str) -> Iterator[str]:
    """Yield the DNS names a certificate is valid for."""
    certificate = x509.load_pem_x509_certificate(Path(certificate_path).read_bytes())
    try:
        subject_alternative_name = certificate.extensions.get_extension_for_class(
            x509.SubjectAlternativeName
        ).value
        yield from subject_alternative_name.get_values_for_type(x509.DNSName)
    except x509.ExtensionNotFound:
        yield certificate.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)[
            0
        ].value


def wait_for_certificate_and_key(
    certificate_path: str | list[str],
    key_path: str | list[str],
    timeout: dt.timedelta = dt.timedelta(minutes=5),
) -> None:
    """
    Block until the certificate and key files load successfully.

    Accept one path pair, or one pair per MX hostname.
    Raise TimeoutError if the files do not load within timeout.
    Return immediately when no TLS paths are configured.
    """
    if certificate_path and key_path:
        deadline = time.monotonic() + timeout.total_seconds()
        warning_logged = False
        while True:
            try:
                create_tls_context(certificate_path, key_path)
            except OSError:
                if time.monotonic() > deadline:
                    raise CertificateLoadTimeoutError(
                        certificate_path, key_path, timeout
                    )
                if not warning_logged:
                    logger.warning(
                        "Waiting for TLS certificate (%s) and key (%s)…",
                        certificate_path,
                        key_path,
                    )
                    warning_logged = True
                else:
                    logger.debug(
                        "Waiting for TLS certificate (%s) and key (%s)…",
                        certificate_path,
                        key_path,
                    )
                time.sleep(5)
            else:
                logger.info("TLS certificate and key are available.")
                return


def parse_peer_certificates(
    ssl_object: ssl.SSLObject,
) -> Iterator[x509.Certificate]:
    """Yield the X.509 certificates the remote server presented."""
    chain = ssl_object.get_unverified_chain() or ssl_object.get_verified_chain() or ()
    for der_bytes in chain:
        yield x509.load_der_x509_certificate(der_bytes)
