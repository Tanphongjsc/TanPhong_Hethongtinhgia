// Synchronize filter controls after table-only pagination/sort updates.
document.addEventListener('htmx:afterSwap', (event) => {
  const target = event.detail.elt || event.target;
  if (target?.matches('[data-sort][data-per-page]')) {
    const formId = target.dataset.filterForm || 'cost-element-filters';
    const filters = document.getElementById(formId);
    if (filters) {
      filters.elements.sort.value = target.dataset.sort;
      filters.elements.per_page.value = target.dataset.perPage;
    }
  }
});

// Cached history restores HTML attributes, while input values may have changed
// only as DOM properties. Restore the visible controls from the pushed URL.
document.addEventListener('htmx:historyRestore', () => {
  const query = new URLSearchParams(window.location.search);
  document.querySelectorAll('[data-filter-form]').forEach((table) => {
    const form = document.getElementById(table.dataset.filterForm);
    if (!form) return;
    Array.from(form.elements).forEach((control) => {
      if (!control.name || control.type === 'submit') return;
      if (control.name === 'sort') control.value = table.dataset.sort;
      else if (control.name === 'per_page') control.value = table.dataset.perPage;
      else control.value = query.get(control.name) || '';
    });
  });
});

// Native POST forms (including new-version forms) need the same protection as
// hx-disabled-elt. Defer disabling so the clicked button's name/value is sent.
document.addEventListener('submit', (event) => {
  const form = event.target;
  if (event.defaultPrevented || !(form instanceof HTMLFormElement)
      || form.method.toLowerCase() !== 'post' || form.hasAttribute('hx-post')) return;
  if (form.dataset.submitting === 'true') {
    event.preventDefault();
    return;
  }
  form.dataset.submitting = 'true';
  window.setTimeout(() => {
    form.querySelectorAll('button[type="submit"], input[type="submit"]').forEach((button) => {
      if (!button.disabled) {
        button.dataset.submitLocked = 'true';
        button.disabled = true;
      }
    });
  }, 0);
});
window.addEventListener('pageshow', () => {
  document.querySelectorAll('form[data-submitting]').forEach((form) => delete form.dataset.submitting);
  document.querySelectorAll('[data-submit-locked]').forEach((button) => {
    button.disabled = false;
    delete button.dataset.submitLocked;
  });
});

// HTMX writes: lock the submitting form's buttons for the request lifetime, and
// warn before a request swaps away a form with unsaved edits. htmx collected the
// parameters (including the clicked submitter's name/value) before this event.
(() => {
  const message = 'Bạn có thay đổi chưa lưu. Rời đi và bỏ các thay đổi?';
  const formOf = (elt) => elt?.form || elt?.closest?.('form') || null;
  // Dirty tracking: any user edit of a named, visible control in a POST form.
  // Delete/confirm forms hold only hidden inputs, so they never become dirty.
  const markDirty = (event) => {
    const control = event.target;
    const form = control?.form;
    if (!control.name || control.type === 'hidden' || !form
        || (form.getAttribute('method') || '').toLowerCase() !== 'post'
        || form.hasAttribute('data-no-dirty-guard')) return;
    form.dataset.dirty = 'true';
  };
  document.addEventListener('input', markDirty);
  document.addEventListener('change', markDirty);
  const dirtyIn = (root) => [root, ...(root?.querySelectorAll?.('form[data-dirty]') || [])]
    .filter((form) => form instanceof HTMLFormElement && form.dataset.dirty === 'true');
  // Shared with overlayPanel.close(): true when nothing is lost or the user agrees.
  window.costingConfirmDiscard = (root, except = null) => {
    const forms = dirtyIn(root).filter((form) => form !== except);
    if (!forms.length) return true;
    if (!window.confirm(message)) return false;
    forms.forEach((form) => delete form.dataset.dirty);
    return true;
  };
  // A native submit is the save; nothing is lost when that page unloads.
  document.addEventListener('submit', (event) => {
    if (!event.defaultPrevented && event.target instanceof HTMLFormElement) delete event.target.dataset.dirty;
  });
  window.addEventListener('beforeunload', (event) => {
    if (!document.querySelector('form[data-dirty="true"]')) return;
    event.preventDefault();
    event.returnValue = '';
  });

  const locked = new WeakMap();
  document.addEventListener('htmx:beforeRequest', (event) => {
    const { elt, target, xhr, requestConfig } = event.detail;
    const form = formOf(elt);
    const write = (requestConfig?.verb || 'get') !== 'get';
    // Only the form being saved may be replaced without asking; a GET from inside
    // the form (e.g. "Hủy") or another row's edit button still asks first.
    if (target && !window.costingConfirmDiscard(target, write ? form : null)) {
      event.preventDefault();
      return;
    }
    if (!form || !write) return;
    const outside = form.id ? document.querySelectorAll(`[form="${CSS.escape(form.id)}"]`) : [];
    const buttons = [...form.querySelectorAll('button:not([type]), button[type="submit"], input[type="submit"]'), ...outside]
      .filter((button) => button.matches('button:not([type]), [type="submit"]') && !button.disabled);
    buttons.forEach((button) => { button.disabled = true; });
    locked.set(xhr, buttons);
  });
  document.addEventListener('htmx:afterRequest', (event) => {
    const { elt, xhr, successful } = event.detail;
    locked.get(xhr)?.forEach((button) => { button.disabled = false; });
    locked.delete(xhr);
    const form = formOf(elt);
    if (successful && form && (event.detail.requestConfig?.verb || 'get') !== 'get') delete form.dataset.dirty;
  });
})();

// Searchable selects (Tom Select): only `select[data-searchable]` with more than
// 8 options. The original <select> stays in the form (visually hidden), keeps
// its value/name and still receives native input/change events (hx-trigger).
(() => {
  const focusQuietly = (control) => {
    // Programmatic focus (first invalid field, editor x-init) must not pop the list open.
    control.ignoreFocus = true;
    control.control_input.focus({ preventScroll: true });
    window.setTimeout(() => { control.ignoreFocus = false; control.isFocused = true; control.refreshState(); }, 0);
  };
  const enhance = (root) => {
    if (!window.TomSelect || !root?.querySelectorAll) return;
    const selects = [...(root.matches?.('select[data-searchable]') ? [root] : []), ...root.querySelectorAll('select[data-searchable]')];
    selects.forEach((select) => {
      if (select.tomselect || select.multiple || select.options.length <= 8) return;
      const control = new window.TomSelect(select, {
        plugins: ['change_listener'],
        allowEmptyOption: true,
        maxOptions: 500,
        create: false,
        render: { no_results: () => '<div class="no-results">Không tìm thấy lựa chọn phù hợp</div>' },
      });
      // Typing in the search box is not a form edit and must not trigger hx-trigger="change".
      ['input', 'change'].forEach((name) => control.wrapper.addEventListener(name, (event) => {
        if (event.target === control.control_input) event.stopPropagation();
      }));
      // Tom Select points the <label for> at its combobox; keep the original select labelled too.
      const labelId = control.control_input.getAttribute('aria-labelledby');
      if (labelId && !select.hasAttribute('aria-labelledby') && !select.hasAttribute('aria-label')) select.setAttribute('aria-labelledby', labelId);
      // While searching, hide the current choice (e.g. "---------") next to the typed text.
      control.on('type', (query) => control.wrapper.classList.toggle('ts-typing', Boolean(query)));
      ['blur', 'change', 'dropdown_close'].forEach((name) => control.on(name, () => control.wrapper.classList.remove('ts-typing')));
      select.addEventListener('focus', () => focusQuietly(control));
      if (document.activeElement === select) focusQuietly(control);
    });
  };
  window.costingFocusSearchable = (select) => {
    if (!select?.tomselect) return false;
    focusQuietly(select.tomselect);
    return true;
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => enhance(document.body));
  else enhance(document.body);
  document.addEventListener('htmx:load', (event) => enhance(event.detail.elt));
  // Swapped-out selects release Tom Select's document/window listeners.
  // Deferred: htmx is still walking the children of the element being removed.
  document.addEventListener('htmx:beforeCleanupElement', (event) => {
    const select = event.detail.elt;
    if (select?.tomselect) queueMicrotask(() => { if (!select.isConnected) select.tomselect?.destroy(); });
  });
  // History restore rewrites select values directly; refresh the visible control.
  document.addEventListener('htmx:historyRestore', () => {
    document.querySelectorAll('select.tomselected').forEach((select) => select.tomselect?.sync());
  });
})();

// Number inputs in POST forms: a live, Vietnamese-formatted preview below the
// field ("= 1.250.000 VND / kg") for large or fractional values only.
(() => {
  const group = (text) => {
    const negative = text.startsWith('-');
    const [whole, fraction] = text.replace(/^[-+]/, '').split('.');
    return `${negative ? '-' : ''}${whole.replace(/\B(?=(\d{3})+(?!\d))/g, '.')}${fraction ? `,${fraction}` : ''}`;
  };
  const update = (input) => {
    const value = input.value.trim();
    const number = Number(value);
    let preview = input.nextElementSibling?.classList.contains('ui-number-preview') ? input.nextElementSibling : null;
    const show = value !== '' && Number.isFinite(number) && (Math.abs(number) >= 1000 || !Number.isInteger(number));
    if (!show) { if (preview) preview.hidden = true; return; }
    if (!preview) {
      preview = document.createElement('p');
      preview.className = 'ui-number-preview';
      preview.setAttribute('aria-hidden', 'true');
      input.insertAdjacentElement('afterend', preview);
    }
    const text = /e/i.test(value) ? new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 10 }).format(number) : group(value);
    preview.textContent = `= ${text}${input.dataset.unit ? ` ${input.dataset.unit}` : ''}`;
    preview.hidden = false;
  };
  const selector = 'form[method="post" i] input[type="number"]';
  const scan = (root) => root?.querySelectorAll?.(selector).forEach(update);
  document.addEventListener('input', (event) => { if (event.target.matches?.(selector)) update(event.target); });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => scan(document));
  else scan(document);
  document.addEventListener('htmx:load', (event) => scan(event.detail.elt));
})();

// Return to the filtered list: remember each list's query string per path and
// re-apply it to breadcrumb links and `a[data-list-return]` that point to it.
(() => {
  const key = (path) => `costing.list:${path}`;
  const remember = () => {
    if (!document.querySelector('form[method="get" i][hx-push-url], .ui-pagination')) return;
    try {
      if (window.location.search) sessionStorage.setItem(key(window.location.pathname), window.location.search);
      else sessionStorage.removeItem(key(window.location.pathname));
    } catch (_) { /* Storage can be disabled. */ }
  };
  const rewrite = (root) => {
    root?.querySelectorAll?.('.ui-breadcrumbs a[href], a[data-list-return][href]').forEach((link) => {
      const href = link.getAttribute('href');
      if (!href || href.includes('?') || href.includes('#')) return;
      const url = new URL(href, window.location.href);
      if (url.origin !== window.location.origin || url.pathname === window.location.pathname) return;
      let search = null;
      try { search = sessionStorage.getItem(key(url.pathname)); } catch (_) { return; }
      if (search) link.setAttribute('href', `${href}${search}`);
    });
  };
  const run = () => { remember(); rewrite(document); };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run);
  else run();
  document.addEventListener('htmx:pushedIntoHistory', remember);
  document.addEventListener('htmx:replacedInHistory', remember);
  document.addEventListener('htmx:load', (event) => rewrite(event.detail.elt));
})();
