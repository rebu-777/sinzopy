import { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, Check, Crosshair } from "lucide-react";
import "../pages/landing.css";

const newTarget = () => 22 + Math.floor(Math.random() * 62);

export const HumanCheck = ({ onPass }) => {
  const [target, setTarget] = useState(newTarget);
  const [value, setValue] = useState(4);
  const [moves, setMoves] = useState(0);
  const [state, setState] = useState("idle");
  const locked = Math.abs(value - target) <= 3;

  const confirm = () => {
    if (locked && moves >= 3) {
      setState("ok");
      sessionStorage.setItem("human_ok", "1");
      setTimeout(onPass, 700);
      return;
    }
    setState("miss");
    setTimeout(() => { setTarget(newTarget()); setValue(4); setMoves(0); setState("idle"); }, 600);
  };

  return (
    <div className="lp lp-noise grid place-items-center px-5 py-10" data-testid="human-check-page">
      <div className="lp-grid" />
      <div className="lp-glow h-[360px] w-[360px] bg-[#c8ff2e]/20 -top-32 left-1/4" />
      <div className={`lp-card lp-cut relative z-10 w-full max-w-md p-8 lp-rise ${state === "miss" ? "hc-shake" : ""}`}>
        <Link to="/" className="lp-nav-link inline-flex items-center gap-2" data-testid="human-check-back"><ArrowLeft className="h-3.5 w-3.5" />Back</Link>
        <div className="lp-eyebrow mt-8">Security checkpoint</div>
        <h1 className="lp-display mt-3 text-3xl">Prove you're not a bot</h1>
        <p className="mt-3 text-sm leading-relaxed text-[var(--mute)]">Drag the crosshair into the green zone to lock on, then confirm.</p>
        <div className="hc-track mt-8" data-testid="human-check-track" data-target={target}>
          <div className="hc-zone" style={{ left: `${target}%` }} />
          <div className={`hc-thumb ${locked ? "on" : ""}`} style={{ left: `${value}%` }}>{state === "ok" ? <Check className="h-5 w-5" /> : <Crosshair className="h-5 w-5" />}</div>
          <input type="range" min="0" max="100" value={value} disabled={state === "ok"} className="hc-range" aria-label="Lock on target"
            onChange={(e) => { setValue(Number(e.target.value)); setMoves((m) => m + 1); }} data-testid="human-check-slider" />
        </div>
        <div className="mt-3 h-5 text-xs uppercase tracking-[0.2em]" data-testid="human-check-status">
          {state === "ok" ? <span className="text-[var(--lime)]">Target locked. Access granted.</span> : state === "miss" ? <span className="text-[var(--hot)]">Missed. Try again.</span> : locked ? <span className="text-[var(--lime)]">On target</span> : <span className="text-[var(--mute)]">Searching…</span>}
        </div>
        <button type="button" className="lp-btn mt-6 w-full justify-center" onClick={confirm} disabled={state !== "idle"} data-testid="human-check-confirm">Confirm lock</button>
      </div>
    </div>
  );
};
