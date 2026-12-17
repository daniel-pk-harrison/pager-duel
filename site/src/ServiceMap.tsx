import { latestChecks, serviceStates } from "./selectors";
import type { RecordingEvent } from "./types";

/** The center column's shop view: one tile per service, colored by the most recent
 * checks state at the scrubbed point in time — passed green, failed red, observed amber,
 * unknown grey — with the tile's title carrying the observed message when there is one.
 * The Kubernetes inventory rides below as a collapsible detail: the recordings hold no
 * topology beyond its name list. */
export function ServiceMap({
  events,
  inventory,
  uptoTs,
}: {
  events: RecordingEvent[];
  inventory: string[];
  uptoTs?: string;
}) {
  const checks = latestChecks(events, uptoTs);
  const tiles = serviceStates(events, inventory, uptoTs);

  return (
    <div className="service-map">
      {checks === null ? (
        <p className="empty">No customer checks yet.</p>
      ) : (
        <div className="tile-grid">
          {tiles.map((tile) => (
            <span
              key={tile.name}
              className={`tile ${tile.state}`}
              title={`${tile.name} — ${checks.observed[tile.name] ?? tile.state}`}
            >
              {tile.name}
            </span>
          ))}
        </div>
      )}
      {inventory.length > 0 && (
        <details className="inventory">
          <summary>{`Inventory (${inventory.length})`}</summary>
          <ul>
            {inventory.map((name) => (
              <li key={name}>{name}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
