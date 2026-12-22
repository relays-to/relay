from contextvars import ContextVar
from pathlib import Path

import django
from django.apps import apps
from django.forms.renderers import DjangoTemplates, TemplatesSetting
from django.utils.functional import cached_property


class AdminWidgetRenderer(DjangoTemplates):
    """Render form widgets with Django's stock templates, not the app's."""

    @cached_property
    def engine(self):
        django_path = Path(django.__file__).parent
        return self.backend(
            {
                "APP_DIRS": False,
                # Only Django's own templates, so app overrides never leak in.
                "DIRS": [
                    Path(config.path) / "templates"
                    for config in apps.get_app_configs()
                    if Path(config.path).is_relative_to(django_path)
                ],
                "NAME": "adminforms",
                "OPTIONS": {},
            }
        )


class RelayFormRenderer(TemplatesSetting):
    """Use stock widgets in the admin and app widgets everywhere else."""

    ADMIN_RENDERING = ContextVar("admin_rendering", default=False)
    ADMIN_RENDERER = AdminWidgetRenderer()

    def get_template(self, template_name):
        if self.ADMIN_RENDERING.get():
            return self.ADMIN_RENDERER.get_template(template_name)
        return super().get_template(template_name)
