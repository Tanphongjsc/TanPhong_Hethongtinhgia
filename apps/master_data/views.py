from datetime import timedelta
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from django.views.decorators.vary import vary_on_headers

from apps.core.models import CostElement

from .access import require_access
from .constants import COST_SCOPES, PAGE_SIZES, SOURCE_MODES, SORT_FIELDS, VALUE_TYPES, SUPPLIER_PRICE_ACTIVATABLE_STATUSES
from .forms import CostElementForm, CurrencyForm, SupplierForm, SupplierPriceForm, UomCategoryForm, UomForm, UomConversionForm
from . import selectors, services
from .selectors import cost_element_detail as get_element, cost_element_groups, cost_element_list as get_list
from .services import save_cost_element
from .presentation import (
    dimension_label, format_measure, format_number, supplier_detail_fields, supplier_price_amount,
    supplier_price_detail_fields, supplier_price_label, supplier_price_period, unit_text,
)
from .ui_helpers import is_htmx, add_form_error, cell, related_section, saved_response

CATALOG_ROOT = ("Dữ liệu danh mục", None)


def page_context(title, **extra):
    return {
        "page_title": title,
        "resource_label": "phần tử chi phí",
        "page_description": "Quản lý các biến nghiệp vụ được sử dụng trong công thức và phương án tính giá thành.",
        "breadcrumbs": (CATALOG_ROOT, ("Danh mục phần tử chi phí", reverse("master_data:cost_element_list"))),
        **extra,
    }


@require_GET
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def cost_element_list(request):
    workspace = require_access(request)
    page, sort, per_page = get_list(organization=workspace.organization, permissions=workspace.permissions, filters=request.GET)
    list_url = reverse("master_data:cost_element_list")
    groups = cost_element_groups(organization=workspace.organization)
    filter_options = tuple({"name": name, "label": label, "choices": choices, "selected": request.GET.get(name, "")} for name, label, choices in (
        ("group", "Nhóm chi phí", tuple((group.pk, group.name) for group in groups)),
        ("value_type", "Loại giá trị", VALUE_TYPES), ("source_mode", "Nguồn dữ liệu", SOURCE_MODES),
        ("cost_scope", "Phạm vi chi phí", COST_SCOPES),
        ("active", "Trạng thái", (("true", "Đang hoạt động"), ("false", "Ngừng hoạt động"))),
    ))
    context = page_context("Danh mục phần tử chi phí", page_obj=page, elements=page.object_list,
        filters=request.GET, current_sort=sort, per_page=per_page, page_sizes=PAGE_SIZES,
        groups=groups, value_types=VALUE_TYPES, source_modes=SOURCE_MODES, cost_scopes=COST_SCOPES,
        filter_options=filter_options, list_url=list_url, table_id="cost-element-table",
        filter_form_id="cost-element-filters", search_id="cost-element-search",
        search_placeholder="Tìm theo mã, tên hoặc mô tả…",
        sort_options=tuple((prefix + field, {"code": "Mã", "name": "Tên", "value_type": "Loại giá trị", "created_at": "Ngày tạo"}[field] + (" ↓" if prefix else " ↑")) for field in SORT_FIELDS for prefix in ("", "-")),
        has_filters=any(request.GET.get(name) for name in ("q", "group", "value_type", "source_mode", "cost_scope", "active")))
    context["primary_action_url"] = reverse("master_data:cost_element_create") if workspace.permissions.can_create_cost_element else None
    context["primary_action_label"] = "+ Thêm phần tử chi phí"
    return render(request, "master_data/partials/cost_element_table.html" if is_htmx(request) else "master_data/cost_element_list.html", context)


@require_GET
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def cost_element_detail(request, pk):
    request.costing_resource_label = "phần tử chi phí"
    workspace = require_access(request)
    element = get_element(organization=workspace.organization, permissions=workspace.permissions, pk=pk)
    can_edit = workspace.permissions.can_edit_cost_element and (not element.is_sensitive or workspace.permissions.can_manage_sensitive_cost_element)
    context = page_context(element.name, element=element, page_description=None,
        breadcrumbs=(*page_context("")["breadcrumbs"], (element.name, None)),
        currency_text=f"{element.currency_code.code} — {element.currency_code.name}" if element.currency_code else None,
        uom_text=unit_text(element.default_uom) if element.default_uom else None,
        dimension_text=dimension_label(element.dimension_code) if element.dimension_code else None,
        primary_action_url=reverse("master_data:cost_element_edit", args=[element.pk]) if can_edit else None,
        primary_action_label="Chỉnh sửa")
    return render(request, "master_data/partials/cost_element_detail_content.html" if is_htmx(request) else "master_data/cost_element_detail.html", context)


def element_form(request, *, pk=None):
    request.costing_resource_label = "phần tử chi phí"
    workspace = require_access(request, "edit" if pk else "create")
    element = get_element(organization=workspace.organization, permissions=workspace.permissions, pk=pk) if pk else None
    if element and element.is_sensitive and not workspace.permissions.can_manage_sensitive_cost_element:
        raise PermissionDenied("Bạn không có quyền thực hiện thao tác này.")
    form = CostElementForm(request.POST if request.method == "POST" else None,
        organization=workspace.organization, permissions=workspace.permissions, instance=element)
    if request.method == "POST" and form.is_valid():
        try:
            saved = save_cost_element(workspace=workspace, data=form.cleaned_data, instance=element)
        except ValidationError as error:
            add_form_error(form, error)
        except CostElement.DoesNotExist:
            raise Http404("Không tìm thấy phần tử chi phí.") from None
        else:
            messages.success(request, "Đã cập nhật phần tử chi phí." if element else "Đã tạo phần tử chi phí.")
            destination = reverse("master_data:cost_element_detail", args=[saved.pk])
            return saved_response(request, destination)
    if form.is_bound:
        form.mark_errors()
    crumbs = page_context("")["breadcrumbs"]
    crumbs = (*crumbs, (element.name, reverse("master_data:cost_element_detail", args=[element.pk])), ("Chỉnh sửa", None)) if element else (*crumbs, ("Thêm mới", None))
    context = page_context("Chỉnh sửa phần tử chi phí" if element else "Thêm phần tử chi phí", form=form, element=element,
        page_description=None, breadcrumbs=crumbs)
    return render(request, "master_data/partials/cost_element_form_content.html" if is_htmx(request) else "master_data/cost_element_form.html", context)


@require_http_methods(["GET", "POST"])
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def cost_element_create(request):
    return element_form(request)


@require_http_methods(["GET", "POST"])
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def cost_element_edit(request, pk):
    return element_form(request, pk=pk)


# Presentation metadata shared by reference pages. Domain rules remain in
# validators/services and each module keeps an explicit selector and form.
REFERENCE_PAGES = {
    "supplier": ("nhà cung cấp", "Danh mục nhà cung cấp", "Quản lý nhà cung cấp và điều khoản giao dịch.",
        (("code", "Mã", False), ("name", "Tên nhà cung cấp", False), (None, "Mã số thuế", False), (None, "Tiền tệ mặc định", False), (None, "Trạng thái", False), ("created_at", "Ngày tạo", False))),
    "supplier_price": ("giá nhà cung cấp", "Giá nhà cung cấp", "Lịch sử giá mua theo nhà cung cấp, vật tư / hàng hóa và thời gian. Hiệu lực theo ngày hiển thị riêng với trạng thái bản ghi.",
        (("supplier", "Nhà cung cấp", False), ("item", "Vật tư / Hàng hóa", False), ("unit_price", "Đơn giá", True), (None, "Số lượng tối thiểu", True), ("effective_from", "Hiệu lực từ ngày", False), ("effective_to", "Hiệu lực đến ngày", False), (None, "Hiệu lực theo ngày", False), (None, "Trạng thái bản ghi", False))),
    "currency": ("tiền tệ", "Danh mục tiền tệ", "Danh mục tiền tệ dùng chung trong tính giá thành và giá bán.",
        (("code", "Mã", False), ("name", "Tên", False), ("decimal_places", "Số chữ số thập phân", True), (None, "Trạng thái", False))),
    "uom_category": ("nhóm đơn vị tính", "Danh mục nhóm đơn vị tính", "Quản lý nhóm đơn vị tính và mã đại lượng dùng chung.",
        (("code", "Mã", False), ("name", "Tên", False), ("dimension_code", "Mã đại lượng", False), (None, "Trạng thái", False))),
    "uom": ("đơn vị tính", "Danh mục đơn vị tính", "Quản lý đơn vị tính, độ chính xác và nhóm đơn vị tính.",
        (("code", "Mã", False), ("name", "Tên", False), (None, "Ký hiệu", False), ("category", "Nhóm đơn vị tính", False), ("precision", "Độ chính xác", True), (None, "Đơn vị cơ sở", False), (None, "Trạng thái", False))),
    "uom_conversion": ("quy đổi đơn vị tính", "Danh mục quy đổi đơn vị tính", "Quản lý hệ số quy đổi đơn vị tính theo thời gian.",
        (("from_uom", "Đơn vị nguồn", False), ("to_uom", "Đơn vị đích", False), (None, "Hệ số quy đổi", True), (None, "Vật tư / Hàng hóa", False), (None, "Phạm vi", False), ("effective_from", "Hiệu lực từ ngày", False), (None, "Hiệu lực đến ngày", False), (None, "Hiệu lực theo ngày", False))),
}
SEARCH_PLACEHOLDERS = {
    "supplier": "Tìm theo mã, tên hoặc mã số thuế…",
    "supplier_price": "Tìm theo nhà cung cấp hoặc vật tư / hàng hóa…",
    "currency": "Tìm theo mã hoặc tên tiền tệ…",
    "uom_category": "Tìm theo mã, tên hoặc mã đại lượng…",
    "uom": "Tìm theo mã, tên hoặc ký hiệu…",
    "uom_conversion": "Tìm theo đơn vị hoặc vật tư / hàng hóa…",
}


def _reference_context(request, resource, **extra):
    label, title, description, columns = REFERENCE_PAGES[resource]
    request.costing_resource_label = label
    list_url = reverse(f"master_data:{resource}_list")
    return {
        "resource": resource, "resource_label": label, "page_title": title,
        "page_description": description, "columns": columns, "column_count": len(columns) + 1,
        "breadcrumbs": (CATALOG_ROOT, (title, list_url)),
        "list_url": list_url, "detail_url_name": f"master_data:{resource}_detail",
        "edit_url_name": f"master_data:{resource}_edit",
        "table_id": "reference-data-table", "filter_form_id": "reference-data-filters",
        "search_id": "reference-data-search", "search_placeholder": SEARCH_PLACEHOLDERS[resource],
        "count_label": label, "create_label": f"Thêm {label}",
        "rows_template": f"master_data/partials/{resource}_rows.html", **extra,
    }


def record_title(resource, record):
    if resource == "supplier_price":
        return f"{record.supplier.code} / {record.item.code}"
    if resource == "uom_conversion":
        return f"{record.from_uom.code} → {record.to_uom.code}"
    return record.name


def _reference_list(request, *, resource, selector):
    context = _reference_context(request, resource)
    workspace = require_access(request, resource=resource)
    page, sort, per_page = selector(organization=workspace.organization, filters=request.GET)
    filter_options = tuple({"name": name, "label": label, "choices": choices, "selected": request.GET.get(name, request.GET.get("is_active", "") if name == "active" else "")}
        for name, label, choices in selectors.reference_filter_options(resource=resource, organization=workspace.organization))
    sort_options = tuple((prefix + field, label + (" ↓" if prefix else " ↑"))
        for field, label, _ in context["columns"] if field for prefix in ("", "-"))
    context.update(page_obj=page, records=page.object_list, filters=request.GET,
        current_sort=sort, per_page=per_page, page_sizes=PAGE_SIZES, sort_options=sort_options,
        filter_options=filter_options, has_filters=any(request.GET.get(name) for name in ("q", "is_active", *(option["name"] for option in filter_options))),
        can_edit=getattr(workspace.permissions, f"can_edit_{resource}"),
        primary_action_url=reverse(f"master_data:{resource}_create") if getattr(workspace.permissions, f"can_create_{resource}") else None,
        primary_action_label=f"+ {context['create_label']}")
    return render(request, "master_data/partials/reference_data_table.html" if is_htmx(request) else "master_data/reference_data_list.html", context)


def _price_url(name, record):
    return reverse(f"master_data:supplier_price_{name}", args=[record.pk])


def overlap_label(other):
    """"SUP01 / ITEM01 — 1.250.000 VND / kg, 01/03/2026 – không giới hạn"."""
    return f"{other.supplier.code} / {other.item.code} — {supplier_price_amount(other)}, {supplier_price_period(other)}"


def warn_overlaps(request, price):
    """Non-blocking notice: a costing run on the overlapping dates would fail
    because the price resolver finds several matching prices."""
    overlaps = selectors.overlapping_effective_prices(price)
    if overlaps:
        lead = ("Lưu ý: giá này trùng kỳ hiệu lực" if price.status == "EFFECTIVE"
            else "Lưu ý: nếu kích hoạt, giá này sẽ trùng kỳ hiệu lực")
        messages.warning(request, f"{lead} với giá đang hiệu lực khác của cùng vật tư / hàng hóa và tiền tệ "
            f"({'; '.join(overlap_label(other) for other in overlaps)}). Lần tính giá thành vào các ngày trùng sẽ báo lỗi "
            "\"nhiều giá phù hợp\"; hãy điều chỉnh ngày hiệu lực hoặc ngừng dùng một trong các giá.")


def supplier_price_rows(prices, *, show_supplier=True):
    rows = []
    for price in prices:
        reference = price.supplier if show_supplier else price.item
        rows.append((
            cell(f"{reference.code} — {reference.name}", _price_url("detail", price), title=f"{reference.code} — {reference.name}"),
            cell(supplier_price_amount(price), numeric=True, title=format_number(price.unit_price)),
            cell(format_measure(price.min_qty, price.price_uom), numeric=True),
            cell(supplier_price_period(price)),
            cell("", date_status=price.date_status), cell("", status=price.status),
        ))
    return rows


def supplier_price_section(*, organization, can_create, supplier=None, item=None):
    lookup = {"supplier": supplier} if supplier else {"item": item}
    prices = selectors.recent_supplier_prices(organization=organization, **lookup)
    parameter = "supplier" if supplier else "item"
    query = urlencode({parameter: (supplier or item).pk})
    list_url = reverse("master_data:supplier_price_list")
    return related_section(key="supplier-prices", title="Giá nhà cung cấp",
        columns=(("Vật tư / Hàng hóa" if supplier else "Nhà cung cấp", False), ("Đơn giá", True), ("Số lượng tối thiểu", True),
            ("Thời gian hiệu lực", False), ("Hiệu lực theo ngày", False), ("Trạng thái bản ghi", False)),
        rows=supplier_price_rows(prices, show_supplier=not supplier), limit=selectors.RELATED_LIMIT,
        empty="Chưa có giá nhà cung cấp.", more_url=f"{list_url}?{query}",
        add_url=f"{reverse('master_data:supplier_price_create')}?{query}" if can_create else None, add_label="Thêm giá")


def _reference_detail(request, *, resource, pk):
    context = _reference_context(request, resource)
    workspace = require_access(request, resource=resource)
    record = selectors.reference_detail(resource=resource, pk=pk, organization=workspace.organization)
    can_edit = getattr(workspace.permissions, f"can_edit_{resource}")
    primary_action_url = reverse(context["edit_url_name"], args=[record.pk]) if can_edit else None
    if resource == "supplier_price":
        can_create = workspace.permissions.can_create_supplier_price
        context.update(can_edit=can_edit, can_activate_supplier_price=can_edit and record.status in SUPPLIER_PRICE_ACTIVATABLE_STATUSES,
            copy_url=f"{reverse('master_data:supplier_price_create')}?{urlencode({'copy_from': record.pk})}" if can_create else None,
            edit_url=primary_action_url, overlaps=tuple((overlap_label(other), _price_url("detail", other))
                for other in selectors.overlapping_effective_prices(record)))
        primary_action_url = None  # Actions live next to the record status (one primary action).
        fields = supplier_price_detail_fields(record)
    elif resource == "uom_conversion":
        can_edit = can_edit and record.organization_id == workspace.organization.pk
        primary_action_url = primary_action_url if can_edit else None
        source, target = (f"{unit.name} ({unit.code})" for unit in (record.from_uom, record.to_uom))
        fields = (("Đơn vị nguồn", source), ("Đơn vị đích", target),
            ("Hệ số quy đổi", f"×{format_number(record.factor)}"), ("Quy đổi", f"1 {source} = {format_number(record.factor)} {target}"),
            ("Vật tư / Hàng hóa", f"{record.item.code} — {record.item.name}" if record.item else "Áp dụng chung cho mọi vật tư / hàng hóa"),
            ("Phạm vi", "Dùng chung" if record.organization_id is None else "Công ty"),
            ("Hiệu lực từ ngày", record.effective_from.strftime("%d/%m/%Y")), ("Hiệu lực đến ngày", record.effective_to.strftime("%d/%m/%Y") if record.effective_to else "Không giới hạn"),
            ("Nguồn tham chiếu", record.source_reference or "—"))
    else:
        fields = (("Mã", record.code), ("Tên", record.name))
        if resource == "currency":
            fields += (("Số chữ số thập phân", record.decimal_places),)
        elif resource == "uom_category":
            fields += (("Mã đại lượng", dimension_label(record.dimension_code)), ("Mô tả", record.description or "—"))
        elif resource == "supplier":
            fields = supplier_detail_fields(record)
            context["related_sections"] = (supplier_price_section(organization=workspace.organization, supplier=record,
                can_create=workspace.permissions.can_create_supplier_price),)
        else:
            fields += (("Ký hiệu", record.symbol), ("Nhóm đơn vị tính", f"{record.category.name} ({record.category.code})"), ("Độ chính xác", record.precision), ("Đơn vị cơ sở", "Có" if record.is_base else "Không"))
    title = record_title(resource, record)
    context.update(record=record, detail_fields=fields, page_title=title, page_description=None,
        breadcrumbs=(*context["breadcrumbs"], (title, None)),
        primary_action_url=primary_action_url, primary_action_label="Chỉnh sửa")
    return render(request, "master_data/partials/reference_data_detail_content.html" if is_htmx(request) else "master_data/reference_data_detail.html", context)


def _positive_id(value):
    if not value or not value.isascii() or not value.isdecimal() or len(value) > 18 or int(value) == 0:
        return None
    return int(value)


PRICE_COPY_FIELDS = ("min_qty", "unit_price", "tax_inclusive", "tax_rate", "tax_recoverable_ratio", "source_type", "source_reference")


def _supplier_price_initial(request, workspace):
    """Create-form prefill from GET only (nothing is saved): ?copy_from=<price>
    copies a company price into a new DRAFT period; ?supplier= / ?item= preselect."""
    organization = workspace.organization
    if "copy_from" in request.GET:
        source_id = _positive_id(request.GET["copy_from"])
        if source_id is None:
            raise Http404
        source = selectors.reference_detail(resource="supplier_price", pk=source_id, organization=organization)
        start = source.effective_to + timedelta(days=1) if source.effective_to else max(timezone.localdate(), source.effective_from + timedelta(days=1))
        initial = {name: getattr(source, f"{name}_id") for name in ("supplier", "item", "price_uom", "currency_code")}
        initial.update({name: getattr(source, name) for name in PRICE_COPY_FIELDS}, effective_from=start, effective_to=None)
        notice = (f"Tạo giá kỳ mới từ giá {supplier_price_label(source)}. Giá mới được lưu ở trạng thái Nháp; giá cũ giữ nguyên. "
            "Kiểm tra đơn giá và ngày hiệu lực trước khi lưu.")
        if source.status == "EFFECTIVE" and source.effective_to is None:
            notice += (" Giá cũ đang hiệu lực không có ngày kết thúc: hãy đặt ngày kết thúc cho giá cũ trước khi kích hoạt giá mới "
                "để lần tính giá thành không gặp hai giá trùng kỳ.")
        return initial, notice
    initial = {}
    supplier_id, item_id = _positive_id(request.GET.get("supplier", "")), _positive_id(request.GET.get("item", ""))
    if supplier_id:
        supplier = selectors.supplier_default_currency(organization=organization, pk=supplier_id)
        if supplier:
            initial["supplier"], currency_code = supplier
            if currency_code:
                initial["currency_code"] = currency_code
    if item_id:
        initial["item"] = item_id  # The form queryset is company-scoped; foreign ids are never selectable.
    return initial, None


def _reference_form(request, *, resource, form_class, service, pk=None):
    context = _reference_context(request, resource)
    workspace = require_access(request, "edit" if pk is not None else "create", resource=resource)
    record = selectors.reference_detail(resource=resource, pk=pk, organization=workspace.organization) if pk is not None else None
    if resource == "uom_conversion" and record and record.organization_id != workspace.organization.pk:
        raise PermissionDenied("Bạn không có quyền chỉnh sửa quy đổi dùng chung trong phạm vi công ty này.")
    initial, copy_notice = ({}, None)
    if resource == "supplier_price" and record is None and request.method == "GET":
        initial, copy_notice = _supplier_price_initial(request, workspace)
    form = form_class(request.POST if request.method == "POST" else None, workspace=workspace, instance=record, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            saved = service(workspace=workspace, data=form.cleaned_data, instance=record)
        except ValidationError as error:
            add_form_error(form, error)
        else:
            if resource == "supplier_price":
                warn_overlaps(request, saved)
            if record is None and resource == "supplier_price" and request.POST.get("_addanother"):
                messages.success(request, f"Đã tạo {context['resource_label']}. Tiếp tục thêm giá mới.")
                return saved_response(request, f"{reverse('master_data:supplier_price_create')}?{urlencode({'supplier': saved.supplier_id})}")
            messages.success(request, f"Đã {'cập nhật' if record else 'tạo'} {context['resource_label']}.")
            destination = reverse(context["detail_url_name"], args=[saved.pk])
            return saved_response(request, destination)
    if form.is_bound:
        form.mark_errors()
    if record:
        title = record_title(resource, record)
        crumbs = (*context["breadcrumbs"], (title, reverse(context["detail_url_name"], args=[record.pk])), ("Chỉnh sửa", None))
    else:
        crumbs = (*context["breadcrumbs"], ("Thêm mới", None))
    context.update(form=form, record=record, page_title=f"{'Chỉnh sửa' if record else 'Thêm'} {context['resource_label']}",
        page_description=None, breadcrumbs=crumbs,
        cancel_url=reverse(context["detail_url_name"], args=[record.pk]) if record else context["list_url"])
    if resource == "supplier_price":
        context["save_and_add"] = record is None
        if record and record.status == "EFFECTIVE":
            context["form_warning"] = ("Giá đang được dùng để tính giá thành. Sửa giá này sẽ thay đổi lịch sử: các lần tính giá thành mới "
                "sẽ dùng giá đã sửa và không còn giữ được giá cũ. Khi nhà cung cấp báo giá cho kỳ mới, hãy dùng \"Tạo giá kỳ mới\" thay vì sửa.")
            context["form_warning_url"] = f"{reverse('master_data:supplier_price_create')}?{urlencode({'copy_from': record.pk})}"
        context["form_notice"] = copy_notice or (
            "Chỉnh sửa sẽ thay đổi bản ghi lịch sử này. Khi cập nhật báo giá cho kỳ mới, hãy thêm bản ghi mới để giữ giá cũ. Trạng thái bản ghi hiện có được giữ nguyên."
            if record else "Giá mới được lưu ở trạng thái Nháp. Sau khi lưu, mở chi tiết và chọn Kích hoạt giá để đưa giá vào hiệu lực."
        )
    return render(request, "master_data/partials/reference_data_form_content.html" if is_htmx(request) else "master_data/reference_data_form.html", context)


@require_GET
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def currency_list(request):
    return _reference_list(request, resource="currency", selector=selectors.currency_list)


@require_GET
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def currency_detail(request, code):
    return _reference_detail(request, resource="currency", pk=code)


@require_http_methods(["GET", "POST"])
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def currency_create(request):
    return _reference_form(request, resource="currency", form_class=CurrencyForm, service=services.save_currency)


@require_http_methods(["GET", "POST"])
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def currency_edit(request, code):
    return _reference_form(request, resource="currency", form_class=CurrencyForm, service=services.save_currency, pk=code)


@require_GET
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def uom_category_list(request):
    return _reference_list(request, resource="uom_category", selector=selectors.uom_category_list)


@require_GET
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def uom_category_detail(request, pk):
    return _reference_detail(request, resource="uom_category", pk=pk)


@require_http_methods(["GET", "POST"])
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def uom_category_create(request):
    return _reference_form(request, resource="uom_category", form_class=UomCategoryForm, service=services.save_uom_category)


@require_http_methods(["GET", "POST"])
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def uom_category_edit(request, pk):
    return _reference_form(request, resource="uom_category", form_class=UomCategoryForm, service=services.save_uom_category, pk=pk)


@require_GET
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def uom_list(request):
    return _reference_list(request, resource="uom", selector=selectors.uom_list)


@require_GET
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def uom_detail(request, pk):
    return _reference_detail(request, resource="uom", pk=pk)


@require_http_methods(["GET", "POST"])
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def uom_create(request):
    return _reference_form(request, resource="uom", form_class=UomForm, service=services.save_uom)


@require_http_methods(["GET", "POST"])
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def uom_edit(request, pk):
    return _reference_form(request, resource="uom", form_class=UomForm, service=services.save_uom, pk=pk)


@require_GET
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def uom_conversion_list(request):
    return _reference_list(request, resource="uom_conversion", selector=selectors.uom_conversion_list)


@require_GET
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def uom_conversion_detail(request, pk):
    return _reference_detail(request, resource="uom_conversion", pk=pk)


@require_http_methods(["GET", "POST"])
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def uom_conversion_create(request):
    return _reference_form(request, resource="uom_conversion", form_class=UomConversionForm, service=services.save_uom_conversion)


@require_http_methods(["GET", "POST"])
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def uom_conversion_edit(request, pk):
    return _reference_form(request, resource="uom_conversion", form_class=UomConversionForm, service=services.save_uom_conversion, pk=pk)


@require_GET
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def supplier_list(request):
    return _reference_list(request, resource="supplier", selector=selectors.supplier_list)


@require_GET
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def supplier_detail(request, pk):
    return _reference_detail(request, resource="supplier", pk=pk)


@require_http_methods(["GET", "POST"])
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def supplier_create(request):
    return _reference_form(request, resource="supplier", form_class=SupplierForm, service=services.save_supplier)


@require_http_methods(["GET", "POST"])
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def supplier_edit(request, pk):
    return _reference_form(request, resource="supplier", form_class=SupplierForm, service=services.save_supplier, pk=pk)


@require_GET
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def supplier_price_list(request):
    return _reference_list(request, resource="supplier_price", selector=selectors.supplier_price_list)


@require_GET
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def supplier_price_detail(request, pk):
    return _reference_detail(request, resource="supplier_price", pk=pk)


@require_http_methods(["GET", "POST"])
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def supplier_price_create(request):
    return _reference_form(request, resource="supplier_price", form_class=SupplierPriceForm, service=services.save_supplier_price)


@require_http_methods(["GET", "POST"])
@vary_on_headers("HX-Request", "HX-History-Restore-Request")
def supplier_price_edit(request, pk):
    return _reference_form(request, resource="supplier_price", form_class=SupplierPriceForm, service=services.save_supplier_price, pk=pk)


@require_POST
def supplier_price_activate(request, pk):
    workspace = require_access(request, "edit", resource="supplier_price")
    record = selectors.reference_detail(resource="supplier_price", pk=pk, organization=workspace.organization)
    try:
        price = services.activate_supplier_price(workspace=workspace, instance=record)
    except ValidationError as error:
        # PRG: persistent error toasts survive the redirect; refresh never re-posts.
        for message in error.messages:
            messages.error(request, f"Không thể kích hoạt giá nhà cung cấp. {message}")
    else:
        messages.success(request, "Đã kích hoạt giá nhà cung cấp.")
        warn_overlaps(request, price)
    return saved_response(request, reverse("master_data:supplier_price_detail", args=[pk]))
