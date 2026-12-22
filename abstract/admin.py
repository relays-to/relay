class TimeStampedAdminMixin:
    readonly_fields = ["modified_at", "created_at"]
    list_filter = ["modified_at", "created_at"]

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        for field_name in ("readonly_fields", "list_filter"):
            class_fields = getattr(cls, field_name, [])
            mixin_fields = TimeStampedAdminMixin.__dict__.get(field_name, [])
            merged = [
                *mixin_fields,
                *(field for field in class_fields if field not in mixin_fields),
            ]
            setattr(cls, field_name, merged)
