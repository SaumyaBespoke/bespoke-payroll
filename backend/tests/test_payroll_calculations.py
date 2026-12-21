from datetime import date
from decimal import Decimal
from types import SimpleNamespace
import unittest

from services.payroll.calculation_rules import (
    calculate_basic_salary,
    earnings_proration_factor,
    payable_days_for_period,
)
from services.payroll.tax_calculation import calculate_annual_tax_projection


class FixedThirtyDayPayrollTests(unittest.TestCase):
    def test_full_months_have_thirty_paid_days(self):
        for period in ("2026-02", "2028-02", "2026-04", "2026-12"):
            with self.subTest(period=period):
                self.assertEqual(payable_days_for_period(period), Decimal("30"))

        self.assertEqual(payable_days_for_period(
            "2027-02", employment_start_date=date(2027, 2, 1),
            employment_end_date=date(2027, 2, 28),
        ), Decimal("30"))

    def test_partial_employment_is_prorated(self):
        self.assertEqual(payable_days_for_period(
            "2027-02", employment_start_date=date(2027, 2, 15),
        ), Decimal("14"))
        self.assertEqual(payable_days_for_period(
            "2027-02", employment_end_date=date(2027, 2, 15),
        ), Decimal("15"))
        self.assertEqual(payable_days_for_period(
            "2027-02", employment_start_date=date(2027, 3, 1),
        ), Decimal("0"))

    def test_full_february_uses_full_salary(self):
        _, _, gross, deductions, net = calculate_basic_salary(
            basic_salary=Decimal("60000"), hra=0, special_allowance=0,
            regular_bonus=0, pf_applicable=False, pf=0, professional_tax=0,
            tds=0, earnings_proration=earnings_proration_factor(
                payable_days_for_period("2027-02"),
            ),
        )
        self.assertEqual(gross, Decimal("60000.00"))
        self.assertEqual(deductions, Decimal("0.00"))
        self.assertEqual(net, Decimal("60000.00"))

    def test_salary_only_tax_projection_uses_full_february_forecast(self):
        compensation = SimpleNamespace(
            effective_from=date(2026, 4, 1), effective_to=None,
            basic_salary=Decimal("60000"), hra=0, special_allowance=0, bonus=0,
        )
        policy_rules = {
            "standard_deduction": "10000",
            "slabs": [{"up_to": None, "rate": "0.10"}],
        }
        projection = calculate_annual_tax_projection(
            tax_year="2026-27", as_of_period="2027-01", compensations=[compensation],
            actual_earnings_by_period={"2026-12": Decimal("60000")},
            tds_deducted_ytd=Decimal("1000"), policy_rules=policy_rules,
        )
        self.assertEqual(projection.monthly_earnings["2027-02"], Decimal("60000.00"))
        self.assertEqual(projection.projected_annual_income, Decimal("720000.00"))
        self.assertEqual(projection.taxable_income, Decimal("710000.00"))
        self.assertEqual(projection.projected_annual_tax, Decimal("71000.00"))
        self.assertEqual(projection.remaining_tds, Decimal("70000.00"))


if __name__ == "__main__":
    unittest.main()
