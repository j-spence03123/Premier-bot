import { useEffect, useRef, useState } from "react";

export function calmMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** A number that rolls to its new value. Screen readers only hear where it ends up. */
export function RollingNumber({ value }: { value: number }) {
  const [shown, setShown] = useState(value);
  const current = useRef(value);
  useEffect(() => {
    const from = current.current;
    if (from === value) return;
    const started = performance.now();
    const length = calmMotion() ? 0 : 700;
    let frame = 0;
    const step = (now: number) => {
      const progress = length ? Math.min(1, Math.max(0, now - started) / length) : 1;
      current.current = Math.round(from + (value - from) * (1 - (1 - progress) ** 3));
      setShown(current.current);
      if (progress < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [value]);
  return (
    <>
      <b className={`num ${shown < value ? "rising" : ""}`} aria-hidden="true">{shown.toLocaleString()}</b>
      <span className="sr-only">{value.toLocaleString()}</span>
    </>
  );
}

const COLOURS = ["#ffcf5c", "#ffe9ae", "#5fd38d", "#8fb4ff", "#ff7a85"];

/** Confetti over its parent. Give it a new key to throw it again. */
export function Confetti({ pieces }: { pieces: number }) {
  const [bits] = useState(() =>
    Array.from({ length: calmMotion() ? 0 : pieces }, (_, index) => ({
      left: `${Math.random() * 100}%`,
      background: COLOURS[index % COLOURS.length],
      animationDelay: `${Math.random() * 500}ms`,
      animationDuration: `${1400 + Math.random() * 1200}ms`,
      "--drift": `${Math.random() * 160 - 80}px`,
      "--spin": `${360 + Math.random() * 720}deg`,
    }) as React.CSSProperties),
  );
  return <div className="confetti" aria-hidden="true">{bits.map((style, index) => <i key={index} style={style} />)}</div>;
}

// ---------- Sounds, made in the browser so there are no files to load ----------
const SOUND_KEY = "casino-sound";
let audio: AudioContext | null = null;

export function useSound(): [boolean, () => void] {
  const [on, setOn] = useState(soundOn);
  const toggle = () => {
    try {
      window.localStorage.setItem(SOUND_KEY, on ? "off" : "on");
    } catch {
      return; // no storage, so nothing would remember or read the choice
    }
    setOn(!on);
  };
  return [on, toggle];
}

function soundOn(): boolean {
  try {
    return window.localStorage.getItem(SOUND_KEY) !== "off";
  } catch {
    return false;
  }
}

/** Browsers only allow sound that starts from a click, so call this in the click itself. */
export function readySound(): void {
  if (!soundOn()) return;
  try {
    audio ??= new AudioContext();
    void audio.resume().catch(() => undefined);
  } catch {
    audio = null;
  }
}

/** [frequency in Hz, start in seconds, length in seconds] */
type Note = [number, number, number];
const SOUNDS = {
  card: [[210, 0, 0.05]],
  win: [[523, 0, 0.14], [659, 0.1, 0.14], [784, 0.2, 0.3]],
  blackjack: [[523, 0, 0.14], [659, 0.09, 0.14], [784, 0.18, 0.14], [1047, 0.27, 0.2], [1319, 0.4, 0.5]],
  push: [[392, 0, 0.14], [392, 0.16, 0.14]],
  loss: [[247, 0, 0.18], [185, 0.16, 0.3]],
} satisfies Record<string, Note[]>;

export function playSound(name: keyof typeof SOUNDS): void {
  if (!audio || audio.state !== "running" || !soundOn()) return;
  for (const [frequency, start, length] of SOUNDS[name]) {
    const at = audio.currentTime + start;
    const tone = audio.createOscillator();
    const volume = audio.createGain();
    tone.type = "triangle";
    tone.frequency.value = frequency;
    volume.gain.setValueAtTime(0.09, at);
    volume.gain.exponentialRampToValueAtTime(0.0001, at + length);
    tone.connect(volume).connect(audio.destination);
    tone.start(at);
    tone.stop(at + length);
  }
}
