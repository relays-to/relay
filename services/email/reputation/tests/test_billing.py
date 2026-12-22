import decimal

from services.email.reputation.billing import calculate_month_cost, get_overage_price


class TestCalculateMonthCost:
    def test_calculate_month_cost__inside_the_allowance_is_free(self, settings):
        settings.FREE_MONTHLY_MESSAGES = 1000
        settings.PRICE_PER_1000_MESSAGES = 10.0

        assert calculate_month_cost(1000) == decimal.Decimal("0.00")
        assert calculate_month_cost(0) == decimal.Decimal("0.00")

    def test_calculate_month_cost__past_the_allowance_bills_every_thousand(
        self, settings
    ):
        settings.FREE_MONTHLY_MESSAGES = 1000
        settings.PRICE_PER_1000_MESSAGES = 10.0

        assert calculate_month_cost(1500) == decimal.Decimal("5.00")
        assert calculate_month_cost(2000) == decimal.Decimal("10.00")

    def test_calculate_month_cost__without_a_price_is_free(self, settings):
        settings.FREE_MONTHLY_MESSAGES = 1
        settings.PRICE_PER_1000_MESSAGES = 0.0

        assert calculate_month_cost(5000) == decimal.Decimal("0.00")

    def test_calculate_month_cost__with_a_negative_allowance_bills_from_zero(
        self, settings
    ):
        settings.FREE_MONTHLY_MESSAGES = -100
        settings.PRICE_PER_1000_MESSAGES = 10.0

        assert calculate_month_cost(0) == decimal.Decimal("0.00")
        assert calculate_month_cost(50) == decimal.Decimal("0.50")

    def test_calculate_month_cost__with_a_negative_price_is_free(self, settings):
        settings.FREE_MONTHLY_MESSAGES = 0
        settings.PRICE_PER_1000_MESSAGES = -5.0

        assert calculate_month_cost(5000) == decimal.Decimal("0.00")

    def test_calculate_month_cost__for_a_free_organization_is_free(self, settings):
        settings.FREE_MONTHLY_MESSAGES = 1000
        settings.PRICE_PER_1000_MESSAGES = 10.0

        assert calculate_month_cost(5000, is_free=True) == decimal.Decimal("0.00")


class TestGetOveragePrice:
    def test_get_overage_price__without_a_price_has_none(self, settings):
        settings.PRICE_PER_1000_MESSAGES = 0.0

        assert get_overage_price() is None

    def test_get_overage_price__with_a_price_is_the_price(self, settings):
        settings.PRICE_PER_1000_MESSAGES = 2.5

        assert get_overage_price() == decimal.Decimal("2.5")

    def test_get_overage_price__with_a_negative_price_has_none(self, settings):
        settings.PRICE_PER_1000_MESSAGES = -5.0

        assert get_overage_price() is None
