from django.contrib import admin

from abstract.admin import TimeStampedAdminMixin


class TestTimeStampedAdminMixin:
    def test_init_subclass__merges_readonly_fields(self):
        class MyAdmin(TimeStampedAdminMixin, admin.ModelAdmin):
            readonly_fields = ["my_field"]

        assert "modified_at" in MyAdmin.readonly_fields
        assert "created_at" in MyAdmin.readonly_fields
        assert "my_field" in MyAdmin.readonly_fields

    def test_init_subclass__merges_list_filter(self):
        class MyAdmin(TimeStampedAdminMixin, admin.ModelAdmin):
            list_filter = ["my_filter"]

        assert "modified_at" in MyAdmin.list_filter
        assert "created_at" in MyAdmin.list_filter
        assert "my_filter" in MyAdmin.list_filter

    def test_init_subclass__keeps_each_default_once(self):
        class MyAdmin(TimeStampedAdminMixin, admin.ModelAdmin):
            readonly_fields = ["modified_at", "my_field"]

        assert MyAdmin.readonly_fields.count("modified_at") == 1
        assert MyAdmin.readonly_fields.count("created_at") == 1

    def test_init_subclass__applies_defaults_without_subclass_fields(self):
        class MyAdmin(TimeStampedAdminMixin, admin.ModelAdmin): ...

        assert "modified_at" in MyAdmin.readonly_fields
        assert "created_at" in MyAdmin.readonly_fields
