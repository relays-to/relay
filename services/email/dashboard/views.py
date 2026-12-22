from django.shortcuts import redirect
from django.utils.translation import gettext_lazy as _
from django.views import generic

from abstract.views import NoStoreCacheMixin
from accounts.views import OrganizationScopedView
from domains.models import Domain
from services.email.dmarc.charts import create_dmarc_chart
from services.email.dmarc.models import DmarcFailureReport, DmarcReport
from services.email.msa.submission import (
    get_credential_key_context,
    get_submission_context,
)
from services.email.mta.charts import create_tls_chart
from services.email.mta.models import TlsReport
from services.email.reputation.models import FblReport

from .charts import ReportType, create_report_chart
from .onboarding import get_onboarding_context


class GetStartedView(OrganizationScopedView, NoStoreCacheMixin, generic.TemplateView):
    """Walk a new organization through the first sending steps."""

    template_name = "dashboard/get_started.html"
    title = _("Get started")
    parent = "accounts:org-home"

    def get(self, request, *args, **kwargs):
        if get_onboarding_context(self.org, request)["onboarding_complete"]:
            return redirect("monitoring:overview", org_slug=self.org.slug)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = get_onboarding_context(self.org, self.request)
        return (
            super().get_context_data(**kwargs)
            | context
            | get_submission_context()
            | get_credential_key_context(self.request, self.org.slug)
        )


class ReportListView(OrganizationScopedView, NoStoreCacheMixin, generic.ListView):
    """Display a merged timeline of reports."""

    def get_template_names(self):
        return ["dashboard/report_list.html"]

    context_object_name = "reports"
    paginate_by = 50
    title = _("Reports")
    parent = "accounts:org-home"

    TYPE_ICONS = {
        ReportType.DMARC: "shield-check",
        ReportType.DMARC_FAILURES: "alert-triangle",
        ReportType.TLS: "lock",
        ReportType.FBL: "flag",
    }

    def get_selected_types(self):
        """Return the valid report types named by the repeated `type` parameter."""
        valid = {report_type.value for report_type in ReportType}
        return list(
            dict.fromkeys(
                value for value in self.request.GET.getlist("type") if value in valid
            )
        )

    def get_selected_ip(self):
        """Return the active IP address filter."""
        return self.request.GET.get("ip", "")

    def get_selected_domain(self):
        """Return the active domain filter."""
        return self.request.GET.get("domain", "")

    def get_type_queryset(self, report_type, ip, domain):
        """Return the queryset for one report type with the active filters."""
        match report_type:
            case ReportType.DMARC:
                queryset = DmarcReport.objects.filter(org=self.org).select_related(
                    "domain"
                )
                if ip:
                    queryset = queryset.filter(records__source_ip_address=ip).distinct()
            case ReportType.DMARC_FAILURES:
                queryset = DmarcFailureReport.objects.filter(
                    org=self.org
                ).select_related("domain")
                if ip:
                    queryset = queryset.filter(source_ip_address=ip)
            case ReportType.TLS:
                queryset = TlsReport.objects.filter(org=self.org).select_related(
                    "domain"
                )
                if ip:
                    queryset = queryset.filter(
                        failures__sending_mta_ip_address=ip
                    ).distinct()
            case ReportType.FBL:
                queryset = FblReport.objects.filter(org=self.org).select_related(
                    "domain"
                )
                if ip:
                    queryset = queryset.filter(source_ip_address=ip)
        if domain:
            queryset = queryset.filter(domain__name=domain)
        return queryset

    def annotate_report(self, report, report_type):
        """Attach the per-row display values of one report type."""
        report.report_type_label = report_type.label
        report.report_icon = self.TYPE_ICONS[report_type]
        match report_type:
            case ReportType.TLS:
                report.report_subtitle = report.reporting_email
            case ReportType.FBL:
                report.report_subtitle = report.original_mail_from
            case _:
                report.report_subtitle = report.mail_from

    def get_queryset(self):
        selected_types = self.get_selected_types() or [
            report_type.value for report_type in ReportType
        ]
        ip = self.get_selected_ip()
        domain = self.get_selected_domain()
        reports = []
        for report_type in (
            ReportType(selected_type) for selected_type in selected_types
        ):
            queryset = self.get_type_queryset(report_type, ip, domain)
            for report in queryset:
                self.annotate_report(report, report_type)
            reports.extend(queryset)
        return sorted(reports, key=lambda report: report.created_at, reverse=True)

    def get_chart(self, selected_types):
        """Return the title and chart for the selected report types, or none."""
        if len(selected_types) == 1:
            match selected_types[0]:
                case ReportType.DMARC:
                    return _("messages by DMARC verdict"), create_dmarc_chart(self.org)
                case ReportType.TLS:
                    return _("failures by type"), create_tls_chart(self.org)
                case _:
                    return None, None
        report_types = [ReportType(value) for value in selected_types] or list(
            ReportType
        )
        return _("volume by report type"), create_report_chart(self.org, report_types)

    def get_type_label(self, selected_types):
        """Return the trigger label for the selected report types."""
        if not selected_types or len(selected_types) == len(ReportType):
            return _("all reports")
        return ", ".join(str(ReportType(value).label) for value in selected_types)

    def get_type_options(self, selected_types):
        """Return one toggle link per report type."""
        query = self.request.GET.copy()
        query.pop("page", None)
        query.pop("type", None)
        options = []
        for report_type in ReportType:
            values = [value for value in selected_types if value != report_type.value]
            if report_type.value not in selected_types:
                values.append(report_type.value)
            params = query.copy()
            if values:
                params.setlist("type", values)
            options.append(
                {
                    "value": report_type.value,
                    "label": report_type.label,
                    "icon": self.TYPE_ICONS[report_type],
                    "checked": report_type.value in selected_types,
                    "href": f"?{params.urlencode()}",
                }
            )
        return options

    def get_context_data(self, **kwargs):
        selected_types = self.get_selected_types()
        ip = self.get_selected_ip()
        domain = self.get_selected_domain()
        chart_title, chart = self.get_chart(selected_types)
        return super().get_context_data(**kwargs) | {
            "types": selected_types,
            "type_label": self.get_type_label(selected_types),
            "type_options": self.get_type_options(selected_types),
            "domain": domain,
            "domains": Domain.objects.filter(org=self.org).order_by("name"),
            "ip": ip,
            "chart_title": chart_title,
            "chart": chart,
        }
