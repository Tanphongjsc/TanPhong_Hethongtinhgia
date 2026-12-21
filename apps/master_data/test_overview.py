"""Overview home page and workflow-ordered sidebar: read-only, bounded queries."""
import os
import re
import uuid
from datetime import datetime, time, timedelta
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import resolve, reverse
from django.utils import timezone

from apps.core import models as m
from apps.costing.demo_data import DAY, FUTURE, seed_demo
from apps.costing.demo_verification import create_golden_run
from apps.costing.run_test_data import cleanup
from apps.pricing.demo_scenario import verify_pricing_demo
from .navigation import DESTINATIONS, NAVIGATION_LABELS, SECTIONS
from .overview_selectors import ATTENTION_ITEMS, SETUP_LEVELS, overview_counts
from .templatetags.ui_tags import SIDEBAR_ICONS

# Organization, one aggregate COUNT query, recent runs, recent scenarios (+ expiring prices when any).
QUERY_LIMIT = 5
WRITE_SQL = re.compile(r"\b(INSERT INTO|UPDATE |DELETE FROM|TRUNCATE )", re.I)


def navigation_html(response):
    return response.content.decode().split('<nav aria-label="Điều hướng hệ thống"', 1)[1].split("</nav>", 1)[0]


class OverviewAssertions:
    def get_overview(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse("overview"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "master_data/overview.html")
        sql = " ".join(query["sql"] for query in queries)
        self.assertIsNone(WRITE_SQL.search(sql))
        self.assertNotIn("organization_member", sql)
        return response, len(queries)

    def assert_links_resolve(self, response):
        html = response.content.decode().split('<main', 1)[1]
        links = set(re.findall(r'href="([^"#]+)"', html))
        self.assertTrue(links)
        for link in links:
            with self.subTest(link=link):
                resolve(link.split("?", 1)[0])


class OverviewEmptyTests(OverviewAssertions, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = m.Organization.objects.create(code="INTERNAL", name="Công ty nội bộ")

    def test_root_is_overview_page_not_redirect(self):
        self.assertEqual(reverse("overview"), "/")
        response, _ = self.get_overview()
        self.assertContains(response, "<h1 class=\"ui-page-title break-words\">Tổng quan</h1>", html=False)
        for text in ("Thiết lập dữ liệu", "Cần xử lý", "Không có việc cần xử lý.", "Thao tác nhanh",
                     "Chưa có lần tính giá thành.", "Chưa có kịch bản giá bán."):
            self.assertContains(response, text)
        self.assertContains(response, f'href="{reverse("costing:run_create")}"')
        self.assertContains(response, f'href="{reverse("pricing:scenario_create")}"')
        self.assertNotIn("sessionid", response.cookies)
        self.assert_links_resolve(response)

    def test_checklist_follows_levels_and_marks_missing_steps(self):
        response, _ = self.get_overview()
        levels = response.context["setup_levels"]
        self.assertEqual([level["number"] for level in levels], list(range(9)))
        steps = {step["key"]: step for level in levels for step in level["steps"]}
        for key in ("cost_element", "product", "scheme", "run", "channel", "scenario", "bom", "supplier_price"):
            self.assertEqual(steps[key]["usable"], 0, key)
            self.assertEqual(steps[key]["state"], "missing", key)
        self.assertEqual(steps["scheme"]["total"], 0)
        self.assertIsNone(steps["product"]["total"])
        self.assertEqual(response.context["attention_items"], [])
        self.assertLess(response.context["setup_done"], response.context["setup_required"])
        html = response.content.decode()
        self.assertIn('data-step="run" data-state="missing"', html)
        for key in steps:
            self.assertEqual(html.count(f'data-step="{key}"'), 1, key)

    def test_sidebar_overview_first_and_only_active(self):
        response, _ = self.get_overview()
        navigation = navigation_html(response)
        self.assertEqual(navigation.count('aria-current="page"'), 1)
        self.assertIn('href="/" aria-current="page"', navigation)
        first_link = re.search(r'<a href="([^"]+)"[^>]*class="ui-nav-link"', navigation)
        self.assertEqual(first_link.group(1), "/")
        self.assertEqual([title for title, items, active in response.context["sidebar_sections"] if active], [""])
        self.assertContains(response, '<a href="/" class="flex min-w-0 items-center gap-2.5"')

    def test_other_pages_keep_their_own_active_item(self):
        response = self.client.get(reverse("master_data:cost_element_list"))
        navigation = navigation_html(response)
        self.assertEqual(navigation.count('aria-current="page"'), 1)
        self.assertIn(f'href="{reverse("master_data:cost_element_list")}" aria-current="page"', navigation)
        self.assertNotIn('href="/" aria-current="page"', navigation)
        self.assertEqual([title for title, items, active in response.context["sidebar_sections"] if active], ["DANH MỤC NỀN"])

    def test_fixed_query_count_on_empty_database(self):
        with self.assertNumQueries(QUERY_LIMIT - 1):
            self.client.get(reverse("overview"))

    def test_non_get_is_rejected(self):
        self.assertEqual(self.client.post(reverse("overview")).status_code, 405)


class SidebarInformationArchitectureTests(TestCase):
    def test_sections_follow_setup_workflow(self):
        self.assertEqual([NAVIGATION_LABELS[title] for title, _ in SECTIONS], [
            "", "DANH MỤC NỀN", "SẢN PHẨM & VẬT TƯ", "MUA HÀNG", "SẢN XUẤT", "CÔNG THỨC & PHƯƠNG ÁN", "TÍNH GIÁ THÀNH", "GIÁ BÁN"])
        self.assertEqual([[NAVIGATION_LABELS[item] for item in items] for _, items in SECTIONS], [
            ["Tổng quan"],
            ["Tiền tệ", "Nhóm đơn vị tính", "Đơn vị tính", "Quy đổi đơn vị tính", "Phần tử chi phí"],
            ["Nhóm sản phẩm", "Vật tư / Hàng hóa", "Sản phẩm", "SKU"],
            ["Nhà cung cấp", "Giá nhà cung cấp"],
            ["BOM / Công thức sản xuất", "Cấu hình bao bì", "Trung tâm sản xuất", "Nguồn lực", "Đơn giá nguồn lực",
             "Quy trình sản xuất", "Nhóm chi phí chung", "Quy tắc phân bổ"],
            ["Thiết lập công thức", "Phương án tính giá thành"],
            ["Lần tính giá thành"],
            ["Kênh bán", "Quy tắc phí kênh", "Quy tắc thuế", "Tỷ giá", "Kịch bản giá bán", "So sánh kịch bản"],
        ])
        names = [name for _, items in SECTIONS for name in items]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(names), set(DESTINATIONS))

    def test_every_destination_has_a_distinct_icon(self):
        labels = [NAVIGATION_LABELS[name] for name in DESTINATIONS]
        self.assertEqual(set(labels) - set(SIDEBAR_ICONS), set())
        icons = [SIDEBAR_ICONS[label] for label in labels]
        self.assertEqual(len(icons), len(set(icons)))

    def test_checklist_and_attention_links_resolve(self):
        for _, _, _, steps in SETUP_LEVELS:
            for key, label, why, url_name, required, minimum in steps:
                reverse(url_name)
                self.assertTrue(label and why)
        for key, label, url_name, query in ATTENTION_ITEMS:
            reverse(url_name)
            self.assertTrue(query)


class OverviewDemoTests(OverviewAssertions, TestCase):
    @classmethod
    def setUpTestData(cls):
        m.Organization.objects.create(code="INTERNAL", name="Công ty nội bộ")
        cls.demo = seed_demo()
        cls.golden_run = create_golden_run(cls.demo)
        verify_pricing_demo()
        cls.company = cls.demo.workspace.organization
        cls.scenario = m.PriceScenario.objects.get(code="DEMO_PRICING_GOLDEN")

    def clone(self, model, record, **changes):
        data = model.objects.values().get(pk=record.pk)
        data.pop(model._meta.pk.attname)
        data.update(changes)
        return model.objects.create(**data)

    def test_counts_reflect_demo_sources_drafts_and_expiring_prices(self):
        counts = overview_counts(organization=self.company, today=DAY, now=timezone.make_aware(datetime.combine(DAY, time(12))))
        for key in ("currency", "uom", "cost_element", "product", "sku", "supplier_price", "bom", "packaging", "routing",
                    "resource_rate", "allocation_rule", "formula", "scheme", "channel"):
            self.assertGreater(counts[key], 0, key)
        self.assertEqual(counts["run"], m.CostingRun.objects.filter(organization=self.company, run_status="LOCKED").count())
        self.assertGreaterEqual(counts["scenario"], 1)
        # Demo clones one version 2 Draft per definition (two formulas).
        self.assertEqual((counts["draft_bom"], counts["draft_packaging"], counts["draft_formula"], counts["draft_scheme"]), (1, 1, 2, 1))
        self.assertGreater(counts["expiring_prices"], 0)
        later = FUTURE + timedelta(days=400)
        self.assertEqual(overview_counts(organization=self.company, today=later, now=timezone.now())["expiring_prices"], 0)

    def test_ended_sources_are_reported_as_expired_not_needing_activation(self):
        from .overview_views import _setup_levels
        later = FUTURE + timedelta(days=4000)
        counts = overview_counts(organization=self.company, today=later, now=timezone.make_aware(datetime.combine(later, time(12))))
        states = {step["key"]: step["state"] for level in _setup_levels(counts)[0] for step in level["steps"]}
        ended_rates = m.ResourceRate.objects.filter(organization=self.company, status="EFFECTIVE", effective_to__lt=later)
        if counts["resource_rate"] == 0 and ended_rates.exists():
            self.assertEqual(states["resource_rate"], "expired")
        ended_prices = m.SupplierPrice.objects.filter(organization=self.company, status="EFFECTIVE", effective_to__lt=later)
        if counts["supplier_price"] == 0 and ended_prices.exists():
            self.assertEqual(states["supplier_price"], "expired")
        self.assertIn("expired", states.values())
        # Steps with no records at all are still "missing", never "expired".
        self.assertTrue(all(state != "expired" for key, state in states.items() if not counts.get(f"{key}__total")))

    def test_draft_routing_needs_attention_and_matches_filtered_list(self):
        counts = overview_counts(organization=self.company)
        expected = sum(1 for routing in m.Routing.objects.filter(organization=self.company)
            if (latest := m.RoutingVersion.objects.filter(routing=routing).order_by("-version_no", "-pk").first()) and latest.status == "DRAFT")
        self.assertEqual(counts["draft_routing"], expected)
        if expected:
            listing = self.client.get(reverse("bom:routing_list") + "?status=DRAFT")
            self.assertEqual(listing.context["page_obj"].paginator.count, expected)

    def test_failed_runs_and_draft_scenarios_need_attention(self):
        failed = self.clone(m.CostingRun, self.golden_run, public_id=uuid.uuid4(), run_no="RUN-FAILED-OVERVIEW", run_status="FAILED",
            trace_id=uuid.uuid4(), idempotency_key=None, created_at=timezone.now(), locked_at=None, supersedes_run=None)
        self.clone(m.PriceScenario, self.scenario, code="OVERVIEW_DRAFT", name="Kịch bản nháp tổng quan", status="DRAFT", output_snapshot_jsonb={})
        response, _ = self.get_overview()
        attention = {item["key"]: item for item in response.context["attention_items"]}
        self.assertEqual(attention["failed_runs"]["count"], 1)
        self.assertEqual(attention["failed_runs"]["url"], reverse("costing:run_list") + "?status=FAILED")
        self.assertEqual(attention["draft_scenarios"]["count"], 1)
        self.assertEqual(attention["draft_scenarios"]["url"], reverse("pricing:scenario_list") + "?status=DRAFT")
        self.assertEqual(attention["draft_bom"]["url"], reverse("bom:bom_list") + "?status=DRAFT")
        self.assertContains(response, f'href="{reverse("costing:run_detail", args=[failed.public_id])}"')
        self.assertContains(response, "OVERVIEW_DRAFT")
        # Counts equal what the linked, filtered lists show.
        listing = self.client.get(attention["draft_bom"]["url"])
        self.assertEqual(listing.context["page_obj"].paginator.count, attention["draft_bom"]["count"])
        listing = self.client.get(attention["draft_scenarios"]["url"])
        self.assertEqual(listing.context["page_obj"].paginator.count, attention["draft_scenarios"]["count"])

    def test_recent_lists_link_to_details_with_status_badges(self):
        response, _ = self.get_overview()
        self.assertLessEqual(len(response.context["recent_runs"]), 5)
        self.assertContains(response, f'href="{reverse("costing:run_detail", args=[self.golden_run.public_id])}"')
        self.assertContains(response, self.golden_run.run_no)
        self.assertContains(response, f'href="{reverse("pricing:scenario_detail", args=[self.scenario.pk])}"')
        self.assertContains(response, 'data-status="LOCKED"')
        self.assertContains(response, 'data-step="scheme"')
        self.assert_links_resolve(response)

    def test_query_count_is_bounded_and_independent_of_data_volume(self):
        _, demo_queries = self.get_overview()
        self.assertLessEqual(demo_queries, QUERY_LIMIT)
        for index in range(6):
            self.clone(m.PriceScenario, self.scenario, code=f"OVERVIEW_EXTRA_{index}", name=f"Kịch bản {index}", status="DRAFT", output_snapshot_jsonb={})
        _, more_queries = self.get_overview()
        self.assertEqual(more_queries, demo_queries)
        self.assertEqual(len(self.get_overview()[0].context["recent_scenarios"]), 5)

    def test_expiring_prices_listed_with_detail_links_within_query_bound(self):
        today = timezone.localdate()
        source = self.demo.records["coffee_price"]
        price = self.clone(m.SupplierPrice, source, status="EFFECTIVE", min_qty=source.min_qty + 999,
            effective_from=today - timedelta(days=5), effective_to=today + timedelta(days=10), source_reference="OVERVIEW:EXPIRING")
        response, queries = self.get_overview()
        self.assertEqual(queries, QUERY_LIMIT)
        attention = {item["key"]: item for item in response.context["attention_items"]}
        self.assertGreaterEqual(attention["expiring_prices"]["count"], 1)
        self.assertIn(price, response.context["expiring_prices"])
        self.assertContains(response, f'href="{reverse("master_data:supplier_price_detail", args=[price.pk])}"')
        self.assertContains(response, (today + timedelta(days=10)).strftime("%d/%m/%Y"))
        # The headline link opens the price list with the soonest-ending prices first.
        listing = self.client.get(attention["expiring_prices"]["url"])
        self.assertEqual(listing.status_code, 200)
        first = listing.context["page_obj"].object_list[0]
        self.assertEqual(first.effective_to, price.effective_to)


@skipUnless(os.environ.get("COSTING_BROWSER_TESTS") == "1", "Enable Chromium UI checks.")
class OverviewBrowserTests(StaticLiveServerTestCase):
    def setUp(self):
        cleanup()
        m.Organization.objects.create(code="INTERNAL", name="Công ty nội bộ")
        self.demo = seed_demo()
        create_golden_run(self.demo)
        verify_pricing_demo()

    def tearDown(self):
        cleanup()
        super().tearDown()

    def test_overview_responsive_collapsed_sidebar_and_navigation(self):
        from playwright.sync_api import expect, sync_playwright
        folder = Path(settings.BASE_DIR) / "artifacts" / "screenshots"
        folder.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(locale="vi-VN")
            errors, missing = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("response", lambda r: missing.append(r.url) if "/static/" in r.url and r.status >= 400 else None)
            for width in (1440, 1024, 390):
                page.set_viewport_size({"width": width, "height": 960 if width >= 1024 else 844})
                page.goto(self.live_server_url + "/")
                expect(page.locator("h1")).to_have_text("Tổng quan")
                expect(page.locator("#overview-setup [data-step]")).to_have_count(sum(len(steps) for *_, steps in SETUP_LEVELS))
                expect(page.locator("#overview-recent-runs tbody tr")).not_to_have_count(0)
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width, width)
                page.screenshot(path=str(folder / f"overview-{width}.png"), full_page=True)
            page.set_viewport_size({"width": 1440, "height": 960})
            page.goto(self.live_server_url + "/")
            links = page.locator("#workspace-sidebar .ui-nav-link")
            expect(links).to_have_count(len(DESTINATIONS))
            expect(links.first).to_have_attribute("aria-current", "page")
            page.get_by_role("button", name="Đóng hoặc mở thanh điều hướng").click()
            expect(page.locator("#workspace-sidebar")).to_have_css("width", "72px")
            self.assertTrue(all(links.nth(i).is_visible() for i in range(len(DESTINATIONS))))
            page.screenshot(path=str(folder / "overview-collapsed-1440.png"), full_page=True)
            page.get_by_role("button", name="Đóng hoặc mở thanh điều hướng").click()
            page.locator("#overview-recent-runs tbody a").first.click()
            expect(page.locator('#workspace-sidebar a[aria-current="page"]')).to_have_text("Lần tính giá thành")
            self.assertEqual(errors, [])
            self.assertEqual(missing, [])
            browser.close()
