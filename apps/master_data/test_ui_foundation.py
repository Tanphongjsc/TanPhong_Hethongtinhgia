"""Shared UI foundation: money/date-status presentation, components and fields."""
from decimal import Decimal
from types import SimpleNamespace

from django import forms
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.template import Context, Template
from django.template.loader import get_template
from django.test import RequestFactory, TestCase

from apps.core.models import Uom
from apps.master_data.forms import PercentageField, ReferenceChoiceField, UnitChoiceField
from apps.master_data.presentation import DATE_STATUS_LABELS, date_status_label, display_label, format_money


def render(template_name, **context):
    return get_template(template_name).render(context)


class MoneyFormatTests(TestCase):
    def test_rounds_half_even_to_currency_places_with_vietnamese_separators(self):
        price = Decimal("89972.41379310")
        self.assertEqual(format_money(price, 0), "89.972")
        self.assertEqual(format_money(price, 2), "89.972,41")
        self.assertEqual(format_money(Decimal("2.5"), 0), "2")
        self.assertEqual(format_money(Decimal("3.5"), 0), "4")
        self.assertEqual(format_money(Decimal("1234567.005"), 2), "1.234.567,00")
        self.assertEqual(format_money(Decimal("100.5"), 2), "100,50")
        self.assertEqual(format_money(Decimal("-0.4"), 0), "0")
        self.assertEqual(format_money(Decimal("-1500.6"), "0"), "-1.501")

    def test_missing_values_and_unknown_places(self):
        self.assertEqual(format_money(None, 0), "—")
        self.assertEqual(format_money("", 0), "—")
        self.assertEqual(format_money(Decimal("NaN"), 0), "—")
        # Without the currency's places nothing is rounded away.
        self.assertEqual(format_money(Decimal("89972.41379310"), None), "89.972,4137931")

    def test_filter_and_component_keep_full_precision_in_tooltip(self):
        value = Decimal("89972.41379310")
        html = Template("{% load workspace_tags %}{{ value|vn_money:places }}").render(Context({"value": value, "places": 0}))
        self.assertEqual(html, "89.972")
        html = render("components/money.html", value=value, places=0, currency="VND")
        self.assertIn('title="89.972,4137931 VND"', html)
        self.assertIn(">89.972 VND</span>", html)
        self.assertIn("tabular-nums", html)
        self.assertIn("—", render("components/money.html", value=None, places=0, currency="VND"))
        self.assertNotIn("VND", render("components/money.html", value=None, places=0, currency="VND"))


class DateStatusTests(TestCase):
    def test_labels_never_reuse_record_status_vocabulary(self):
        self.assertEqual(set(DATE_STATUS_LABELS), {"UNDATED", "FUTURE", "EFFECTIVE", "EXPIRED"})
        self.assertEqual(date_status_label("EFFECTIVE"), "Trong kỳ hiệu lực")
        self.assertEqual(date_status_label("FUTURE"), "Chưa tới kỳ")
        self.assertEqual(date_status_label("EXPIRED"), "Hết kỳ")
        self.assertEqual(date_status_label("UNDATED"), "Chưa đặt kỳ")
        self.assertNotEqual(date_status_label("EFFECTIVE"), display_label("EFFECTIVE"))
        self.assertEqual(display_label("EFFECTIVE"), "Đang hiệu lực")  # Record status is unchanged.

    def test_badge_is_neutral_and_distinct_from_status_badge(self):
        html = render("components/date_status_badge.html", status="EFFECTIVE")
        self.assertIn('data-date-status="EFFECTIVE"', html)
        self.assertIn("ui-date-badge", html)
        self.assertIn("Trong kỳ hiệu lực", html)
        self.assertIn("#calendar-clock", html)
        self.assertNotIn("emerald", html)
        self.assertNotIn("data-status=", html)


class ComponentMarkupTests(TestCase):
    def toast(self, tags):
        class Message(SimpleNamespace):
            def __str__(self):
                return "Nội dung"
        return render("components/toast.html", message=Message(tags=tags))

    def test_toast_icon_and_role_follow_severity(self):
        cases = {"error": ("#circle-alert", 'role="alert"'), "warning": ("#triangle-alert", 'role="status"'),
                 "info": ("#info", 'role="status"'), "success": ("#circle-check", 'role="status"')}
        for tags, (icon, role) in cases.items():
            with self.subTest(tags=tags):
                html = self.toast(tags)
                self.assertIn(icon, html)
                self.assertIn(role, html)
                self.assertIn(f'data-severity="{tags}"', html)
        self.assertNotIn("#circle-check", self.toast("error"))
        self.assertIn('role="status"', self.toast(""))

    def test_button_variant_icon_and_legacy_fallback(self):
        html = render("components/button.html", href="/x/", label="Mở", primary=True)
        self.assertIn("ui-button--primary", html)
        self.assertNotIn("arrow-up-right", html)
        self.assertNotIn("<svg", html)
        html = render("components/button.html", label="Xác nhận xóa", primary=True, type="submit")
        self.assertIn("ui-button--danger", html)
        self.assertIn("#trash-2", html)
        html = render("components/button.html", label="Ngừng hiệu lực", variant="danger", icon="power-off", type="submit")
        self.assertIn("ui-button--danger", html)
        self.assertIn("#power-off", html)
        html = render("components/button.html", label="Lưu", primary=True, variant="secondary")
        self.assertIn("ui-button--secondary", html)
        self.assertNotIn("ui-button--primary", html)
        self.assertIn("ui-button--secondary", render("components/button.html", label="Lọc"))
        self.assertIn("data-list-return", render("components/button.html", href="/x/", label="Hủy", list_return=True))

    def test_page_header_turns_plus_prefix_into_icon(self):
        html = render("layouts/page_header.html", page_title="Tiêu đề", primary_action_url="/new/", primary_action_label="+ Thêm mới")
        self.assertIn("#plus", html)
        self.assertRegex(html, r">\s*Thêm mới</a>")
        self.assertIn('aria-label="+ Thêm mới"', html)
        html = render("layouts/page_header.html", page_title="Tiêu đề", primary_action_url="/run/", primary_action_label="Chạy lại")
        self.assertNotIn("<svg", html)
        self.assertIn(">Chạy lại</a>", html)

    def test_modal_confirm_variant_wins_over_title_heuristic(self):
        base = {"modal_id": "m", "modal_description": "Mô tả", "confirm_form_id": "f", "confirm_label": "OK"}
        self.assertIn("ui-button--danger", render("components/modal.html", modal_title="Xóa dòng", **base))
        self.assertIn("ui-button--primary", render("components/modal.html", modal_title="Xóa dòng", confirm_variant="primary", **base))
        html = render("components/modal.html", modal_title="Kích hoạt", confirm_variant="danger", **base)
        self.assertIn("ui-button--danger", html)
        self.assertIn('aria-describedby="m-description"', html)
        self.assertIn('id="m-description"', html)

    def test_form_error_summary_uses_display_labels(self):
        class Sample(forms.Form):
            output = forms.CharField(label="Nhãn hiển thị")
        html = render("partials/form_errors.html", form=Sample(data={}))
        self.assertIn(">Tên hiển thị</a>", html)
        self.assertNotIn(">Nhãn hiển thị</a>", html)


class PaginationTests(TestCase):
    def render_page(self, number, count=340, query="q=abc&page={}"):
        page = Paginator(range(count), 25).get_page(number)
        request = RequestFactory().get("/master-data/items/?" + query.format(number))
        return render("components/pagination.html", page_obj=page, request=request, page_sizes=(25, 50, 100), per_page=25,
            table_id="item-table", filter_form_id="item-filters")

    def test_range_total_and_elided_numbers(self):
        html = self.render_page(7)
        self.assertIn("Hiển thị <span class=\"tabular-nums\">151–175</span> / <span class=\"tabular-nums\">340</span>", html)
        self.assertIn("Trang 7 / 14", html)
        self.assertIn('<span class="ui-page-link" aria-current="page">7</span>', html)
        for number in (1, 5, 6, 8, 9, 14):
            self.assertIn(f'href="/master-data/items/?q=abc&amp;page={number}" hx-get="/master-data/items/?q=abc&amp;page={number}" class="ui-page-link" aria-label="Trang {number}"', html)
        for number in (2, 3, 4, 10, 11, 12, 13):
            self.assertNotIn(f'aria-label="Trang {number}"', html)
        self.assertEqual(html.count("…"), 2)
        self.assertIn('id="page-size"', html)
        self.assertIn("Trước</a>", html)
        self.assertIn(">Sau", html)

    def test_single_page_and_empty_list(self):
        html = self.render_page(1, count=3)
        self.assertIn("1–3</span> / <span class=\"tabular-nums\">3</span>", html)
        self.assertNotIn("ui-page-numbers", html)
        html = self.render_page(1, count=0)
        self.assertIn("Không có bản ghi", html)


class PercentageFieldTests(TestCase):
    def test_user_types_percent_and_form_returns_ratio(self):
        field = PercentageField(required=False)
        self.assertEqual(field.clean("10"), Decimal("0.1"))
        self.assertEqual(field.clean("12.5"), Decimal("0.125"))
        self.assertEqual(field.clean("0"), Decimal("0"))
        self.assertEqual(field.clean("100"), Decimal("1"))
        self.assertIsNone(field.clean(""))
        with self.assertRaises(ValidationError):
            field.clean("100.5")
        with self.assertRaises(ValidationError):
            field.clean("-1")
        with self.assertRaises(ValidationError):
            field.clean("1.1234567")  # Default 6 decimal places on the typed percent.

    def test_bounds_and_places_are_configurable(self):
        field = PercentageField(max_value=None, min_value=None, decimal_places=8, max_digits=14)
        self.assertEqual(field.clean("250"), Decimal("2.5"))
        self.assertEqual(field.clean("-5"), Decimal("-0.05"))
        self.assertEqual(field.clean("1.12345678"), Decimal("0.0112345678"))
        self.assertNotIn("max", field.widget.attrs)
        self.assertEqual(str(PercentageField(max_value=99).widget.attrs["max"]), "99")

    def test_saved_ratio_is_displayed_as_percent(self):
        class Sample(forms.Form):
            tax_rate = PercentageField(label="Thuế suất (%)")
        form = Sample(initial={"tax_rate": Decimal("0.100000")})
        html = str(form["tax_rate"])
        self.assertIn('value="10"', html)
        self.assertIn('data-unit="%"', html)
        self.assertIn('min="0"', html)
        self.assertIn('max="100"', html)
        bound = Sample(data={"tax_rate": "8"})
        self.assertTrue(bound.is_valid())
        self.assertEqual(bound.cleaned_data["tax_rate"], Decimal("0.08"))
        self.assertIn('value="8"', str(bound["tax_rate"]))  # Submitted input is preserved as typed.
        invalid = Sample(data={"tax_rate": "abc"})
        self.assertFalse(invalid.is_valid())


class SearchableSelectTests(TestCase):
    def test_reference_fields_opt_into_tom_select(self):
        for field_class in (ReferenceChoiceField, UnitChoiceField):
            field = field_class(queryset=Uom.objects.none())
            self.assertTrue(field.widget.attrs["data-searchable"])
            self.assertIn("data-searchable", field.widget.render("uom", None))
        self.assertIn("data-searchable", render("components/filter_select.html", name="item", label="Vật tư", choices=(), selected=""))
