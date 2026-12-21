"""Pricing UX: run → scenario prefill, save-and-calculate, rounded result tiles,
confirmations, code suggestions and the comparison CSV. Stored values unchanged."""
import csv
import io
from decimal import Decimal as D
import uuid
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from apps.core.models import ChannelFeeRule, PriceScenario
from . import test_scenarios, test_comparison
from .scenario_services import calculate_scenario


class PricingUxTests(TestCase):
    setUpTestData = classmethod(test_scenarios.PricingScenarioTests.setUpTestData.__func__)
    payload = classmethod(test_scenarios.PricingScenarioTests.payload.__func__)
    create = test_scenarios.PricingScenarioTests.create

    def calculated(self, **overrides):
        return calculate_scenario(workspace=self.workspace, instance=self.create(**overrides))

    def test_base_run_prefill_only_for_locked_company_run(self):
        response = self.client.get(reverse("pricing:scenario_create"), {"base_run": str(self.costing_run.public_id)})
        form = response.context["form"]
        self.assertEqual((form.initial["product"], form.initial["sku"], form.initial["base_run"]), (self.costing_run.product_id, self.costing_run.sku_id, self.costing_run.pk))
        self.assertEqual(form["base_run"].value(), self.costing_run.pk)
        self.assertTrue(form.initial["code"].startswith("KB-"))
        for value in ("not-a-uuid", str(uuid.uuid4()), "1"):
            form = self.client.get(reverse("pricing:scenario_create"), {"base_run": value}).context["form"]
            self.assertNotIn("base_run", form.initial)

    def test_form_order_target_visibility_datalists_and_secondary_submit(self):
        content = self.client.get(reverse("pricing:scenario_create")).content.decode()
        order = [content.index(f'name="{name}"') for name in ("product", "sku", "base_run", "channel", "pricing_method", "target_margin", "tax_mode", "jurisdiction_code")]
        self.assertEqual(order, sorted(order))
        self.assertIn('data-target-method="MARKUP" x-show="method === $el.dataset.targetMethod"', content)
        self.assertIn('<datalist id="id_jurisdiction_code_suggestions"><option value="VN">', content)
        self.assertIn('name="save_and_calculate"', content)
        self.assertIn("Nhập %, ví dụ 20 nghĩa là 20%.", content)
        self.assertNotIn("DB lưu", content)
        self.assertIn('hx-disabled-elt="find button[type=\'submit\']"', content)

    def test_no_locked_run_message_links_costing(self):
        from apps.core.models import Product
        other = Product.objects.create(organization=self.workspace.organization, code="NO_RUN", name="Chưa tính", costing_uom=self.costing_run.quantity_uom)
        response = self.client.get(reverse("pricing:scenario_options"), {"product": other.pk}, HTTP_HX_REQUEST="true")
        self.assertContains(response, "data-no-runs")
        self.assertContains(response, reverse("costing:run_create"))

    def test_save_and_calculate_uses_existing_services(self):
        response = self.client.post(reverse("pricing:scenario_create"), self.payload(code="SAVE_CALC", save_and_calculate="1"))
        row = PriceScenario.objects.get(code="SAVE_CALC")
        self.assertRedirects(response, reverse("pricing:scenario_detail", args=[row.pk]), fetch_redirect_response=False)
        self.assertEqual(row.status, "CALCULATED")
        self.assertEqual(row.suggested_price, D("89972.41379310"))
        self.client.post(reverse("pricing:scenario_create"), self.payload(code="SAVE_ONLY"))
        self.assertEqual(PriceScenario.objects.get(code="SAVE_ONLY").status, "DRAFT")

    def test_save_and_calculate_failure_keeps_draft_with_diagnostics(self):
        self.client.post(reverse("pricing:scenario_create"), self.payload(code="SAVE_FAIL", tax_mode="REQUIRED", jurisdiction_code="NOWHERE", save_and_calculate="1"))
        row = PriceScenario.objects.get(code="SAVE_FAIL")
        self.assertEqual(row.status, "DRAFT")
        self.assertTrue(row.output_snapshot_jsonb["errors"])

    def test_detail_rounds_money_groups_tiles_and_hides_technical_data(self):
        row = self.calculated(code="DETAIL_UX")
        self.assertEqual(row.output_snapshot_jsonb["result"]["gross_price"], "89972.41379310")
        content = self.client.get(reverse("pricing:scenario_detail", args=[row.pk])).content.decode()
        self.assertIn('<div class="ui-metric ui-metric--emphasis" data-metric="gross_price"><dt>Giá khách trả (gồm thuế)</dt><dd><span class="tabular-nums" title="89.972,4137931 VND">89.972 VND</span>', content)
        # Rounded on the result tiles and waterfall; full precision stays in the explanation section.
        self.assertNotIn(">89.972,4137931", content[:content.index("Nguồn và diễn giải đã lưu")])
        for group in ("Giá", "Doanh thu và lợi nhuận", "Tỷ lệ"):
            self.assertIn(f">{group}</h4>", content)
        technical = content[content.index("data-technical-info"):]
        self.assertIn(row.output_snapshot_jsonb["hash"], technical)
        self.assertNotIn(row.output_snapshot_jsonb["hash"], content[:content.index("data-technical-info")])
        self.assertNotIn("Bản ghi #", content)
        self.assertNotIn(" · #", content)
        self.assertIn("data-base-run", content)
        self.assertIn("58.300 VND", content)

    def test_draft_detail_confirms_before_calculation(self):
        row = self.create(code="CONFIRM_UX")
        content = self.client.get(reverse("pricing:scenario_detail", args=[row.pk])).content.decode()
        self.assertIn('id="calculate-scenario-form"', content)
        self.assertIn('hx-disabled-elt="find button"', content)
        self.assertNotIn('hx-disabled-elt="button"', content)
        self.assertIn("$dispatch('open-modal', { id: 'calculate-scenario' })", content)
        self.assertIn("Nhân bản thành kịch bản mới", content)
        self.assertIn('form="calculate-scenario-form"', content)

    def test_list_shows_rounded_cost_and_price_with_currency(self):
        self.calculated(code="LIST_UX")
        response = self.client.get(reverse("pricing:scenario_list"))
        self.assertContains(response, "58.300 VND")
        self.assertContains(response, "89.972 VND")

    def test_fee_rule_form_suggestions_effective_warning_and_confirm(self):
        content = self.client.get(reverse("pricing:channel_fee_rule_create")).content.decode()
        self.assertIn('<datalist id="id_fee_type_suggestions">', content)
        self.assertIn('<option value="COMMISSION">Hoa hồng</option>', content)
        self.assertIn("data-effective-warning", content)
        self.assertIn('id="confirm-effective-title"', content)
        self.assertIn("status === 'EFFECTIVE'", content)
        self.assertNotIn("Mã nghiệp vụ do công ty quy định.", content)
        self.assertNotIn("chưa quyết định thứ tự", content)
        detail = self.client.get(reverse("pricing:channel_fee_rule_detail", args=[self.fee.pk])).content.decode()
        self.assertIn("DIRECT — Kênh trực tiếp · Hoa hồng", detail)
        self.assertIn('data-date-status="', detail)
        # Locked records render read-only without the confirmation wrapper.
        locked = self.client.get(reverse("pricing:channel_fee_rule_edit", args=[self.fee.pk])).content.decode()
        self.assertNotIn("data-effective-warning", locked)


class ComparisonExportTests(TestCase):
    setUpTestData = classmethod(test_comparison.ComparisonTests.setUpTestData.__func__)

    def params(self):
        return {"scenario": [row.pk for row in self.rows], "compare": "1"}

    def test_csv_export_matrix_with_bom_and_bounded_queries(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse("pricing:scenario_compare_export"), self.params())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("attachment", response["Content-Disposition"])
        body = response.content.decode("utf-8")
        self.assertTrue(body.startswith("﻿"))
        self.assertIn("Chỉ tiêu", body)
        self.assertIn("Giá khách trả (gồm thuế)", body)
        self.assertIn("89.972 VND", body)
        self.assertIn("Chênh lệch so với mốc", body)
        self.assertLessEqual(len(queries), 4)
        sql = " ".join(q["sql"].lower() for q in queries)
        for forbidden in ("channel_fee_rule", "tax_rule", "fx_rate", "update ", "insert ", "delete "):
            self.assertNotIn(forbidden, sql)
        self.assertEqual(self.client.get(reverse("pricing:scenario_compare_export"), {"scenario": [self.rows[0].pk]}).status_code, 400)

    def test_csv_cells_that_spreadsheets_would_evaluate_are_kept_as_text(self):
        from .comparison_presentation import csv_safe
        for value, expected in (("=HYPERLINK(1)", "'=HYPERLINK(1)"), ("+1.000 VND", "'+1.000 VND"), ("-2", "'-2"),
                ("@SUM(A1)", "'@SUM(A1)"), ("\tx", "'\tx"), ("−1.000 VND", "−1.000 VND"), ("KB01", "KB01"), (None, "")):
            self.assertEqual(csv_safe(value), expected)
        # Positive deltas ("+... VND") are escaped in the real export too.
        rows = list(csv.reader(io.StringIO(self.client.get(reverse("pricing:scenario_compare_export"), self.params()).content.decode("utf-8-sig"))))
        cells = [cell for row in rows for cell in row]
        self.assertTrue(any(cell.startswith("'+") for cell in cells))
        self.assertFalse(any(cell.startswith(("=", "+", "-", "@")) for cell in cells))

    def test_page_offers_export_print_and_marks_best_and_direction(self):
        response = self.client.get(reverse("pricing:scenario_compare"), self.params())
        content = response.content.decode()
        self.assertIn(reverse("pricing:scenario_compare_export") + "?", content)
        self.assertIn("window.print()", content)
        rows = {r["key"]: r for group in response.context["comparison"]["groups"] for r in group["rows"]}
        self.assertEqual([cell["best"] for cell in rows["profit"]["cells"]], [False, False, True])
        self.assertFalse(any(cell["best"] for cell in rows["gross_price"]["cells"]))
        self.assertEqual(rows["profit"]["cells"][1]["direction"], "up")
        self.assertEqual(rows["profit"]["cells"][1]["tone"], "good")
        self.assertEqual(rows["fees"]["cells"][1]["tone"], "bad")
        self.assertIsNone(rows["gross_price"]["cells"][1]["tone"])
        self.assertIn("data-best", content)
        self.assertIn("Thông tin kỹ thuật", content)
