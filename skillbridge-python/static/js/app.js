import './landscape.js';
import './motion.js';

const menu = document.querySelector('#menu');
const nav = document.querySelector('#nav');
function setMenu(open) {
    menu.setAttribute('aria-expanded', String(open));
    nav.classList.toggle('open', open);
    if (open) nav.querySelector('a')?.focus();
}
menu?.addEventListener('click', () => setMenu(!nav.classList.contains('open')));
document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && nav?.classList.contains('open')) {
        setMenu(false);
        menu.focus();
    }
});
document.addEventListener('click', (e) => {
    if (menu && !menu.contains(e.target) && !nav.contains(e.target))
        setMenu(false);
    if (nav?.contains(e.target) && e.target.closest('a')) setMenu(false);
});
document.addEventListener('submit', (e) => {
    const form = e.target;
    if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) {
        e.preventDefault();
        return;
    }
    if (form.getAttribute('aria-busy') === 'true') return e.preventDefault();
    form.setAttribute('aria-busy', 'true');
    setTimeout(() => form.removeAttribute('aria-busy'), 10000);
});
window.addEventListener('pageshow', () =>
    document
        .querySelectorAll('[aria-busy]')
        .forEach((f) => f.removeAttribute('aria-busy')),
);
const pay = document.querySelector('[data-pay]');
if (pay) {
    const amount = pay.form.elements.compensation_amount;
    function syncPay() {
        amount.disabled = pay.value === 'unpaid';
        amount.required = !amount.disabled;
    }
    pay.addEventListener('change', syncPay);
    syncPay();
}
