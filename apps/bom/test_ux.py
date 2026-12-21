"""UX improvements for BOM / packaging / routing / resources / overhead screens (agent B1)."""
import re
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

from django.db import connection
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.core.models import (AllocationRule, CostPool, Formula, Item, Organization, PackagingConfig, PackagingConfigVersion,
    PackagingLine, Product, Recipe, RecipeLine, RecipeVersion, Resource, ResourceRate, Routing, RoutingOperation, RoutingVersion,
    Currency, Uom, UomCategory, UomConversion, WorkCenter)
from apps.master_data.access import INTERNAL_ACCESS, Workspace
from apps.master_data.presentation import format_number
from . import packaging_views, views
from .forms import RecipeLineForm


class BomUxTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Organization.objects.create(code="UX_COMPANY", name="Công ty")
        mass = UomCategory.objects.create(code="MASS", name="Khối lượng", dimension_code="MASS")
        count = UomCategory.objects.create(code="COUNT", name="Số lượng", dimension_code="COUNT")
        cls.kg = Uom.objects.create(category=mass, code="KG", name="Kilôgam", symbol="kg")
        cls.g = Uom.objects.create(category=mass, code="G", name="Gam", symbol="g")
        cls.ton = Uom.objects.create(category=mass, code="T", name="Tấn", symbol="t")
        cls.pc = Uom.objects.create(category=count, code="PC", name="Cái", symbol="cái")
        cls.today = timezone.localdate()
        UomConversion.objects.create(organization=cls.company, from_uom=cls.g, to_uom=cls.kg, factor=Decimal("0.001"), effective_from=cls.today - timedelta(days=5))
        cls.item = Item.objects.create(organization=cls.company, code="COFFEE", name="Cà phê", item_type="RAW_MATERIAL", base_uom=cls.kg)
        cls.box = Item.objects.create(organization=cls.company, code="BOX", name="Hộp", item_type="PACKAGING", base_uom=cls.pc)
        cls.product = Product.objects.create(organization=cls.company, code="CAP", name="Cappuccino", costing_uom=cls.kg)
        cls.recipe = Recipe.objects.create(organization=cls.company, product=cls.product, code="BOM_CAP", name="Định mức")
        cls.v1 = RecipeVersion.objects.create(recipe=cls.recipe, version_no=1, output_qty=100, output_uom=cls.kg, yield_rate=Decimal("0.98"),
            status="EFFECTIVE", effective_from=cls.today - timedelta(days=10), effective_to=cls.today + timedelta(days=30))
        cls.v2 = RecipeVersion.objects.create(recipe=cls.recipe, version_no=2, output_qty=100, output_uom=cls.kg, yield_rate=Decimal("0.98"))
        cls.line = RecipeLine.objects.create(recipe_version=cls.v2, component_item=cls.item, qty=Decimal("0.40000001"), uom=cls.kg,
            scrap_rate=Decimal("0.02"), display_order=10)
        routing = Routing.objects.create(organization=cls.company, product=cls.product, code="RT_CAP", name="Quy trình")
        cls.routing_version = RoutingVersion.objects.create(routing=routing, version_no=1)
        RoutingOperation.objects.create(routing_version=cls.routing_version, sequence_no=10, operation_code="MIX_1", operation_name="Trộn")

    def setUp(self):
        config = override_settings(DEFAULT_ORGANIZATION_ID=self.company.pk)
        config.enable()
        self.addCleanup(config.disable)

    def detail(self, version):
        return reverse("bom:bom_version_detail", args=[self.recipe.pk, version.pk])

    def test_list_effective_version_column_and_query_bound(self):
        response = self.client.get(reverse("bom:bom_list"))
        self.assertContains(response, "Phiên bản đang hiệu lực")
        self.assertContains(response, f'href="{self.detail(self.v1)}" class="text-brand-700 hover:underline" data-effective-version>v1</a>')
        record = response.context["records"][0]
        self.assertEqual((record.latest_version_no, record.effective_version_no), (2, 1))
        # The cell shows the effective version's own period (regression: dates were blank / "Không giới hạn").
        period = f'{self.v1.effective_from:%d/%m/%Y} → {self.v1.effective_to:%d/%m/%Y}'
        self.assertContains(response, period)

        def count():
            with CaptureQueriesContext(connection) as captured:
                self.assertEqual(self.client.get(reverse("bom:bom_list")).status_code, 200)
            return len(captured)
        initial = count()
        for index in range(5):
            recipe = Recipe.objects.create(organization=self.company, product=self.product, code=f"BOM_{index}", name="Khác")
            RecipeVersion.objects.create(recipe=recipe, version_no=1, output_qty=1, output_uom=self.kg, status="EFFECTIVE", effective_from=self.today)
        self.assertEqual(count(), initial)

    def test_expired_or_draft_only_shows_dash(self):
        other = Recipe.objects.create(organization=self.company, product=self.product, code="BOM_DRAFT", name="Nháp")
        RecipeVersion.objects.create(recipe=other, version_no=1, output_qty=1, output_uom=self.kg, effective_from=self.today)
        expired = Recipe.objects.create(organization=self.company, product=self.product, code="BOM_OLD", name="Hết kỳ")
        RecipeVersion.objects.create(recipe=expired, version_no=1, output_qty=1, output_uom=self.kg, status="EFFECTIVE",
            effective_from=self.today - timedelta(days=20), effective_to=self.today - timedelta(days=1))
        records = {record.code: record for record in self.client.get(reverse("bom:bom_list")).context["records"]}
        self.assertIsNone(records["BOM_DRAFT"].effective_pk)
        self.assertIsNone(records["BOM_OLD"].effective_pk)

    def test_switcher_and_non_effective_banner(self):
        draft = self.client.get(self.detail(self.v2))
        self.assertContains(draft, "data-version-banner")
        self.assertContains(draft, "Bạn đang xem phiên bản Nháp v2; phiên bản đang hiệu lực là")
        self.assertContains(draft, f'<a href="{self.detail(self.v1)}" class="font-semibold underline">v1 →</a>', html=False)
        self.assertContains(draft, "data-version-switcher")
        self.assertContains(draft, "Đang áp dụng hôm nay")
        default = self.client.get(reverse("bom:bom_detail", args=[self.recipe.pk]))
        self.assertEqual(default.context["version"], self.v2)  # default stays the latest version
        effective = self.client.get(self.detail(self.v1))
        self.assertNotContains(effective, "data-version-banner")

    def test_locked_notice_has_copy_action_and_delete_sits_with_version(self):
        response = self.client.get(self.detail(self.v1))
        content = response.content.decode()
        notice = content[content.index("data-locked-notice"):]
        self.assertIn("Phiên bản đã được chốt.", notice[:400])
        copy = reverse("bom:bom_version_create", args=[self.recipe.pk]) + f"?source={self.v1.pk}"
        self.assertIn(f'href="{copy}"', notice[:800])
        self.assertIn("Tạo phiên bản mới từ phiên bản 1", notice[:1200])
        # The single copy link for a locked version lives in the notice, not also in the header nav.
        self.assertEqual(content.count("Tạo phiên bản mới từ phiên bản 1"), 1)

    def test_version_rows_copy_aria_matches_visible_text(self):
        response = self.client.get(reverse("bom:bom_version_list", args=[self.recipe.pk]))
        self.assertContains(response, 'aria-label="Tạo phiên bản mới từ phiên bản 1"')
        self.assertNotContains(response, "Sao chép phiên bản")
        self.assertContains(response, "Trạng thái phiên bản")

    def test_delete_panel_focuses_cancel_first(self):
        url = reverse("bom:bom_line_remove", args=[self.recipe.pk, self.v2.pk, self.line.pk])
        content = self.client.get(url, HTTP_HX_REQUEST="true").content.decode()
        cancel = re.search(r"<button[^>]*>Hủy</button>", content).group(0)
        self.assertIn("autofocus", cancel)
        self.assertLess(content.index(cancel), content.index("Xác nhận xóa"))
        confirm = re.search(r"<button[^>]*>(?:(?!</button>).)*Xác nhận xóa</button>", content, re.S).group(0)
        self.assertNotIn("autofocus", confirm)
        self.assertIn('id="bom-line-drawer-title"', content)
        # Full-page fallback: the cancel link is focused, not the destructive button.
        page = self.client.get(url).content.decode()
        self.assertRegex(page, r'<a href="[^"]+" class="ui-button ui-button--secondary" autofocus')

    def test_line_editor_drawer_order_suggestion_and_datalist(self):
        response = self.client.get(reverse("bom:bom_line_create", args=[self.recipe.pk, self.v2.pk]), HTTP_HX_REQUEST="true")
        self.assertContains(response, "max-w-4xl")  # wide drawer for the two-column form
        self.assertEqual(response.context["form"]["display_order"].value(), 20)
        self.assertContains(response, '<datalist id="bom-operation-codes"><option value="MIX_1"></option></datalist>', html=False)
        self.assertContains(response, 'list="bom-operation-codes"')
        self.assertContains(response, 'id="line-uom-field"')

    def test_unit_filter_endpoint_defaults_to_base_unit(self):
        url = reverse("bom:bom_line_units", args=[self.recipe.pk, self.v2.pk])
        response = self.client.get(url, {"component_item": self.item.pk, "uom": self.pc.pk}, HTTP_HX_REQUEST="true")
        self.assertEqual(set(response.context["field"].field.queryset), {self.kg, self.g})
        self.assertContains(response, f'<option value="{self.kg.pk}" selected>', html=False)
        self.assertNotContains(response, f'value="{self.ton.pk}"')
        self.assertNotContains(response, f'value="{self.pc.pk}"')
        self.assertEqual(self.client.get(url, {"component_item": self.item.pk}).status_code, 302)  # not HTMX → back to the version
        # Edit form shows only the item's units; POST validation still uses the full list (messages unchanged).
        form = RecipeLineForm(workspace=Workspace(self.company), version=self.v2, instance=self.line)
        self.assertEqual(set(form.fields["uom"].queryset), {self.kg, self.g})
        bound = RecipeLineForm({"component_item": self.item.pk, "qty": "1", "uom": self.ton.pk, "scrap_rate": "0", "display_order": "1"},
            workspace=Workspace(self.company), version=self.v2)
        self.assertFalse(bound.is_valid())
        self.assertIn("không tìm thấy quy đổi đơn vị phù hợp", " ".join(bound.errors["uom"]))
        self.assertIn(self.ton, set(bound.fields["uom"].queryset))  # submitted value kept visible

    def test_required_quantity_mirrors_engine_formula(self):
        response = self.client.get(self.detail(self.v2))
        line = response.context["lines"][0]
        expected = (Decimal("0.40000001") / Decimal("0.98") / (Decimal(1) - Decimal("0.02"))).quantize(Decimal("0.00000001"))
        self.assertEqual(line.required_qty, expected)
        self.assertContains(response, "SL cần gồm hao hụt")
        self.assertContains(response, format_number(expected))

    def test_permission_flags_hide_actions(self):
        denied = replace(INTERNAL_ACCESS, can_edit_bom_version=False, can_create_bom_version=False, can_create_bom_line=False,
            can_edit_bom_line=False, can_delete_bom_line=False, can_edit_bom=False)
        request = RequestFactory().get(self.detail(self.v2))
        request._costing_workspace = Workspace(self.company, denied)
        content = views.bom_version_detail(request, self.recipe.pk, self.v2.pk).content.decode()
        for text in ("Chỉnh sửa phiên bản", "+ Thêm thành phần", "Kích hoạt phiên bản", "Chỉnh sửa thông tin định mức", "Tạo phiên bản mới từ phiên bản"):
            self.assertNotIn(text, content)
        self.assertNotIn(reverse("bom:bom_line_edit", args=[self.recipe.pk, self.v2.pk, self.line.pk]), content)
        allowed = self.client.get(self.detail(self.v2)).content.decode()
        for text in ("Chỉnh sửa phiên bản", "+ Thêm thành phần", "Kích hoạt phiên bản"):
            self.assertIn(text, allowed)

    def test_date_status_uses_neutral_badge_and_labels(self):
        response = self.client.get(reverse("bom:bom_version_list", args=[self.recipe.pk]))
        self.assertContains(response, 'data-date-status="EFFECTIVE"')
        self.assertContains(response, "Trong kỳ hiệu lực")
        self.assertNotContains(response, 'data-status="UNDATED"')
        options = dict(dict((entry["name"], entry["choices"]) for entry in self.client.get(reverse("bom:bom_list")).context["filter_options"])["effective"])
        self.assertEqual(options["FUTURE"], "Chưa tới kỳ")


class PackagingUxTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Organization.objects.create(code="UX_PACK", name="Công ty")
        count = UomCategory.objects.create(code="COUNT", name="Số lượng", dimension_code="COUNT")
        cls.pc = Uom.objects.create(category=count, code="PC", name="Cái", symbol="cái")
        cls.ct = Uom.objects.create(category=count, code="CT", name="Thùng", symbol="thùng")
        cls.pack = Uom.objects.create(category=count, code="PK", name="Gói", symbol="gói")
        cls.today = timezone.localdate()
        UomConversion.objects.create(organization=cls.company, from_uom=cls.ct, to_uom=cls.pc, factor=12, effective_from=cls.today - timedelta(days=5))
        cls.box = Item.objects.create(organization=cls.company, code="BOX", name="Hộp", item_type="PACKAGING", base_uom=cls.pc)
        cls.raw = Item.objects.create(organization=cls.company, code="RAW", name="Nguyên liệu", item_type="RAW_MATERIAL", base_uom=cls.pc)
        product = Product.objects.create(organization=cls.company, code="CAP", name="Cappuccino", costing_uom=cls.pc)
        cls.config = PackagingConfig.objects.create(organization=cls.company, product=product, code="PACK", name="Bao bì")
        cls.v1 = PackagingConfigVersion.objects.create(packaging_config=cls.config, version_no=1, status="EFFECTIVE", effective_from=cls.today)
        cls.v2 = PackagingConfigVersion.objects.create(packaging_config=cls.config, version_no=2)
        cls.line = PackagingLine.objects.create(packaging_config_version=cls.v2, packaging_item=cls.box, qty=1, uom=cls.pc, level_code="PRIMARY", display_order=30)

    def setUp(self):
        config = override_settings(DEFAULT_ORGANIZATION_ID=self.company.pk)
        config.enable()
        self.addCleanup(config.disable)

    def test_list_effective_version_and_banner(self):
        record = self.client.get(reverse("bom:packaging_list")).context["records"][0]
        self.assertEqual(record.effective_version_no, 1)
        detail = self.client.get(reverse("bom:packaging_version_detail", args=[self.config.pk, self.v2.pk]))
        self.assertContains(detail, "phiên bản đang hiệu lực là")
        locked = self.client.get(reverse("bom:packaging_version_detail", args=[self.config.pk, self.v1.pk]))
        self.assertContains(locked, "data-locked-notice")
        self.assertContains(locked, reverse("bom:packaging_version_create", args=[self.config.pk]) + f"?source={self.v1.pk}")

    def test_line_form_groups_items_filters_units_and_suggests_order(self):
        response = self.client.get(reverse("bom:packaging_line_create", args=[self.config.pk, self.v2.pk]), HTTP_HX_REQUEST="true")
        self.assertContains(response, '<optgroup label="Bao bì">', html=False)
        self.assertContains(response, '<optgroup label="Nguyên liệu">', html=False)
        self.assertEqual(response.context["form"]["display_order"].value(), 40)
        self.assertContains(response, "max-w-4xl")
        units = self.client.get(reverse("bom:packaging_line_units", args=[self.config.pk, self.v2.pk]), {"packaging_item": self.box.pk}, HTTP_HX_REQUEST="true")
        self.assertEqual(set(units.context["field"].field.queryset), {self.pc, self.ct})
        self.assertContains(units, f'<option value="{self.pc.pk}" selected>', html=False)

    def test_permission_flags_hide_line_actions(self):
        denied = replace(INTERNAL_ACCESS, can_create_packaging_line=False, can_edit_packaging_line=False, can_delete_packaging_line=False,
            can_edit_packaging_version=False, can_create_packaging_assignment=False)
        request = RequestFactory().get("/")
        request._costing_workspace = Workspace(self.company, denied)
        content = packaging_views.packaging_version_detail(request, self.config.pk, self.v2.pk).content.decode()
        for text in ("+ Thêm thành phần", "Kích hoạt phiên bản", "+ Gán SKU", "Chỉnh sửa phiên bản"):
            self.assertNotIn(text, content)


class RoutingAndCatalogUxTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Organization.objects.create(code="UX_ROUTING", name="Công ty")
        time = UomCategory.objects.create(code="TIME", name="Thời gian", dimension_code="TIME")
        mass = UomCategory.objects.create(code="MASS", name="Khối lượng", dimension_code="MASS")
        cls.minute = Uom.objects.create(category=time, code="MIN", name="Phút", symbol="phút")
        cls.kg = Uom.objects.create(category=mass, code="KG", name="Kilôgam", symbol="kg")
        cls.today = timezone.localdate()
        product = Product.objects.create(organization=cls.company, code="CAP", name="Cappuccino", costing_uom=cls.kg)
        cls.routing = Routing.objects.create(organization=cls.company, product=product, code="RT", name="Quy trình")
        cls.v1 = RoutingVersion.objects.create(routing=cls.routing, version_no=1, effective_from=cls.today)
        RoutingOperation.objects.create(routing_version=cls.v1, sequence_no=10, operation_code="MIX", operation_name="Trộn",
            run_time=30, time_uom=cls.minute, quantity_basis=100, quantity_uom=cls.kg)
        RoutingVersion.objects.filter(pk=cls.v1.pk).update(status="EFFECTIVE")
        cls.center = WorkCenter.objects.create(organization=cls.company, code="WC", name="Xưởng")
        cls.currency = Currency.objects.create(code="VND", name="Đồng")
        cls.resource = Resource.objects.create(organization=cls.company, code="MIXER", name="Máy trộn", resource_type="MACHINE", work_center=cls.center, is_active=False)
        cls.rate = ResourceRate.objects.create(organization=cls.company, resource=cls.resource, rate_type="MACHINE_HOUR", amount=100, currency_code=cls.currency,
            per_uom=cls.minute, effective_from=cls.today - timedelta(days=1), status="RETIRED")
        cls.pool = CostPool.objects.create(organization=cls.company, code="FACTORY", name="Nhà máy", pool_type="OTHER", is_active=False)
        cls.formula = Formula.objects.create(organization=cls.company, code="ALLOC_F", name="Công thức phân bổ")
        cls.rule = AllocationRule.objects.create(organization=cls.company, pool=cls.pool, code="RULE", name="Quy tắc", basis_type="KG",
            formula_code="ALLOC_F", effective_from=cls.today, status="RETIRED")

    def setUp(self):
        config = override_settings(DEFAULT_ORGANIZATION_ID=self.company.pk)
        config.enable()
        self.addCleanup(config.disable)

    def test_routing_list_links_code_and_effective_version(self):
        response = self.client.get(reverse("bom:routing_list"))
        self.assertContains(response, f'<a href="{reverse("bom:routing_detail", args=[self.routing.pk])}" class="text-brand-700 hover:underline">RT</a>', html=False)
        self.assertEqual(response.context["records"][0].effective_version_no, 1)
        versions = self.client.get(reverse("bom:routing_version_list", args=[self.routing.pk]))
        self.assertContains(versions, reverse("bom:routing_version_create", args=[self.routing.pk]) + f"?source={self.v1.pk}")
        detail = self.client.get(reverse("bom:routing_version_detail", args=[self.routing.pk, self.v1.pk]))
        self.assertContains(detail, "30 <span")  # run time merged with its unit and basis
        self.assertContains(detail, " / 100 ")
        self.assertContains(detail, "data-locked-notice")

    def test_retired_rate_and_rule_hide_date_badge_and_explain_hidden_actions(self):
        rates = self.client.get(reverse("bom:resource_rate_list"))
        self.assertNotContains(rates, 'data-date-status=')
        self.assertContains(rates, reverse("bom:resource_rate_detail", args=[self.rate.pk]))
        rate = self.client.get(reverse("bom:resource_rate_detail", args=[self.rate.pk]))
        self.assertContains(rate, "Không áp dụng (đã ngừng hiệu lực)")
        resource = self.client.get(reverse("bom:resource_detail", args=[self.resource.pk]))
        self.assertContains(resource, "Nguồn lực đã ngừng hoạt động nên không thể thêm đơn giá.")
        rule = self.client.get(reverse("bom:allocation_rule_detail", args=[self.rule.pk]))
        self.assertContains(rule, "Không áp dụng (đã ngừng hiệu lực)")
        self.assertContains(rule, f'href="{reverse("formula_engine:formula_detail", args=[self.formula.pk])}"')
        self.assertNotContains(rule, "màn hình không thực hiện phân bổ")
        pool = self.client.get(reverse("bom:cost_pool_detail", args=[self.pool.pk]))
        self.assertContains(pool, "Nhóm chi phí đã ngừng hoạt động nên không thể thêm quy tắc phân bổ.")
        self.assertContains(self.client.get(reverse("bom:cost_pool_list")), reverse("bom:cost_pool_detail", args=[self.pool.pk]))

    def test_allocation_rule_form_suggests_formula_codes(self):
        response = self.client.get(reverse("bom:allocation_rule_create"))
        self.assertContains(response, 'list="allocation-formula-codes"')
        self.assertContains(response, '<datalist id="allocation-formula-codes"><option value="ALLOC_F"></option></datalist>', html=False)

    def test_work_center_shows_resource_cap(self):
        for index in range(11):
            Resource.objects.create(organization=self.company, code=f"R{index:02}", name="Nguồn lực", resource_type="LABOR", work_center=self.center)
        response = self.client.get(reverse("bom:work_center_detail", args=[self.center.pk]))
        self.assertContains(response, "Hiển thị 10 nguồn lực đầu tiên")
        self.assertContains(response, "(12)")
        self.assertContains(response, "Xem tất cả →")
