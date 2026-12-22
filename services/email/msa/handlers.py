"""Store and submit outgoing mail."""

import base64
import datetime as dt
import logging
from email import message_from_bytes
from email.parser import BytesHeaderParser
from email.utils import parsedate_to_datetime

from aiosmtpd.smtp import TLSSetupException
from asgiref.sync import sync_to_async
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.utils import timezone

from abstract.email_message import decode_header_value
from abstract.signals import request_scoped
from accounts.models import Organization
from domains.dkim import sign_message
from domains.models import Domain, canonicalize_domain_name
from services.email.message.models import Transmission
from services.email.proxy_protocol import ProxyProtocolMixin, get_client_ip

from .models import MsaCredential, OutgoingMessage, SuppressionEntry
from .tasks import check_outgoing_spam, deliver_message

logger = logging.getLogger(__name__)


class SendAfterFormatError(ValueError):
    MESSAGES_BY_REASON = {
        "repeated": "X-Send-After must appear once",
        "invalid_timestamp": "X-Send-After is not a valid timestamp",
        "naive_timestamp": "X-Send-After has no timezone",
        "overflow": "X-Send-After is out of range",
        "far_ahead": "X-Send-After is more than 7 days ahead",
    }

    def __init__(self, reason: str) -> None:
        self.message = self.MESSAGES_BY_REASON[reason]
        super().__init__(self.message)


class SendAfterHeader:
    HEADER = "X-Send-After"
    MAX_DELAY = dt.timedelta(days=7)

    @classmethod
    def parse(cls, raw_bytes: bytes) -> dt.datetime | None:
        """
        Return the delivery time requested in the X-Send-After field.

        Accepts an RFC 5322 date or an ISO 8601 timestamp that carries a
        UTC offset. An offset of -0000 means UTC. A time in the past is
        valid.

        Raises `SendAfterFormatError` when the field appears more than
        once, has no offset, cannot be read, is out of range, or lands
        more than seven days ahead.
        """
        if values := BytesHeaderParser().parsebytes(raw_bytes).get_all(cls.HEADER):
            if len(values) > 1:
                raise SendAfterFormatError("repeated")
            value = decode_header_value(values[0])
            try:
                scheduled_at = parsedate_to_datetime(value)
            except ValueError:
                try:
                    scheduled_at = dt.datetime.fromisoformat(value)
                except ValueError as error:
                    raise SendAfterFormatError("invalid_timestamp") from error
            if timezone.is_naive(scheduled_at):
                if not value.rstrip().endswith("-0000"):
                    raise SendAfterFormatError("naive_timestamp")
                scheduled_at = scheduled_at.replace(tzinfo=dt.UTC)
            try:
                scheduled_at = scheduled_at.astimezone(dt.UTC)
            except OverflowError as error:
                raise SendAfterFormatError("overflow") from error
            if scheduled_at > timezone.now() + cls.MAX_DELAY:
                raise SendAfterFormatError("far_ahead")
        else:
            scheduled_at = None
        return scheduled_at


def remove_header_fields(raw_bytes: bytes, name: str) -> bytes:
    """
    Return a raw message without the named metadata entry.

    Every match goes, together with its folded continuation lines. The
    body stays byte for byte. When the name does not occur, the input
    comes back unchanged.
    """
    field = name.lower().encode("ascii")
    kept = []
    removed = False
    in_headers = True
    deleting = False
    for line in raw_bytes.splitlines(keepends=True):
        if in_headers and not line.strip(b"\r\n"):
            in_headers = False
            deleting = False
        if not in_headers:
            kept.append(line)
        elif deleting and line[:1] in b" \t":
            pass
        else:
            deleting = line.partition(b":")[0].lower().rstrip(b" \t") == field
            if deleting:
                removed = True
            else:
                kept.append(line)
    return b"".join(kept) if removed else raw_bytes


class FeedbackID:
    HEADER = "Feedback-ID"

    @classmethod
    def add(cls, raw_bytes: bytes, org: Organization, domain: Domain) -> bytes:
        """
        Prepend the relay Feedback-ID header, replacing customer-supplied ones.

        The identifiers are the sending domain, the organization, and the mail
        type, followed by the SenderId that stays the same for every message.
        Providers aggregate FBL data per identifier, so a value that changes
        with each message would never be reported.
        """
        header = f"{cls.HEADER}: {domain.sender_domain}:{org.pk}:tx:relay\015\012"
        return header.encode("ascii") + remove_header_fields(raw_bytes, cls.HEADER)


class SMTPHandler(ProxyProtocolMixin):
    """Receive authenticated outgoing mail submissions from SMTP clients."""

    async def handle_exception(self, error):
        session = getattr(self, "session", None)
        peer = getattr(session, "peer", None)
        if isinstance(error, TLSSetupException):
            logger.debug("%r TLS error during SMTP session", peer, exc_info=error)
            return f"500 Error: ({error.__class__.__name__}) {error}"
        logger.exception("%r SMTP session exception", peer)
        return f"500 Error: ({error.__class__.__name__}) {str(error)}"

    async def handle_DATA(self, server, session, envelope):
        """Store a submitted outgoing message."""
        credential = getattr(session, "credential", None)
        if credential is None:
            return "530 Authentication required"

        mail_from = envelope.mail_from or ""
        recipient = envelope.rcpt_tos[0] if envelope.rcpt_tos else ""
        raw_data = envelope.content
        raw_bytes = raw_data.encode("utf-8") if isinstance(raw_data, str) else raw_data
        client_ip = get_client_ip(session)
        result = await process_message(
            mail_from,
            recipient,
            raw_bytes,
            credential,
            getattr(session, "ssl", False),
            client_ip,
            timezone.now(),
        )
        logger.info("Message from %r to %r: %r", mail_from, recipient, result)
        return result

    async def handle_AUTH(self, server, session, envelope, arg):
        """Handle SMTP AUTH. Verify the username and API key."""
        try:
            match arg[0].upper():
                case "PLAIN":
                    decoded = base64.b64decode(arg[1]).decode("utf-8")
                    fields = decoded.split("\0")
                    if len(fields) < 3:
                        return "535 Authentication failed"
                    username, credential_key = fields[1], fields[2]
                case _:
                    return "504 Unrecognized authentication type"

            credential = await authenticate(username, credential_key)
            if credential is None:
                return "535 Authentication failed"
            session.credential = credential
        except IndexError:
            return "535 Authentication failed"
        except ValueError, DatabaseError:
            logger.exception("AUTH error")
            return "535 Authentication failed"
        else:
            logger.info(
                "Authenticated org '%s' with credential '%s…'",
                credential.org,
                credential.name or credential.key_prefix,
            )
            return "235 Authentication successful"


class ImplicitTLSHandler(SMTPHandler):
    """
    Handler for implicit TLS (port 465) connections.

    aiosmtpd doesn't detect pre-wrapped TLS sockets, so `session.ssl`
    is never set for implicit TLS. Mark the session as encrypted before
    delegating to the standard handler so AUTH and TLS reporting work.
    """

    async def handle_DATA(self, server, session, envelope):
        session.ssl = True
        return await super().handle_DATA(server, session, envelope)


class BalancerHandler(ImplicitTLSHandler):
    """
    Handler for the plaintext balancer port behind the Caddy L4 proxy.

    Caddy terminates the client's TLS and forwards the session as plain
    SMTP with a PROXY protocol header. Marking the session as encrypted
    before delegating reflects Caddy's terminated TLS in TLS reporting.
    AUTH relies on this port being configured with auth_require_tls
    disabled, since the client-facing leg is TLS at the proxy.
    """


@sync_to_async
@request_scoped
def authenticate(username: str, key: str):
    """
    Authenticate an org by its slug and SMTP credential key.

    Return the credential, or `None` if authentication fails.
    """
    credentials = MsaCredential.objects.select_related("org").filter(
        key_prefix=key[:4],
        org__slug=username,
        hold=False,
    )
    for credential in credentials:
        if credential.verify_key(key):
            return credential
    return None


def store_outgoing_message(
    *,
    org,
    rcpt_to,
    mail_from,
    domain,
    credential,
    status,
    ssl,
    client_ip,
    raw_bytes,
    started_at,
    is_system_mail=False,
    message_pk=None,
    scheduled_at=None,
):
    """
    Store an outgoing message with its submission record.

    Enqueues spam processing for customer submissions, and delivery directly
    for the system mail relay authored itself.
    """
    parsed_message = message_from_bytes(raw_bytes)
    message_id = parsed_message.get("Message-ID", "")
    subject = decode_header_value(parsed_message.get("Subject", ""))
    # The message carries the marker, the credential can go away later.
    is_sandbox = (
        credential is not None and credential.type == MsaCredential.Type.SANDBOX
    )
    with Transmission.record_submission(ssl, started_at, client_ip) as transmission:
        transmission.message = message = OutgoingMessage.objects.create(
            id=message_pk,
            org=org,
            rcpt_to=rcpt_to,
            mail_from=mail_from,
            subject=subject,
            message_id=message_id,
            domain=domain,
            credential=credential,
            is_sandbox=is_sandbox,
            scheduled_at=scheduled_at,
            status=status,
            headers=OutgoingMessage.headers_from_raw(raw_bytes),
            raw_body=SimpleUploadedFile(
                "message.eml", raw_bytes, content_type="message/rfc822"
            ),
        )
    if status == OutgoingMessage.Status.PENDING:
        if is_system_mail:
            transaction.on_commit(
                lambda: deliver_message.enqueue(message_id=str(message.id))
            )
        else:
            transaction.on_commit(
                lambda: check_outgoing_spam.enqueue(
                    message_pk=str(message.id),
                    client_ip=client_ip,
                )
            )
    return message


def submit_relay_message(
    *,
    org,
    domain,
    email,
    mail_from,
    rcpt_to,
    started_at,
    message_pk=None,
    ssl=None,
    client_ip=None,
):
    """
    Stamp, sign and queue one message relay generated for an organization.

    The message leaves relay from the organization's own domain, which is
    what puts it in their dashboard and on their bill. A caller that passes
    message_pk renders the body against the ID the message will carry, so a
    message can link to its own transmission trace.
    """
    raw_bytes = FeedbackID.add(email.message().as_bytes(), org, domain)
    raw_bytes = sign_message(raw_bytes, domain)
    return store_outgoing_message(
        org=org,
        rcpt_to=rcpt_to,
        mail_from=mail_from,
        domain=domain,
        credential=None,
        status=OutgoingMessage.Status.PENDING,
        ssl=ssl,
        client_ip=client_ip,
        raw_bytes=raw_bytes,
        started_at=started_at,
        is_system_mail=True,
        message_pk=message_pk,
    )


@sync_to_async
@request_scoped
def process_message(
    mail_from, recipient, raw_bytes, credential, ssl, client_ip, started_at
):
    """
    Store a submitted outgoing message and enqueue its delivery.

    A suppressed recipient is stored without delivery, even if the
    organization is suspended. Otherwise a suspended organization is refused
    before relay stores anything.
    A submission with a sandbox credential is stamped and signed like any
    other, and its delivery walk stops before the SMTP session.
    """
    if "@" not in mail_from:
        return "550 Sender domain not registered"

    try:
        from_domain = canonicalize_domain_name(mail_from.rsplit("@", 1)[1])
        domain = Domain.objects.get(name=from_domain, org=credential.org)
        resolved_domain = Domain.objects.root_for(
            from_domain,
            include_managed=True,
        )
    except Domain.DoesNotExist, ValidationError:
        return "550 Sender domain not registered"

    if (
        resolved_domain.pk != domain.pk
        or resolved_domain.org_id != domain.org_id
        or resolved_domain.name != domain.name
    ):
        return "550 Sender domain not registered"

    try:
        scheduled_at = SendAfterHeader.parse(raw_bytes)
    except SendAfterFormatError as error:
        return f"550 {error.message}"
    if scheduled_at:
        raw_bytes = remove_header_fields(raw_bytes, SendAfterHeader.HEADER)

    if SuppressionEntry.objects.is_suppressed(credential.org, recipient):
        # Suppressed mail never leaves relay, so relay mints no Feedback-ID
        # and the stored copy carries none.
        raw_bytes = remove_header_fields(raw_bytes, FeedbackID.HEADER)
        message = store_outgoing_message(
            org=credential.org,
            rcpt_to=recipient,
            mail_from=mail_from,
            domain=domain,
            credential=credential,
            status=OutgoingMessage.Status.SUPPRESSED,
            ssl=ssl,
            client_ip=client_ip,
            raw_bytes=raw_bytes,
            started_at=started_at,
        )
        logger.info("Suppressed message %r", message)
        return "250 OK"

    if (
        not credential.org.billing_is_active
        and not credential.org.members.filter(email__iexact=recipient).exists()
    ):
        return "550 Recipient not allowed without active billing"

    if credential.org.suspended_at:
        return "550 Account suspended due to sender reputation"

    raw_bytes = FeedbackID.add(raw_bytes, credential.org, domain)
    raw_bytes = sign_message(raw_bytes, domain)
    store_outgoing_message(
        org=credential.org,
        rcpt_to=recipient,
        mail_from=mail_from,
        domain=domain,
        credential=credential,
        status=OutgoingMessage.Status.PENDING,
        ssl=ssl,
        client_ip=client_ip,
        raw_bytes=raw_bytes,
        started_at=started_at,
        scheduled_at=scheduled_at,
    )
    return "250 OK"
