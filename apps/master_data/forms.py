from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone
from decimal import Decimal

from apps.core.models import CostElement, CostElementGroup, Currency, Item, Supplier, SupplierPrice, Uom, UomCategory, UomConversion
from .constants import ACCOUNTING_SCOPES, COST_SCOPES, CURRENCY_FIELDS, EDITABLE_FIELDS, ROUNDING_MODES, SOURCE_MODES, UOM_CATEGORY_FIELDS, UOM_CONVERSION_FIELDS, UOM_FIELDS, VALUE_TYPES
from .validators import (
    normalize_cost_element, normalize_reference_values, validate_cost_element,
    validate_currency, validate_uom_category, validate_uom, validate_uom_conversion,
    normalize_supplier_values, validate_supplier, validate_supplier_price,
)
from .constants import SUPPLIER_FIELDS, SUPPLIER_PRICE_FIELDS
from .presentation import DIMENSION_SUGGESTIONS, SUPPLIER_PRICE_SOURCE_TYPES, datalist_options, dimension_label, display_label

FIELD_CLASSES = "w-full rounded border border-slate-300 bg-white px-3 py-2 text-sm focus:border-brand-600 focus:ring-1 focus:ring-brand-600 disabled:bg-slate-100"


class CompactNumberInput(forms.NumberInput):
    """Trim insignificant zeroes on initial values, preserve submitted input."""
    def format_value(self, value):
        if isinstance(value, Decimal):
            text = format(value, "f")
            return text.rstrip("0").rstrip(".") if "." in text else text
        return super().format_value(value)


class PercentageField(forms.DecimalField):
    """Shared percent input: the user types 10 for 10%, the form returns the exact
    Decimal ratio 0.1 stored by the DB, and saved ratios are shown ×100 again.
    Bounds/decimal_places apply to the typed percent (default 0..100, 6 places)."""
    def __init__(self, *, min_value=0, max_value=100, max_digits=9, decimal_places=6, **kwargs):
        attrs = {"step": "any", "data-unit": "%"}
        if min_value is not None:
            attrs["min"] = str(min_value)
        if max_value is not None:
            attrs["max"] = str(max_value)
        kwargs.setdefault("widget", CompactNumberInput(attrs=attrs))
        super().__init__(max_digits=max_digits, decimal_places=decimal_places, min_value=min_value,
            max_value=max_value, **kwargs)

    def clean(self, value):
        value = super().clean(value)
        return value / Decimal(100) if value is not None else None

    def prepare_value(self, value):
        return Decimal(value) * Decimal(100) if isinstance(value, (int, Decimal)) and not isinstance(value, bool) else value


class ReferenceChoiceField(forms.ModelChoiceField):
    """Company reference select; data-searchable enables the Tom Select combobox
    in static/js/app.js when the list has more than 8 options."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.widget.attrs.setdefault("data-searchable", True)

    def label_from_instance(self, instance):
        suffix = " (ngừng hoạt động)" if not instance.is_active else ""
        return f"{instance.code} — {instance.name}{suffix}"


class UnitChoiceField(ReferenceChoiceField):
    def label_from_instance(self, instance):
        suffix = " (ngừng hoạt động)" if not instance.is_active else ""
        return f"{instance.name} ({instance.symbol}){suffix}"


class DatalistTextInput(forms.TextInput):
    """Free-text input with native <datalist> suggestions; no value restriction."""
    def __init__(self, attrs=None, options=()):
        super().__init__(attrs)
        self.options = options

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        context["widget"]["attrs"]["list"] = f"{context['widget']['attrs'].get('id') or name}_suggestions"
        return context

    def render(self, name, value, attrs=None, renderer=None):
        from django.utils.html import format_html, format_html_join
        html = super().render(name, value, attrs, renderer)
        list_id = f"{(attrs or {}).get('id') or name}_suggestions"
        options = format_html_join("", '<option value="{}">{}</option>', self.options)
        return format_html('{}<datalist id="{}">{}</datalist>', html, list_id, options)


def dimension_datalist(field, existing):
    field.widget = DatalistTextInput(options=datalist_options(DIMENSION_SUGGESTIONS, existing, dimension_label))
    field.help_text = ("Chọn gợi ý hoặc nhập mã đại lượng bằng chữ in hoa, ví dụ MASS (khối lượng), LENGTH (chiều dài), "
        "VOLUME (thể tích). Vật tư / hàng hóa lọc đơn vị trọng lượng theo MASS và đơn vị kích thước theo LENGTH.")


class GroupedModelChoiceIterator(forms.models.ModelChoiceIterator):
    """Unit options grouped by UoM category as <optgroup>; one query."""
    def __iter__(self):
        if self.field.empty_label is not None:
            yield ("", self.field.empty_label)
        groups = {}
        for unit in self.queryset:
            groups.setdefault(unit.category.name, []).append(self.choice(unit))
        yield from groups.items()


class GroupedUnitChoiceField(ReferenceChoiceField):
    iterator = GroupedModelChoiceIterator

    def label_from_instance(self, instance):
        suffix = " (ngừng hoạt động)" if not instance.is_active else ""
        return f"{instance.name} ({instance.code}){suffix}"


class CostElementForm(forms.ModelForm):
    group = ReferenceChoiceField(queryset=CostElementGroup.objects.none(), required=False, label="Nhóm chi phí")
    currency_code = ReferenceChoiceField(queryset=Currency.objects.none(), required=False, label="Tiền tệ")
    default_uom = ReferenceChoiceField(queryset=Uom.objects.none(), required=False, label="Đơn vị tính mặc định")
    value_type = forms.ChoiceField(choices=VALUE_TYPES, label="Loại giá trị")
    default_source_mode = forms.ChoiceField(choices=SOURCE_MODES, label="Nguồn dữ liệu")
    accounting_scope = forms.ChoiceField(choices=ACCOUNTING_SCOPES, label="Phạm vi kế toán")
    cost_scope = forms.ChoiceField(choices=COST_SCOPES, label="Phạm vi chi phí")
    rounding_mode = forms.ChoiceField(choices=ROUNDING_MODES, label="Phương pháp làm tròn")
    rounding_scale = forms.IntegerField(min_value=0, max_value=12, initial=6, label="Số chữ số làm tròn", help_text="Từ 0 đến 12 chữ số thập phân.")

    class Meta:
        model = CostElement
        fields = EDITABLE_FIELDS
        labels = {
            "code": "Mã", "name": "Tên", "description": "Mô tả", "dimension_code": "Đại lượng",
            "is_sensitive": "Dữ liệu nhạy cảm", "is_active": "Đang hoạt động",
        }
        help_texts = {
            "code": "Mã được chuẩn hóa thành chữ hoa, không có khoảng trắng ở đầu/cuối.",
            "is_sensitive": "Đánh dấu dữ liệu cần thận trọng khi sử dụng hoặc chia sẻ.",
        }
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, organization, permissions, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self.instance.organization = organization
        self.fields["group"].queryset = CostElementGroup.objects.filter(organization=organization).filter(Q(is_active=True) | Q(pk=self.instance.group_id)).order_by("display_order", "code")
        self.fields["currency_code"].queryset = Currency.objects.filter(Q(is_active=True) | Q(pk=self.instance.currency_code_id)).order_by("code")
        self.fields["default_uom"].queryset = Uom.objects.filter(Q(is_active=True) | Q(pk=self.instance.default_uom_id)).select_related("category").order_by("code")
        self.fields["is_sensitive"].disabled = not permissions.can_manage_sensitive_cost_element
        if self.fields["is_sensitive"].disabled:
            self.fields["is_sensitive"].help_text += " Bạn không có quyền thay đổi."
        dimension_datalist(self.fields["dimension_code"], CostElement.objects.filter(organization=organization)
            .exclude(dimension_code__isnull=True).values_list("dimension_code", flat=True).distinct().order_by("dimension_code")[:50])
        for name, field in self.fields.items():
            field.widget.attrs["class"] = "h-4 w-4 rounded border-slate-300 accent-brand-600" if isinstance(field.widget, forms.CheckboxInput) else FIELD_CLASSES
            field.widget.attrs["aria-describedby"] = f"{self[name].auto_id}_help {self[name].auto_id}_errors"
        if self.is_bound:
            self.mark_errors()

    def mark_errors(self):
        for name in self.errors:
            if name in self.fields:
                self.fields[name].widget.attrs["aria-invalid"] = "true"

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()

    def clean_name(self):
        return self.cleaned_data["name"].strip()

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        data = normalize_cost_element(data)
        try:
            validate_cost_element(data=data, organization=self.organization, instance=self.instance)
        except ValidationError as error:
            for name, errors in error.message_dict.items():
                self.add_error(name, errors)
        return data

    @property
    def sections(self):
        return (
            ("Thông tin chung", tuple(self[name] for name in ("group", "code", "name", "description"))),
            ("Cấu hình giá trị", tuple(self[name] for name in ("value_type", "dimension_code", "default_source_mode", "currency_code", "default_uom", "rounding_scale", "rounding_mode"))),
            ("Phạm vi", tuple(self[name] for name in ("accounting_scope", "cost_scope"))),
            ("Bảo mật & trạng thái", tuple(self[name] for name in ("is_sensitive", "is_active"))),
        )


class ReferenceDataForm(forms.ModelForm):
    """Shared field presentation and validation plumbing for reference forms."""
    uppercase_fields = ("code",)
    normalize_values = staticmethod(normalize_reference_values)

    def __init__(self, *args, workspace, **kwargs):
        self.workspace = workspace
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            field.widget.attrs["class"] = "h-4 w-4 rounded border-slate-300 accent-brand-600" if isinstance(field.widget, forms.CheckboxInput) else FIELD_CLASSES
            field.widget.attrs["aria-describedby"] = f"{self[name].auto_id}_help {self[name].auto_id}_errors"

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        data = self.normalize_values(data, uppercase=self.uppercase_fields)
        try:
            self.validate_values(data=data, organization=self.workspace.organization, instance=self.instance)
        except ValidationError as error:
            for name, errors in error.message_dict.items():
                self.add_error(name, errors)
        return data

    def mark_errors(self):
        for name in self.errors:
            if name in self.fields:
                self.fields[name].widget.attrs["aria-invalid"] = "true"

    @property
    def sections(self):
        return (("Thông tin danh mục", tuple(self)),)


class CurrencyForm(ReferenceDataForm):
    validate_values = staticmethod(validate_currency)
    decimal_places = forms.IntegerField(min_value=0, max_value=8, initial=2, label="Số chữ số thập phân", help_text="Từ 0 đến 8.")

    class Meta:
        model = Currency
        fields = CURRENCY_FIELDS
        labels = {"code": "Mã tiền tệ", "name": "Tên", "is_active": "Đang hoạt động"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance._state.adding:
            self.uppercase_fields = ()  # Preserve existing primary keys, including legacy casing.
            self.fields["code"].disabled = True
            self.fields["code"].help_text = "Mã tiền tệ là định danh cố định; không thay đổi khi chỉnh sửa."


class UomCategoryForm(ReferenceDataForm):
    validate_values = staticmethod(validate_uom_category)
    uppercase_fields = ("code", "dimension_code")

    class Meta:
        model = UomCategory
        fields = UOM_CATEGORY_FIELDS
        labels = {"code": "Mã nhóm", "name": "Tên", "dimension_code": "Mã đại lượng", "description": "Mô tả", "is_active": "Đang hoạt động"}
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        dimension_datalist(self.fields["dimension_code"], UomCategory.objects.values_list("dimension_code", flat=True).distinct().order_by("dimension_code")[:50])
        self.fields["dimension_code"].widget.attrs.update({"class": FIELD_CLASSES, "aria-describedby": f"{self['dimension_code'].auto_id}_help {self['dimension_code'].auto_id}_errors"})


class UomForm(ReferenceDataForm):
    validate_values = staticmethod(validate_uom)
    category = ReferenceChoiceField(queryset=UomCategory.objects.none(), label="Nhóm đơn vị tính")
    precision = forms.IntegerField(min_value=0, max_value=12, initial=6, label="Độ chính xác", help_text="Từ 0 đến 12 chữ số thập phân.")

    class Meta:
        model = Uom
        fields = UOM_FIELDS
        labels = {"code": "Mã đơn vị", "name": "Tên", "symbol": "Ký hiệu", "is_base": "Đơn vị cơ sở", "is_active": "Đang hoạt động"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = UomCategory.objects.filter(Q(is_active=True) | Q(pk=self.instance.category_id)).order_by("code")


class UomConversionForm(ReferenceDataForm):
    validate_values = staticmethod(validate_uom_conversion)
    uppercase_fields = ()
    from_uom = GroupedUnitChoiceField(queryset=Uom.objects.none(), label="Đơn vị nguồn")
    to_uom = GroupedUnitChoiceField(queryset=Uom.objects.none(), label="Đơn vị đích")
    item = ReferenceChoiceField(queryset=Item.objects.none(), required=False, label="Vật tư / Hàng hóa", help_text="Để trống cho quy đổi chung cùng nhóm đơn vị tính. Chỉ chọn vật tư / hàng hóa của công ty.")
    effective_from = forms.DateField(initial=timezone.localdate, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), label="Hiệu lực từ ngày")
    effective_to = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), label="Hiệu lực đến ngày")

    class Meta:
        model = UomConversion
        fields = UOM_CONVERSION_FIELDS
        labels = {"factor": "Hệ số quy đổi", "source_reference": "Nguồn tham chiếu"}
        help_texts = {"factor": "Giá trị đích = giá trị nguồn × hệ số. Tối đa 12 chữ số thập phân."}
        widgets = {"source_reference": forms.Textarea(attrs={"rows": 3}), "factor": CompactNumberInput(attrs={"step": "any"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.organization = self.workspace.organization
        for name in ("from_uom", "to_uom"):
            self.fields[name].queryset = Uom.objects.filter(Q(is_active=True) | Q(pk=getattr(self.instance, f"{name}_id"))).select_related("category").order_by("category__name", "category__code", "name", "code")
        self.fields["item"].queryset = Item.objects.filter(organization=self.workspace.organization).filter(Q(is_active=True) | Q(pk=self.instance.item_id)).order_by("code")

    @property
    def sections(self):
        return tuple((title, tuple(self[name] for name in fields)) for title, fields in (
            ("Quy đổi", ("item", "from_uom", "to_uom", "factor")),
            ("Thời gian hiệu lực", ("effective_from", "effective_to")),
            ("Thông tin tham chiếu", ("source_reference",)),
        ))


class SupplierForm(ReferenceDataForm):
    validate_values = staticmethod(validate_supplier)
    normalize_values = staticmethod(normalize_supplier_values)
    default_currency_code = ReferenceChoiceField(queryset=Currency.objects.none(), required=False, label="Tiền tệ mặc định")

    class Meta:
        model = Supplier
        fields = SUPPLIER_FIELDS
        labels = {"code": "Mã nhà cung cấp", "name": "Tên nhà cung cấp", "tax_code": "Mã số thuế", "payment_terms": "Điều khoản thanh toán", "is_active": "Đang hoạt động"}
        error_messages = {"code": {"required": "Vui lòng nhập mã nhà cung cấp."}, "name": {"required": "Vui lòng nhập tên nhà cung cấp."}}
        widgets = {"payment_terms": forms.Textarea(attrs={"rows": 3})}
        help_texts = {"code": "Mã được chuẩn hóa thành chữ hoa."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.organization = self.workspace.organization
        self.fields["default_currency_code"].queryset = Currency.objects.filter(
            Q(is_active=True) | Q(pk=self.instance.default_currency_code_id)
        ).order_by("code")

    @property
    def sections(self):
        return tuple((title, tuple(self[name] for name in fields)) for title, fields in (
            ("Thông tin chung", ("code", "name", "tax_code")),
            ("Thông tin giao dịch", ("default_currency_code", "payment_terms")),
            ("Quản lý", ("is_active",)),
        ))


class SupplierPriceForm(ReferenceDataForm):
    validate_values = staticmethod(validate_supplier_price)
    normalize_values = staticmethod(normalize_supplier_values)
    uppercase_fields = ()
    supplier = ReferenceChoiceField(queryset=Supplier.objects.none(), label="Nhà cung cấp", error_messages={"required": "Vui lòng chọn nhà cung cấp."})
    item = ReferenceChoiceField(queryset=Item.objects.none(), label="Vật tư / Hàng hóa", error_messages={"required": "Vui lòng chọn vật tư / hàng hóa."})
    price_uom = UnitChoiceField(queryset=Uom.objects.none(), label="Đơn vị tính", error_messages={"required": "Vui lòng chọn đơn vị tính."}, help_text="Lưu đơn vị tính trên báo giá; không tự quy đổi sang đơn vị của vật tư / hàng hóa.")
    currency_code = ReferenceChoiceField(queryset=Currency.objects.none(), label="Tiền tệ", error_messages={"required": "Vui lòng chọn tiền tệ."})
    effective_from = forms.DateField(initial=timezone.localdate, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), label="Hiệu lực từ ngày", error_messages={"required": "Vui lòng nhập ngày bắt đầu hiệu lực."})
    effective_to = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), label="Hiệu lực đến ngày", help_text="Để trống nếu không giới hạn. Ngày kết thúc phải sau ngày bắt đầu.")
    # Stored ratios are unchanged (0.1); the user types the percent (10).
    tax_rate = PercentageField(required=False, label="Tỷ lệ thuế", help_text="Nhập theo %, ví dụ 10 là 10%. Để trống nếu không áp dụng thuế.")
    tax_recoverable_ratio = PercentageField(initial=Decimal(1), label="Tỷ lệ thuế được khấu trừ", help_text="Nhập theo %, ví dụ 100 là khấu trừ toàn bộ thuế.",
        error_messages={"required": "Vui lòng nhập tỷ lệ thuế được khấu trừ."})

    class Meta:
        model = SupplierPrice
        fields = SUPPLIER_PRICE_FIELDS
        labels = {
            "unit_price": "Đơn giá", "min_qty": "Số lượng tối thiểu", "tax_inclusive": "Đơn giá đã gồm thuế",
            "tax_rate": "Tỷ lệ thuế", "tax_recoverable_ratio": "Tỷ lệ thuế được khấu trừ",
            "source_type": "Nguồn dữ liệu", "source_reference": "Tham chiếu / Số báo giá",
        }
        error_messages = {"unit_price": {"required": "Vui lòng nhập đơn giá."}}
        help_texts = {
            "min_qty": "Số lượng theo đơn vị tính của báo giá. Giá trị tối thiểu là 0.",
            "source_type": "Chọn gợi ý hoặc nhập nguồn của giá, ví dụ báo giá, hợp đồng, hóa đơn.",
        }
        widgets = {
            **{field: CompactNumberInput(attrs={"min": "0", "step": "any"}) for field in ("unit_price", "min_qty")},
            "source_reference": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.organization = self.workspace.organization
        for name, model in (("supplier", Supplier), ("item", Item), ("price_uom", Uom), ("currency_code", Currency)):
            queryset = model.objects.all()
            if model in (Supplier, Item):
                queryset = queryset.filter(organization=self.workspace.organization)
            self.fields[name].queryset = queryset.filter(
                Q(is_active=True) | Q(pk=getattr(self.instance, f"{name}_id"))
            ).order_by("name" if name == "price_uom" else "code", "pk")
        existing = SupplierPrice.objects.filter(organization=self.workspace.organization).exclude(source_type__isnull=True).exclude(
            source_type="").values_list("source_type", flat=True).distinct().order_by("source_type")[:50]
        field = self.fields["source_type"]
        field.widget = DatalistTextInput(attrs={"class": FIELD_CLASSES, "maxlength": "50",
            "aria-describedby": f"{self['source_type'].auto_id}_help {self['source_type'].auto_id}_errors"},
            options=datalist_options(SUPPLIER_PRICE_SOURCE_TYPES, existing, display_label))

    @property
    def sections(self):
        return tuple((title, tuple(self[name] for name in fields)) for title, fields in (
            ("Thông tin giá", ("supplier", "item", "unit_price", "currency_code", "price_uom")),
            ("Điều kiện áp dụng", ("min_qty",)),
            ("Thuế", ("tax_inclusive", "tax_rate", "tax_recoverable_ratio")),
            ("Thời gian hiệu lực", ("effective_from", "effective_to")),
            ("Thông tin tham chiếu", ("source_type", "source_reference")),
        ))
