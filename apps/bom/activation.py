"""Small publication checks shared by Recipe, Packaging and Routing definitions."""
from contextlib import contextmanager
from datetime import timedelta
from hashlib import sha256
import json

from django.core.exceptions import ValidationError
from django.db.models import Q

from apps.core.models import Uom


def require_active(*records):
    for record in records:
        if record is None:
            continue
        if not record.is_active:
            raise ValidationError("Danh mục tham chiếu đã ngừng hoạt động. Vui lòng kiểm tra trước khi kích hoạt.")
        if isinstance(record, Uom) and not record.category.is_active:
            raise ValidationError("Nhóm đơn vị tính đã ngừng hoạt động.")


def period_label(start, end):
    return f"từ {start:%d/%m/%Y} đến {end:%d/%m/%Y}" if end else f"từ {start:%d/%m/%Y}, không giới hạn ngày kết thúc"


def overlap_guidance(conflict_start, conflict_end, start):
    """What the user can still do: locked versions never change their dates."""
    options = []
    if conflict_start > start:
        options.append(f"đặt ngày hết hiệu lực trước ngày {conflict_start:%d/%m/%Y}")
    if conflict_end:
        options.append(f"chọn ngày bắt đầu hiệu lực từ {conflict_end + timedelta(days=1):%d/%m/%Y} trở đi")
    if options:
        return "Vui lòng " + " hoặc ".join(options) + " cho phiên bản này."
    return ("Phiên bản đang hiệu lực không có ngày kết thúc nên không thể thay thế bằng phiên bản khác "
            "(phiên bản đã chốt không sửa được ngày). Vui lòng liên hệ quản trị hệ thống.")


def validate_activation_period(version, peers, *, parent_field=None):
    start, end = version.effective_from, version.effective_to
    if not start:
        raise ValidationError("Vui lòng nhập ngày bắt đầu hiệu lực trước khi kích hoạt.")
    if end and end <= start:
        raise ValidationError("Ngày kết thúc hiệu lực phải sau ngày bắt đầu hiệu lực.")
    overlaps = peers.exclude(pk=version.pk).filter(
        status="EFFECTIVE", effective_from__isnull=False,
    ).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=start))
    if end:
        overlaps = overlaps.filter(effective_from__lte=end)
    if parent_field:
        overlaps = overlaps.select_related(parent_field)
    conflict = overlaps.order_by("effective_from", "pk").first()
    if conflict:
        # Name the competing source: peers may span every definition of the Product.
        owner = getattr(conflict, parent_field).code + " " if parent_field else ""
        raise ValidationError(
            "Đã có phiên bản đang hiệu lực chồng khoảng ngày áp dụng: "
            f"{owner}phiên bản {conflict.version_no}, hiệu lực {period_label(conflict.effective_from, conflict.effective_to)}. "
            + overlap_guidance(conflict.effective_from, conflict.effective_to, start)
        )


@contextmanager
def line_errors(label):
    """Prefix validation messages with the line they belong to."""
    try:
        yield
    except ValidationError as error:
        raise ValidationError([f"{label}: {message}" for message in error.messages]) from None


def definition_hash(version, version_fields, lines, line_fields):
    def values(record, fields):
        return {name: getattr(record, record._meta.get_field(name).attname) for name in fields}
    content = {"version": values(version, version_fields),
               "lines": [values(line, line_fields) for line in lines]}
    return sha256(json.dumps(content, sort_keys=True, default=str,
                             separators=(",", ":")).encode("utf-8")).hexdigest()
