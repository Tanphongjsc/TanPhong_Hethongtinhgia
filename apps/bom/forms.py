from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Max, Q

from apps.core.models import Item, Product, Recipe, RecipeLine, RecipeVersion, Uom
from apps.master_data.forms import CompactNumberInput, PercentageField, ReferenceChoiceField, ReferenceDataForm, UnitChoiceField
from .constants import IMMUTABLE_STATUSES, LINE_FIELDS, RECIPE_FIELDS, VERSION_FIELDS
from .validators import convertible_units_q, normalize_values, validate_conversions, validate_line, validate_recipe, validate_version


class ItemUnitFilterMixin:
    """Line unit select shows the chosen item's base unit plus units with a
    conversion (dependent refresh like routing work center → resource).
    Display only: bound forms validate against the full unit list first, so
    the server-side rules and messages stay unchanged."""
    item_field = "component_item"
    lines_model = None
    version_field = None

    def setup_line_fields(self, units_url=None):
        if units_url:
            self.fields[self.item_field].widget.attrs.update({"hx-get": units_url, "hx-trigger": "change",
                "hx-include": "closest form", "hx-target": "#line-uom-field", "hx-swap": "outerHTML",
                "hx-push-url": "false", "hx-sync": "closest form:replace"})
        if not self.is_bound:
            if not self.instance.pk:
                number = self.lines_model.objects.filter(**{self.version_field: self.version}).aggregate(number=Max("display_order"))["number"] or 0
                if number < 2147483638:
                    self.initial.setdefault("display_order", max(number, 0) + 10)
            item = self.narrow_units()
            if item is not None and not self.instance.pk:
                self.initial.setdefault("uom", item.base_uom_id)

    def selected_item(self):
        if self.is_bound:
            cleaned = getattr(self, "cleaned_data", {}).get(self.item_field)
            if isinstance(cleaned, Item):
                return cleaned
            value = self.data.get(self.add_prefix(self.item_field)) or ""
        else:
            value = self.initial.get(self.item_field) or getattr(self.instance, f"{self.item_field}_id", None) or ""
            if isinstance(value, Item):
                return value
            value = str(value)
        if not (value.isascii() and value.isdecimal() and len(value) <= 18):
            return None
        return self.fields[self.item_field].queryset.filter(pk=value).first()

    def narrow_units(self):
        item = self.selected_item()
        field = self.fields["uom"]
        if item is None:
            field.help_text = "Chọn vật tư trước; danh sách đơn vị sẽ lọc theo đơn vị gốc và quy đổi của vật tư."
            return None
        keep = {pk for pk in (self.instance.uom_id, self.data.get(self.add_prefix("uom")) if self.is_bound else None) if pk}
        keep = {str(pk) for pk in keep if str(pk).isascii() and str(pk).isdecimal() and len(str(pk)) <= 18}
        field.queryset = field.queryset.filter(convertible_units_q(item=item, organization=self.workspace.organization,
            effective_from=self.version.effective_from) | Q(pk__in=keep))
        field.help_text = "Đơn vị gốc của vật tư và các đơn vị có quy đổi tại ngày hiệu lực của phiên bản."
        return item

    def full_clean(self):
        super().full_clean()
        if self.is_bound:
            self.narrow_units()


class RecipeForm(ReferenceDataForm):
    normalize_values = staticmethod(normalize_values)
    validate_values = staticmethod(validate_recipe)
    product = ReferenceChoiceField(queryset=Product.objects.none(), label="Sản phẩm", error_messages={"required": "Vui lòng chọn sản phẩm."})

    class Meta:
        model = Recipe
        fields = RECIPE_FIELDS
        labels = {"code": "Mã định mức", "name": "Tên định mức", "description": "Mô tả", "is_active": "Đang hoạt động"}
        error_messages = {"code": {"required": "Vui lòng nhập mã định mức."}, "name": {"required": "Vui lòng nhập tên định mức."}}
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.organization = self.workspace.organization
        self.fields["product"].queryset = Product.objects.filter(organization=self.workspace.organization).filter(
            Q(is_active=True) | Q(pk=self.instance.product_id)).order_by("code")
        if self.instance.pk and self.instance.recipeversion_set.filter(status__in=IMMUTABLE_STATUSES).exists():
            self.fields["product"].disabled = True
            self.fields["product"].help_text = "Sản phẩm được giữ cố định vì định mức đã có phiên bản được chốt."

    @property
    def sections(self):
        return (("Thông tin chung", tuple(self[name] for name in ("product", "code", "name", "description"))),
            ("Quản lý", (self["is_active"],)))


class RecipeVersionForm(ReferenceDataForm):
    normalize_values = staticmethod(normalize_values)
    uppercase_fields = ()
    output_uom = UnitChoiceField(queryset=Uom.objects.none(), label="Đơn vị tính đầu ra", error_messages={"required": "Vui lòng chọn đơn vị tính đầu ra."})
    yield_rate = PercentageField(label="Tỷ lệ thu hồi (%)", initial=Decimal("1"), help_text="Lớn hơn 0 và không vượt quá 100%. Không tự điều chỉnh số lượng thành phần.")
    effective_from = forms.DateField(required=False, label="Hiệu lực từ ngày", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    effective_to = forms.DateField(required=False, label="Hiệu lực đến ngày", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))

    class Meta:
        model = RecipeVersion
        fields = VERSION_FIELDS
        labels = {"output_qty": "Sản lượng chuẩn", "change_reason": "Lý do thay đổi"}
        widgets = {"output_qty": CompactNumberInput(attrs={"min": "0", "step": "any"}), "change_reason": forms.Textarea(attrs={"rows": 3})}
        error_messages = {"output_qty": {"required": "Vui lòng nhập sản lượng chuẩn."}}

    def __init__(self, *args, source=None, **kwargs):
        self.source = source
        if source and "instance" not in kwargs:
            kwargs.setdefault("initial", {field: getattr(source, field) for field in VERSION_FIELDS})
        super().__init__(*args, **kwargs)
        reference = source or self.instance
        self.fields["output_uom"].queryset = Uom.objects.filter(Q(is_active=True) | Q(pk=reference.output_uom_id)).order_by("code")

    def validate_values(self, *, data, organization, instance):
        validate_version(data=data, organization=organization, instance=self.source or instance)

    @property
    def sections(self):
        return (("Đầu ra sản xuất", tuple(self[name] for name in ("output_qty", "output_uom", "yield_rate"))),
            ("Hiệu lực và thay đổi", tuple(self[name] for name in ("effective_from", "effective_to", "change_reason"))))


class RecipeLineForm(ItemUnitFilterMixin, ReferenceDataForm):
    lines_model = RecipeLine
    version_field = "recipe_version"
    normalize_values = staticmethod(normalize_values)
    validate_values = staticmethod(validate_line)
    uppercase_fields = ()
    component_item = ReferenceChoiceField(queryset=Item.objects.none(), label="Vật tư / Hàng hóa", error_messages={"required": "Vui lòng chọn vật tư / hàng hóa."})
    uom = UnitChoiceField(queryset=Uom.objects.none(), label="Đơn vị tính", error_messages={"required": "Vui lòng chọn đơn vị tính."})
    scrap_rate = PercentageField(label="Tỷ lệ hao hụt (%)", initial=Decimal("0"), help_text="Nhập 2 cho 2%; từ 0 đến dưới 100% (không nhận 100). Khi tính giá: lượng cần = Số lượng ÷ Tỷ lệ thu hồi ÷ (1 - Tỷ lệ hao hụt).")

    class Meta:
        model = RecipeLine
        fields = LINE_FIELDS
        labels = {"qty": "Số lượng", "operation_code": "Mã công đoạn", "substitute_group": "Nhóm thay thế", "is_optional": "Thành phần tùy chọn", "display_order": "Thứ tự", "notes": "Ghi chú"}
        widgets = {"qty": CompactNumberInput(attrs={"min": "0", "step": "any"}), "notes": forms.Textarea(attrs={"rows": 2})}
        error_messages = {"qty": {"required": "Vui lòng nhập số lượng."}}

    def __init__(self, *args, version, units_url=None, **kwargs):
        self.version = version
        super().__init__(*args, **kwargs)
        self.instance.recipe_version = version
        self.fields["component_item"].queryset = Item.objects.filter(organization=self.workspace.organization).filter(
            Q(is_active=True) | Q(pk=self.instance.component_item_id)).order_by("code")
        self.fields["uom"].queryset = Uom.objects.filter(Q(is_active=True) | Q(pk=self.instance.uom_id)).order_by("code")
        self.fields["operation_code"].widget.attrs["list"] = "bom-operation-codes"
        self.fields["operation_code"].help_text = "Gợi ý từ mã công đoạn của quy trình sản xuất cùng sản phẩm; có thể nhập mã khác."
        self.setup_line_fields(units_url)

    def clean(self):
        data = super().clean()
        if not self.errors:
            try:
                validate_conversions(lines=[(data["component_item"], data["uom"])], organization=self.workspace.organization,
                    effective_from=self.version.effective_from)
            except ValidationError as error:
                self.add_error("uom", error)
        return data

    @property
    def sections(self):
        return (("Thành phần định mức", tuple(self[name] for name in ("component_item", "qty", "uom", "scrap_rate"))),
            ("Thông tin bổ sung", tuple(self[name] for name in ("operation_code", "substitute_group", "is_optional", "display_order", "notes"))))
