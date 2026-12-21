"""Catalog-only display filters (master data / product pages)."""
from django import template

from apps.master_data.presentation import DIMENSION_LABELS

register = template.Library()


@register.filter
def dimension_hint(code):
    """Vietnamese hint for a dimension code ("Khối lượng"); "" when unknown."""
    return DIMENSION_LABELS.get(code, "")
