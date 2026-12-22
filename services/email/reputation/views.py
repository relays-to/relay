from django.conf import settings
from django.utils.translation import gettext_lazy as _
from django.views import generic

from abstract.hostnames import add_sender_hostname
from abstract.views import ConditionalGetMixin, NoStoreCacheMixin
from accounts.views import OrganizationScopedView
from domains.models import Domain

from .billing import calculate_month_cost, get_overage_price
from .charts import ReputationChart, VolumeChart
from .models import FblReport


class FblReportListView(OrganizationScopedView, NoStoreCacheMixin, generic.ListView):
    def get_template_names(self):
        return ["reputation/fbl_report_list.html"]

    context_object_name = "reports"
    paginate_by = 50
    title = _("FBL reports")
    parent = "email-dashboard:report-list"

    def get_queryset(self):
        queryset = FblReport.objects.filter(org=self.org)
        if domain := self.request.GET.get("domain"):
            queryset = queryset.filter(domain__name=domain)
        if feedback_type := self.request.GET.get("feedback_type"):
            queryset = queryset.filter(feedback_type=feedback_type)
        return queryset

    def get_context_data(self, **kwargs):
        return super().get_context_data(**kwargs) | {
            "domains": Domain.objects.filter(org=self.org),
            "filters": {
                "domain": self.request.GET.get("domain", ""),
                "feedback_type": self.request.GET.get("feedback_type", ""),
            },
            "feedback_types": list(FblReport.FeedbackType),
        }


class FblReportDetailView(
    OrganizationScopedView, ConditionalGetMixin, generic.DetailView
):
    def get_template_names(self):
        return ["reputation/fbl_report_detail.html"]

    context_object_name = "report"
    parent = "email-dashboard:report-list"

    def get_queryset(self):
        return FblReport.objects.filter(org=self.org)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        parsed = self.object.message.parsed_email()
        headers = list(parsed.items()) if parsed else []
        payload = parsed.get_payload(decode=True) if parsed else None
        body = (
            payload.decode(parsed.get_content_charset() or "utf-8", errors="replace")
            if isinstance(payload, bytes)
            else ""
        )
        add_sender_hostname(self.object, self.object.source_ip_address)
        return context | {
            "headers": headers,
            "body": body,
        }


class ReputationOverviewView(
    OrganizationScopedView, NoStoreCacheMixin, generic.TemplateView
):
    def get_template_names(self):
        return ["reputation/overview.html"]

    title = _("Monitoring")
    parent = "accounts:org-home"

    def get_context_data(self, **kwargs):
        reputation_chart = ReputationChart.create(self.org)
        volume_chart = VolumeChart.create(self.org)
        cost = calculate_month_cost(
            volume_chart["this_month_total"], is_free=self.org.is_free
        )
        last = reputation_chart["rows"][-1]
        bounce_threshold = settings.REPUTATION_BOUNCE_RATE_THRESHOLD
        complaint_threshold = settings.REPUTATION_COMPLAINT_RATE_THRESHOLD
        # The chart carries rates in per cent. The cards format fractions.
        hard_bounce_rate = (last["hard_bounce_rate"] or 0.0) / 100
        complaint_rate = (last["complaint_rate"] or 0.0) / 100
        stats = {
            "hard_bounce_rate": hard_bounce_rate,
            "complaint_rate": complaint_rate,
            "hard_bounce_over_limit": hard_bounce_rate > bounce_threshold,
            "complaint_over_limit": complaint_rate > complaint_threshold,
        }
        return super().get_context_data(**kwargs) | {
            "stats": stats,
            "chart_hard_bounces": reputation_chart["hard_bounce_chart"],
            "chart_soft_bounces": reputation_chart["soft_bounce_chart"],
            "chart_complaints": reputation_chart["complaint_chart"],
            "chart_volume": volume_chart,
            "cost": cost,
            "month_messages": volume_chart["this_month_total"],
            "overage_price": get_overage_price(),
            "free_monthly_messages": settings.FREE_MONTHLY_MESSAGES,
            "bounce_threshold": bounce_threshold,
            "complaint_threshold": complaint_threshold,
        }
