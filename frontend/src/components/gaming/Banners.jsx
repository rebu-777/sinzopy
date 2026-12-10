import { useEffect, useState } from "react";
import { ArrowRight } from "lucide-react";

const SLIDES = [
  { img: "/lobby/b1.jpg", eyebrow: "Featured slots", title: ["Spin the", "big reels"], text: "Hundreds of slots from the studios you know, all in one lobby." },
  { img: "/lobby/b2.jpg", eyebrow: "Live casino", title: ["Take a seat", "at the table"], text: "Roulette, baccarat and card tables streamed live from real studios." },
  { img: "/lobby/b3.jpg", eyebrow: "Fishing & crash", title: ["Fast rounds.", "Wild action."], text: "Arcade fishing, crash and quick-fire games for short sessions." },
];

export function Banners({ cta, onCta, ghost }) {
  const [i, setI] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setI((n) => (n + 1) % SLIDES.length), 6000);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="lb-hero lp-cut gm-banner" data-testid="gaming-banners">
      {SLIDES.map((s, n) => <img key={s.img} src={s.img} alt="" className={`gm-slide ${n === i ? "on" : ""}`} />)}
      <div className="lb-hero-fade" />
      <div key={i} className="relative z-10 max-w-xl p-8 sm:p-12 lg:p-16">
        <div className="lp-eyebrow lp-rise">{SLIDES[i].eyebrow}</div>
        <h1 className="lp-display lp-rise mt-5 text-4xl leading-[1] sm:text-5xl lg:text-6xl" style={{ animationDelay: "0.08s" }} data-testid="banner-headline">
          {SLIDES[i].title[0]}<br /><span className="text-[var(--lime)]">{SLIDES[i].title[1]}</span>
        </h1>
        <p className="lp-rise mt-5 max-w-md text-sm leading-relaxed text-[#d3d8e6] sm:text-base" style={{ animationDelay: "0.16s" }}>{SLIDES[i].text}</p>
        <div className="lp-rise mt-8 flex flex-wrap gap-4" style={{ animationDelay: "0.24s" }}>
          <button className="lp-btn" onClick={onCta} data-testid="banner-cta">{cta} <ArrowRight className="h-4 w-4" /></button>
          {ghost}
        </div>
      </div>
      <div className="absolute bottom-6 right-6 z-10 flex gap-2">
        {SLIDES.map((s, n) => <button key={s.img} onClick={() => setI(n)} className={`gm-dot ${n === i ? "on" : ""}`} aria-label={`Banner ${n + 1}`} data-testid={`banner-dot-${n}`} />)}
      </div>
    </div>
  );
}
