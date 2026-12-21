"""Lifecycle actions: Routing activation, ResourceRate/AllocationRule activate + retire."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch
import uuid

from django.contrib.messages import get_messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, connections, transaction
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.core.models import (
    AllocationRule, CostPool, Currency, Organization, Product, Resource, ResourceRate, Routing,
    RoutingOperation, RoutingVersion, Uom, UomCategory, WorkCenter,
)
from apps.master_data.access import Workspace
from . import overhead_services, resource_services, routing_services


def flash(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


class _CompanyTestCase(TestCase):
    def setUp(self):
        setting = override_settings(DEFAULT_ORGANIZATION_ID=self.company.pk)
        setting.enable()
        self.addCleanup(setting.disable)
        self.workspace = Workspace(self.company)


class RoutingActivationTests(_CompanyTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Organization.objects.create(code="ROUTING_ACTIVATION", name="Công ty kiểm thử")
        cls.today = timezone.localdate()
        time = UomCategory.objects.create(code="TIME", name="Thời gian", dimension_code="TIME")
        cls.mass = UomCategory.objects.create(code="MASS", name="Khối lượng", dimension_code="MASS")
        cls.hour = Uom.objects.create(category=time, code="H", name="Giờ", symbol="h")
        cls.kg = Uom.objects.create(category=cls.mass, code="KG", name="Kilôgam", symbol="kg")
        cls.product = Product.objects.create(organization=cls.company, code="CAP", name="Cà phê", costing_uom=cls.kg)
        cls.center = WorkCenter.objects.create(organization=cls.company, code="MIX", name="Khu phối trộn")
        cls.machine = Resource.objects.create(organization=cls.company, work_center=cls.center, code="MIXER", name="Máy trộn", resource_type="MACHINE")
        cls.routing = Routing.objects.create(organization=cls.company, product=cls.product, code="RT_CAP", name="Quy trình")
        cls.version = RoutingVersion.objects.create(routing=cls.routing, version_no=1, batch_size=100, batch_uom=cls.kg,
            effective_from=cls.today, effective_to=cls.today + timedelta(days=30))
        cls.operation = RoutingOperation.objects.create(routing_version=cls.version, sequence_no=10, operation_code="MIX", operation_name="Phối trộn",
            work_center=cls.center, primary_resource=cls.machine, setup_time=Decimal("0.5"), run_time=Decimal(1), time_uom=cls.hour)

    def url(self, action="version_activate", routing=None, version=None):
        return reverse(f"bom:routing_{action}", args=[(routing or self.routing).pk, (version or self.version).pk])

    def activate(self, version=None, routing=None):
        return routing_services.activate_version(workspace=self.workspace, routing=routing or self.routing, version=version or self.version)

    def assert_draft(self, version=None):
        version = version or self.version
        version.refresh_from_db()
        self.assertEqual(version.status, "DRAFT")
        self.assertIsNone(version.content_hash)

    def effective_peer(self, *, start, end, code="RT_OTHER", active=True):
        routing = Routing.objects.create(organization=self.company, product=self.product, code=code, name="Quy trình khác", is_active=active)
        # INSERT with EFFECTIVE is allowed by the trigger (it only guards UPDATE/DELETE).
        return RoutingVersion.objects.create(routing=routing, version_no=1, status="EFFECTIVE", effective_from=start, effective_to=end)

    def test_post_activates_only_status_and_hash_prg(self):
        before = RoutingVersion.objects.values().get(pk=self.version.pk)
        self.assertEqual(self.client.get(self.url()).status_code, 405)
        response = self.client.post(self.url())
        self.assertRedirects(response, self.url("version_detail"))
        self.assertIn("Đã kích hoạt phiên bản quy trình", " ".join(flash(response)))
        self.version.refresh_from_db()
        self.assertEqual(self.version.status, "EFFECTIVE")
        self.assertEqual(len(self.version.content_hash), 64)
        after = RoutingVersion.objects.values().get(pk=self.version.pk)
        self.assertEqual({k: v for k, v in after.items() if k not in ("status", "content_hash")},
                         {k: v for k, v in before.items() if k not in ("status", "content_hash")})
        self.assertIsNone(self.version.approved_by)
        # Idempotent: re-posting an EFFECTIVE version changes nothing.
        self.assertEqual(self.activate().content_hash, self.version.content_hash)

    def test_button_only_for_editable_and_effective_is_trigger_protected(self):
        page = self.client.get(self.url("version_detail"))
        self.assertContains(page, 'id="activate-routing-form"')
        self.assertNotContains(page, "data-open-ended-warning")
        RoutingVersion.objects.filter(pk=self.version.pk).update(effective_to=None)
        self.assertContains(self.client.get(self.url("version_detail")), "data-open-ended-warning")
        self.activate()
        page = self.client.get(self.url("version_detail"))
        self.assertNotContains(page, 'id="activate-routing-form"')
        self.assertContains(page, "Phiên bản đã được chốt")
        with self.assertRaises(DatabaseError), transaction.atomic():
            RoutingVersion.objects.filter(pk=self.version.pk).update(change_reason="Sửa trực tiếp")
        with self.assertRaisesMessage(ValidationError, "Không thể chỉnh sửa"):
            routing_services.remove_operation(workspace=self.workspace, routing=self.routing, version=self.version, instance=self.operation)
        clone = routing_services.create_version(workspace=self.workspace, routing=self.routing, source=self.version,
            data={"batch_size": Decimal(100), "batch_uom": self.kg, "effective_from": None, "effective_to": None, "change_reason": None})
        self.assertEqual((clone.status, clone.routingoperation_set.count()), ("DRAFT", 1))

    def test_validation_error_redirects_with_persistent_message(self):
        RoutingVersion.objects.filter(pk=self.version.pk).update(effective_from=None, effective_to=None)
        for headers in ({}, {"HTTP_HX_REQUEST": "true"}):
            response = self.client.post(self.url(), **headers)
            if headers:
                self.assertEqual((response.status_code, response.headers["HX-Redirect"]), (200, self.url("version_detail")))
            else:
                self.assertRedirects(response, self.url("version_detail"))
            self.assertIn("Không thể kích hoạt phiên bản. Vui lòng nhập ngày bắt đầu hiệu lực", " ".join(flash(response)))
            self.assert_draft()
        page = self.client.post(self.url(), follow=True)
        self.assertContains(page, 'data-severity="error"')

    def test_empty_and_uncostable_operations_rejected(self):
        RoutingOperation.objects.filter(pk=self.operation.pk).update(primary_resource=None)
        with self.assertRaisesMessage(ValidationError, "Công đoạn 10 (MIX): Công đoạn có thời gian sử dụng nhưng chưa chọn nguồn lực chính"):
            self.activate()
        RoutingOperation.objects.filter(pk=self.operation.pk).update(primary_resource=self.machine)
        RoutingVersion.objects.filter(pk=self.version.pk).update(batch_size=None, batch_uom=None)
        with self.assertRaisesMessage(ValidationError, "thiếu sản lượng cơ sở"):
            self.activate()
        self.assert_draft()
        # An operation-level basis is enough, as in the resolver.
        RoutingOperation.objects.filter(pk=self.operation.pk).update(quantity_basis=10, quantity_uom=self.kg)
        self.assertEqual(self.activate().status, "EFFECTIVE")

    def test_resource_outside_operation_work_center_rejected_like_resolver(self):
        # validate_operation would also catch a mismatch, so bypass it to prove the
        # costability check mirrors the resolver on its own (incl. no work center).
        with patch.object(routing_services, "validate_operation"):
            RoutingOperation.objects.filter(pk=self.operation.pk).update(work_center=None)
            with self.assertRaisesMessage(ValidationError, "Nguồn lực chính không thuộc trung tâm sản xuất của công đoạn"):
                self.activate()
            other = WorkCenter.objects.create(organization=self.company, code="PACK", name="Khu đóng gói")
            RoutingOperation.objects.filter(pk=self.operation.pk).update(work_center=other)
            with self.assertRaisesMessage(ValidationError, "Nguồn lực chính không thuộc trung tâm sản xuất của công đoạn"):
                self.activate()
            RoutingOperation.objects.filter(pk=self.operation.pk).update(work_center=self.center, time_uom=self.kg)
            with self.assertRaisesMessage(ValidationError, "không thuộc nhóm thời gian"):
                self.activate()
            self.assert_draft()
            # Zero-time operations are skipped by the resolver, so they never block.
            RoutingOperation.objects.filter(pk=self.operation.pk).update(setup_time=0, run_time=0, primary_resource=None)
            self.assertEqual(self.activate().status, "EFFECTIVE")

    def test_version_without_operations_rejected(self):
        RoutingOperation.objects.filter(pk=self.operation.pk).delete()
        with self.assertRaisesMessage(ValidationError, "chưa có công đoạn"):
            self.activate()
        self.assert_draft()

    def test_inactive_references_rejected(self):
        for record in (self.machine, self.center, self.hour, self.kg, self.mass, self.routing, self.product):
            type(record).objects.filter(pk=record.pk).update(is_active=False)
            with self.subTest(model=type(record).__name__), self.assertRaises(ValidationError):
                self.activate()
            type(record).objects.filter(pk=record.pk).update(is_active=True)
            self.assert_draft()

    def test_overlap_with_other_routing_of_product_is_named_and_boundary_inclusive(self):
        self.effective_peer(start=self.today - timedelta(days=30), end=self.today)
        with self.assertRaises(ValidationError) as caught:
            self.activate()
        message = " ".join(caught.exception.messages)
        self.assertIn("chồng khoảng ngày", message)
        self.assertIn("RT_OTHER phiên bản 1", message)
        self.assertIn(f"từ {self.today - timedelta(days=30):%d/%m/%Y} đến {self.today:%d/%m/%Y}", message)
        self.assertIn(f"chọn ngày bắt đầu hiệu lực từ {self.today + timedelta(days=1):%d/%m/%Y} trở đi", message)
        self.assert_draft()

    def test_adjacent_period_and_inactive_routing_do_not_block(self):
        self.effective_peer(start=self.today - timedelta(days=30), end=self.today - timedelta(days=1))
        self.effective_peer(start=self.today - timedelta(days=30), end=None, code="RT_RETIRED_HEADER", active=False)
        self.assertEqual(self.activate().status, "EFFECTIVE")

    def test_open_ended_effective_version_blocks_with_explicit_period(self):
        self.effective_peer(start=self.today - timedelta(days=60), end=None)
        response = self.client.post(self.url())
        self.assertIn("không giới hạn ngày kết thúc", " ".join(flash(response)))
        self.assertIn("không thể thay thế bằng phiên bản khác", " ".join(flash(response)))
        self.assertIn("liên hệ quản trị hệ thống", " ".join(flash(response)))
        self.assert_draft()

    def test_approved_rejected_and_stale_instance_reloaded_under_lock(self):
        stale = RoutingVersion.objects.get(pk=self.version.pk)
        RoutingVersion.objects.filter(pk=self.version.pk).update(effective_from=None, effective_to=None)
        with self.assertRaisesMessage(ValidationError, "ngày bắt đầu hiệu lực"):
            self.activate(version=stale)
        RoutingVersion.objects.filter(pk=self.version.pk).update(status="APPROVED", effective_from=self.today)
        with self.assertRaisesMessage(ValidationError, "đã được chốt"):
            self.activate()

    def test_csrf_parent_mismatch_foreign_workspace_and_write_hook(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.post(self.url()).status_code, 403)
        other_routing = Routing.objects.create(organization=self.company, product=self.product, code="MISMATCH", name="Khác")
        self.assertEqual(self.client.post(self.url(routing=other_routing)).status_code, 404)
        other = Organization.objects.create(code="OTHER_COMPANY", name="Công ty khác")
        with self.assertRaises(ValidationError):
            routing_services.activate_version(workspace=Workspace(other), routing=self.routing, version=self.version)
        with patch.object(routing_services, "require_write_access", side_effect=PermissionDenied):
            self.assertEqual(self.client.post(self.url()).status_code, 403)
        self.assert_draft()


class ResourceRateLifecycleTests(_CompanyTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Organization.objects.create(code="RATE_LIFECYCLE", name="Công ty kiểm thử")
        cls.today = timezone.localdate()
        cls.vnd = Currency.objects.create(code="VND", name="Đồng Việt Nam", decimal_places=0)
        time = UomCategory.objects.create(code="TIME", name="Thời gian", dimension_code="TIME")
        cls.hour = Uom.objects.create(category=time, code="H", name="Giờ", symbol="h")
        cls.center = WorkCenter.objects.create(organization=cls.company, code="WC", name="Khu phối trộn")
        cls.resource = Resource.objects.create(organization=cls.company, work_center=cls.center, code="MIXER", name="Máy trộn", resource_type="MACHINE")
        cls.other_resource = Resource.objects.create(organization=cls.company, code="LABOR", name="Nhân công", resource_type="LABOR")
        cls.rate = ResourceRate.objects.create(organization=cls.company, resource=cls.resource, rate_type="STANDARD", amount=Decimal("120000.5"),
            currency_code=cls.vnd, per_uom=cls.hour, effective_from=cls.today, effective_to=cls.today + timedelta(days=30))

    def url(self, action, record=None):
        return reverse(f"bom:resource_rate_{action}", args=[(record or self.rate).pk])

    def make_rate(self, *, start, end=None, status="EFFECTIVE", resource=None, rate_type="OVERTIME"):
        return ResourceRate.objects.create(organization=self.company, resource=resource or self.resource, rate_type=rate_type, amount=Decimal(150000),
            currency_code=self.vnd, per_uom=self.hour, effective_from=start, effective_to=end, status=status)

    def status(self, record=None):
        return ResourceRate.objects.values_list("status", flat=True).get(pk=(record or self.rate).pk)

    def test_activate_then_retire_prg_preserves_values(self):
        before = ResourceRate.objects.values().get(pk=self.rate.pk)
        for action in ("activate", "retire"):
            self.assertEqual(self.client.get(self.url(action)).status_code, 405)
        page = self.client.get(self.url("detail"))
        self.assertContains(page, 'id="activate-rate-form"')
        self.assertNotContains(page, 'id="retire-rate-form"')
        response = self.client.post(self.url("activate"))
        self.assertRedirects(response, self.url("detail"))
        self.assertIn("Đã kích hoạt đơn giá nguồn lực.", flash(response))
        self.assertEqual(self.status(), "EFFECTIVE")
        page = self.client.get(self.url("detail"))
        self.assertNotContains(page, 'id="activate-rate-form"')
        self.assertContains(page, 'id="retire-rate-form"')
        response = self.client.post(self.url("retire"))
        self.assertRedirects(response, self.url("detail"))
        self.assertIn("Đã ngừng hiệu lực đơn giá nguồn lực.", flash(response))
        after = ResourceRate.objects.values().get(pk=self.rate.pk)
        self.assertEqual(after.pop("status"), "RETIRED")
        before.pop("status")
        self.assertEqual(after, before)
        page = self.client.get(self.url("detail"))
        self.assertContains(page, "Kích hoạt lại đơn giá")
        self.assertNotContains(page, 'id="retire-rate-form"')
        self.assertEqual(resource_services.retire_resource_rate(workspace=self.workspace, instance=self.rate).status, "RETIRED")
        # RETIRED -> EFFECTIVE re-activation runs every activation check again.
        blocker = self.make_rate(start=self.today, end=self.today + timedelta(days=1))
        response = self.client.post(self.url("activate"))
        self.assertIn("chồng khoảng ngày", " ".join(flash(response)))
        self.assertEqual(self.status(), "RETIRED")
        resource_services.retire_resource_rate(workspace=self.workspace, instance=blocker)
        response = self.client.post(self.url("activate"))
        self.assertIn("Đã kích hoạt đơn giá nguồn lực.", flash(response))
        self.assertEqual(self.status(), "EFFECTIVE")

    def edit_data(self, **changes):
        data = {field: getattr(self.rate, field) for field in ("resource", "rate_type", "amount", "currency_code", "per_uom", "effective_from", "effective_to", "source_reference")}
        data.update(changes)
        return data

    def test_editing_effective_rate_rechecks_overlap(self):
        ResourceRate.objects.filter(pk=self.rate.pk).update(status="EFFECTIVE")
        self.rate.refresh_from_db()
        self.make_rate(start=self.today + timedelta(days=40))
        # Same dates and a non-overlapping change still save; status is preserved.
        saved = resource_services.save_resource_rate(workspace=self.workspace, data=self.edit_data(amount=Decimal(130000)), instance=self.rate)
        self.assertEqual((saved.status, saved.amount), ("EFFECTIVE", Decimal(130000)))
        with self.assertRaises(ValidationError) as caught:
            resource_services.save_resource_rate(workspace=self.workspace, data=self.edit_data(effective_to=None), instance=self.rate)
        self.assertIn("chồng khoảng ngày", caught.exception.message_dict["effective_from"][0])
        self.assertIn("effective_to", caught.exception.message_dict)
        self.rate.refresh_from_db()
        self.assertEqual(self.rate.effective_to, self.today + timedelta(days=30))
        # The form shows the error on the date fields.
        form = {"resource": self.resource.pk, "rate_type": "STANDARD", "amount": "130000", "currency_code": "VND", "per_uom": self.hour.pk,
            "effective_from": self.today.isoformat(), "effective_to": "", "source_reference": ""}
        response = self.client.post(self.url("edit"), form)
        self.assertEqual(response.status_code, 200)
        self.assertIn("effective_from", response.context["form"].errors)
        self.assertIn("chồng khoảng ngày", response.context["form"].errors["effective_from"][0])
        # DRAFT rates keep the previous edit behaviour (checked only at activation).
        draft = self.make_rate(start=self.today, status="DRAFT")
        resource_services.save_resource_rate(workspace=self.workspace, data={**self.edit_data(), "effective_to": None}, instance=draft)

    def test_retire_requires_effective(self):
        response = self.client.post(self.url("retire"))
        self.assertRedirects(response, self.url("detail"))
        self.assertIn("Không thể ngừng hiệu lực đơn giá. Chỉ có thể ngừng hiệu lực đơn giá đang hiệu lực.", flash(response))
        self.assertEqual(self.status(), "DRAFT")

    def test_overlap_any_rate_type_same_resource_rejected_with_details(self):
        conflict = self.make_rate(start=self.today - timedelta(days=10), end=self.today)
        response = self.client.post(self.url("activate"))
        message = " ".join(flash(response))
        self.assertIn("Nguồn lực MIXER đã có đơn giá đang hiệu lực chồng khoảng ngày: loại OVERTIME", message)
        self.assertIn("150.000 VND / Giờ", message)
        self.assertIn(f"đến {self.today:%d/%m/%Y}", message)
        self.assertEqual(self.status(), "DRAFT")
        # Retiring the conflicting rate (or ending it the day before) unblocks activation.
        resource_services.retire_resource_rate(workspace=self.workspace, instance=conflict)
        self.assertEqual(resource_services.activate_resource_rate(workspace=self.workspace, instance=self.rate).status, "EFFECTIVE")

    def test_non_overlapping_other_resource_draft_and_retired_rates_do_not_block(self):
        self.make_rate(start=self.today - timedelta(days=10), end=self.today - timedelta(days=1))
        self.make_rate(start=self.today, resource=self.other_resource)
        self.make_rate(start=self.today, status="RETIRED")
        self.make_rate(start=self.today, status="DRAFT")
        self.make_rate(start=self.today + timedelta(days=31))
        self.assertEqual(resource_services.activate_resource_rate(workspace=self.workspace, instance=self.rate).status, "EFFECTIVE")
        open_ended = self.make_rate(start=self.today + timedelta(days=5), status="DRAFT")
        with self.assertRaisesMessage(ValidationError, "chồng khoảng ngày"):
            resource_services.activate_resource_rate(workspace=self.workspace, instance=open_ended)

    def test_inactive_references_rejected(self):
        for record in (self.resource, self.center, self.hour, self.vnd):
            type(record).objects.filter(pk=record.pk).update(is_active=False)
            with self.subTest(model=type(record).__name__), self.assertRaises(ValidationError):
                resource_services.activate_resource_rate(workspace=self.workspace, instance=self.rate)
            type(record).objects.filter(pk=record.pk).update(is_active=True)
            self.assertEqual(self.status(), "DRAFT")

    def test_csrf_foreign_and_write_hook(self):
        self.assertEqual(Client(enforce_csrf_checks=True).post(self.url("activate")).status_code, 403)
        other = Organization.objects.create(code="OTHER_RATE", name="Công ty khác")
        for service in (resource_services.activate_resource_rate, resource_services.retire_resource_rate):
            with self.assertRaisesMessage(ValidationError, "Không tìm thấy"):
                service(workspace=Workspace(other), instance=self.rate)
        with patch.object(resource_services, "require_write_access", side_effect=PermissionDenied):
            self.assertEqual(self.client.post(self.url("activate")).status_code, 403)
        self.assertEqual(self.status(), "DRAFT")


class AllocationRuleLifecycleTests(_CompanyTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Organization.objects.create(code="RULE_LIFECYCLE", name="Công ty kiểm thử")
        cls.today = timezone.localdate()
        time = UomCategory.objects.create(code="TIME", name="Thời gian", dimension_code="TIME")
        cls.hour = Uom.objects.create(category=time, code="H", name="Giờ", symbol="h")
        cls.pool = CostPool.objects.create(organization=cls.company, code="FACTORY", name="Nhà máy", pool_type="FACTORY_FIXED")
        cls.rule = AllocationRule.objects.create(organization=cls.company, pool=cls.pool, code="MACHINE", name="Phân bổ giờ máy",
            basis_type="MACHINE_HOUR", basis_uom=cls.hour, priority=10, effective_from=cls.today, condition_jsonb={"market": "VN"})

    def url(self, action):
        return reverse(f"bom:allocation_rule_{action}", args=[self.rule.pk])

    def status(self):
        return AllocationRule.objects.values_list("status", flat=True).get(pk=self.rule.pk)

    def test_activate_then_retire_prg_preserves_values(self):
        before = AllocationRule.objects.values().get(pk=self.rule.pk)
        for action in ("activate", "retire"):
            self.assertEqual(self.client.get(self.url(action)).status_code, 405)
        self.assertContains(self.client.get(self.url("detail")), 'id="activate-rule-form"')
        response = self.client.post(self.url("activate"))
        self.assertRedirects(response, self.url("detail"))
        self.assertIn("Đã kích hoạt quy tắc phân bổ.", flash(response))
        page = self.client.get(self.url("detail"))
        self.assertNotContains(page, 'id="activate-rule-form"')
        self.assertContains(page, 'id="retire-rule-form"')
        response = self.client.post(self.url("retire"))
        self.assertIn("Đã ngừng hiệu lực quy tắc phân bổ.", flash(response))
        after = AllocationRule.objects.values().get(pk=self.rule.pk)
        self.assertEqual(after.pop("status"), "RETIRED")
        before.pop("status")
        self.assertEqual(after, before)
        self.assertContains(self.client.get(self.url("detail")), "Kích hoạt lại quy tắc")
        # Re-activation repeats the activation checks.
        CostPool.objects.filter(pk=self.pool.pk).update(is_active=False)
        response = self.client.post(self.url("activate"))
        self.assertRedirects(response, self.url("detail"))
        self.assertIn("Không thể kích hoạt quy tắc. Danh mục tham chiếu đã ngừng hoạt động.", " ".join(flash(response)))
        self.assertEqual(self.status(), "RETIRED")
        CostPool.objects.filter(pk=self.pool.pk).update(is_active=True)
        response = self.client.post(self.url("activate"))
        self.assertIn("Đã kích hoạt quy tắc phân bổ.", flash(response))
        self.assertEqual(self.status(), "EFFECTIVE")

    def test_retire_requires_effective_and_inactive_references_block_activation(self):
        response = self.client.post(self.url("retire"))
        self.assertIn("Chỉ có thể ngừng hiệu lực quy tắc đang hiệu lực.", " ".join(flash(response)))
        for record in (self.pool, self.hour):
            type(record).objects.filter(pk=record.pk).update(is_active=False)
            with self.subTest(model=type(record).__name__), self.assertRaises(ValidationError):
                overhead_services.activate_allocation_rule(workspace=self.workspace, instance=self.rule)
            type(record).objects.filter(pk=record.pk).update(is_active=True)
        self.assertEqual(self.status(), "DRAFT")

    def test_csrf_foreign_and_write_hook(self):
        self.assertEqual(Client(enforce_csrf_checks=True).post(self.url("activate")).status_code, 403)
        other = Organization.objects.create(code="OTHER_RULE", name="Công ty khác")
        with self.assertRaises(ValidationError):
            overhead_services.activate_allocation_rule(workspace=Workspace(other), instance=self.rule)
        with patch.object(overhead_services, "require_write_access", side_effect=PermissionDenied):
            self.assertEqual(self.client.post(self.url("retire")).status_code, 403)
        self.assertEqual(self.status(), "DRAFT")


class LifecycleConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.company = Organization.objects.create(code="LIFECYCLE_RACE", name="Công ty kiểm thử")
        self.workspace = Workspace(self.company)
        self.day = timezone.localdate()
        time = UomCategory.objects.create(code="TIME", name="Thời gian", dimension_code="TIME")
        self.hour = Uom.objects.create(category=time, code="H", name="Giờ", symbol="h")
        self.vnd = Currency.objects.create(code="VND", name="Đồng Việt Nam", decimal_places=0)
        self.product = Product.objects.create(organization=self.company, code="P", name="Sản phẩm", costing_uom=self.hour)
        self.resource = Resource.objects.create(organization=self.company, code="R", name="Nguồn lực", resource_type="LABOR")

    def tearDown(self):
        from apps.costing.run_test_data import cleanup
        cleanup()  # TRUNCATE: EFFECTIVE versions cannot be deleted row by row.
        super().tearDown()

    def simultaneous(self, actions):
        barrier = Barrier(len(actions))

        def execute(action):
            try:
                barrier.wait(timeout=10)
                action()
                return "activated"
            except ValidationError as error:
                self.assertIn("chồng khoảng ngày", " ".join(error.messages))
                return "overlap"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(actions)) as pool:
            return sorted(future.result(timeout=20) for future in [pool.submit(execute, action) for action in actions])

    def test_overlapping_routings_of_one_product_activate_once(self):
        candidates = []
        for code in ("RT_A", "RT_B"):
            routing = Routing.objects.create(organization=self.company, product=self.product, code=code, name="Quy trình")
            version = RoutingVersion.objects.create(routing=routing, version_no=1, effective_from=self.day)
            RoutingOperation.objects.create(routing_version=version, sequence_no=10, operation_code="OP", operation_name="Công đoạn")
            candidates.append((routing, version))
        actions = [lambda r=r, v=v: routing_services.activate_version(workspace=self.workspace, routing=r, version=v) for r, v in candidates]
        self.assertEqual(self.simultaneous(actions), ["activated", "overlap"])
        self.assertEqual(RoutingVersion.objects.filter(routing__product=self.product, status="EFFECTIVE").count(), 1)

    def test_overlapping_rates_of_one_resource_activate_once(self):
        rates = [ResourceRate.objects.create(organization=self.company, resource=self.resource, rate_type=kind, amount=1,
            currency_code=self.vnd, per_uom=self.hour, effective_from=self.day) for kind in ("A", "B")]
        actions = [lambda rate=rate: resource_services.activate_resource_rate(workspace=self.workspace, instance=rate) for rate in rates]
        self.assertEqual(self.simultaneous(actions), ["activated", "overlap"])
        self.assertEqual(ResourceRate.objects.filter(resource=self.resource, status="EFFECTIVE").count(), 1)


class LifecycleCostingIntegrationTests(TestCase):
    """New actions feed the unchanged costing resolvers; stored runs never re-resolve."""

    def setUp(self):
        from apps.costing.run_test_data import golden_data
        self.data = golden_data()
        self.workspace = Workspace(self.data.company)
        for record in (self.data.rate, self.data.rule):
            type(record).objects.filter(pk=record.pk).update(status="DRAFT")
        # Sources outside this feature are sealed as fixtures (activated elsewhere).
        for record in (self.data.recipe_version, self.data.packaging_version, self.data.scheme_version):
            type(record).objects.filter(pk=record.pk).update(status="EFFECTIVE")

    def run_costing(self, **changes):
        from apps.costing.run_services import create_run
        from apps.costing.run_test_data import request_data
        return create_run(workspace=self.workspace, data=request_data(self.data, **changes), idempotency_key=uuid.uuid4())

    def sources(self, run):
        return run.version_snapshot_jsonb["sources"]

    def activate_all(self):
        routing_services.activate_version(workspace=self.workspace, routing=self.data.routing, version=self.data.routing_version)
        resource_services.activate_resource_rate(workspace=self.workspace, instance=self.data.rate)
        overhead_services.activate_allocation_rule(workspace=self.workspace, instance=self.data.rule)

    def test_activated_sources_cost_and_retire_only_affects_new_runs(self):
        self.activate_all()
        run = self.run_costing()
        self.assertEqual(run.run_status, "LOCKED", run.context_jsonb)
        self.assertEqual(run.full_cost, Decimal("60000"))
        for record in (self.data.routing_version, self.data.rate, self.data.rule):
            self.assertIn(f"{record._meta.db_table}:{record.pk}", self.sources(run))
        resource_services.retire_resource_rate(workspace=self.workspace, instance=self.data.rate)
        failed = self.run_costing()
        self.assertEqual(failed.run_status, "FAILED")
        self.assertEqual(failed.context_jsonb["errors"][0]["code"], "MISSING_RATE")
        overhead_services.retire_allocation_rule(workspace=self.workspace, instance=self.data.rule)
        run.refresh_from_db()
        self.assertEqual((run.run_status, run.full_cost), ("LOCKED", Decimal("60000")))

    def test_new_routing_version_used_inside_its_period_old_version_before(self):
        day = self.data.day
        RoutingVersion.objects.filter(pk=self.data.routing_version.pk).update(effective_to=day - timedelta(days=1))
        self.data.routing_version.refresh_from_db()
        self.activate_all()
        new = routing_services.create_version(workspace=self.workspace, routing=self.data.routing, source=self.data.routing_version,
            data={"batch_size": Decimal(1), "batch_uom": self.data.kg, "effective_from": day, "effective_to": None, "change_reason": "Tăng thời gian chạy"})
        RoutingOperation.objects.filter(routing_version=new).update(run_time=2)
        routing_services.activate_version(workspace=self.workspace, routing=self.data.routing, version=new)
        current = self.run_costing()
        self.assertEqual(current.run_status, "LOCKED", current.context_jsonb)
        table = RoutingVersion._meta.db_table
        self.assertIn(f"{table}:{new.pk}", self.sources(current))
        self.assertNotIn(f"{table}:{self.data.routing_version.pk}", self.sources(current))
        self.assertEqual(current.full_cost, Decimal("70000"))
        earlier = self.run_costing(costing_date=day - timedelta(days=5))
        self.assertEqual(earlier.run_status, "LOCKED", earlier.context_jsonb)
        self.assertIn(f"{table}:{self.data.routing_version.pk}", self.sources(earlier))
        self.assertEqual(earlier.full_cost, Decimal("60000"))
