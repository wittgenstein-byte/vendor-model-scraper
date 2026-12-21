export function mountTooltip(tipEl, doc = document) {
  if (!tipEl) return () => {};

  const hide = () => {
    tipEl.hidden = true;
  };

  const show = (ev) => {
    const target = ev.target?.closest?.("[data-tip]");
    if (!target) {
      hide();
      return;
    }
    tipEl.textContent = target.dataset.tip;
    tipEl.hidden = false;
    const box = target.getBoundingClientRect();
    const maxLeft = Math.max(8, window.innerWidth - tipEl.offsetWidth - 10);
    const maxTop = Math.max(5, window.innerHeight - tipEl.offsetHeight - 8);
    tipEl.style.left = `${Math.max(8, Math.min(box.left, maxLeft))}px`;
    tipEl.style.top = `${Math.max(5, Math.min(box.bottom + 6, maxTop))}px`;
  };

  const onKeyDown = (ev) => {
    if (ev.key === "Escape") hide();
  };

  doc.addEventListener("focusin", show);
  doc.addEventListener("mouseover", show);
  doc.addEventListener("focusout", hide, true);
  doc.addEventListener("mouseout", hide, true);
  doc.addEventListener("scroll", hide, true);
  doc.addEventListener("keydown", onKeyDown);

  return () => {
    doc.removeEventListener("focusin", show);
    doc.removeEventListener("mouseover", show);
    doc.removeEventListener("focusout", hide, true);
    doc.removeEventListener("mouseout", hide, true);
    doc.removeEventListener("scroll", hide, true);
    doc.removeEventListener("keydown", onKeyDown);
  };
}
