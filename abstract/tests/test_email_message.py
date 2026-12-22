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

from abstract.email_message import (
    ReportAttachment,
    decode_payload,
    extract_part_text,
    format_platform_sender,
)


def create_email_with_attachment(filename, data, content_type="application/gzip"):
    message = EmailMessage()
    message["Subject"] = "Test"
    message["From"] = "test@example.com"
    message["To"] = "dmarc@example.com"
    message.set_content("Report body")
    message.add_attachment(
        data,
        maintype=content_type.split("/")[0],
        subtype=content_type.split("/")[1],
        filename=filename,
    )
    return message.as_bytes()


class TestReportAttachment:
    def test_iterate_from__yields_plain_attachment(self):
        raw = create_email_with_attachment("report.xml", b"<feedback/>", "text/xml")
        payloads = list(ReportAttachment.iterate_from(raw))
        assert payloads == [b"<feedback/>"]

    def test_iterate_from__yields_gzip_attachment(self):
        compressed = gzip.compress(b"<feedback/>")
        raw = create_email_with_attachment("report.xml.gz", compressed)
        payloads = list(ReportAttachment.iterate_from(raw))
        assert payloads == [b"<feedback/>"]

    def test_iterate_from__yields_inline_gzip_attachment(self):
        message = MIMEMultipart()
        message.attach(MIMEText("Report body"))
        attachment = MIMEApplication(gzip.compress(b"<feedback/>"), _subtype="gzip")
        attachment.add_header("Content-Disposition", "inline", filename="report.xml.gz")
        message.attach(attachment)
        payloads = list(ReportAttachment.iterate_from(message.as_bytes()))
        assert payloads == [b"<feedback/>"]

    def test_iterate_from__yields_zip_attachment(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("report.xml", b"<feedback/>")
        raw = create_email_with_attachment(
            "report.zip", buffer.getvalue(), "application/zip"
        )
        payloads = list(ReportAttachment.iterate_from(raw))
        assert payloads == [b"<feedback/>"]

    def test_iterate_from__yields_nothing_without_attachment(self):
        message = EmailMessage()
        message["Subject"] = "Test"
        message.set_content("No attachment")
        payloads = list(ReportAttachment.iterate_from(message.as_bytes()))
        assert payloads == []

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
        payloads = list(ReportAttachment.iterate_from(message.as_bytes()))
        assert len(payloads) == 2

    def test_iterate_from__skips_multipart_attachment_parts(self):
        """Skip an attachment-disposed multipart container."""
        outer = MIMEMultipart()
        nested = MIMEMultipart()
        nested.add_header("Content-Disposition", "attachment", filename="nested.eml")
        outer.attach(nested)
        attachment = MIMEApplication(b"payload", _subtype="json")
        attachment.add_header("Content-Disposition", "attachment", filename="a.json")
        outer.attach(attachment)
        assert list(ReportAttachment.iterate_from(outer.as_bytes())) == [b"payload"]

    def test_iterate_from__derives_gzip_from_the_content_type(self):
        """Derive gzip when a reporter omits the suffix and labels by content type."""
        compressed = gzip.compress(b"<feedback/>")
        raw = create_email_with_attachment("report", compressed, "application/gzip")
        assert list(ReportAttachment.iterate_from(raw)) == [b"<feedback/>"]

    def test_iterate_from__logs_corrupt_gzip_attachment(self, caplog):
        raw = create_email_with_attachment("report.xml.gz", b"not gzip")
        with caplog.at_level(logging.WARNING):
            assert list(ReportAttachment.iterate_from(raw)) == []
        assert "report.xml.gz" in caplog.text
        assert "failed to decompress" in caplog.text

    def test_iterate_from__logs_zip_without_a_file_entry(self, caplog):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("empty/", b"")
        raw = create_email_with_attachment(
            "report.zip", buffer.getvalue(), "application/zip"
        )
        with caplog.at_level(logging.WARNING):
            assert list(ReportAttachment.iterate_from(raw)) == []
        assert "report.zip" in caplog.text
        assert "no file entry" in caplog.text

    def test_iterate_from__logs_attachment_over_the_size_limit(self, caplog):
        oversized = gzip.compress(b"a" * (ReportAttachment.MAX_BYTES + 1))
        raw = create_email_with_attachment("report.xml.gz", oversized)
        with caplog.at_level(logging.WARNING):
            assert list(ReportAttachment.iterate_from(raw)) == []
        assert "larger than the size limit" in caplog.text


def create_multipart_with_sub_part(sub_part):
    """Wrap a raw sub-part (headers + body) in a multipart/mixed envelope."""
    return (
        "Content-Type: multipart/mixed; boundary=OUTER\r\n\r\n"
        "--OUTER\r\n"
        f"{sub_part}\r\n"
        "--OUTER--\r\n"
    )


class TestExtractPartText:
    def test_extract_part_text__decodes_plain_sub_part(self):
        raw = create_multipart_with_sub_part(
            "Content-Type: text/plain\r\n\r\nhello world"
        )
        assert extract_part_text(message_from_string(raw)) == "hello world"

    def test_extract_part_text__decodes_base64_sub_part(self):
        encoded = base64.b64encode(b"encoded body").decode()
        raw = create_multipart_with_sub_part(
            "Content-Type: text/plain\r\n"
            "Content-Transfer-Encoding: base64\r\n\r\n"
            f"{encoded}"
        )
        assert extract_part_text(message_from_string(raw)) == "encoded body"

    def test_extract_part_text__skips_nested_multipart_sub_part(self):
        raw = create_multipart_with_sub_part(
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

    def test_extract_part_text__decodes_base64_body_without_content_transfer_encoding(
        self,
    ):
        """Decode base64 text when the content-transfer-encoding header does not declare it."""
        encoded = base64.b64encode(b"undetected base64").decode()
        raw = create_multipart_with_sub_part(
            f"Content-Type: text/plain\r\n\r\n{encoded}"
        )
        assert extract_part_text(message_from_string(raw)) == "undetected base64"

    def test_extract_part_text__keeps_payload_when_base64_round_trip_fails(self):
        """Keep a body whose base64 round trip fails."""
        raw = create_multipart_with_sub_part(
            "Content-Type: text/plain\r\n\r\naGVs bG8="
        )
        assert extract_part_text(message_from_string(raw)) == "aGVs bG8="


class TestDecodePayload:
    def test_decode_payload__uses_declared_charset(self):
        assert decode_payload("héllo".encode("latin-1"), "latin-1") == "héllo"

    def test_decode_payload__defaults_to_utf_8_without_a_charset(self):
        assert decode_payload("héllo".encode(), None) == "héllo"

    def test_decode_payload__unknown_charset_falls_back_to_utf_8(self):
        """Fall back to UTF-8 when the sender names an unknown charset."""
        assert decode_payload("héllo".encode(), "x-bogus") == "héllo"


class TestFormatPlatformSender:
    def test_format_platform_sender__adds_a_plus_address(self, settings):
        settings.DEFAULT_FROM_EMAIL = "relay <noreply@relays.to>"

        assert format_platform_sender("acme") == "relay <noreply+acme@relays.to>"

    def test_format_platform_sender__without_a_display_name(self, settings):
        settings.DEFAULT_FROM_EMAIL = "noreply@relays.to"

        assert format_platform_sender("acme") == "noreply+acme@relays.to"
