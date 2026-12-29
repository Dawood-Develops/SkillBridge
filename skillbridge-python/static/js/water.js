// The canvas covers only the foreground water on the daylight photograph.
// Coordinates below use the same 900-unit reference frame as the cable lights.
export function animateWater(hero, reduced) {
    const canvas = hero.querySelector('.water');
    const photo = hero.querySelector('.daylight img');
    const scene = hero.querySelector('.daylight');
    const ctx = canvas.getContext('2d');
    if (!ctx || !CSS.supports('width: 1cqh')) return;

    const { sin, cos, PI } = Math;
    const startX = 400,
        startY = 262,
        width = 500,
        height = 244.45;
    const sx = canvas.width / width,
        sy = canvas.height / height;
    ctx.setTransform(sx, 0, 0, sy, -startX * sx, -startY * sy);
    // Exclude the truss, the far pier and the rocks at the foot of the tower.
    ctx.clip(
        new Path2D(
            'M400 363 L434 356 L437 350 L696 263 L710 263 L707 278 L746 278 L764 267 L900 263 V507 H442 L432 492 L416 478 L400 470 Z',
        ),
    );

    // Stagger the reflections so the entire surface never flashes at once.
    const glints = Array.from({ length: 330 }, (_, i) => {
        const depth = (i + 0.5) / 330;
        return {
            x: startX + width * ((i * 0.618034) % 1),
            y: startY + height * depth,
            length: (1 + (i % 6)) * (0.5 + depth),
            phase: i * 2.4 + sin(i * 73) * 3,
            rate: 3 + (i % 5),
        };
    });

    function draw(time) {
        const unit = photo.naturalWidth / 900;
        const t = (time * 2 * PI) / 18000;
        ctx.globalAlpha = 1;
        // Displace thin horizontal bands. Wave height increases toward the viewer.
        for (let row = 0; row < canvas.height; row++) {
            const d = row / canvas.height;
            const y = startY + row / sy;
            const phase = 104 * Math.sqrt(d + 0.06);
            const wave = sin(phase - 3 * t) + 0.42 * sin(phase * 2.7 + 5 * t);
            const dx = (0.4 + 2.7 * d) * wave;
            const dy = (0.22 + 1.15 * d) * cos(phase * 1.45 - 4 * t);
            ctx.drawImage(
                photo,
                (startX + dx) * unit,
                (y + dy) * unit,
                (width - Math.max(0, dx)) * unit,
                unit / sy,
                startX,
                y,
                width,
                1 / sy,
            );
        }
        ctx.fillStyle = '#eaffff';
        for (const g of glints) {
            const phase = t * g.rate + g.phase;
            const light = 0.5 + 0.5 * sin(phase);
            if (light < 0.55) continue;
            const x = g.x + 5 * cos(t * 2 + g.phase);
            const y = g.y + 1.6 * sin(phase);
            ctx.globalAlpha = 0.66 * light ** 6;
            ctx.fillRect(x, y, g.length * light, 0.88);
            ctx.globalAlpha *= 0.38;
            ctx.fillRect(x - 2, y + 1.6, g.length * 0.7, 0.75);
        }
    }

    let frame,
        previous,
        elapsed = 0;
    function tick(now) {
        if (previous === undefined || now - previous >= 32) {
            elapsed +=
                previous === undefined ? 0 : Math.min(now - previous, 80);
            previous = now;
            draw(elapsed);
        }
        frame = requestAnimationFrame(tick);
    }
    function sync() {
        cancelAnimationFrame(frame);
        previous = undefined;
        if (
            reduced.matches ||
            document.hidden ||
            !photo.naturalWidth ||
            !scene.classList.contains('is-current') ||
            hero.matches('.paused, .offscreen')
        )
            return;
        frame = requestAnimationFrame(tick);
    }
    const observer = new MutationObserver(sync);
    for (const target of [hero, scene])
        observer.observe(target, { attributeFilter: ['class'] });
    photo.addEventListener('load', sync, { once: true });
    document.addEventListener('visibilitychange', sync);
    reduced.addEventListener('change', sync);
    sync();
}
