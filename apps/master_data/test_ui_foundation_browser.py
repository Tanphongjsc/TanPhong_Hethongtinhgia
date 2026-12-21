"""Browser checks for the shared UI foundation in static/js (opt-in Playwright)."""
import os
import re
from datetime import timedelta
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.utils import timezone

from apps.core.models import Currency, Item, Organization, Supplier, SupplierPrice, Uom, UomCategory


@skipUnless(os.environ.get("COSTING_BROWSER_TESTS") == "1", "Set COSTING_BROWSER_TESTS=1 for Playwright checks.")
class UIFoundationBrowserTests(StaticLiveServerTestCase):
    def setUp(self):
        self.company = Organization.objects.create(code="UI_FOUNDATION", name="Công ty nội bộ")
        self.currency = Currency.objects.create(code="VND", name="Đồng Việt Nam", decimal_places=0)
        category = UomCategory.objects.create(code="MASS", name="Khối lượng", dimension_code="MASS")
        self.kg = Uom.objects.create(category=category, code="KG", name="Kilôgam", symbol="kg")
        self.supplier = Supplier.objects.create(organization=self.company, code="NCC_A", name="Nhà cung cấp A")
        self.items = Item.objects.bulk_create([Item(organization=self.company, code=f"VT_{i:02}", name=f"Vật tư số {i:02}",
            item_type="RAW_MATERIAL", base_uom=self.kg) for i in range(12)])
        self.start = (timezone.localdate() - timedelta(days=1)).isoformat()

    def tearDown(self):
        for model in (SupplierPrice, Supplier, Item, Uom, UomCategory, Currency, Organization):
            model.objects.all().delete()
        super().tearDown()

    def test_searchable_select_dirty_guard_preview_and_list_return(self):
        from playwright.sync_api import expect, sync_playwright
        self.screenshots = Path(settings.BASE_DIR) / "artifacts" / "screenshots"
        self.screenshots.mkdir(parents=True, exist_ok=True)
        errors, dialogs = [], []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 960}, locale="vi-VN")
            page.on("pageerror", lambda error: errors.append(error.stack))

            # The filtered list query is remembered and re-applied to "Hủy" on the form.
            page.goto(self.live_server_url + "/master-data/supplier-prices/?q=VT_0")
            page.goto(self.live_server_url + "/master-data/supplier-prices/create/")
            expect(page.get_by_role("link", name="Hủy", exact=True)).to_have_attribute("href", "/master-data/supplier-prices/?q=VT_0")

            # >8 options: Tom Select; diacritics-insensitive search; the native select keeps the value.
            expect(page.locator("#id_item + .ts-wrapper")).to_have_count(1)
            expect(page.locator("#id_supplier + .ts-wrapper")).to_have_count(0)
            self.assertFalse(page.evaluate("document.querySelector('#reference-data-form').dataset.dirty === 'true'"))
            page.locator("#id_item + .ts-wrapper .ts-control").click()
            expect(page.locator("#id_item + .ts-wrapper")).to_have_class(re.compile("dropdown-active"))
            page.keyboard.type("vat tu so 07")
            expect(page.locator(".ts-dropdown .option")).to_have_count(1)
            page.screenshot(path=str(self.screenshots / "ui-foundation-searchable-select.png"))
            page.keyboard.press("Enter")
            expect(page.locator("#id_item")).to_have_value(str(self.items[7].pk))
            expect(page.locator("#id_item + .ts-wrapper .item")).to_contain_text("VT_07")
            self.assertTrue(page.evaluate("document.querySelector('#reference-data-form').dataset.dirty === 'true'"))
            page.locator("#id_item + .ts-wrapper .ts-control").click()
            expect(page.locator("#id_item + .ts-wrapper")).to_have_class(re.compile("dropdown-active"))
            page.keyboard.type("không có")
            expect(page.locator(".ts-dropdown .no-results")).to_have_text("Không tìm thấy lựa chọn phù hợp")
            page.keyboard.press("Escape")
            # Playwright select_option on the original select still works and refreshes the combobox.
            page.locator("#id_item").select_option(str(self.items[3].pk))
            expect(page.locator("#id_item + .ts-wrapper .item")).to_contain_text("VT_03")

            # Live formatted preview with the field unit.
            page.locator("#id_unit_price").fill("1250000.5")
            expect(page.locator("#id_unit_price + .ui-number-preview")).to_have_text("= 1.250.000,5")
            page.locator("#id_unit_price").fill("12")
            expect(page.locator("#id_unit_price + .ui-number-preview")).to_be_hidden()

            # Invalid submit focuses the searchable combobox of the first invalid field.
            page.locator("#id_item").select_option("")
            page.locator("#id_supplier").select_option(str(self.supplier.pk))
            page.get_by_role("button", name="Lưu giá nhà cung cấp", exact=True).click()
            expect(page.locator("#id_item")).to_have_attribute("aria-invalid", "true")
            expect(page.locator("#id_item-ts-control")).to_be_focused()
            expect(page.locator("#id_item + .ts-wrapper .ts-dropdown")).to_be_hidden()
            page.screenshot(path=str(self.screenshots / "ui-foundation-invalid-searchable.png"), full_page=True)

            # Leaving an edited form asks first (beforeunload).
            page.locator("#id_source_reference").fill("BG-01")
            page.once("dialog", lambda dialog: (dialogs.append(dialog.type), dialog.accept()))
            page.get_by_role("link", name="Hủy", exact=True).click()
            page.wait_for_url("**/supplier-prices/?q=VT_0")
            self.assertEqual(dialogs, ["beforeunload"])

            # HTMX write: buttons locked during the request, submitter name/value sent once.
            posts = []
            page.route("**/__ui_echo/", lambda route: (posts.append(route.request.post_data), page.wait_for_timeout(300),
                route.fulfill(status=200, content_type="text/html", body="<p id='echo-done'>Đã lưu</p>")))
            page.evaluate("""() => {
                document.querySelector('main').insertAdjacentHTML('beforeend', `
                  <div id="echo-box"><form id="echo-form" method="post" hx-post="/__ui_echo/" hx-target="#echo-box">
                    <input id="echo-name" name="name"><button type="submit" name="action" value="save">Lưu thử</button>
                  </form></div>
                  <div x-data="overlayPanel(true)" @keydown.escape.window="close()"><div id="echo-panel" x-show="open">
                    <form method="post"><input id="echo-drawer-input" name="qty"></form></div></div>
                  <div id="echo-editor"><form method="post"><input id="echo-editor-input" name="note"></form></div>
                  <a id="echo-swap" href="#" hx-get="/__ui_echo/" hx-target="#echo-editor">Mở dòng khác</a>`);
                htmx.process(document.querySelector('main'));
            }""")
            page.locator("#echo-name").fill("A")
            page.get_by_role("button", name="Lưu thử", exact=True).dblclick()
            expect(page.locator("#echo-done")).to_be_visible()
            self.assertEqual(len(posts), 1)
            self.assertIn("action=save", posts[0])
            self.assertIn("name=A", posts[0])

            # Closing an overlay or swapping away an edited form asks first; cancel keeps it.
            page.locator("#echo-drawer-input").fill("5")
            page.once("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))
            page.keyboard.press("Escape")
            expect(page.locator("#echo-panel")).to_be_visible()
            page.once("dialog", lambda dialog: dialog.accept())
            page.keyboard.press("Escape")
            expect(page.locator("#echo-panel")).to_be_hidden()
            self.assertEqual(dialogs[-1], "Bạn có thay đổi chưa lưu. Rời đi và bỏ các thay đổi?")
            page.locator("#echo-editor-input").fill("x")
            page.once("dialog", lambda dialog: dialog.dismiss())
            page.locator("#echo-swap").click()
            expect(page.locator("#echo-editor-input")).to_have_value("x")
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#echo-swap").click()
            expect(page.locator("#echo-editor #echo-done")).to_be_visible()
            browser.close()
        self.assertEqual(errors, [])
