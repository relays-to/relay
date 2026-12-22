import datetime as dt
import gzip
from email.message import EmailMessage

import pytest
from defusedxml import ElementTree

from services.email.dmarc.parser import (
    InvalidSourceIPAddressError,
    NoArfFeedbackError,
    parse_arf,
    parse_dmarc_record,
    parse_dmarc_xml,
)


def create_report_email(xml_bytes, filename="report.xml.gz"):
    message = EmailMessage()
    message["Subject"] = "DMARC Report"
    message["From"] = "reporter@example.com"
    message["To"] = "dmarc@example.com"
    message.set_content("DMARC aggregate report")
    compressed_xml = gzip.compress(xml_bytes)
    message.add_attachment(
        compressed_xml, maintype="application", subtype="gzip", filename=filename
    )
    return message.as_bytes()


SAMPLE_XML = b"""<?xml version="1.0"?>
<feedback>
  <report_metadata>
    <org_name>google.com</org_name>
    <email>noreply-dmarc-support@google.com</email>
    <report_id>1234567890</report_id>
    <date_range>
      <begin>1704067200</begin>
      <end>1704153600</end>
    </date_range>
  </report_metadata>
  <policy_published>
    <domain>example.com</domain>
    <adkim>r</adkim>
    <aspf>r</aspf>
    <p>none</p>
    <sp>none</sp>
    <pct>100</pct>
  </policy_published>
  <record>
    <row>
      <source_ip>192.168.1.1</source_ip>
      <count>5</count>
      <policy_evaluated>
        <disposition>none</disposition>
        <dkim>pass</dkim>
        <spf>pass</spf>
      </policy_evaluated>
    </row>
    <identifiers>
      <header_from>example.com</header_from>
      <envelope_from>example.com</envelope_from>
    </identifiers>
    <auth_results>
      <dkim>
        <domain>example.com</domain>
        <result>pass</result>
      </dkim>
      <spf>
        <domain>example.com</domain>
        <result>pass</result>
      </spf>
    </auth_results>
  </record>
</feedback>"""


class TestParseDmarcXml:
    def test_parse_dmarc_xml__extracts_metadata(self):
        result = parse_dmarc_xml(SAMPLE_XML)
        metadata = result["metadata"]
        assert metadata["reporting_org"] == "google.com"
        assert metadata["report_id"] == "1234567890"
        assert metadata["begin_at"] is not None
        assert metadata["end_at"] is not None

    def test_parse_dmarc_xml__extracts_records(self):
        result = parse_dmarc_xml(SAMPLE_XML)
        records = result["records"]
        assert len(records) == 1
        assert records[0]["source_ip_address"] == "192.168.1.1"
        assert records[0]["count"] == 5
        assert records[0]["disposition"] == "none"
        assert records[0]["dkim_alignment"] == "pass"
        assert records[0]["spf_alignment"] == "pass"
        assert records[0]["header_from"] == "example.com"

    def test_parse_dmarc_xml__skips_record_without_source_ip(self):
        result = parse_dmarc_xml(
            SAMPLE_XML.replace(b"<source_ip>192.168.1.1</source_ip>", b"")
        )
        assert result["records"] == []

    def test_parse_dmarc_xml__skips_record_with_invalid_source_ip(self):
        result = parse_dmarc_xml(
            SAMPLE_XML.replace(
                b"<source_ip>192.168.1.1</source_ip>",
                b"<source_ip>not-an-ip</source_ip>",
            )
        )
        assert result["records"] == []

    def test_parse_dmarc_xml__skips_empty_record(self):
        result = parse_dmarc_xml(
            SAMPLE_XML.replace(
                b"</feedback>",
                b"<record></record></feedback>",
            )
        )
        assert len(result["records"]) == 1
        assert result["records"][0]["source_ip_address"] == "192.168.1.1"

    def test_parse_dmarc_xml__rejects_entity_expansion(self):
        bomb = (
            b"<!DOCTYPE feedback [<!ENTITY lol 'expanded'>]>"
            b"<feedback><report_metadata>"
            b"<org_name>&lol;</org_name>"
            b"</report_metadata></feedback>"
        )
        with pytest.raises(ElementTree.EntitiesForbidden):
            parse_dmarc_xml(bomb)


class TestParseDmarcRecord:
    def test_parse_dmarc_record__raises_invalid_source_ip_address_error(self):
        with pytest.raises(InvalidSourceIPAddressError):
            parse_dmarc_record(ElementTree.fromstring(b"<record><row /></record>"))


class TestParseArf:
    def test_parse_arf__raises_on_no_feedback_report(self):
        message = EmailMessage()
        message["Subject"] = "Not a report"
        message.set_content("Just a regular email")
        with pytest.raises(NoArfFeedbackError):
            parse_arf(message.as_bytes())

    def test_parse_arf__extracts_feedback_fields(self):
        message = EmailMessage()
        message["Subject"] = "RUF Report"
        message["From"] = "reporter@example.com"
        message.set_content("This is a report")
        message.add_attachment(
            b"Feedback-Type: auth-failure\n"
            b"Source-IP: 10.0.0.1\n"
            b"Original-Mail-From: sender@evil.com\n"
            b"Original-Rcpt-To: victim@example.com\n"
            b"Delivery-Result: policy\n",
            maintype="message",
            subtype="feedback-report",
        )
        message.add_attachment(
            b"From: sender@evil.com\r\nTo: victim@example.com\r\n",
            maintype="text",
            subtype="rfc822-headers",
        )
        result = parse_arf(message.as_bytes())
        assert result["source_ip_address"] == "10.0.0.1"
        assert result["original_mail_from"] == "sender@evil.com"
        assert result["delivery_result"] == "policy"
        assert "From: sender@evil.com" in result["original_headers"]

    def test_parse_arf__parses_rfc3339_arrival_at(self):
        message = EmailMessage()
        message["Subject"] = "RUF Report"
        message["From"] = "reporter@example.com"
        message.set_content("This is a report")
        message.add_attachment(
            b"Feedback-Type: auth-failure\n"
            b"Source-IP: 10.0.0.1\n"
            b"Arrival-Date: 2026-01-15T10:30:00Z\n",
            maintype="message",
            subtype="feedback-report",
        )
        result = parse_arf(message.as_bytes())
        assert result["arrival_at"] == dt.datetime(2026, 1, 15, 10, 30, tzinfo=dt.UTC)

    def test_parse_arf__keeps_arrival_at_none_for_invalid_value(self):
        message = EmailMessage()
        message["Subject"] = "RUF Report"
        message["From"] = "reporter@example.com"
        message.set_content("This is a report")
        message.add_attachment(
            b"Feedback-Type: auth-failure\n"
            b"Source-IP: 10.0.0.1\n"
            b"Arrival-Date: not-a-date\n",
            maintype="message",
            subtype="feedback-report",
        )
        result = parse_arf(message.as_bytes())
        assert result["arrival_at"] is None
        assert result["source_ip_address"] == "10.0.0.1"

    def test_parse_arf__keeps_default_delivery_result_for_unknown_value(self):
        message = EmailMessage()
        message["Subject"] = "RUF Report"
        message["From"] = "reporter@example.com"
        message.set_content("This is a report")
        message.add_attachment(
            b"Feedback-Type: auth-failure\n"
            b"Source-IP: 10.0.0.1\n"
            b"Delivery-Result: something-weird\n",
            maintype="message",
            subtype="feedback-report",
        )
        result = parse_arf(message.as_bytes())
        assert result["delivery_result"] == "other"

    def test_parse_arf__skips_empty_and_unparseable_parts(self):
        message = EmailMessage()
        message["Subject"] = "RUF Report"
        message["From"] = "reporter@example.com"
        message.set_content("This is a report")
        message.add_attachment(b"", maintype="message", subtype="feedback-report")
        message.add_attachment(
            b"not a header line\nSource-IP: 10.0.0.7\n",
            maintype="message",
            subtype="feedback-report",
        )
        message.add_attachment(b"", maintype="text", subtype="rfc822-headers")
        result = parse_arf(message.as_bytes())
        assert result["source_ip_address"] == "10.0.0.7"
        assert result["original_headers"] == ""
