"""Costing Run UX: failure guidance, result emphasis, unpaginated lines, smart form
defaults and the percent input convention. Stored values and the engine are unchanged."""
from decimal import Decimal
import uuid
from unittest.mock import patch
from django.test import TestCase, override_settings
from django.urls import reverse
from apps.core.models import CostElement, CostingSchemeLine, SupplierPrice
from apps.master_data.access import Workspace
from .presentation import run_error_guides
from .run_forms import RunForm
from .run_services import create_run
from .run_test_data import golden_data, seal, request_data


class RunErrorGuideTests(TestCase):
    def test_known_codes_map_to_title_hint_and_prefilled_fix_link(self):
        guide, = run_error_guides([{"code": "MISSING_PRICE", "stage": "supplier_price", "message": "Không tìm thấy giá nhà cung cấp phù hợp cho vật tư MILK_01 tại ngày 07/10/2026."}])
        self.assertEqual(guide["title"], "Chưa có giá nhà cung cấp phù hợp")
        self.assertIn("tiền tệ", guide["hint"])
        self.assertEqual(guide["url"], reverse("master_data:supplier_price_list") + "?q=MILK_01")
        self.assertTrue(guide["message"].startswith("Không tìm thấy giá"))
        conversion, = run_error_guides([{"code": "MISSING_CONVERSION", "stage": "conversion", "message": "Không tìm thấy quy đổi đơn vị từ Hộp sang Kilôgam cho vật tư SUGAR."}])
        self.assertEqual(conversion["url"], reverse("master_data:uom_conversion_list") + "?q=SUGAR")
        rate, = run_error_guides([{"code": "AMBIGUOUS_RATE", "stage": "resource_rate", "message": "Có nhiều đơn giá nguồn lực MIXER tại ngày tính giá; không có chính sách chọn rate_type."}])
        self.assertEqual(rate["url"], reverse("bom:resource_rate_list") + "?q=MIXER")
        formula, = run_error_guides([{"code": "FORMULA_ERROR", "stage": "formula", "message": "Chia cho 0."}])
        self.assertEqual(formula["url"], reverse("formula_engine:formula_list"))

    def test_source_errors_link_to_the_named_source_and_scheme(self):
        routing, = run_error_guides([{"code": "AMBIGUOUS_SOURCE", "stage": "resolution", "message": "Có nhiều phiên bản quy trình sản xuất phù hợp; chưa có quy tắc chọn nguồn."}])
        self.assertEqual(routing["url"], reverse("bom:routing_list"))
        scheme, = run_error_guides([{"code": "MISSING_SOURCE", "stage": "resolution", "message": "Không tìm thấy phiên bản phương án có hiệu lực tại ngày tính giá."}], scheme_url="/costing/schemes/1/")
        self.assertEqual(scheme["url"], "/costing/schemes/1/")
        bom, = run_error_guides([{"code": "MISSING_SOURCE", "stage": "resolution", "message": "Không tìm thấy định mức nguyên vật liệu có hiệu lực tại ngày tính giá."}])
        self.assertEqual(bom["url"], reverse("bom:bom_list"))

    def test_unknown_codes_fall_back_to_stage_then_generic(self):
        bom, = run_error_guides([{"code": "CONFIGURATION_ERROR", "stage": "bom", "message": "Định mức chưa có thành phần."}])
        self.assertEqual(bom["title"], "Định mức nguyên vật liệu chưa hợp lệ")
        self.assertEqual(bom["url"], reverse("bom:bom_list"))
        unknown, = run_error_guides([{"code": "SOMETHING_NEW", "stage": "elsewhere", "message": "x"}], scheme_url="/s/")
        self.assertEqual(unknown["title"], "Cấu hình hoặc dữ liệu chưa hợp lệ")
        self.assertEqual(unknown["url"], "/s/")
        system, = run_error_guides([{"code": "SYSTEM_ERROR", "stage": "execution", "message": "Đã xảy ra lỗi."}])
        self.assertIsNone(system["url"])
        self.assertEqual(run_error_guides([{}])[0]["title"], "Cấu hình hoặc dữ liệu chưa hợp lệ")
        self.assertEqual(run_error_guides(None), [])


class RunUxTests(TestCase):
    def setUp(self):
        self.data = golden_data()
        self.workspace = Workspace(self.data.company)
        setting = override_settings(DEFAULT_ORGANIZATION_ID=self.data.company.pk)
        setting.enable(); self.addCleanup(setting.disable)

    def run_costing(self, **changes):
        seal(self.data)
        return create_run(workspace=self.workspace, data=request_data(self.data, **changes), idempotency_key=uuid.uuid4())

    def test_failed_run_shows_guidance_link_original_message_and_primary_rerun(self):
        SupplierPrice.objects.filter(pk=self.data.prices[0].pk).update(status="DRAFT")
        run = self.run_costing()
        self.assertEqual(run.run_status, "FAILED")
        response = self.client.get(reverse("costing:run_detail", args=[run.public_id]))
        self.assertContains(response, "Chưa có giá nhà cung cấp phù hợp")
        self.assertContains(response, reverse("master_data:supplier_price_list") + "?q=")
        self.assertContains(response, run.context_jsonb["errors"][0]["message"])
        self.assertContains(response, 'data-error-code="MISSING_PRICE"')
        self.assertContains(response, "Sửa dữ liệu &amp; tính lại")
        self.assertContains(response, reverse("costing:run_rerun", args=[run.public_id]))
        self.assertNotContains(response, "Tạo kịch bản giá bán từ lần tính này")

    def test_locked_run_emphasizes_unit_cost_banner_scenario_link_and_technical_section(self):
        run = self.run_costing()
        self.assertEqual(run.run_status, "LOCKED")
        response = self.client.get(reverse("costing:run_detail", args=[run.public_id]))
        content = response.content.decode()
        self.assertIn("Kết quả đã khóa — không sửa được.", content)
        self.assertIn(reverse("pricing:scenario_create") + f"?base_run={run.public_id}", content)
        self.assertIn('class="ui-metric ui-metric--emphasis" data-metric="per-unit"', content)
        self.assertLess(content.index('data-metric="per-unit"'), content.index('data-metric="total"'))
        self.assertIn("60.000 VND", content)
        technical = content[content.index("data-technical-info"):]
        self.assertIn(str(run.trace_id), technical)
        self.assertNotIn(str(run.trace_id), content[:content.index("data-technical-info")])
        # Label first, code second in the result lines.
        line = run.costingrunline_set.get(line_code="FULL_COST")
        table = content[content.index('id="run-lines-table"'):]
        self.assertIn(f'<span class="font-medium">{line.label}</span><span class="block font-mono text-xs text-slate-500">FULL_COST</span>', table)

    def test_lines_unpaginated_up_to_threshold_then_paginated(self):
        run = self.run_costing()
        url = reverse("costing:run_detail", args=[run.public_id])
        response = self.client.get(url)
        self.assertIsNone(response.context["page_obj"])
        self.assertEqual(len(response.context["lines"]), run.costingrunline_set.count())
        with patch("apps.costing.run_selectors.UNPAGINATED_LINE_LIMIT", 2):
            response = self.client.get(url, {"per_page": 25})
        self.assertIsNotNone(response.context["page_obj"])

    def test_list_shows_currency_rounded_unit_cost(self):
        run = self.run_costing(quantity=Decimal(3))
        response = self.client.get(reverse("costing:run_list"))
        per_unit = Decimal(run.context_jsonb["per_unit"])
        from apps.master_data.presentation import format_money
        self.assertContains(response, f"{format_money(per_unit, 0)} VND")

    def test_form_order_and_smart_defaults(self):
        seal(self.data)
        form = RunForm(workspace=self.workspace, initial={"product": self.data.product.pk, "costing_date": self.data.day})
        self.assertEqual(form.initial["quantity_uom"], self.data.product.costing_uom_id)
        self.assertTrue(form.uom_defaulted)
        self.assertEqual(form.initial["result_currency_code"], "VND")
        self.assertEqual(form.initial["scheme"], self.data.scheme.pk)
        self.assertIsNotNone(form.version)
        self.assertEqual(form.fields["scheme"].help_text, "Chọn phương án tính giá thành. Chỉ hiện các phương án có hiệu lực tại ngày tính giá.")
        page = self.client.get(reverse("costing:run_create")).content.decode()
        order = [page.index(f'name="{name}"') for name in ("product", "sku", "scheme", "costing_date", "quantity", "quantity_uom", "result_currency_code", "run_type")]
        self.assertEqual(order, sorted(order))
        self.assertIn('hx-indicator="#run-options-loading"', page)
        options = self.client.get(reverse("costing:run_options"), {"product": self.data.product.pk, "costing_date": self.data.day.isoformat(), "quantity_uom": ""}, HTTP_HX_REQUEST="true")
        # Fills the unit only if the user has not chosen one yet (no out-of-band overwrite).
        self.assertContains(options, f'data-default-uom="{self.data.product.costing_uom_id}"')
        self.assertNotContains(options, 'id="run-quantity-uom" hx-swap-oob')
        self.assertContains(options, 'id="run-extra-fields" hx-swap-oob="true"')
        signature = options.context["form"].extra_signature
        same = self.client.get(reverse("costing:run_options"), {"product": self.data.product.pk, "costing_date": self.data.day.isoformat(), "extra_signature": signature}, HTTP_HX_REQUEST="true")
        self.assertNotContains(same, 'id="run-extra-fields"')

    def test_configuration_message_says_none_and_links_versions(self):
        seal(self.data)
        early = self.data.scheme_version.effective_from.replace(year=2020)
        form = RunForm({"product": self.data.product.pk, "scheme": self.data.scheme.pk, "costing_date": early.isoformat()}, workspace=self.workspace)
        self.assertIn("chưa có phiên bản đang hiệu lực", form.configuration_message)
        self.assertEqual(form.configuration_url, reverse("costing:scheme_version_list", args=[self.data.scheme.pk]))

    def test_percent_manual_input_typed_as_percent_engine_receives_ratio(self):
        element = CostElement.objects.create(organization=self.data.company, code="DISCOUNT_PCT", name="Tỷ lệ chiết khấu", value_type="PERCENT",
            default_source_mode="MANUAL", accounting_scope="ANALYTICS", cost_scope="ANALYTICS")
        CostingSchemeLine.objects.create(scheme_version=self.data.scheme_version, cost_element=element, line_code="DISCOUNT_PCT", label="Tỷ lệ chiết khấu",
            line_type="INFO", source_mode="MANUAL", display_order=95, cost_scope="ANALYTICS")
        seal(self.data)
        values = {"product": self.data.product.pk, "sku": self.data.sku.pk, "scheme": self.data.scheme.pk, "costing_date": self.data.day.isoformat(), "quantity": "1",
            "quantity_uom": self.data.box.pk, "result_currency_code": "VND", "run_type": "STANDARD", "packaging_quantity": "1", "packaging_uom": self.data.box.pk, "idempotency_key": str(uuid.uuid4())}
        form = RunForm(values, workspace=self.workspace)
        name = next(field for _, field, kind in form.manual_rows if kind == "PERCENT")
        self.assertEqual(form.fields[name].label, "Tỷ lệ chiết khấu")
        self.assertIn("DISCOUNT_PCT", form.fields[name].widget.attrs["title"])
        form = RunForm(values | {name: "10"}, workspace=self.workspace)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["manual"]["DISCOUNT_PCT"], Decimal("0.1"))
        response = self.client.post(reverse("costing:run_create"), values | {name: "10"})
        self.assertEqual(response.status_code, 302)
        from apps.core.models import CostingRun
        run = CostingRun.objects.get(organization=self.data.company, idempotency_key=values["idempotency_key"])
        self.assertEqual(run.run_status, "LOCKED", run.context_jsonb)
        self.assertEqual(run.context_jsonb["request"]["manual"], {"DISCOUNT_PCT": "0.1"})
        self.assertEqual(run.costingrunline_set.get(line_code="DISCOUNT_PCT").percent_value, Decimal("0.1"))
        self.assertEqual(run.full_cost, Decimal(60000))
        rerun = self.client.get(reverse("costing:run_rerun", args=[run.public_id]))
        self.assertEqual(Decimal(str(rerun.context["form"][name].value())), Decimal(10))
