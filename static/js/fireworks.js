// Салют и очередь оверлеев «БИНГО!» в золотых и рубиновых тонах
class FireworksOverlay {
  constructor(overlayEl, canvasEl, avatarEl, nameEl, titleEl) {
    this.overlay = overlayEl;
    this.canvas = canvasEl;
    this.ctx = canvasEl.getContext('2d');
    this.avatarEl = avatarEl;
    this.nameEl = nameEl;
    this.titleEl = titleEl;
    this.queue = [];
    this.active = false;
    this.particles = [];
    this.rafId = null;
    this.reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  }

  enqueue(event) {
    this.queue.push(event);
    if (!this.active) {
      this._next();
    }
  }

  _next() {
    if (this.queue.length === 0) {
      this.active = false;
      this.overlay.classList.add('hidden');
      this._stopParticles();
      return;
    }

    this.active = true;
    const ev = this.queue.shift();
    this.avatarEl.innerHTML = window.getAvatarSvg(ev.avatar_id);
    this.nameEl.textContent = ev.name;
    this.titleEl.textContent = `Бинго №${ev.bingo_number}`;
    this.overlay.classList.remove('hidden');

    if (!this.reducedMotion) {
      this._resizeCanvas();
      this._spawnBurst();
      this._animate();
    }

    setTimeout(() => {
      this._stopParticles();
      this._next();
    }, 3800);
  }

  _resizeCanvas() {
    this.canvas.width = window.innerWidth;
    this.canvas.height = window.innerHeight;
  }

  _spawnBurst() {
    const colors = ['#E5C382', '#F3D79B', '#C83E4D', '#DC4D5D', '#F5EFE1'];
    this.particles = [];
    const centers = [
      { x: this.canvas.width * 0.25, y: this.canvas.height * 0.38 },
      { x: this.canvas.width * 0.75, y: this.canvas.height * 0.38 },
      { x: this.canvas.width * 0.5, y: this.canvas.height * 0.28 },
    ];
    centers.forEach((center) => {
      for (let i = 0; i < 45; i++) {
        const angle = Math.random() * Math.PI * 2;
        const speed = 2 + Math.random() * 6.5;
        this.particles.push({
          x: center.x,
          y: center.y,
          vx: Math.cos(angle) * speed,
          vy: Math.sin(angle) * speed - 1.5,
          size: 3 + Math.random() * 4,
          color: colors[Math.floor(Math.random() * colors.length)],
          alpha: 1,
          decay: 0.01 + Math.random() * 0.01,
        });
      }
    });
  }

  _animate() {
    this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
    this.particles.forEach((p) => {
      p.x += p.vx;
      p.y += p.vy;
      p.vy += 0.09;
      p.alpha -= p.decay;
      if (p.alpha > 0) {
        this.ctx.globalAlpha = Math.max(0, p.alpha);
        this.ctx.fillStyle = p.color;
        this.ctx.beginPath();
        this.ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2);
        this.ctx.fill();
      }
    });
    this.ctx.globalAlpha = 1;
    this.particles = this.particles.filter((p) => p.alpha > 0);
    if (this.particles.length > 0 && this.active) {
      this.rafId = requestAnimationFrame(() => this._animate());
    }
  }

  _stopParticles() {
    if (this.rafId) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
    this.particles = [];
    this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
  }
}

window.FireworksOverlay = FireworksOverlay;
