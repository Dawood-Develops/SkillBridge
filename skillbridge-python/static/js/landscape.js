const controls = document.querySelector('.scene-controls');
if (controls) {
    const images = [...document.querySelectorAll('.landscape .bridge')];
    const indicators = controls.querySelectorAll('.scene-indicator i');
    const status = controls.querySelector('[role=status]');
    const descriptions = [
        'Golden Gate Bridge in daylight',
        'The bridge in morning mist',
        'Sunrise over the bay',
    ];
    let selected = 0;
    function changePhoto(step) {
        controls.closest('.hero').classList.add('intro-done');
        selected = (selected + step + images.length) % images.length;
        images.forEach((image, index) => {
            image.classList.toggle('is-current', selected === index);
            indicators[index].classList.toggle('current', selected === index);
        });
        status.textContent = `${selected + 1} of ${images.length}. ${descriptions[selected]}.`;
    }
    controls.querySelectorAll('[data-step]').forEach((button) => {
        button.addEventListener('click', () =>
            changePhoto(Number(button.dataset.step)),
        );
    });
    controls.addEventListener('keydown', (event) => {
        if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
            event.preventDefault();
            changePhoto(event.key === 'ArrowLeft' ? -1 : 1);
        }
    });
    controls.hidden = false;
}
