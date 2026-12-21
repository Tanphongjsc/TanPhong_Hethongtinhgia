"""Request/form presentation helpers reused by the implemented slices."""
from django.shortcuts import redirect


def is_htmx(request):
    return request.headers.get("HX-Request") == "true" and request.headers.get("HX-History-Restore-Request") != "true"


def add_form_error(form, error):
    if hasattr(error, "message_dict"):
        for field, errors in error.message_dict.items():
            form.add_error(field if field in form.fields else None, errors)
    else:
        form.add_error(None, error)


def saved_response(request, destination):
    response = redirect(destination)
    if is_htmx(request):
        response.status_code = 200
        response["HX-Redirect"] = destination
    return response


def cell(text, url=None, *, numeric=False, title=None, status=None, date_status=None):
    """One cell of a detail page's related-records table (templates only render)."""
    return {"text": text, "url": url, "numeric": numeric, "title": title, "status": status, "date_status": date_status}


def related_section(*, key, title, columns, rows, limit, empty, more_url=None, add_url=None, add_label=None):
    """Bounded related table: ``rows`` may hold limit + 1 entries; the extra row
    only tells the page to offer "Xem tất cả" (no COUNT query)."""
    return {"key": key, "title": title, "columns": columns, "rows": rows[:limit],
        "has_more": len(rows) > limit, "limit": limit, "empty": empty,
        "more_url": more_url, "add_url": add_url, "add_label": add_label}
