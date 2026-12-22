from abstract.forms import DomainInput


class TestDomainInput:
    def test_domain_input__uses_default_attributes(self):
        assert DomainInput().attrs == DomainInput.DEFAULT_ATTRIBUTES

    def test_domain_input__merges_and_overrides_attributes(self):
        widget = DomainInput({"placeholder": "acme.com", "input_group": "child"})

        assert widget.attrs["placeholder"] == "acme.com"
        assert widget.attrs["input_group"] == "child"
        assert widget.attrs["autocomplete"] == "off"

    def test_domain_input__keeps_default_attributes_without_overrides(self):
        assert DomainInput(None).attrs["inputmode"] == "url"
