import { animateWater } from './water.js';

const reduced = matchMedia('(prefers-reduced-motion: reduce)');
const precise = matchMedia('(hover: hover) and (pointer: fine)');
const hero = document.querySelector('.hero');
const pause = document.querySelector('[data-atmosphere]');

if (hero) {
    // Direct links to lower sections and preference changes should skip the opener.
    const finishIntro = () => hero.classList.add('intro-done');
    if (reduced.matches || location.hash) finishIntro();
    reduced.addEventListener('change', finishIntro);
    animateWater(hero, reduced);
}

if (pause) {
    pause.addEventListener('click', () => {
        const paused = hero.classList.toggle('paused');
        pause.setAttribute(
            'aria-label',
            paused
                ? 'Resume background animation'
                : 'Pause background animation',
        );
    });
}

// The default layout is fully visible without JavaScript. Reveal each section only once.
if ('IntersectionObserver' in window) {
    const sections = new IntersectionObserver(
        (entries, observer) => {
            for (const entry of entries) {
                if (entry.target === hero) {
                    hero.classList.toggle('offscreen', !entry.isIntersecting);
                } else if (entry.isIntersecting) {
                    if (
                        !reduced.matches &&
                        !entry.target.matches(':focus-within')
                    )
                        entry.target.classList.add('arrived');
                    observer.unobserve(entry.target);
                }
            }
        },
        { rootMargin: '0px 0px 24px' },
    );
    if (hero) sections.observe(hero);
    document
        .querySelectorAll(
            '.journey, #business, .latest > .split, .page > .panel:not(.banner), .grid > .panel, .pager',
        )
        .forEach((section) => sections.observe(section));
}

const actions =
    '.btn, button:not(.link), .scene-controls button, .page-links a, .more';
let active;
let frame;
function resetPull() {
    cancelAnimationFrame(frame);
    if (!active) return;
    active.style.removeProperty('--pull-x');
    active.style.removeProperty('--pull-y');
    active = null;
}

function pull(event) {
    if (
        reduced.matches ||
        !precise.matches ||
        event.pointerType === 'touch' ||
        event.buttons
    )
        return;
    const target = event.currentTarget;
    if (target !== active) resetPull();
    active = target;
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => {
        const box = target.getBoundingClientRect();
        const x = (event.clientX - box.left) / box.width - 0.5;
        const y = (event.clientY - box.top) / box.height - 0.5;
        target.style.setProperty(
            '--pull-x',
            x * Math.min(8, box.width * 0.1) + 'px',
        );
        target.style.setProperty('--pull-y', y * 4 + 'px');
    });
}

document.querySelectorAll(actions).forEach((el) => {
    el.addEventListener('pointermove', pull);
    el.addEventListener('pointerleave', resetPull);
    el.addEventListener('pointercancel', resetPull);
});
window.addEventListener('pagehide', resetPull);
precise.addEventListener('change', resetPull);
reduced.addEventListener('change', resetPull);

// Pointer feedback starts before navigation. Keyboard activation pulses from the center.
function pulse(event) {
    if (reduced.matches || event.button !== 0) return;
    const target = event.target.closest(actions + ', a.panel, .tabs a');
    if (!target || target.matches(':disabled')) return;
    const box = target.getBoundingClientRect();
    const keyboard = event.type === 'click';
    const wave = document.createElement('span');
    wave.className = 'pulse';
    wave.setAttribute('aria-hidden', 'true');
    wave.style.setProperty(
        '--x',
        keyboard ? '50%' : event.clientX - box.left + 'px',
    );
    wave.style.setProperty(
        '--y',
        keyboard ? '50%' : event.clientY - box.top + 'px',
    );
    target.querySelector(':scope > .pulse')?.remove();
    target.append(wave);
    const remove = () => wave.remove();
    wave.addEventListener('animationend', remove);
    wave.addEventListener('animationcancel', remove);
}
document.addEventListener('pointerdown', pulse, { passive: true });
document.addEventListener('click', (event) => {
    if (event.detail === 0) pulse(event);
});
