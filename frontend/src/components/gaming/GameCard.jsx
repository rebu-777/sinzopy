import { Play } from "lucide-react";
import { typeLabel } from "./lobbyData";

export function GameCard({ game, studio, onPlay, index = 0, rank, big }) {
  return (
    <div className={`lb-card ${big ? "gm-big" : ""}`} style={{ animationDelay: `${Math.min(index, 12) * 35}ms` }} data-testid={`game-card-${game.game_uid}`}>
      <button type="button" onClick={() => onPlay(game)} className={`lb-thumb gm-thumb group w-full text-left ${game.real ? "gm-real" : ""}`} aria-label={`Play ${game.game_name}`}>
        <img src={game.img} alt={game.real ? game.game_name : ""} loading="lazy" data-testid={`game-image-${game.game_uid}`} />
        <span className="gm-shade" />
        {rank ? <span className="gm-rank lp-display" data-testid={`game-rank-${game.game_uid}`}>{String(rank).padStart(2, "0")}</span> : <span className="gm-studio-tag">{studio?.name || game.provider}</span>}
        {!game.real && <span className="gm-title lp-display">{game.game_name}</span>}
        <span className="gm-play" data-testid={`game-play-${game.game_uid}`}><Play className="h-5 w-5 translate-x-[1px]" fill="currentColor" /></span>
      </button>
      <div className="px-1 pt-2.5">
        <div className="truncate text-sm font-semibold" data-testid={`game-name-${game.game_uid}`}>{game.game_name}</div>
        <div className="mt-0.5 text-[11px] uppercase tracking-widest text-[var(--mute)]">{typeLabel(game.game_type)}</div>
      </div>
    </div>
  );
}
