"""Small presentation/query helpers shared by Recipe and Packaging."""
from django.db.models import Case, CharField, Q, Subquery, Value, When
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone

from apps.master_data.constants import PAGE_SIZES


def date_status(start="effective_from", end="effective_to"):
    today = timezone.localdate()
    return Case(When(**{f"{start}__isnull": True}, then=Value("UNDATED")),
        When(**{f"{start}__gt": today}, then=Value("FUTURE")),
        When(**{f"{end}__lt": today}, then=Value("EXPIRED")), default=Value("EFFECTIVE"), output_field=CharField())


def get_by_pk(queryset, pk):
    if not isinstance(pk, int) or not 0 < pk <= 9223372036854775807:
        raise Http404
    try:
        return queryset.get(pk=pk)
    except queryset.model.DoesNotExist:
        raise Http404 from None


def table_context(*, page, sort, per_page, list_url, columns, rows_template, sort_labels, **extra):
    return {"page_obj": page, "records": page.object_list, "current_sort": sort, "per_page": per_page,
        "page_sizes": PAGE_SIZES, "list_url": list_url, "columns": columns, "column_count": len(columns) + 1,
        "rows_template": rows_template, "table_id": "reference-data-table", "filter_form_id": "reference-data-filters",
        "search_id": "reference-data-search", "sort_options": tuple((prefix + field, label + (" ↓" if prefix else " ↑"))
            for field, label in sort_labels for prefix in ("", "-")), **extra}


VERSION_INFO_FIELDS = ("pk", "version_no", "effective_from", "effective_to")


def _current_effective(versions):
    # Same eligibility the dated resolvers use today: EFFECTIVE and the date inside the period.
    today = timezone.localdate()
    return versions.filter(status="EFFECTIVE", effective_from__lte=today).filter(
        Q(effective_to__isnull=True) | Q(effective_to__gte=today)).order_by("-effective_from", "-version_no", "-pk")


def effective_version_annotations(versions):
    """Correlated subqueries for list pages: `versions` is already filtered by
    OuterRef("pk"), so the column costs no extra query per row."""
    current = _current_effective(versions)
    return {f"effective_{field}": Subquery(current.values(field)[:1]) for field in VERSION_INFO_FIELDS}


def version_navigation(versions, current, url_for, *, limit=30):
    """Version switcher data for a detail page: two bounded queries."""
    effective = _current_effective(versions).values(*VERSION_INFO_FIELDS, "status").first()
    rows = list(versions.order_by("-version_no", "-pk").values(*VERSION_INFO_FIELDS, "status")[:limit])
    if effective and all(row["pk"] != effective["pk"] for row in rows):
        rows.append(effective)
    for row in rows:
        row.update(url=url_for(row["pk"]), is_current=row["pk"] == current.pk,
            is_effective=bool(effective) and row["pk"] == effective["pk"])
    if effective:
        effective = {**effective, "url": url_for(effective["pk"])}
    return {"version_choices": rows, "effective_version": effective,
        "viewing_non_effective": bool(effective) and effective["pk"] != current.pk}


def unit_field_response(request, form):
    """HTMX partial for BOM/packaging lines: unit select for the chosen item,
    preselecting the item's base unit (ItemUnitFilterMixin)."""
    item = form.selected_item()
    if item is not None:
        form.data["uom"] = str(item.base_uom_id)
    form.narrow_units()
    return render(request, "bom/partials/unit_field.html", {"field": form["uom"]})
