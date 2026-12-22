import contextlib
import datetime as dt
import ipaddress
from email import message_from_bytes

from defusedxml import ElementTree

from abstract.email_message import extract_part_text

ARF_FIELD_MAP = {
    "source-ip": "source_ip_address",
    "original-mail-from": "original_mail_from",
    "original-rcpt-to": "original_rcpt_to",
    "auth-failure": "authentication_results",
    "authentication-results": "authentication_results",
}
VALID_DELIVERY_RESULTS = frozenset({"delivered", "spam", "policy", "rejected", "other"})


class NoArfFeedbackError(ValueError):
    """The message contains no ARF feedback-report content."""


class InvalidSourceIPAddressError(ValueError):
    """The DMARC record has no valid source IP address."""


def parse_dmarc_xml(xml_bytes):
    """Convert a DMARC aggregate report XML into a dict."""
    root = ElementTree.fromstring(xml_bytes)

    metadata_element = root.find("report_metadata")
    metadata = {
        "reporting_org": extract_text(metadata_element, "org_name"),
        "reporting_email": extract_text(metadata_element, "email"),
        "report_id": extract_text(metadata_element, "report_id"),
        "begin_at": parse_timestamp(metadata_element, "date_range/begin"),
        "end_at": parse_timestamp(metadata_element, "date_range/end"),
    }

    records = []
    for record_element in root.findall("record"):
        with contextlib.suppress(InvalidSourceIPAddressError):
            records.append(parse_dmarc_record(record_element))

    return {"metadata": metadata, "records": records}


def parse_dmarc_record(record_element):
    """
    Return a DMARC record dict.

    Raises `InvalidSourceIPAddressError` when the source IP address is missing
    or invalid.
    """
    row = record_element.find("row")
    source_ip_address = extract_text(row, "source_ip")
    try:
        ipaddress.ip_address(source_ip_address)
    except ValueError as error:
        raise InvalidSourceIPAddressError(source_ip_address) from error
    policy_evaluated = row.find("policy_evaluated") if row is not None else None
    identifiers = record_element.find("identifiers")
    auth_results = record_element.find("auth_results")
    dkim_result_element = (
        auth_results.find("dkim") if auth_results is not None else None
    )
    spf_result_element = auth_results.find("spf") if auth_results is not None else None
    return {
        "source_ip_address": source_ip_address,
        "count": int(extract_text(row, "count") or "0"),
        "disposition": extract_text(policy_evaluated, "disposition") or "none",
        "dkim_alignment": extract_text(policy_evaluated, "dkim") or "fail",
        "spf_alignment": extract_text(policy_evaluated, "spf") or "fail",
        "header_from": extract_text(identifiers, "header_from"),
        "envelope_from": extract_text(identifiers, "envelope_from"),
        "dkim_domain": extract_text(dkim_result_element, "domain"),
        "dkim_result": extract_text(dkim_result_element, "result") or "none",
        "spf_domain": extract_text(spf_result_element, "domain"),
        "spf_result": extract_text(spf_result_element, "result") or "none",
    }


def extract_text(parent, path):
    """Return stripped text from an XML element at the given XPath, or empty string."""
    element = parent.find(path) if parent is not None else None
    return element.text.strip() if element is not None and element.text else ""


def parse_timestamp(parent, path):
    """Convert a Unix timestamp from an XML element into an aware datetime."""
    value = extract_text(parent, path)
    return dt.datetime.fromtimestamp(int(value), tz=dt.UTC) if value else None


def parse_arf(raw_bytes):
    """Return the parsed ARF (Abuse Reporting Format) DMARC RUF report as a dict."""
    message = message_from_bytes(raw_bytes)
    report_data = {
        "reporting_org": message.get("From", ""),
        "reporting_email": message.get("From", ""),
        "source_ip_address": "",
        "arrival_at": None,
        "original_mail_from": "",
        "original_rcpt_to": "",
        "authentication_results": "",
        "delivery_result": "other",
        "original_headers": "",
    }

    for part in message.walk():
        match part.get_content_type():
            case "message/feedback-report":
                if body := extract_part_text(part):
                    update_arf_report(report_data, body)
            case "text/rfc822-headers" | "message/rfc822":
                if body := extract_part_text(part):
                    report_data["original_headers"] = body

    if not report_data["source_ip_address"] and not report_data["original_mail_from"]:
        raise NoArfFeedbackError
    return report_data


def update_arf_report(report_data, body):
    """Map the feedback-report body fields onto the report dict."""
    for line in body.splitlines():
        if ":" in line:
            key, value = (part.strip() for part in line.split(":", 1))
            match key.lower():
                case field_name if field_name in ARF_FIELD_MAP:
                    report_data[ARF_FIELD_MAP[field_name]] = value
                case "arrival-date":
                    with contextlib.suppress(ValueError):
                        report_data["arrival_at"] = dt.datetime.fromisoformat(value)
                case "delivery-result":
                    delivery_result = value.lower().replace(" ", "-")
                    if delivery_result in VALID_DELIVERY_RESULTS:
                        report_data["delivery_result"] = delivery_result
