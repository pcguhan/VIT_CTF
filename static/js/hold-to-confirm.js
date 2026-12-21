// Shared by React and the server-rendered participant instance controls.
export function attachHoldToConfirm(button, onConfirm) {
    const duration = 1200;
    let timer;
    let input;
    let confirmed = false;
    button.style.setProperty('--ca-hold-duration', `${duration}ms`);

    function cancel() {
        clearTimeout(timer);
        timer = undefined;
        input = undefined;
        confirmed = false;
        delete button.dataset.holding;
    }

    function begin(source) {
        if (input || button.disabled || !button.isConnected || document.hidden) return;
        input = source;
        confirmed = false;
        button.dataset.holding = 'true';
        timer = setTimeout(() => {
            timer = undefined;
            if (button.disabled || !button.isConnected || document.hidden) {
                cancel();
                return;
            }
            confirmed = true;
            delete button.dataset.holding;
            onConfirm();
        }, duration);
    }

    function pointerDown(event) {
        if (event.button !== 0 || !event.isPrimary || input) return;
        button.focus({ preventScroll: true });
        button.setPointerCapture(event.pointerId);
        begin(`pointer:${event.pointerId}`);
    }

    function pointerMove(event) {
        if (input !== `pointer:${event.pointerId}`) return;
        const bounds = button.getBoundingClientRect();
        if (event.clientX < bounds.left || event.clientX > bounds.right ||
            event.clientY < bounds.top || event.clientY > bounds.bottom) cancel();
    }

    function pointerEnd(event) {
        if (input === `pointer:${event.pointerId}`) cancel();
    }

    function keyDown(event) {
        if (event.key === 'Escape') {
            cancel();
        } else if (event.key === ' ' || event.key === 'Enter') {
            event.preventDefault();
            if (!event.repeat) begin(`key:${event.key}`);
        }
    }

    function keyUp(event) {
        if (input === `key:${event.key}`) {
            event.preventDefault();
            cancel();
        }
    }

    function click(event) {
        // Pointer/keyboard clicks never bypass the hold. Assistive activation
        // (which has no preceding press) gets an explicit confirmation instead.
        event.preventDefault();
        if (event.detail === 0 && !input && !confirmed && !button.disabled) {
            const label = button.getAttribute('aria-label') ||
                (button.querySelector('.ca-stop-action') || button).textContent.trim();
            if (window.confirm(`${label}?`)) onConfirm();
        }
    }

    function preventMenu(event) { event.preventDefault(); }
    function visibilityChange() { if (document.hidden) cancel(); }
    const handlers = {
        pointerdown: pointerDown, pointermove: pointerMove, pointerup: pointerEnd,
        pointercancel: pointerEnd, lostpointercapture: pointerEnd,
        keydown: keyDown, keyup: keyUp, click, blur: cancel, contextmenu: preventMenu,
    };
    for (const [name, handler] of Object.entries(handlers)) button.addEventListener(name, handler);
    window.addEventListener('blur', cancel);
    document.addEventListener('visibilitychange', visibilityChange);
    return () => {
        cancel();
        for (const [name, handler] of Object.entries(handlers)) button.removeEventListener(name, handler);
        window.removeEventListener('blur', cancel);
        document.removeEventListener('visibilitychange', visibilityChange);
    };
}
