"""Read-only overview counts; one aggregate query plus three bounded lists.

Nothing here evaluates formulas, resolves costing sources or writes data. The
"usable" counts are dashboard hints (active flag, or EFFECTIVE status that has
not ended), not the engine's exact eligibility rules for a given costing date.
"""
from datetime import timedelta

from django.db.models import Exists, IntegerField, OuterRef, Q, Subquery
from django.utils import timezone

from apps.core.models import (
    AllocationRule, Channel, ChannelFeeRule, CostElement, CostingRun, CostingScheme, CostingSchemeVersion, CostPool,
    Currency, Formula, FormulaVersion, FxRate, Item, Organization, PackagingConfig, PackagingConfigVersion,
    PriceScenario, Product, ProductCategory, Recipe, RecipeVersion, Resource, ResourceRate, Routing, RoutingVersion,
    Sku, Supplier, SupplierPrice, TaxRule, Uom, UomCategory, UomConversion, WorkCenter,
)

RECENT_LIMIT = 5
ATTENTION_DAYS = 30


class _Count(Subquery):
    """Scalar COUNT(*) of a queryset, so every count shares one round trip."""
    template = "(SELECT COUNT(*) FROM (%(subquery)s) AS overview_count)"
    output_field = IntegerField()


# (level, title, why, steps); step = (key, label, why, url_name, required, minimum)
SETUP_LEVELS = (
    (0, "Nền tảng", "Tiền tệ và đơn vị tính dùng cho mọi giá, sản lượng và thời gian.", (
        ("currency", "Tiền tệ", "Tiền của giá mua, đơn giá, kết quả và giá bán.", "master_data:currency_list", True, 1),
        ("uom_category", "Nhóm đơn vị tính", "Đại lượng: khối lượng, thời gian, số lượng…", "master_data:uom_category_list", True, 1),
        ("uom", "Đơn vị tính", "Đơn vị nguyên liệu, sản lượng, đóng gói, thời gian.", "master_data:uom_list", True, 1),
    )),
    (1, "Danh mục nghiệp vụ", "Biến chi phí, vật tư, nhà cung cấp và quy đổi đơn vị.", (
        ("cost_element", "Phần tử chi phí", "Biến dùng trong công thức và phương án.", "master_data:cost_element_list", True, 1),
        ("category", "Nhóm sản phẩm", "Phân loại; áp phí kênh theo nhóm.", "product:category_list", False, 1),
        ("item", "Vật tư / Hàng hóa", "Nguyên liệu và vật tư bao bì.", "product:item_list", False, 1),
        ("supplier", "Nhà cung cấp", "Nơi báo giá mua vật tư.", "master_data:supplier_list", False, 1),
        ("uom_conversion", "Quy đổi đơn vị tính", "Khi đơn vị dòng BOM, giá mua, sản lượng khác nhau.", "master_data:uom_conversion_list", False, 1),
    )),
    (2, "Sản phẩm và SKU", "Đối tượng tính giá thành và quy cách bán.", (
        ("product", "Sản phẩm", "Đối tượng tính giá thành, có đơn vị tính giá thành.", "product:product_list", True, 1),
        ("sku", "SKU", "Quy cách bán; cần cho bao bì và giá bán theo SKU.", "product:sku_list", False, 1),
    )),
    (3, "Giá mua", "Vật tư có định mức cần đúng một giá hiệu lực để tính tiền.", (
        ("supplier_price", "Giá nhà cung cấp", "Kích hoạt giá thì mới được dùng khi tính.", "master_data:supplier_price_list", False, 1),
    )),
    (4, "Cấu hình sản xuất", "Định mức, bao bì, thời gian công đoạn và phân bổ chi phí chung.", (
        ("bom", "BOM / Công thức sản xuất", "Định mức nguyên vật liệu theo sản phẩm.", "bom:bom_list", False, 1),
        ("packaging", "Cấu hình bao bì", "Vật tư bao bì theo SKU.", "bom:packaging_list", False, 1),
        ("work_center", "Trung tâm sản xuất", "Nơi thực hiện công đoạn.", "bom:work_center_list", False, 1),
        ("resource", "Nguồn lực", "Máy, nhân công dùng trong công đoạn.", "bom:resource_list", False, 1),
        ("resource_rate", "Đơn giá nguồn lực", "Giá theo thời gian của nguồn lực.", "bom:resource_rate_list", False, 1),
        ("routing", "Quy trình sản xuất", "Công đoạn, thời gian và nguồn lực chính.", "bom:routing_list", False, 1),
        ("cost_pool", "Nhóm chi phí chung", "Chi phí chung cần phân bổ.", "bom:cost_pool_list", False, 1),
        ("allocation_rule", "Quy tắc phân bổ", "Cách phân bổ nhóm chi phí chung.", "bom:allocation_rule_list", False, 1),
    )),
    (5, "Công thức và phương án", "Nối phần tử chi phí với nguồn dữ liệu và công thức.", (
        ("formula", "Thiết lập công thức", "Biểu thức tính từ phần tử chi phí.", "formula_engine:formula_list", False, 1),
        ("scheme", "Phương án tính giá thành", "Cần một phiên bản đang hiệu lực để tính.", "costing:scheme_list", True, 1),
    )),
    (6, "Tính giá thành", "Tạo giá vốn đơn vị đã lưu cùng nguồn và diễn giải.", (
        ("run", "Lần tính giá thành", "Kết quả đã khóa dùng làm nguồn giá vốn.", "costing:run_list", True, 1),
    )),
    (7, "Giá bán", "Nối giá vốn với kênh, phí, thuế và mục tiêu lợi nhuận.", (
        ("channel", "Kênh bán", "Nơi bán; phí áp theo kênh.", "pricing:channel_list", True, 1),
        ("channel_fee_rule", "Quy tắc phí kênh", "Phí sàn, phí thanh toán… nếu có.", "pricing:channel_fee_rule_list", False, 1),
        ("tax_rule", "Quy tắc thuế", "Khi kịch bản áp thuế.", "pricing:tax_rule_list", False, 1),
        ("fx_rate", "Tỷ giá", "Khi giá vốn và giá bán khác tiền tệ.", "pricing:fx_rate_list", False, 1),
        ("scenario", "Kịch bản giá bán", "Kịch bản đã tính giá bán.", "pricing:scenario_list", True, 1),
    )),
    (8, "Phân tích", "So sánh kết quả trên cùng cơ sở.", (
        ("comparison", "So sánh kịch bản", "Cần ít nhất 2 kịch bản đã tính.", "pricing:scenario_compare", False, 2),
    )),
)

# (key, label, url_name, query string); counts come from the same aggregate query.
ATTENTION_ITEMS = (
    ("failed_runs", f"Lần tính giá thành thất bại trong {ATTENTION_DAYS} ngày", "costing:run_list", "status=FAILED"),
    ("draft_bom", "BOM có phiên bản mới nhất là Nháp", "bom:bom_list", "status=DRAFT"),
    ("draft_packaging", "Cấu hình bao bì có phiên bản mới nhất là Nháp", "bom:packaging_list", "status=DRAFT"),
    ("draft_routing", "Quy trình sản xuất có phiên bản mới nhất là Nháp", "bom:routing_list", "status=DRAFT"),
    ("draft_formula", "Công thức có phiên bản mới nhất là Nháp", "formula_engine:formula_list", "status=DRAFT"),
    ("draft_scheme", "Phương án có phiên bản mới nhất là Nháp", "costing:scheme_list", "status=DRAFT"),
    ("expiring_prices", f"Giá nhà cung cấp hết hiệu lực trong {ATTENTION_DAYS} ngày", "master_data:supplier_price_list", "status=EFFECTIVE&effective=EFFECTIVE&sort=effective_to"),  # Soonest end date first; open-ended last.
    ("draft_scenarios", "Kịch bản giá bán còn Nháp", "pricing:scenario_list", "status=DRAFT"),
)


def _has_effective_version(version_model, parent_field, today):
    return Exists(version_model.objects.filter(**{f"{parent_field}_id": OuterRef("pk")}, status="EFFECTIVE").filter(
        Q(effective_to__isnull=True) | Q(effective_to__gte=today)))


def _has_ended_version(version_model, parent_field, today):
    return Exists(version_model.objects.filter(**{f"{parent_field}_id": OuterRef("pk")}, status="EFFECTIVE",
        effective_to__lt=today))


def _latest_status(version_model, parent_field):
    latest = version_model.objects.filter(**{f"{parent_field}_id": OuterRef("pk")}).order_by("-version_no", "-pk")
    return Subquery(latest.values("status")[:1])


def _count_querysets(organization, today, now):
    """Return {name: queryset}; usable counts use the step key, totals add `__total`."""
    org = organization
    recipes = Recipe.objects.filter(organization=org, product__organization=org)
    configs = PackagingConfig.objects.filter(organization=org, product__organization=org)
    routings = Routing.objects.filter(organization=org, product__organization=org)
    formulas = Formula.objects.filter(organization=org)
    schemes = CostingScheme.objects.filter(organization=org)
    prices = SupplierPrice.objects.filter(organization=org, supplier__organization=org, item__organization=org)
    rates = ResourceRate.objects.filter(organization=org, resource__organization=org)
    rules = AllocationRule.objects.filter(organization=org, pool__organization=org)
    fees = ChannelFeeRule.objects.filter(organization=org)
    taxes = TaxRule.objects.filter(organization=org)
    fx = FxRate.objects.filter(organization=org)
    not_ended = Q(effective_to__isnull=True) | Q(effective_to__gte=today)  # Costing periods: end date inclusive.
    ended = Q(effective_to__lt=today)
    open_period = Q(effective_to__isnull=True) | Q(effective_to__gt=today)  # Pricing periods: [start, end).
    calculated = PriceScenario.objects.filter(organization=org, status="CALCULATED")
    return {
        "currency": Currency.objects.filter(is_active=True),
        "uom_category": UomCategory.objects.filter(is_active=True),
        "uom": Uom.objects.filter(is_active=True),
        "cost_element": CostElement.objects.filter(organization=org, is_active=True),
        "category": ProductCategory.objects.filter(organization=org, is_active=True),
        "item": Item.objects.filter(organization=org, is_active=True),
        "supplier": Supplier.objects.filter(organization=org, is_active=True),
        "uom_conversion": UomConversion.objects.filter(Q(organization=org) | Q(organization__isnull=True)).filter(
            Q(item__isnull=True) | Q(item__organization=org)).filter(not_ended),
        "product": Product.objects.filter(organization=org, is_active=True),
        "sku": Sku.objects.filter(organization=org, product__organization=org, is_active=True),
        "supplier_price": prices.filter(not_ended, status="EFFECTIVE"),
        "supplier_price__total": prices,
        "supplier_price__expired": prices.filter(ended, status="EFFECTIVE"),
        "bom": recipes.filter(_has_effective_version(RecipeVersion, "recipe", today), is_active=True),
        "bom__total": recipes,
        "bom__expired": recipes.filter(_has_ended_version(RecipeVersion, "recipe", today)),
        "packaging": configs.filter(_has_effective_version(PackagingConfigVersion, "packaging_config", today), is_active=True),
        "packaging__total": configs,
        "packaging__expired": configs.filter(_has_ended_version(PackagingConfigVersion, "packaging_config", today)),
        "work_center": WorkCenter.objects.filter(organization=org, is_active=True),
        "resource": Resource.objects.filter(organization=org, is_active=True),
        "resource_rate": rates.filter(not_ended, status="EFFECTIVE"),
        "resource_rate__total": rates,
        "resource_rate__expired": rates.filter(ended, status="EFFECTIVE"),
        "routing": routings.filter(_has_effective_version(RoutingVersion, "routing", today), is_active=True),
        "routing__total": routings,
        "routing__expired": routings.filter(_has_ended_version(RoutingVersion, "routing", today)),
        "cost_pool": CostPool.objects.filter(organization=org, is_active=True),
        "allocation_rule": rules.filter(not_ended, status="EFFECTIVE"),
        "allocation_rule__total": rules,
        "allocation_rule__expired": rules.filter(ended, status="EFFECTIVE"),
        "formula": formulas.filter(_has_effective_version(FormulaVersion, "formula", today), is_active=True),
        "formula__total": formulas,
        "formula__expired": formulas.filter(_has_ended_version(FormulaVersion, "formula", today)),
        "scheme": schemes.filter(_has_effective_version(CostingSchemeVersion, "scheme", today), is_active=True),
        "scheme__total": schemes,
        "scheme__expired": schemes.filter(_has_ended_version(CostingSchemeVersion, "scheme", today)),
        "run": CostingRun.objects.filter(organization=org, run_status="LOCKED"),
        "channel": Channel.objects.filter(organization=org, is_active=True),
        "channel_fee_rule": fees.filter(open_period, status="EFFECTIVE"),
        "channel_fee_rule__total": fees,
        "channel_fee_rule__expired": fees.filter(Q(effective_to__lte=today), status="EFFECTIVE"),
        "tax_rule": taxes.filter(open_period, status="EFFECTIVE"),
        "tax_rule__total": taxes,
        "tax_rule__expired": taxes.filter(Q(effective_to__lte=today), status="EFFECTIVE"),
        "fx_rate": fx.filter(Q(valid_to__isnull=True) | Q(valid_to__gt=now), status="EFFECTIVE"),
        "fx_rate__total": fx,
        "fx_rate__expired": fx.filter(Q(valid_to__lte=now), status="EFFECTIVE"),
        "scenario": calculated,
        "comparison": calculated,
        # "Cần xử lý": each count matches the filtered list it links to where a filter exists.
        "failed_runs": CostingRun.objects.filter(organization=org, run_status="FAILED", created_at__gte=now - timedelta(days=ATTENTION_DAYS)),
        "draft_bom": recipes.annotate(overview_latest=_latest_status(RecipeVersion, "recipe")).filter(overview_latest="DRAFT"),
        "draft_routing": routings.annotate(overview_latest=_latest_status(RoutingVersion, "routing")).filter(overview_latest="DRAFT"),
        "draft_packaging": configs.annotate(overview_latest=_latest_status(PackagingConfigVersion, "packaging_config")).filter(overview_latest="DRAFT"),
        "draft_formula": formulas.annotate(overview_latest=_latest_status(FormulaVersion, "formula")).filter(overview_latest="DRAFT"),
        "draft_scheme": schemes.annotate(overview_latest=_latest_status(CostingSchemeVersion, "scheme")).filter(overview_latest="DRAFT"),
        "expiring_prices": _expiring_prices(prices, today),
        "draft_scenarios": PriceScenario.objects.filter(organization=org, status="DRAFT"),
    }


def _expiring_prices(prices, today):
    return prices.filter(status="EFFECTIVE", effective_to__gte=today, effective_to__lte=today + timedelta(days=ATTENTION_DAYS))


def overview_counts(*, organization, today=None, now=None):
    """All overview counts in a single SELECT of scalar COUNT subqueries."""
    now = now or timezone.now()
    today = today or timezone.localdate(now)
    querysets = _count_querysets(organization, today, now)
    aliases = {f"overview_{index}": name for index, name in enumerate(querysets)}
    expressions = {alias: _Count(querysets[name].order_by().values("pk")) for alias, name in aliases.items()}
    row = Organization.objects.filter(pk=organization.pk).values(**expressions).first() or {}
    return {name: row.get(alias, 0) or 0 for alias, name in aliases.items()}


def recent_runs(*, organization, limit=RECENT_LIMIT):
    # Display names come from the run's own context snapshot; large snapshots are not loaded.
    return list(CostingRun.objects.filter(organization=organization).only(
        "pk", "public_id", "run_no", "run_status", "effective_at", "created_at", "full_cost", "result_currency_code_id",
        "context_jsonb").order_by("-created_at", "-pk")[:limit])


def recent_scenarios(*, organization, limit=RECENT_LIMIT):
    return list(PriceScenario.objects.filter(organization=organization).only(
        "pk", "code", "name", "status", "created_at", "currency_code_id", "scenario_context_jsonb").order_by("-created_at", "-pk")[:limit])


def expiring_prices(*, organization, today=None, limit=RECENT_LIMIT):
    today = today or timezone.localdate()
    prices = SupplierPrice.objects.filter(organization=organization, supplier__organization=organization, item__organization=organization)
    return list(_expiring_prices(prices, today).select_related("supplier", "item").only(
        "pk", "effective_to", "supplier__code", "supplier__name", "item__code", "item__name").order_by("effective_to", "pk")[:limit])
