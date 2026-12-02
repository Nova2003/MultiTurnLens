import { useEffect, useRef } from "react";
import { ArrowRight } from "lucide-react";
import "./welcome.css";

const pigments = [
  [51, 88, 173],
  [57, 84, 199],
  [106, 83, 169],
  [176, 70, 114],
  [209, 89, 66],
  [210, 143, 51],
];
const pigmentSteps = 80;
const saturationSteps = 12;

const clamp = (value: number) => Math.max(0, Math.min(1, value));

// Cache the blended ink and pigment colors to avoid building CSS strings each frame.
const grainColors = Array.from({ length: saturationSteps + 1 }, (_, saturation) =>
  Array.from({ length: pigmentSteps + 1 }, (_, step) => {
    const index = step / pigmentSteps * (pigments.length - 1);
    const left = pigments[Math.floor(index)];
    const right = pigments[Math.ceil(index)];
    const fraction = index % 1;
    const blend = fraction * fraction * (3 - 2 * fraction);
    const ink = [43, 49, 53];
    const channels = ink.map((channel, i) =>
      Math.round(channel + (left[i] + (right[i] - left[i]) * blend - channel) * saturation / saturationSteps),
    );
    return `rgb(${channels.join(",")})`;
  }),
);

type PointerSample = { x: number; y: number; time: number };
type Particle = {
  x: number;
  y: number;
  z: number;
  offsetX: number;
  offsetY: number;
  offsetZ: number;
  velocityX: number;
  velocityY: number;
  velocityZ: number;
  size: number;
  length: number;
  angle: number;
  phase: number;
  colorPhase: number;
  energy: number;
};

function arrangeParticles(width: number, height: number, focalLength: number) {
  const spacing = Math.max(width < 600 ? 20 : 25, Math.sqrt(width * height / 1500));
  let seed = 4177;
  const random = () => {
    seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
    return seed / 4294967296;
  };
  const particles: Particle[] = [];
  for (let row = spacing / 2; row < height; row += spacing) {
    for (let column = spacing / 2; column < width; column += spacing) {
      const x = column + (random() - 0.5) * spacing * 0.76 - width / 2;
      const y = row + (random() - 0.5) * spacing * 0.76 - height / 2;
      const phase = x / width * 8.4 + y / height * 3.7 + 0.9 * Math.sin(y / height * 5.5);
      const band = 0.5 + 0.5 * Math.cos(phase);
      const z = focalLength * (-0.41 + 2.65 * random() ** 1.25 + (1 - band) * 1.07);
      const inverseScale = 1 + z / focalLength;
      particles.push({
        x: x * inverseScale, y: y * inverseScale, z,
        offsetX: 0, offsetY: 0, offsetZ: 0,
        velocityX: 0, velocityY: 0, velocityZ: 0,
        size: 0.64 + 1.28 * random(),
        length: 0.52 + random() * 2.15,
        angle: -0.58 + Math.sin(phase * 0.52) * 0.86 + (random() - 0.5) * 0.55,
        phase,
        colorPhase: 1.75 + x / width * 4.6 - y / height * 2.8 + phase * 0.18 + random() * 0.18,
        energy: 0,
      });
    }
  }
  return particles.sort((a, b) => b.z - a.z);
}

function ParticleField() {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const surface = canvasRef.current;
    const drawing = surface?.getContext("2d");
    if (!surface || !drawing) return;
    const canvas = surface;
    const context = drawing;

    const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
    let particles: Particle[] = [];
    let width = 0;
    let height = 0;
    let focalLength = 1;
    let yaw = 0;
    let pitch = 0;
    let frame = 0;
    let lastFrame = 0;
    let elapsed = 0;
    let hoverX = 0;
    let hoverY = 0;
    let hoverOpacity = 0;
    let gesture = 0;
    let latest: PointerSample | null = null;
    let handled: PointerSample | null = null;

    function draw(now: number) {
      frame = 0;
      const animate = !reducedMotion.matches && !document.hidden;
      const delta = animate ? (lastFrame ? Math.max(0, Math.min((now - lastFrame) / 1000, 0.034)) : 1 / 60) : 0;
      lastFrame = now;
      elapsed += delta;
      const reveal = animate ? clamp(elapsed / 1.05) : 1;

      // Use the whole path between frames so that a fast sweep still affects nearby particles.
      const trail = latest && latest !== handled ? latest : null;
      const from = trail && handled && trail.time - handled.time < 240 ? handled : trail;
      const dx = trail && from ? trail.x - from.x : 0;
      const dy = trail && from ? trail.y - from.y : 0;
      const distanceSquared = dx * dx + dy * dy;
      const distance = Math.sqrt(distanceSquared);
      const speed = trail && from ? distance / Math.max(14, trail.time - from.time) : 0;
      const strength = 1 - Math.exp(-speed / 1.9);
      gesture = Math.max(strength, gesture * Math.exp(-2.1 * delta));
      const ease = 1 - Math.exp(-4.2 * delta);
      if (latest) {
        hoverX += (latest.x - hoverX) * ease;
        hoverY += (latest.y - hoverY) * ease;
      }
      hoverOpacity += ((latest ? 1 : 0) - hoverOpacity) * ease;
      yaw += ((hoverX / width - 0.5) * 0.11 * hoverOpacity - yaw) * ease;
      pitch += ((0.5 - hoverY / height) * 0.085 * hoverOpacity - pitch) * ease;
      const cosYaw = Math.cos(yaw);
      const sinYaw = Math.sin(yaw);
      const cosPitch = Math.cos(pitch);
      const sinPitch = Math.sin(pitch);
      const centerX = width / 2;
      const centerY = height / 2;
      const hoverRadius = Math.min(width * 0.72, 255 + gesture * 66);
      const hoverRadiusSquared = hoverRadius * hoverRadius;
      const trailRadius = Math.min(width * 0.53, 116 + strength * 117);
      const arrivalDepth = focalLength * 0.13 * (1 - reveal) ** 2;
      const damp = Math.exp(-4.9 * delta);
      const fade = Math.exp(-1.75 * delta);
      if (trail) handled = trail;

      context.clearRect(0, 0, width, height);
      for (const particle of particles) {
        const swell = particle.phase - elapsed * 0.49;
        const wave = Math.sin(swell);
        const hoverWave = Math.sin(elapsed * 0.92 + particle.phase * 0.65);
        const worldX = particle.x + wave * 11;
        const worldY = particle.y + Math.cos(swell * 0.84) * 14;
        const worldZ = particle.z + wave * focalLength * 0.12;
        const rotatedX = worldX * cosYaw - worldZ * sinYaw;
        const rotatedZ = worldX * sinYaw + worldZ * cosYaw;
        const rotatedY = worldY * cosPitch - rotatedZ * sinPitch;
        const depth = worldY * sinPitch + rotatedZ * cosPitch + arrivalDepth;
        const anchorScale = focalLength / Math.max(focalLength * 0.48, focalLength + depth);
        const anchorX = centerX + rotatedX * anchorScale;
        const anchorY = centerY + rotatedY * anchorScale;
        if (from && distanceSquared) {
          const progress = clamp(((anchorX - from.x) * dx + (anchorY - from.y) * dy) / distanceSquared);
          const awayX = anchorX - (from.x + dx * progress);
          const awayY = anchorY - (from.y + dy * progress);
          const gap = Math.hypot(awayX, awayY);
          const reach = Math.max(0, 1 - gap / (trailRadius * (0.76 + anchorScale * 0.24)));
          if (reach > 0) {
            const push = reach ** 1.55;
            const impulse = push * (14 + 122 * strength) / Math.max(gap, 1);
            const swirl = 0.54 + strength * 0.44;
            const breeze = push * strength * 70 / distance;
            particle.velocityX = particle.velocityX * 0.65 + impulse * (awayX - awayY * swirl) + dx * breeze;
            particle.velocityY = particle.velocityY * 0.65 + impulse * (awayY + awayX * swirl) + dy * breeze;
            particle.velocityZ = particle.velocityZ * 0.65 - push * (28 + strength * 135);
          }
        }

        particle.velocityX = (particle.velocityX - particle.offsetX * 14 * delta) * damp;
        particle.velocityY = (particle.velocityY - particle.offsetY * 14 * delta) * damp;
        particle.velocityZ = (particle.velocityZ - particle.offsetZ * 12 * delta) * damp;
        particle.offsetX += particle.velocityX * delta;
        particle.offsetY += particle.velocityY * delta;
        particle.offsetZ += particle.velocityZ * delta;
        // Keep a slow eddy under a stationary pointer, with a soft falloff and depth breathing.
        const relativeX = anchorX - hoverX;
        const relativeY = anchorY - hoverY;
        const reach = clamp(1 - (relativeX ** 2 + relativeY ** 2) / hoverRadiusSquared);
        const hover = reach ** 2 * hoverOpacity;
        const curl = hover * (0.24 + 0.36 * hoverWave + 0.18 * gesture);
        const lift = hover * (0.17 + 0.09 * hoverWave + gesture * 0.075) * focalLength;
        particle.energy = Math.max(particle.energy * fade, hover * gesture);
        const scale = focalLength / Math.max(focalLength * 0.48, focalLength + depth + particle.offsetZ - lift);
        const viewX = rotatedX + particle.offsetX - relativeY * curl / anchorScale;
        const viewY = rotatedY + particle.offsetY + relativeX * curl / anchorScale;
        const x = centerX + viewX * scale;
        const y = centerY + viewY * scale;
        if (x < -10 || x > width + 10 || y < -10 || y > height + 10) continue;
        const screenVelocityX = (particle.velocityX - viewX * particle.velocityZ * scale / focalLength) * scale;
        const screenVelocityY = (particle.velocityY - viewY * particle.velocityZ * scale / focalLength) * scale;
        const screenSpeed = Math.hypot(screenVelocityX, screenVelocityY);
        const foreground = clamp((scale - 0.42) / 0.61);
        const length = Math.min(6.8, particle.length * scale + foreground * 0.52 + screenSpeed * 0.018 + particle.energy * 1.15);
        const angle = particle.angle + wave * 0.21 + curl * 2 + screenVelocityY * 0.004;
        const endX = Math.cos(angle) * length * 0.5;
        const endY = Math.sin(angle) * length * 0.5;
        const color = clamp(0.45 + 0.48 * Math.sin(particle.colorPhase - elapsed * 0.102));
        const saturation = clamp(foreground ** 0.8 + hover * 0.2 + particle.energy * 0.21);
        const alpha = (0.39 + foreground * 0.57) * (0.45 + reveal * 0.55);
        const thickness = Math.min(3.5, (particle.size * (1 + foreground * 0.24) + particle.energy * 0.7) * scale);
        context.globalAlpha = alpha;
        context.strokeStyle = grainColors[Math.round(saturation * saturationSteps)][Math.round(color * pigmentSteps)];
        context.lineWidth = thickness;
        context.beginPath();
        context.moveTo(x - endX, y - endY);
        context.lineTo(x + endX, y + endY);
        context.stroke();
        if (thickness > 1.45 && length > 1.2) {
          context.globalAlpha = foreground * 0.22;
          context.strokeStyle = "#fff";
          context.lineWidth = thickness * 0.27;
          context.beginPath();
          context.moveTo(x - endX * 0.72, y - endY * 0.72 - thickness * 0.24);
          context.lineTo(x + endX * 0.72, y + endY * 0.72 - thickness * 0.24);
          context.stroke();
        }
      }
      if (animate) {
        frame = requestAnimationFrame(draw);
      } else {
        lastFrame = 0;
      }
    }

    function resize() {
      width = canvas.clientWidth;
      height = canvas.clientHeight;
      if (!width || !height) return;
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      context.lineCap = "round";
      focalLength = Math.max(380, Math.min(width, height) * 0.85);
      particles = arrangeParticles(width, height, focalLength);
      yaw = pitch = 0;
      hoverOpacity = gesture = 0;
      lastFrame = 0;
      if (frame) cancelAnimationFrame(frame);
      draw(performance.now());
    }

    function move(event: PointerEvent) {
      if (event.pointerType === "touch" || reducedMotion.matches || document.hidden) return;
      const rect = canvas.getBoundingClientRect();
      const x = event.clientX - rect.left;
      const y = event.clientY - rect.top;
      if (!latest && hoverOpacity < 0.05) {
        hoverX = x;
        hoverY = y;
      }
      latest = { x, y, time: performance.now() };
      if (!frame) frame = requestAnimationFrame(draw);
    }

    function clearPointer() {
      latest = handled = null;
    }

    function visibilityChanged() {
      clearPointer();
      if (document.hidden) {
        cancelAnimationFrame(frame);
        frame = lastFrame = 0;
      } else {
        resize();
      }
    }

    function motionPreferenceChanged() {
      clearPointer();
      elapsed = 0;
      resize();
    }

    const observer = new ResizeObserver(resize);
    observer.observe(canvas);
    window.addEventListener("pointermove", move, { passive: true });
    document.documentElement.addEventListener("pointerleave", clearPointer);
    document.addEventListener("visibilitychange", visibilityChanged);
    reducedMotion.addEventListener("change", motionPreferenceChanged);
    resize();
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      window.removeEventListener("pointermove", move);
      document.documentElement.removeEventListener("pointerleave", clearPointer);
      document.removeEventListener("visibilitychange", visibilityChanged);
      reducedMotion.removeEventListener("change", motionPreferenceChanged);
    };
  }, []);

  return <canvas ref={canvasRef} className="welcome-field" aria-hidden="true" />;
}

function WelcomeMark() {
  return (
    <span className="welcome-mark" aria-hidden="true">
      <svg viewBox="0 0 24 24" focusable="false">
        <g className="welcome-mark-rotor" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
          <circle cx="12" cy="12" r="10" />
          {[0, 60, 120, 180, 240, 300].map((angle) => (
            <g key={angle} transform={`rotate(${angle} 12 12)`}>
              <line className="welcome-mark-blade" x1="9.69" x2="21.17" y1="8" y2="8" />
            </g>
          ))}
        </g>
      </svg>
    </span>
  );
}

export function Welcome({ onEnter }: { onEnter: () => void }) {
  return (
    <main className="welcome" aria-labelledby="welcome-title">
      <ParticleField />
      <div className="welcome-intro">
        <h1 id="welcome-title" className="welcome-brand">
          <WelcomeMark />
          <span>MultiTurnLens</span>
        </h1>
        <p>产品多轮对话压力测试</p>
        <div className="welcome-actions">
          <a href="#overview" onClick={onEnter}>
            <span>进入工作台</span> <ArrowRight size={15} aria-hidden="true" />
          </a>
          <a href="#workbench?project=example&product=general-example" onClick={onEnter}>
            试跑示例
          </a>
        </div>
      </div>
    </main>
  );
}
