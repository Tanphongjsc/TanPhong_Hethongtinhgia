"""UX improvements on master data pages: prefill/copy, warnings, related tables,
readable labels and save-and-add. Business rules and stored values are unchanged."""
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.messages import get_messages
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.core.models import CostElement, Currency, Item, Organization, Supplier, SupplierPrice, Uom, UomCategory, UomConversion
from .access import INTERNAL_ACCESS, Workspace
from .deletion import label_record
from .forms import CostElementForm, UomCategoryForm, UomConversionForm
from . import selectors


class CatalogUxTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Organization.objects.create(code="UX_CO", name="Công ty UX")
        cls.other = Organization.objects.create(code="UX_OTHER", name="Công ty khác")
        cls.vnd = Currency.objects.create(code="VND", name="Đồng Việt Nam", decimal_places=0)
        cls.usd = Currency.objects.create(code="USD", name="Đô la Mỹ", decimal_places=2)
        cls.count = UomCategory.objects.create(code="COUNT", name="Số lượng", dimension_code="COUNT")
        cls.mass = UomCategory.objects.create(code="MASS", name="Khối lượng", dimension_code="MASS")
        cls.carton = Uom.objects.create(category=cls.count, code="THUNG", name="Thùng", symbol="thùng")
        cls.bottle = Uom.objects.create(category=cls.count, code="CHAI", name="Chai", symbol="chai")
        cls.kg = Uom.objects.create(category=cls.mass, code="KG", name="Kilôgam", symbol="kg")
        cls.item = Item.objects.create(organization=cls.company, code="ITEM01", name="Đường tinh luyện", item_type="RAW_MATERIAL", base_uom=cls.kg)
        cls.other_item = Item.objects.create(organization=cls.other, code="SECRET", name="Vật tư khác", item_type="RAW_MATERIAL", base_uom=cls.kg)
        cls.supplier = Supplier.objects.create(organization=cls.company, code="SUP01", name="Nhà cung cấp một", default_currency_code=cls.usd)
        cls.other_supplier = Supplier.objects.create(organization=cls.other, code="SUP_X", name="Nhà cung cấp khác")
        cls.today = timezone.localdate()
        cls.price = SupplierPrice.objects.create(organization=cls.company, supplier=cls.supplier, item=cls.item, price_uom=cls.kg,
            currency_code=cls.vnd, min_qty=Decimal("5"), unit_price=Decimal("1250000"), tax_rate=Decimal("0.1"),
            tax_recoverable_ratio=Decimal("0.5"), source_type="QUOTE", source_reference="BG-01",
            effective_from=date(2026, 3, 1), status="EFFECTIVE")
        cls.foreign_price = SupplierPrice.objects.create(organization=cls.other, supplier=cls.other_supplier, item=cls.other_item,
            price_uom=cls.kg, currency_code=cls.vnd, unit_price=1, effective_from=cls.today)
        cls.conversion = UomConversion.objects.create(organization=cls.company, from_uom=cls.carton, to_uom=cls.bottle,
            factor=Decimal("24"), effective_from=date(2026, 1, 1))
        cls.shared = UomConversion.objects.create(organization=None, from_uom=cls.bottle, to_uom=cls.carton,
            factor=Decimal("0.041666666667"), effective_from=date(2026, 1, 1))

    def setUp(self):
        company = override_settings(DEFAULT_ORGANIZATION_ID=self.company.pk)
        company.enable()
        self.addCleanup(company.disable)

    def url(self, name, *args):
        return reverse(f"master_data:{name}", args=args)

    # Supplier price: EFFECTIVE warning and "Tạo giá kỳ mới".
    def test_effective_price_shows_amber_warning_and_copy_action(self):
        detail = self.client.get(self.url("supplier_price_detail", self.price.pk))
        self.assertContains(detail, "data-effective-price-warning")
        self.assertContains(detail, "Giá đang được dùng để tính giá thành")
        copy_url = f'{self.url("supplier_price_create")}?copy_from={self.price.pk}'
        self.assertContains(detail, f'href="{copy_url}"')
        self.assertContains(detail, "Tạo giá kỳ mới")
        self.assertNotContains(detail, 'id="activate-supplier-price-form"')
        self.assertContains(detail, "SUP01 / ITEM01")  # Breadcrumb/title use readable codes.
        form = self.client.get(self.url("supplier_price_edit", self.price.pk))
        self.assertContains(form, "data-form-warning")
        self.assertContains(form, "Sửa giá này sẽ thay đổi lịch sử")
        self.assertContains(form, copy_url)

    def test_draft_price_has_single_primary_activation_action(self):
        SupplierPrice.objects.filter(pk=self.price.pk).update(status="DRAFT")
        response = self.client.get(self.url("supplier_price_detail", self.price.pk))
        self.assertIsNone(response.context["primary_action_url"])  # No competing header action.
        detail = response.content.decode()
        actions = detail[detail.index('id="activate-supplier-price-form"'):detail.index('activate-supplier-price-title')]
        self.assertEqual(actions.count("ui-button--primary"), 1, "Kích hoạt giá is the only primary action")
        self.assertRegex(actions, r'(?s)ui-button--primary">.{0,300}Kích hoạt giá')
        self.assertRegex(actions, r'(?s)ui-button--secondary">.{0,300}Chỉnh sửa')
        self.assertNotIn("Tạo giá kỳ mới", detail)
        self.assertNotIn("data-effective-price-warning", detail)

    def test_copy_from_prefills_new_draft_without_saving(self):
        before = SupplierPrice.objects.count()
        with CaptureQueriesContext(connection):
            response = self.client.get(self.url("supplier_price_create"), {"copy_from": self.price.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(SupplierPrice.objects.count(), before)
        form = response.context["form"]
        self.assertEqual(form["supplier"].value(), self.supplier.pk)
        self.assertEqual(form["item"].value(), self.item.pk)
        self.assertEqual(form["price_uom"].value(), self.kg.pk)
        self.assertEqual(form["currency_code"].value(), "VND")
        self.assertEqual(form["unit_price"].value(), Decimal("1250000"))
        self.assertEqual(form["source_type"].value(), "QUOTE")
        self.assertEqual(form["effective_from"].value(), max(self.today, date(2026, 3, 2)))
        self.assertIsNone(form["effective_to"].value())
        self.assertContains(response, 'name="tax_rate" value="10"')
        self.assertContains(response, 'name="tax_recoverable_ratio" value="50"')
        self.assertContains(response, "Tạo giá kỳ mới từ giá SUP01 / ITEM01")
        self.assertContains(response, "không có ngày kết thúc")
        self.assertNotContains(response, 'name="status"')

    def test_copy_from_starts_after_old_end_date_and_saves_draft(self):
        SupplierPrice.objects.filter(pk=self.price.pk).update(effective_to=date(2026, 6, 30))
        form = self.client.get(self.url("supplier_price_create"), {"copy_from": self.price.pk}).context["form"]
        self.assertEqual(form["effective_from"].value(), date(2026, 7, 1))
        data = {name: form[name].value() for name in ("supplier", "item", "price_uom", "currency_code", "min_qty", "unit_price", "source_type", "source_reference")}
        data.update(tax_rate="10", tax_recoverable_ratio="50", effective_from="2026-07-01", unit_price="1300000")
        response = self.client.post(self.url("supplier_price_create"), data)
        self.assertEqual(response.status_code, 302)
        saved = SupplierPrice.objects.filter(organization=self.company).exclude(pk=self.price.pk).get()
        self.assertEqual((saved.status, saved.tax_rate, saved.unit_price), ("DRAFT", Decimal("0.1"), Decimal("1300000")))
        self.price.refresh_from_db()
        self.assertEqual((self.price.status, self.price.unit_price), ("EFFECTIVE", Decimal("1250000")))

    def test_copy_from_is_company_scoped_and_validated(self):
        for value in (self.foreign_price.pk, "abc", "0", "-1", "9" * 30, 999999):
            with self.subTest(value=value):
                self.assertEqual(self.client.get(self.url("supplier_price_create"), {"copy_from": value}).status_code, 404)

    def test_supplier_preselect_prefills_default_currency_and_ignores_foreign_ids(self):
        form = self.client.get(self.url("supplier_price_create"), {"supplier": self.supplier.pk, "item": self.item.pk}).context["form"]
        self.assertEqual((form["supplier"].value(), form["currency_code"].value(), form["item"].value()), (self.supplier.pk, "USD", self.item.pk))
        response = self.client.get(self.url("supplier_price_create"), {"supplier": self.other_supplier.pk, "item": self.other_item.pk})
        self.assertIsNone(response.context["form"]["supplier"].value())
        self.assertNotContains(response, self.other_item.name)
        self.assertNotContains(response, f'value="{self.other_item.pk}" selected')

    def test_save_and_add_another_returns_to_prefilled_create_form(self):
        data = dict(supplier=self.supplier.pk, item=self.item.pk, price_uom=self.kg.pk, currency_code="VND", min_qty="0",
            unit_price="1000", tax_rate="", tax_recoverable_ratio="100", effective_from="2027-01-01", _addanother="1")
        response = self.client.post(self.url("supplier_price_create"), data)
        self.assertRedirects(response, f'{self.url("supplier_price_create")}?supplier={self.supplier.pk}', fetch_redirect_response=False)
        page = self.client.get(response.url)
        self.assertContains(page, "Đã tạo giá nhà cung cấp. Tiếp tục thêm giá mới.")
        self.assertEqual(page.context["form"]["supplier"].value(), self.supplier.pk)
        self.assertContains(page, 'name="_addanother"')
        self.assertNotContains(self.client.get(self.url("supplier_price_edit", self.price.pk)), 'name="_addanother"')

    def test_overlap_warning_on_save_activation_and_detail_without_blocking(self):
        data = dict(supplier=self.supplier.pk, item=self.item.pk, price_uom=self.kg.pk, currency_code="VND", min_qty="5",
            unit_price="1300000", tax_rate="", tax_recoverable_ratio="100", effective_from="2026-04-01")
        response = self.client.post(self.url("supplier_price_create"), data)
        self.assertEqual(response.status_code, 302)
        warnings = [str(message) for message in get_messages(response.wsgi_request) if message.level_tag == "warning"]
        self.assertEqual(len(warnings), 1)
        self.assertIn("SUP01 / ITEM01 — 1.250.000 VND / kg, 01/03/2026 – không giới hạn", warnings[0])
        self.assertIn('"nhiều giá phù hợp"', warnings[0])
        self.assertIn("nếu kích hoạt, giá này sẽ trùng kỳ", warnings[0])  # Still a draft: future tense.
        new = SupplierPrice.objects.get(unit_price=Decimal("1300000"))
        self.assertContains(self.client.get(self.url("supplier_price_detail", new.pk)), "Nếu kích hoạt, giá này sẽ trùng kỳ với giá đang hiệu lực khác")
        response = self.client.post(self.url("supplier_price_activate", new.pk), follow=True)
        new.refresh_from_db()
        self.assertEqual(new.status, "EFFECTIVE")  # Informational only: no new rule.
        self.assertContains(response, "Đã kích hoạt giá nhà cung cấp.")
        self.assertContains(response, "Lưu ý: giá này trùng kỳ hiệu lực")
        self.assertContains(response, "nhiều giá phù hợp")
        self.assertContains(self.client.get(self.url("supplier_price_detail", new.pk)), "Trùng kỳ với giá đang hiệu lực khác")

    def test_overlap_mirrors_price_resolver_selection(self):
        # Resolver keys: company + item + currency + EFFECTIVE + active supplier + dated();
        # any supplier, UoM or min_qty still matches once the quantity reaches both minimums.
        second = Supplier.objects.create(organization=self.company, code="SUP02", name="Nhà cung cấp hai")
        def candidate(**changes):
            values = dict(organization=self.company, supplier=second, item=self.item, price_uom=self.bottle, currency_code=self.vnd,
                min_qty=Decimal("1000"), unit_price=Decimal("1"), effective_from=date(2026, 4, 1))
            values.update(changes)
            return SupplierPrice(**values)
        with self.assertNumQueries(2):
            self.assertEqual(selectors.overlapping_effective_prices(candidate()), [self.price])
        for changes in ({"currency_code": self.usd}, {"effective_from": date(2025, 1, 1), "effective_to": date(2026, 2, 28)}):
            with self.subTest(changes=changes):
                self.assertEqual(selectors.overlapping_effective_prices(candidate(**changes)), [])
        self.assertEqual(selectors.overlapping_effective_prices(candidate(effective_from=date(2026, 1, 1), effective_to=date(2026, 3, 1))), [self.price])
        SupplierPrice.objects.filter(pk=self.price.pk).update(status="DRAFT")
        self.assertEqual(selectors.overlapping_effective_prices(candidate()), [])
        SupplierPrice.objects.filter(pk=self.price.pk).update(status="EFFECTIVE")
        Supplier.objects.filter(pk=self.supplier.pk).update(is_active=False)
        self.assertEqual(selectors.overlapping_effective_prices(candidate()), [])  # Resolver skips inactive suppliers.
        Supplier.objects.filter(pk=self.supplier.pk).update(is_active=True)
        Supplier.objects.filter(pk=second.pk).update(is_active=False)
        self.assertEqual(selectors.overlapping_effective_prices(candidate()), [])
        SupplierPrice.objects.bulk_create([SupplierPrice(organization=self.company, supplier=self.supplier, item=self.item, price_uom=self.kg,
            currency_code=self.vnd, unit_price=index, effective_from=date(2026, 1, 1), status="EFFECTIVE") for index in range(8)])
        Supplier.objects.filter(pk=second.pk).update(is_active=True)
        self.assertEqual(len(selectors.overlapping_effective_prices(candidate())), 5)  # Bounded list.

    def test_list_price_cell_links_and_tax_tag(self):
        response = self.client.get(self.url("supplier_price_list"))
        self.assertContains(response, "1.250.000 VND / kg")
        self.assertContains(response, "chưa thuế")
        self.assertContains(response, f'href="{self.url("supplier_price_detail", self.price.pk)}" class="font-medium')
        self.assertContains(response, "5 kg")
        self.assertContains(response, 'aria-label="Xem giá nhà cung cấp SUP01 / ITEM01"')
        self.assertContains(response, "1 giá nhà cung cấp")
        self.assertContains(response, "+ Thêm giá nhà cung cấp")
        self.assertContains(response, "Tìm theo nhà cung cấp hoặc vật tư / hàng hóa…")

    def test_source_type_datalist_and_label(self):
        form = self.client.get(self.url("supplier_price_create"))
        self.assertContains(form, 'list="id_source_type_suggestions"')
        self.assertContains(form, '<datalist id="id_source_type_suggestions"><option value="QUOTE">Báo giá</option>')
        self.assertContains(form, '<option value="CONTRACT">Hợp đồng</option>')
        self.assertContains(form, 'name="tax_recoverable_ratio" value="100"')  # DB default 1 shown as 100%.
        detail = self.client.get(self.url("supplier_price_detail", self.price.pk))
        self.assertContains(detail, "Báo giá")
        self.assertContains(detail, "10%")
        self.assertContains(detail, "50%")

    # Related tables.
    def test_supplier_detail_related_prices_bounded_single_query(self):
        SupplierPrice.objects.bulk_create([SupplierPrice(organization=self.company, supplier=self.supplier, item=self.item,
            price_uom=self.kg, currency_code=self.vnd, unit_price=index, effective_from=date(2025, 1, 1) + timedelta(days=index))
            for index in range(15)])
        with self.assertNumQueries(1):
            prices = selectors.recent_supplier_prices(organization=self.company, supplier=self.supplier)
            _ = [(price.item.name, price.price_uom.symbol, price.currency_code_id, price.date_status) for price in prices]
        self.assertEqual(len(prices), 11)
        with CaptureQueriesContext(connection) as many:
            response = self.client.get(self.url("supplier_detail", self.supplier.pk))
        self.assertEqual(len(response.context["related_sections"][0]["rows"]), 10)
        self.assertContains(response, "Xem tất cả")
        self.assertContains(response, f'{self.url("supplier_price_create")}?supplier={self.supplier.pk}')
        self.assertContains(response, f'{self.url("supplier_price_list")}?supplier={self.supplier.pk}')
        SupplierPrice.objects.filter(organization=self.company).exclude(pk=self.price.pk).delete()
        with CaptureQueriesContext(connection) as few:
            self.client.get(self.url("supplier_detail", self.supplier.pk))
        self.assertEqual(len(many), len(few))

    # Units and conversions.
    def test_conversion_form_order_optgroups_and_preview(self):
        form = UomConversionForm(workspace=Workspace(self.company))
        self.assertEqual([field.name for field in form.sections[0][1]], ["item", "from_uom", "to_uom", "factor"])
        html = str(form["from_uom"])
        self.assertIn('<optgroup label="Số lượng">', html)
        self.assertIn("Thùng (THUNG)", html)
        self.assertIn('<optgroup label="Khối lượng">', html)
        page = self.client.get(self.url("uom_conversion_create"))
        self.assertContains(page, "data-conversion-preview")
        valid = UomConversionForm({"from_uom": self.carton.pk, "to_uom": self.bottle.pk, "factor": "12",
            "effective_from": "2026-02-01"}, workspace=Workspace(self.company))
        self.assertTrue(valid.is_valid(), valid.errors)

    def test_conversion_list_and_detail_are_readable_with_scope_and_date_status(self):
        response = self.client.get(self.url("uom_conversion_list"))
        self.assertContains(response, "Thùng (THUNG)")
        self.assertContains(response, 'data-scope="SHARED"')
        self.assertContains(response, 'data-scope="COMPANY"')
        self.assertContains(response, 'data-date-status="EFFECTIVE"')
        self.assertContains(response, 'aria-label="Xem quy đổi đơn vị tính THUNG → CHAI"')
        detail = self.client.get(self.url("uom_conversion_detail", self.shared.pk))
        self.assertContains(detail, "chỉ được xem")
        self.assertContains(detail, "1 Chai (CHAI) = 0,041666666667 Thùng (THUNG)")
        self.assertIsNone(detail.context["primary_action_url"])

    def test_dimension_code_datalist_and_readable_labels(self):
        html = str(UomCategoryForm(workspace=Workspace(self.company))["dimension_code"])
        self.assertIn('<option value="MASS">Khối lượng (MASS)</option>', html)
        self.assertIn('<option value="COUNT">', html)
        form = CostElementForm(organization=self.company, permissions=INTERNAL_ACCESS)
        self.assertIn('list="id_dimension_code_suggestions"', str(form["dimension_code"]))
        self.assertContains(self.client.get(self.url("uom_list")), "Khối lượng</td>")
        self.assertContains(self.client.get(self.url("uom_category_detail", self.mass.pk)), "Khối lượng (MASS)")

    def test_sensitive_field_disabled_help_and_textarea_span(self):
        denied = replace(INTERNAL_ACCESS, can_manage_sensitive_cost_element=False)
        form = CostElementForm(organization=self.company, permissions=denied)
        self.assertTrue(form.fields["is_sensitive"].disabled)
        self.assertIn("Bạn không có quyền thay đổi", form.fields["is_sensitive"].help_text)
        allowed = CostElementForm(organization=self.company, permissions=INTERNAL_ACCESS)
        self.assertNotIn("Bạn không có quyền thay đổi", allowed.fields["is_sensitive"].help_text)
        page = self.client.get(self.url("supplier_price_create")).content.decode()
        field = page[:page.index('id="id_source_reference"')]
        self.assertIn("md:col-span-2", field[field.rindex('<div class="ui-field'):])

    # Navigation and labels.
    def test_breadcrumbs_end_with_record_and_action(self):
        detail = self.client.get(self.url("supplier_detail", self.supplier.pk))
        self.assertEqual(detail.context["breadcrumbs"][-1], ("Nhà cung cấp một", None))
        self.assertIsNone(detail.context["page_description"])
        edit = self.client.get(self.url("supplier_edit", self.supplier.pk))
        self.assertEqual(edit.context["breadcrumbs"][-2:], (("Nhà cung cấp một", self.url("supplier_detail", self.supplier.pk)), ("Chỉnh sửa", None)))
        create = self.client.get(self.url("supplier_create"))
        self.assertEqual(create.context["breadcrumbs"][-1], ("Thêm mới", None))
        self.assertContains(detail, "data-record-metadata")
        element = CostElement.objects.create(organization=self.company, code="CE1", name="Chi phí một", value_type="NUMBER",
            default_source_mode="MANUAL", accounting_scope="ANALYTICS", cost_scope="ANALYTICS")
        page = self.client.get(reverse("master_data:cost_element_detail", args=[element.pk]))
        self.assertNotContains(page, "Thao tác khác")
        self.assertContains(page, "data-record-metadata")
        self.assertEqual(page.context["breadcrumbs"][-1], ("Chi phí một", None))

    def test_delete_labels_are_readable(self):
        self.assertEqual(label_record(self.conversion), "THUNG → CHAI (×24, từ 01/01/2026)")
        self.assertEqual(label_record(self.price), "SUP01 / ITEM01 — 1.250.000 VND, từ 01/03/2026")

    def test_delete_full_page_breadcrumbs_and_blocker_heading(self):
        response = self.client.get(reverse("master_data:record_delete", args=["supplier_price", self.price.pk]))
        crumbs = response.context["breadcrumbs"]
        self.assertEqual(crumbs[0], ("Danh sách giá nhà cung cấp", self.url("supplier_price_list")))
        self.assertEqual(crumbs[1], ("SUP01 / ITEM01 — 1.250.000 VND, từ 01/03/2026", self.url("supplier_price_detail", self.price.pk)))
        self.assertContains(response, "Không thể xóa</p>")
