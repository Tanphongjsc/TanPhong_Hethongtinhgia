"""Small ORM helpers shared by master data selectors; no CRUD framework."""
import unicodedata

from django.core.paginator import Paginator
from django.db.models import Case, IntegerField, Q, Value, When

from .constants import PAGE_SIZES


def search_queryset(queryset, keyword, fields):
    keyword = keyword.strip()
    if keyword:
        condition = Q()
        for field in fields:
            condition |= Q(**{f"{field}__icontains": keyword})
        queryset = queryset.filter(condition)
    return queryset


def filter_id(queryset, filters, parameter, field):
    value = filters.get(parameter)
    if not value:
        return queryset
    if not value.isascii() or not value.isdecimal() or len(value) > 18:
        return queryset.none()
    return queryset.filter(**{field: value})


def _collation_key(label):
    # Vietnamese order: base letters first, diacritics only break ties.
    base = "".join(char for char in unicodedata.normalize("NFD", label) if not unicodedata.combining(char))
    return (base.replace("Đ", "D~").replace("đ", "d~").casefold(), label)


def label_order(field, choices):
    """Sort expression following the Vietnamese labels of an enum column, so
    sorting matches what the user reads instead of the hidden English code."""
    ordered = sorted(choices, key=lambda choice: _collation_key(str(choice[1])))
    return Case(*(When(**{field: code}, then=Value(index)) for index, (code, _) in enumerate(ordered)),
        default=Value(len(ordered)), output_field=IntegerField())


def paginate_queryset(queryset, filters, sort_fields, default="code"):
    sort = filters.get("sort", default)
    if sort.lstrip("-") not in sort_fields or sort.startswith("--"):
        sort = default
    field = sort_fields[sort.lstrip("-")]
    if not isinstance(field, str):  # An expression such as label_order().
        field = field.desc() if sort.startswith("-") else field.asc()
        page = Paginator(queryset.order_by(field, "pk"), _per_page(filters)).get_page(filters.get("page", 1))
        return page, sort, _per_page(filters)
    ordering = f"-{field}" if sort.startswith("-") else field
    try:
        per_page = int(filters.get("per_page", PAGE_SIZES[0]))
    except (ValueError, TypeError):
        per_page = PAGE_SIZES[0]
    if per_page not in PAGE_SIZES:
        per_page = PAGE_SIZES[0]
    page = Paginator(queryset.order_by(ordering, "pk"), per_page).get_page(filters.get("page", 1))
    return page, sort, per_page


def _per_page(filters):
    try:
        per_page = int(filters.get("per_page", PAGE_SIZES[0]))
    except (ValueError, TypeError):
        return PAGE_SIZES[0]
    return per_page if per_page in PAGE_SIZES else PAGE_SIZES[0]
