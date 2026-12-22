from .onboarding import get_onboarding_context


def onboarding_context(request):
    """Expose the first-steps state and the sending domains to the layout."""
    if org := getattr(request, "current_org", None):
        return get_onboarding_context(org, request)
    return {}
