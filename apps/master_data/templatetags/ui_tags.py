"""Presentation-only icon mapping; no ORM, permissions or business decisions."""
from django import template

register = template.Library()
# One distinct icon per destination (keyed by the Vietnamese label shown in the sidebar).
SIDEBAR_ICONS = {
    "Tổng quan": "layout-dashboard",
    "Tiền tệ": "coins", "Nhóm đơn vị tính": "scale", "Đơn vị tính": "ruler",
    "Quy đổi đơn vị tính": "arrow-left-right", "Phần tử chi phí": "variable",
    "Nhóm sản phẩm": "folder-tree", "Vật tư / Hàng hóa": "boxes", "Sản phẩm": "package", "SKU": "tag",
    "Nhà cung cấp": "truck", "Giá nhà cung cấp": "receipt",
    "BOM / Công thức sản xuất": "flask-conical", "Cấu hình bao bì": "box", "Trung tâm sản xuất": "factory",
    "Nguồn lực": "wrench", "Đơn giá nguồn lực": "banknote", "Quy trình sản xuất": "route",
    "Nhóm chi phí chung": "layers", "Quy tắc phân bổ": "sliders-horizontal",
    "Thiết lập công thức": "code-xml", "Phương án tính giá thành": "clipboard-list",
    "Lần tính giá thành": "calculator",
    "Kênh bán": "store", "Quy tắc phí kênh": "percent", "Quy tắc thuế": "landmark", "Tỷ giá": "chart-line",
    "Kịch bản giá bán": "circle-dollar-sign", "So sánh kịch bản": "chart-column",
}


@register.filter
def sidebar_icon(label):
    return SIDEBAR_ICONS.get(str(label), "layers")
