from domains.check.jurisdictions import get_country_name, match_provider


class TestMatchProvider:
    def test_match_provider__matches_a_subdomain_of_a_provider(self):
        assert (
            match_provider("contoso-com.mail.protection.outlook.com")["name"]
            == "Microsoft 365"
        )

    def test_match_provider__requires_a_label_boundary(self):
        assert match_provider("notoutlook.com") is None


class TestGetCountryName:
    def test_get_country_name__returns_the_name_for_a_known_code(self):
        assert get_country_name("DE") == "Germany"
