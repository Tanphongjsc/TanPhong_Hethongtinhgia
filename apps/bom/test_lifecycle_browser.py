"""Browser checks for the routing / resource rate / allocation rule lifecycle actions."""
import os
from datetime import timedelta
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse

from apps.core.models import AllocationRule, ResourceRate, Routing, RoutingVersion
from apps.costing.run_test_data import golden_data, cleanup


@skipUnless(os.environ.get("COSTING_BROWSER_TESTS") == "1", "Opt-in Playwright check.")
class LifecycleBrowserTests(StaticLiveServerTestCase):
    def setUp(self):
        self.data = golden_data()
        company = override_settings(DEFAULT_ORGANIZATION_ID=self.data.company.pk)
        company.enable()
        self.addCleanup(company.disable)

    def tearDown(self):
        cleanup()  # guarded test-only localhost fixture cleanup; no Supabase
        super().tearDown()

    def confirm(self, page, button_name, confirm_name):
        from playwright.sync_api import expect
        button = page.get_by_role("button", name=button_name, exact=True)
        button.click()
        dialog = page.get_by_role("dialog").filter(has_text=confirm_name)
        expect(dialog).to_be_visible()
        dialog.get_by_role("button", name="Hủy", exact=True).click()
        expect(dialog).not_to_be_visible()
        button.click()
        dialog.get_by_role("button", name=confirm_name, exact=True).click()
        return button

    def test_activate_routing_retire_rate_activate_rule(self):
        from playwright.sync_api import expect, sync_playwright
        AllocationRule.objects.filter(pk=self.data.rule.pk).update(status="DRAFT")
        # A competing EFFECTIVE routing of the same product makes the first attempt fail.
        other = Routing.objects.create(organization=self.data.company, product=self.data.product, code="ROUTE_OLD", name="Quy trình cũ")
        blocker = RoutingVersion.objects.create(routing=other, version_no=1, status="EFFECTIVE",
            effective_from=self.data.day - timedelta(days=60), effective_to=None)
        errors = []
        screenshots = Path(settings.BASE_DIR) / "artifacts" / "screenshots" / "lifecycle"
        screenshots.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 960}, locale="vi-VN")
            page.on("pageerror", lambda error: errors.append(str(error)))
            url = reverse("bom:routing_version_detail", args=[self.data.routing.pk, self.data.routing_version.pk])
            page.goto(self.live_server_url + url)
            page.get_by_role("button", name="Kích hoạt phiên bản", exact=True).click()
            # Open-ended version: the confirm dialog warns that it can never be replaced.
            expect(page.get_by_role("dialog").locator("[data-open-ended-warning]")).to_contain_text("vô thời hạn")
            page.screenshot(path=str(screenshots / "routing-open-ended-warning.png"), full_page=True)
            page.get_by_role("dialog").get_by_role("button", name="Hủy", exact=True).click()
            self.confirm(page, "Kích hoạt phiên bản", "Xác nhận kích hoạt")
            expect(page.locator("#toast-root")).to_contain_text("ROUTE_OLD phiên bản 1")
            expect(page).to_have_url(self.live_server_url + url)
            page.screenshot(path=str(screenshots / "routing-overlap-error.png"), full_page=True)
            browser.close()
        # ORM calls are not allowed inside the Playwright (async) context.
        Routing.objects.filter(pk=other.pk).update(is_active=False)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 960}, locale="vi-VN")
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(self.live_server_url + url)
            activate = self.confirm(page, "Kích hoạt phiên bản", "Xác nhận kích hoạt")
            expect(activate).to_have_count(0)
            expect(page.locator("#toast-root")).to_contain_text("Đã kích hoạt phiên bản quy trình")
            page.screenshot(path=str(screenshots / "routing-activated.png"), full_page=True)

            page.goto(self.live_server_url + reverse("bom:resource_rate_detail", args=[self.data.rate.pk]))
            retire = self.confirm(page, "Ngừng hiệu lực", "Xác nhận ngừng hiệu lực")
            expect(retire).to_have_count(0)
            expect(page.locator("#toast-root")).to_contain_text("Đã ngừng hiệu lực đơn giá nguồn lực")
            expect(page.get_by_role("button", name="Kích hoạt đơn giá", exact=True)).to_have_count(0)
            expect(page.get_by_role("button", name="Kích hoạt lại đơn giá", exact=True)).to_be_visible()
            page.screenshot(path=str(screenshots / "resource-rate-retired.png"), full_page=True)

            page.set_viewport_size({"width": 390, "height": 844})
            page.goto(self.live_server_url + reverse("bom:allocation_rule_detail", args=[self.data.rule.pk]))
            activate = self.confirm(page, "Kích hoạt quy tắc", "Xác nhận kích hoạt")
            expect(activate).to_have_count(0)
            expect(page.get_by_role("button", name="Ngừng hiệu lực", exact=True)).to_be_visible()
            page.screenshot(path=str(screenshots / "allocation-rule-activated-mobile.png"), full_page=True)
            browser.close()
        self.assertEqual(errors, [])
        self.data.routing_version.refresh_from_db()
        self.assertEqual(self.data.routing_version.status, "EFFECTIVE")
        self.assertEqual(ResourceRate.objects.get(pk=self.data.rate.pk).status, "RETIRED")
        self.assertEqual(AllocationRule.objects.get(pk=self.data.rule.pk).status, "EFFECTIVE")
        blocker.refresh_from_db()
        self.assertEqual(blocker.status, "EFFECTIVE")
