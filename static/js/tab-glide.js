// A shared sliding highlight for the React and server-rendered header links.
export function attachTabGlide(nav) {
    let disposed = false;
    let frame;

    function update(target = nav.querySelector('a[aria-current="page"]')) {
        if (disposed) return;
        if (!target || !nav.contains(target) || !target.getClientRects().length) {
            nav.style.setProperty('--ca-tab-visible', '0');
            return;
        }
        const bounds = nav.getBoundingClientRect();
        const tab = target.getBoundingClientRect();
        nav.style.setProperty('--ca-tab-x', `${tab.left - bounds.left - nav.clientLeft}px`);
        nav.style.setProperty('--ca-tab-y', `${tab.top - bounds.top - nav.clientTop}px`);
        nav.style.setProperty('--ca-tab-width', `${tab.width}px`);
        nav.style.setProperty('--ca-tab-height', `${tab.height}px`);
        nav.style.setProperty('--ca-tab-visible', '1');
        cancelAnimationFrame(frame);
        frame = requestAnimationFrame(() => {
            if (!disposed) nav.dataset.glideReady = 'true';
        });
    }

    function reset() { update(); }
    function follow(event) {
        const link = event.target.closest('a');
        if (link && nav.contains(link)) update(link);
    }
    function focusOut(event) {
        if (!nav.contains(event.relatedTarget)) reset();
    }
    nav.addEventListener('pointerover', follow);
    nav.addEventListener('pointerleave', reset);
    nav.addEventListener('focusin', follow);
    nav.addEventListener('focusout', focusOut);
    const resize = new ResizeObserver(reset);
    resize.observe(nav);
    nav.querySelectorAll('a').forEach(link => resize.observe(link));
    const mutation = new MutationObserver(reset);
    mutation.observe(nav, { subtree: true, childList: true, attributes: true,
        attributeFilter: ['aria-current', 'class', 'data-open'] });
    document.fonts?.ready.then(reset);
    reset();

    return () => {
        disposed = true;
        cancelAnimationFrame(frame);
        resize.disconnect();
        mutation.disconnect();
        nav.removeEventListener('pointerover', follow);
        nav.removeEventListener('pointerleave', reset);
        nav.removeEventListener('focusin', follow);
        nav.removeEventListener('focusout', focusOut);
        delete nav.dataset.glideReady;
        for (const name of ['x', 'y', 'width', 'height', 'visible']) {
            nav.style.removeProperty(`--ca-tab-${name}`);
        }
    };
}
