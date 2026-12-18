// The page as the walkthrough agent reads it: visible controls with a ref, role, accessible name and
// value (never a password's). Sets data-wt-ref on each so a ref can be clicked. Shared by explore and take.
// Controls are the proper ones (links, buttons, fields, roles) and the ones that only behave like one: a link
// with no address, an onclick, a tabindex, or the hand pointer (the outermost such element with its own text,
// so a menu built from divs and spans is seen too).
(() => {
  const SEL = 'a[href],button,input:not([type=hidden]),select,textarea,summary,[role=button],[role=link],' +
    '[role=tab],[role=menuitem],[role=option],[role=checkbox],[role=radio],[role=switch],[role=combobox],' +
    '[role=textbox],[contenteditable=true]';
  const text = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    return r.width > 1 && r.height > 1 && cs.visibility !== 'hidden' && cs.display !== 'none' && +cs.opacity > 0.05;
  };
  const LOOSE = 'a:not([href]),[onclick],[tabindex]:not([tabindex="-1"])';
  const pointer = (el) => getComputedStyle(el).cursor === 'pointer';
  const roleOf = (el) => {
    const r = el.getAttribute('role'); if (r) return r;
    const t = el.tagName.toLowerCase(), ty = (el.getAttribute('type') || 'text').toLowerCase();
    if (t === 'a') return 'link';
    if (el.dataset.wtLoose) return 'button';
    if (t === 'button' || t === 'summary') return 'button';
    if (t === 'select') return 'combobox';
    if (t === 'textarea' || el.isContentEditable) return 'textbox';
    if (t === 'input') {
      if (['button', 'submit', 'reset', 'image'].includes(ty)) return 'button';
      if (ty === 'checkbox') return 'checkbox';
      if (ty === 'radio') return 'radio';
      if (ty === 'range') return 'slider';
      return 'textbox';
    }
    return t;
  };
  const nameOf = (el) => {
    const a = el.getAttribute('aria-label'); if (a) return text(a);
    const lb = el.getAttribute('aria-labelledby');
    if (lb) { const n = lb.split(' ').map((i) => document.getElementById(i)).filter(Boolean)
      .map((e) => e.innerText).join(' '); if (text(n)) return text(n); }
    if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l && text(l.innerText)) return text(l.innerText); }
    const wrap = el.closest('label'); if (wrap && wrap !== el && text(wrap.innerText)) return text(wrap.innerText).slice(0, 80);
    if (['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName)) {
      const box = el.closest('label, div, td, li');
      const lab = box && box.querySelector('label'); if (lab && text(lab.innerText)) return text(lab.innerText).slice(0, 80);
      if (el.placeholder) return text(el.placeholder);
      if (el.type === 'submit' || el.type === 'button') return text(el.value);
    }
    return text(el.innerText || el.title || el.getAttribute('alt') || '').slice(0, 80);
  };
  document.querySelectorAll('[data-wt-ref]').forEach((e) => e.removeAttribute('data-wt-ref'));
  document.querySelectorAll('[data-wt-loose]').forEach((e) => e.removeAttribute('data-wt-loose'));
  // the proper controls first, in page order; then what only behaves like one, never inside a proper control
  // and never a wrapper around one, the outermost of a run of hand-pointer elements
  const proper = [...document.querySelectorAll(SEL)];
  const inProper = (el) => el.closest(SEL) || el.querySelector(SEL);
  const loose = [];
  for (const el of document.body.querySelectorAll('*')) {
    if (loose.length >= 60) break;
    if (el.matches(SEL) || inProper(el) || ['HTML', 'BODY', 'LABEL', 'SVG', 'PATH', 'IMG'].includes(el.tagName.toUpperCase())) continue;
    if (!(el.matches(LOOSE) || (pointer(el) && !(el.parentElement && pointer(el.parentElement))))) continue;
    const t = text(el.innerText || el.getAttribute('aria-label') || el.title || '');
    if (!t || t.length > 80 || loose.some((o) => o.contains(el))) continue;
    el.dataset.wtLoose = '1'; loose.push(el);
  }
  const all = [...proper, ...loose].sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));
  const out = []; let ref = 0;
  for (const el of all) {
    if (!visible(el) || el.closest('[aria-hidden=true]') || el.disabled) continue;
    ref += 1; el.setAttribute('data-wt-ref', String(ref));
    const ty = (el.getAttribute('type') || '').toLowerCase();
    const secret = ty === 'password' || el.getAttribute('autocomplete') === 'one-time-code';
    let value = null;
    if (el.tagName === 'SELECT') value = el.options[el.selectedIndex] ? text(el.options[el.selectedIndex].text) : null;
    else if (['INPUT', 'TEXTAREA'].includes(el.tagName) && !['checkbox', 'radio', 'button', 'submit'].includes(ty)) value = el.value || null;
    else if (['checkbox', 'radio'].includes(ty)) value = el.checked ? 'checked' : null;
    const boxed = !!el.closest('dialog,[role=dialog],[role=alertdialog],form');
    out.push({ref, role: roleOf(el), name: nameOf(el), value: secret ? null : value, secret, boxed});
    if (ref >= 200) break;
  }
  const heads = [...document.querySelectorAll('h1,h2,h3,[role=dialog] [role=heading]')].filter(visible)
    .map((h) => text(h.innerText)).filter(Boolean).slice(0, 12);
  return {url: location.href, title: document.title, headings: heads, elements: out};
})
