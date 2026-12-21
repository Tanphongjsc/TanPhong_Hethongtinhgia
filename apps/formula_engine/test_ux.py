"""Formula UX (agent B1): percent test inputs, version copy/switcher, studio helpers, list column."""
from dataclasses import replace
from decimal import Decimal

from django.db import connection
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.core.models import CostElement, Currency, Formula, FormulaTestCase, FormulaVersion, Organization
from apps.master_data.access import INTERNAL_ACCESS, Workspace
from . import views


def element(**values):
    return CostElement.objects.create(default_source_mode="MANUAL", accounting_scope="INVENTORY_COST", cost_scope="MANUFACTURING", **values)


class FormulaUxTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Organization.objects.create(code="FORMULA_UX", name="Công ty")
        cls.currency = Currency.objects.create(code="VND", name="Đồng Việt Nam")
        cls.base = element(organization=cls.company, code="BASE", name="Giá nền", value_type="MONEY", currency_code=cls.currency, dimension_code="MONEY")
        cls.rate = element(organization=cls.company, code="RATE", name="Tỷ lệ", value_type="PERCENT")
        element(organization=cls.company, code="1BAD", name="Mã không hợp lệ", value_type="NUMBER")
        cls.today = timezone.localdate()
        cls.formula = Formula.objects.create(organization=cls.company, code="MARKUP", name="Phụ phí")
        cls.v1 = FormulaVersion.objects.create(formula=cls.formula, version_no=1, expression="BASE * RATE", status="EFFECTIVE", effective_from=cls.today)
        cls.v2 = FormulaVersion.objects.create(formula=cls.formula, version_no=2, expression="BASE * RATE + 1")

    def setUp(self):
        config = override_settings(DEFAULT_ORGANIZATION_ID=self.company.pk)
        config.enable()
        self.addCleanup(config.disable)

    def detail(self, version):
        return reverse("formula_engine:formula_version_detail", args=[self.formula.pk, version.pk])

    def test_percent_test_input_typed_as_percent_and_result_unchanged(self):
        response = self.client.post(self.detail(self.v1), {"action": "test", "input_BASE": "1000", "input_RATE": "10", "expected": "100"})
        self.assertEqual(response.context["result"].value, Decimal("100"))
        self.assertTrue(response.context["passed"])
        self.assertContains(response, "10 tương ứng 10%")
        self.client.post(self.detail(self.v1), {"action": "save_test", "input_BASE": "1000", "input_RATE": "10", "expected": "100", "test_name": "Mười phần trăm"})
        case = FormulaTestCase.objects.get(formula=self.formula, name="Mười phần trăm")
        self.assertEqual(case.input_context["RATE"], "0.1")  # stored ratio, as before

    def test_percent_expected_value_typed_as_percent_stored_as_ratio(self):
        formula = Formula.objects.create(organization=self.company, code="PCT", name="Tỷ lệ")
        version = FormulaVersion.objects.create(formula=formula, version_no=1, expression="RATE")
        FormulaTestCase.objects.create(formula=formula, name="Bộ đã lưu", input_context={"RATE": "0.25"}, expected_value_numeric=Decimal("0.25"), tolerance=0)
        url = reverse("formula_engine:formula_version_detail", args=[formula.pk, version.pk])
        response = self.client.post(url, {"action": "test", "input_RATE": "10", "expected": "10"})
        self.assertEqual(response.context["expected"], Decimal("0.1"))
        self.assertTrue(response.context["passed"])
        self.assertContains(response, "Kết quả mong đợi (%)")
        self.assertContains(response, "25%")  # saved ratio 0.25 shown ×100
        self.client.post(url, {"action": "save_test", "input_RATE": "10", "expected": "10", "test_name": "Mười"})
        self.assertEqual(FormulaTestCase.objects.get(formula=formula, name="Mười").expected_value_numeric, Decimal("0.1"))
        results = self.client.post(url, {"action": "run_cases"}).context["case_results"]
        self.assertTrue(all(entry["passed"] for entry in results))

    def test_deactivate_confirms_and_returns_to_current_version(self):
        case = FormulaTestCase.objects.create(formula=self.formula, name="Bộ cũ", input_context={"BASE": "1", "RATE": "0.1"},
            expected_value_numeric=Decimal("0.1"), tolerance=0)
        page = self.client.get(self.detail(self.v1))
        self.assertContains(page, f'id="deactivate-case-{case.pk}-form"')
        self.assertContains(page, f"open-modal', {{ id: 'deactivate-case-{case.pk}' }}")
        self.assertContains(page, "Xác nhận ngừng sử dụng")
        response = self.client.post(reverse("formula_engine:formula_test_deactivate", args=[self.formula.pk, case.pk]), {"version": self.v1.pk})
        self.assertRedirects(response, self.detail(self.v1), fetch_redirect_response=False)

    def test_new_version_copies_the_viewed_version(self):
        page = self.client.get(self.detail(self.v1))
        create = reverse("formula_engine:formula_version_create", args=[self.formula.pk]) + f"?source={self.v1.pk}"
        self.assertContains(page, f'href="{create}"')
        self.assertContains(page, "data-locked-notice")
        studio = self.client.get(create)
        self.assertEqual(studio.context["version_form"]["expression"].value(), "BASE * RATE")
        self.assertContains(studio, f'action="{create}"')
        saved = self.client.post(create, {"expression": "BASE * RATE * 2", "effective_from": "", "effective_to": "", "change_reason": "", "action": "save"})
        self.assertEqual(saved.status_code, 302)
        self.assertEqual(FormulaVersion.objects.filter(formula=self.formula).count(), 3)
        versions = self.client.get(reverse("formula_engine:formula_version_list", args=[self.formula.pk]))
        self.assertContains(versions, 'aria-label="Tạo phiên bản mới từ phiên bản 1"')

    def test_switcher_banner_and_list_effective_column(self):
        draft = self.client.get(self.detail(self.v2))
        self.assertContains(draft, "Bạn đang xem phiên bản Nháp v2; phiên bản đang hiệu lực là")
        listing = self.client.get(reverse("formula_engine:formula_list"))
        self.assertContains(listing, "Phiên bản đang hiệu lực")
        self.assertEqual(listing.context["records"][0].effective_version_no, 1)

        def count():
            with CaptureQueriesContext(connection) as captured:
                self.client.get(reverse("formula_engine:formula_list"))
            return len(captured)
        initial = count()
        for index in range(5):
            formula = Formula.objects.create(organization=self.company, code=f"F_{index}", name="Khác")
            FormulaVersion.objects.create(formula=formula, version_no=1, expression="1", status="EFFECTIVE", effective_from=self.today)
        self.assertEqual(count(), initial)

    def test_studio_gutter_error_jump_function_insert_and_catalogue(self):
        url = reverse("formula_engine:formula_version_edit", args=[self.formula.pk, self.v2.pk])
        response = self.client.post(url, {"expression": "BASE +", "action": "validate", "effective_from": "", "effective_to": "", "change_reason": ""})
        self.assertContains(response, "ui-formula-gutter")
        self.assertContains(response, "Đến vị trí lỗi")
        self.assertIsNotNone(response.context["error_position"])
        self.assertContains(response, 'aria-label="Chèn hàm ROUND"')
        self.assertContains(response, "Toán tử: + - * /")
        self.assertContains(response, 'hx-indicator="#studio-loading"')
        catalogue = self.client.get(reverse("formula_engine:formula_catalogue"), {"q": "round"})
        self.assertContains(catalogue, "ROUND(value, scale)")
        self.assertNotContains(catalogue, "Chèn BASE")
        everything = self.client.get(reverse("formula_engine:formula_catalogue"))
        self.assertContains(everything, "Không dùng được trong biểu thức")
        self.assertContains(everything, "Phần tử chi phí")
        self.assertContains(everything, "Tiền tệ · VND")

    def test_read_only_detail_validation_text_and_permissions(self):
        FormulaVersion.objects.filter(pk=self.v2.pk).update(expression="BASE +")
        page = self.client.get(self.detail(self.v2))
        self.assertContains(page, 'Bấm "Chỉnh sửa biểu thức" để sửa lỗi')
        self.assertNotContains(page, "Nhập biểu thức rồi bấm Kiểm tra công thức.")
        denied = replace(INTERNAL_ACCESS, can_edit_formula_version=False, can_create_formula_version=False, can_edit_formula=False)
        request = RequestFactory().get(self.detail(self.v2))
        request._costing_workspace = Workspace(self.company, denied)
        content = views.formula_version_detail(request, self.formula.pk, self.v2.pk).content.decode()
        for text in ("Chỉnh sửa biểu thức", "Kích hoạt phiên bản", "Tạo phiên bản mới"):
            self.assertNotIn(text, content)
