"""BIND zone file export for one group of domain records."""


class ZoneFile:
    """BIND zone file export for one group of domain records."""

    TTL_SECONDS = 3600

    @staticmethod
    def format_relative_name(domain, name):
        if name == domain.name:
            return "@"
        return name.removesuffix(f".{domain.name}")

    @staticmethod
    def quote_text(value):
        return f'"{value}"'

    @classmethod
    def create(cls, domain, group, nameservers, mx_hostnames, mx_priority):
        """Return a BIND zone file with the records for one group."""
        match group:
            case "delegation":
                records = [
                    (
                        cls.format_relative_name(domain, domain.sender_domain),
                        "NS",
                        f"{nameserver.split(':')[0]}.",
                    )
                    for nameserver in nameservers
                ]
            case "sending":
                records = [
                    ("@", "TXT", cls.quote_text(domain.root_spf_record)),
                    *(
                        (
                            cls.format_relative_name(domain, name),
                            "CNAME",
                            f"{target}.",
                        )
                        for name, target in domain.dkim_cnames.values()
                    ),
                ]
            case "receiving":
                records = [
                    ("@", "MX", f"{mx_priority} {hostname.split(':')[0]}.")
                    for hostname in mx_hostnames
                ]
            case "reporting":
                records = [
                    (
                        cls.format_relative_name(domain, domain.dmarc_record_name),
                        "TXT",
                        cls.quote_text(domain.dmarc_record),
                    ),
                    (
                        cls.format_relative_name(domain, domain.mta_sts_record_name),
                        "CNAME",
                        f"{domain.mta_sts_record_cname_target}.",
                    ),
                    (
                        cls.format_relative_name(domain, domain.mta_sts_hostname),
                        "CNAME",
                        f"{domain.mta_sts_cname_target}.",
                    ),
                    (
                        cls.format_relative_name(domain, domain.tls_rpt_record_name),
                        "CNAME",
                        f"{domain.tls_rpt_record_cname_target}.",
                    ),
                ]
            case _:
                raise ValueError(group)

        return (
            "\n".join(
                [
                    f"$ORIGIN {domain.name}.",
                    f"$TTL {cls.TTL_SECONDS}",
                    "",
                    *(
                        f"{name} {cls.TTL_SECONDS} IN {record_type} {value}"
                        for name, record_type, value in records
                    ),
                ]
            )
            + "\n"
        )
