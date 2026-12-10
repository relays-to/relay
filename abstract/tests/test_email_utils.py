import base64
import gzip
import io
import logging
import zipfile
from email import message_from_string
from email.message import EmailMessage, Message
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from abstract.email_utils import (
    ReportAttachment,
    decode_payload,
    extract_part_text,
    format_organization_sender,
)


def make_email_with_attachment(filename, data, content_type="application/gzip"):
    msg = EmailMessage()
    msg["Subject"] = "Test"
    msg["From"] = "test@example.com"
    msg["To"] = "dmarc@example.com"
    msg.set_content("Report body")
    msg.add_attachment(
        data,
        maintype=content_type.split("/")[0],
        subtype=content_type.split("/")[1],
        filename=filename,
    )
    return msg.as_bytes()


class TestReportAttachment:
    def test_iterate_from__yields_plain_attachment(self):
        raw = make_email_with_attachment("report.xml", b"<feedback/>", "text/xml")
        results = list(ReportAttachment.iterate_from(raw))
        assert len(results) == 1
        assert results[0] == b"<feedback/>"

    def test_iterate_from__yields_gzip_attachment(self):
        compressed = gzip.compress(b"<feedback/>")
        raw = make_email_with_attachment("report.xml.gz", compressed)
        results = list(ReportAttachment.iterate_from(raw))
        assert len(results) == 1
        assert results[0] == b"<feedback/>"

    def test_iterate_from__yields_inline_gzip_attachment(self):
        message = MIMEMultipart()
        message.attach(MIMEText("Report body"))
        attachment = MIMEApplication(gzip.compress(b"<feedback/>"), _subtype="gzip")
        attachment.add_header("Content-Disposition", "inline", filename="report.xml.gz")
        message.attach(attachment)
        results = list(ReportAttachment.iterate_from(message.as_bytes()))
        assert results == [b"<feedback/>"]

    def test_iterate_from__yields_zip_attachment(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("report.xml", b"<feedback/>")
        raw = make_email_with_attachment(
            "report.zip", buf.getvalue(), "application/zip"
        )
        results = list(ReportAttachment.iterate_from(raw))
        assert len(results) == 1
        assert results[0] == b"<feedback/>"

    def test_iterate_from__empty_for_no_attachment(self):
        message = EmailMessage()
        message["Subject"] = "Test"
        message.set_content("No attachment")
        results = list(ReportAttachment.iterate_from(message.as_bytes()))
        assert results == []

    def test_iterate_from__yields_multiple_attachments(self):
        message = EmailMessage()
        message["Subject"] = "Test"
        message.set_content("body")
        message.add_attachment(
            b"data1", maintype="text", subtype="plain", filename="a.txt"
        )
        message.add_attachment(
            b"data2", maintype="text", subtype="plain", filename="b.txt"
        )
        results = list(ReportAttachment.iterate_from(message.as_bytes()))
        assert len(results) == 2

    def test_iterate_from__skips_multipart_attachment_parts(self):
        """An attachment-disposed multipart container yields no payload."""
        outer = MIMEMultipart()
        nested = MIMEMultipart()
        nested.add_header("Content-Disposition", "attachment", filename="nested.eml")
        outer.attach(nested)
        attachment = MIMEApplication(b"payload", _subtype="json")
        attachment.add_header("Content-Disposition", "attachment", filename="a.json")
        outer.attach(attachment)
        assert list(ReportAttachment.iterate_from(outer.as_bytes())) == [b"payload"]

    def test_iterate_from__derives_gzip_from_the_content_type(self):
        """Some reporters omit the suffix and label the part by content type only."""
        compressed = gzip.compress(b"<feedback/>")
        raw = make_email_with_attachment("report", compressed, "application/gzip")
        assert list(ReportAttachment.iterate_from(raw)) == [b"<feedback/>"]

    def test_iterate_from__logs_corrupt_gzip_attachment(self, caplog):
        raw = make_email_with_attachment("report.xml.gz", b"not gzip")
        with caplog.at_level(logging.WARNING):
            assert list(ReportAttachment.iterate_from(raw)) == []
        assert "report.xml.gz" in caplog.text
        assert "failed to decompress" in caplog.text

    def test_iterate_from__logs_zip_without_a_file_entry(self, caplog):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("empty/", b"")
        raw = make_email_with_attachment(
            "report.zip", buf.getvalue(), "application/zip"
        )
        with caplog.at_level(logging.WARNING):
            assert list(ReportAttachment.iterate_from(raw)) == []
        assert "report.zip" in caplog.text
        assert "no file entry" in caplog.text

    def test_iterate_from__logs_attachment_over_the_size_limit(self, caplog):
        oversized = gzip.compress(b"a" * (ReportAttachment.MAX_BYTES + 1))
        raw = make_email_with_attachment("report.xml.gz", oversized)
        with caplog.at_level(logging.WARNING):
            assert list(ReportAttachment.iterate_from(raw)) == []
        assert "larger than the size limit" in caplog.text


def make_multipart_with_sub_part(sub_part):
    """Wrap a raw sub-part (headers + body) in a multipart/mixed envelope."""
    return (
        "Content-Type: multipart/mixed; boundary=OUTER\r\n\r\n"
        "--OUTER\r\n"
        f"{sub_part}\r\n"
        "--OUTER--\r\n"
    )


class TestExtractPartText:
    def test_extract_part_text__decodes_plain_sub_part(self):
        raw = make_multipart_with_sub_part(
            "Content-Type: text/plain\r\n\r\nhello world"
        )
        assert extract_part_text(message_from_string(raw)) == "hello world"

    def test_extract_part_text__decodes_base64_sub_part(self):
        encoded = base64.b64encode(b"encoded body").decode()
        raw = make_multipart_with_sub_part(
            "Content-Type: text/plain\r\n"
            "Content-Transfer-Encoding: base64\r\n\r\n"
            f"{encoded}"
        )
        assert extract_part_text(message_from_string(raw)) == "encoded body"

    def test_extract_part_text__skips_nested_multipart_sub_part(self):
        raw = make_multipart_with_sub_part(
            "Content-Type: multipart/alternative; boundary=INNER\r\n\r\n"
            "--INNER\r\n"
            "Content-Type: text/plain\r\n\r\n"
            "inner text\r\n"
            "--INNER--"
        )
        assert extract_part_text(message_from_string(raw)) == ""

    def test_extract_part_text__decodes_non_multipart_base64(self):
        encoded = base64.b64encode(b"direct body").decode()
        raw = (
            "Content-Type: text/plain\r\n"
            "Content-Transfer-Encoding: base64\r\n\r\n"
            f"{encoded}"
        )
        assert extract_part_text(message_from_string(raw)) == "direct body"

    def test_extract_part_text__returns_empty_string_without_payload(self):
        assert extract_part_text(Message()) == ""

    def test_extract_part_text__decodes_base64_body_without_cte(self):
        """A sub-part may carry base64 text even when its CTE does not honor it."""
        encoded = base64.b64encode(b"undetected base64").decode()
        raw = make_multipart_with_sub_part(f"Content-Type: text/plain\r\n\r\n{encoded}")
        assert extract_part_text(message_from_string(raw)) == "undetected base64"

    def test_extract_part_text__keeps_payload_when_base64_round_trip_fails(self):
        """A 7-bit body that decodes but does not round-trip is used as-is."""
        raw = make_multipart_with_sub_part("Content-Type: text/plain\r\n\r\naGVs bG8=")
        assert extract_part_text(message_from_string(raw)) == "aGVs bG8="


class TestDecodePayload:
    def test_decode_payload__uses_declared_charset(self):
        assert decode_payload("héllo".encode("latin-1"), "latin-1") == "héllo"

    def test_decode_payload__defaults_to_utf8_without_a_charset(self):
        assert decode_payload("héllo".encode(), None) == "héllo"

    def test_decode_payload__unknown_charset_falls_back_to_utf8(self):
        """The sender picks the charset label, so it can name one Python lacks."""
        assert decode_payload("héllo".encode(), "x-bogus") == "héllo"


class TestFormatOrganizationSender:
    def test_format_organization_sender__adds_a_plus_address(self, settings):
        settings.DEFAULT_FROM_EMAIL = "relay <noreply@relays.to>"

        assert format_organization_sender("acme") == "relay <noreply+acme@relays.to>"

    def test_format_organization_sender__keeps_a_missing_display_name(self, settings):
        settings.DEFAULT_FROM_EMAIL = "noreply@relays.to"

        assert format_organization_sender("acme") == "noreply+acme@relays.to"
