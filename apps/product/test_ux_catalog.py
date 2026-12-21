"""Product catalog UX: related tables, measurements, prefill and save-and-add."""
from datetime import date, timedelta
from decimal import Decimal

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.core.models import Currency, Item, Organization, Product, Sku, Supplier, SupplierPrice, Uom, UomCategory, UomConversion
from apps.master_data.access import Workspace
from .forms import ItemForm, SkuForm


class ProductCatalogUxTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Organization.objects.create(code="UX_PRODUCT", name="Công ty sản phẩm")
        cls.other = Organization.objects.create(code="UX_PRODUCT_OTHER", name="Công ty khác")
        cls.vnd = Currency.objects.create(code="VND", name="Đồng Việt Nam", decimal_places=0)
        mass = UomCategory.objects.create(code="MASS", name="Khối lượng", dimension_code="MASS")
        length = UomCategory.objects.create(code="LENGTH", name="Chiều dài", dimension_code="LENGTH")
        count = UomCategory.objects.create(code="COUNT", name="Số lượng", dimension_code="COUNT")
        cls.g = Uom.objects.create(category=mass, code="G", name="Gam", symbol="g")
        cls.cm = Uom.objects.create(category=length, code="CM", name="Xentimét", symbol="cm")
        cls.pack = Uom.objects.create(category=count, code="GOI", name="Gói", symbol="gói")
        cls.box = Uom.objects.create(category=count, code="HOP", name="Hộp", symbol="hộp")
        cls.item = Item.objects.create(organization=cls.company, code="TEA", name="Trà xanh", item_type="FINISHED_GOOD", base_uom=cls.pack,
            net_weight=Decimal("500"), weight_uom=cls.g, length=Decimal("12.5"), dimension_uom=cls.cm)
        cls.product = Product.objects.create(organization=cls.company, code="P_TEA", name="Trà xanh hộp", costing_uom=cls.pack)
        cls.other_product = Product.objects.create(organization=cls.other, code="P_SECRET", name="Sản phẩm khác", costing_uom=cls.pack)
        cls.supplier = Supplier.objects.create(organization=cls.company, code="SUP", name="Nhà cung cấp trà")

    def setUp(self):
        company = override_settings(DEFAULT_ORGANIZATION_ID=self.company.pk)
        company.enable()
        self.addCleanup(company.disable)

    def url(self, name, *args):
        return reverse(f"product:{name}", args=args)

    def make_skus(self, count, **values):
        return Sku.objects.bulk_create([Sku(organization=self.company, product=self.product, code=f"SKU{index:02}", name=f"SKU {index}",
            sales_uom=self.box, net_quantity=Decimal("250"), net_quantity_uom=self.g, **values) for index in range(count)])

    def test_item_detail_combines_measurements_and_lists_related_records(self):
        SupplierPrice.objects.create(organization=self.company, supplier=self.supplier, item=self.item, price_uom=self.pack,
            currency_code=self.vnd, unit_price=Decimal("15000"), effective_from=date(2026, 1, 1))
        UomConversion.objects.create(organization=self.company, item=self.item, from_uom=self.box, to_uom=self.pack,
            factor=Decimal("20"), effective_from=date(2026, 1, 1))
        self.make_skus(2, sell_item=self.item)
        response = self.client.get(self.url("item_detail", self.item.pk))
        for text in ("500 g", "12,5 cm", "Theo dõi tồn kho", "Giá nhà cung cấp", "15.000 VND / gói",
                "1 Hộp (HOP) = 20 Gói (GOI)", "SKU bán vật tư / hàng hóa này", "SKU00 — SKU 0", "data-record-metadata"):
            self.assertContains(response, text)
        self.assertNotContains(response, "Đơn vị trọng lượng")
        self.assertContains(response, f'{reverse("master_data:supplier_price_create")}?item={self.item.pk}')
        self.assertEqual(response.context["breadcrumbs"][-1], ("Trà xanh", None))

    def test_item_related_queries_are_bounded(self):
        with CaptureQueriesContext(connection) as few:
            self.client.get(self.url("item_detail", self.item.pk))
        SupplierPrice.objects.bulk_create([SupplierPrice(organization=self.company, supplier=self.supplier, item=self.item, price_uom=self.pack,
            currency_code=self.vnd, unit_price=index, effective_from=date(2025, 1, 1) + timedelta(days=index)) for index in range(15)])
        UomConversion.objects.bulk_create([UomConversion(organization=self.company, item=self.item, from_uom=self.box, to_uom=self.pack,
            factor=index + 1, effective_from=date(2025, 1, 1) + timedelta(days=index)) for index in range(15)])
        self.make_skus(15, sell_item=self.item)
        with CaptureQueriesContext(connection) as many:
            response = self.client.get(self.url("item_detail", self.item.pk))
        self.assertEqual(len(few), len(many))
        self.assertTrue(all(len(section["rows"]) == 10 and section["has_more"] for section in response.context["related_sections"]))

    def test_product_detail_lists_its_skus_with_prefilled_add_link(self):
        self.make_skus(12)
        with self.assertNumQueries(1):
            skus = list(Sku.objects.filter(product=self.product).select_related("product", "sales_uom", "net_quantity_uom")[:11])
            _ = [(sku.product.code, sku.sales_uom.symbol, sku.net_quantity_uom.symbol) for sku in skus]
        response = self.client.get(self.url("product_detail", self.product.pk))
        section = response.context["related_sections"][0]
        self.assertEqual((len(section["rows"]), section["has_more"]), (10, True))
        self.assertContains(response, "250 g")
        self.assertContains(response, f'{self.url("sku_create")}?product={self.product.pk}')
        self.assertContains(response, f'{self.url("sku_list")}?product={self.product.pk}')

    def test_sku_create_prefill_is_company_scoped(self):
        form = self.client.get(self.url("sku_create"), {"product": self.product.pk}).context["form"]
        self.assertEqual(form["product"].value(), self.product.pk)
        response = self.client.get(self.url("sku_create"), {"product": self.other_product.pk})
        self.assertNotContains(response, "P_SECRET")
        self.assertEqual(self.client.get(self.url("sku_create"), {"product": "bad"}).status_code, 200)

    def test_save_and_add_another_for_sku_and_item(self):
        data = dict(product=self.product.pk, code="new_sku", name="SKU mới", sales_uom=self.box.pk, net_quantity="100",
            net_quantity_uom=self.g.pk, is_active="on", _addanother="1")
        response = self.client.post(self.url("sku_create"), data)
        self.assertRedirects(response, f'{self.url("sku_create")}?product={self.product.pk}', fetch_redirect_response=False)
        page = self.client.get(response.url)
        self.assertContains(page, "Đã tạo SKU. Tiếp tục thêm SKU mới.")
        self.assertEqual(page.context["form"]["product"].value(), self.product.pk)
        item = dict(code="new_item", name="Vật tư mới", item_type="RAW_MATERIAL", base_uom=self.pack.pk, is_active="on", _addanother="1")
        response = self.client.post(self.url("item_create"), item)
        self.assertRedirects(response, self.url("item_create"), fetch_redirect_response=False)
        self.assertTrue(Item.objects.filter(organization=self.company, code="NEW_ITEM").exists())
        self.assertContains(self.client.get(self.url("item_create")), 'name="_addanother"')
        self.assertNotContains(self.client.get(self.url("item_edit", self.item.pk)), 'name="_addanother"')
        self.assertNotContains(self.client.get(self.url("product_create")), 'name="_addanother"')

    def test_unit_fields_sit_next_to_values_and_explain_missing_dimensions(self):
        form = ItemForm(workspace=Workspace(self.company))
        sections = dict((title, [field.name for field in fields]) for title, fields in form.sections)
        self.assertEqual(sections["Trọng lượng"][0], "weight_uom")
        self.assertEqual(sections["Kích thước"][0], "dimension_uom")
        self.assertEqual([field.name for field in dict(SkuForm(workspace=Workspace(self.company)).sections)["Quy cách"]][:2], ["net_quantity", "net_quantity_uom"])
        self.assertEqual(form.fields["weight_uom"].help_text, "")
        Uom.objects.filter(category__dimension_code="MASS").update(is_active=False)
        Item.objects.filter(pk=self.item.pk).update(weight_uom=None)
        self.assertIn("mã đại lượng MASS", ItemForm(workspace=Workspace(self.company)).fields["weight_uom"].help_text)

    def test_list_labels_counts_and_terminology(self):
        response = self.client.get(self.url("item_list"))
        self.assertContains(response, "+ Thêm vật tư / hàng hóa")
        self.assertContains(response, "1 vật tư / hàng hóa")
        self.assertContains(response, "Theo dõi tồn kho")
        self.assertNotContains(response, "Hàng tồn kho")
        self.assertContains(response, "Tìm theo mã hoặc tên vật tư / hàng hóa…")
        self.make_skus(1)
        response = self.client.get(self.url("sku_list"))
        self.assertContains(response, "250 g")
        self.assertNotContains(response, "Đơn vị lượng tịnh")
