document.addEventListener('htmx:configRequest', (event) => {
  if (['post', 'put', 'patch', 'delete'].includes(event.detail.verb)) {
    const token = document.querySelector('meta[name="csrf-token"]')?.content;
    if (token) event.detail.headers['X-CSRFToken'] = token;
  }
});
document.addEventListener('htmx:beforeRequest', () => {
  document.getElementById('request-error').hidden = true;
});
// The message lives in a child span so the close button survives every update.
const requestErrorText = (notice) => notice.querySelector('[data-request-error-message]') || notice;
document.addEventListener('htmx:responseError', (event) => {
  const notice = document.getElementById('request-error');
  const message = requestErrorText(notice);
  const status = event.detail.xhr.status;
  message.textContent = event.detail.xhr.getResponseHeader('X-Error-Code') === 'CSRF_FAILED'
    ? 'Yêu cầu không hợp lệ hoặc đã hết hạn. Vui lòng tải lại trang rồi thử lại.'
    : status === 403 ? 'Bạn không có quyền thực hiện thao tác này.'
    : status === 404 ? `Không tìm thấy ${document.querySelector('main[data-resource-label]')?.dataset.resourceLabel || 'dữ liệu'}.` : 'Đã xảy ra lỗi khi xử lý yêu cầu.';
  const trace = event.detail.xhr.getResponseHeader('X-Trace-ID');
  if (trace) message.textContent += ` Mã tham chiếu: ${trace}`;
  notice.hidden = false;
});
document.addEventListener('htmx:sendError', () => {
  const notice = document.getElementById('request-error');
  requestErrorText(notice).textContent = 'Không thể kết nối. Vui lòng thử lại.';
  notice.hidden = false;
});
