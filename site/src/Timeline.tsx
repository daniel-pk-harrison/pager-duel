import type { Marker } from "./timeline";

/** The scrubber under the split screen: one tick per marker, a range input over the
 * marker indices, and the marker the shop is currently shown at. With `value` null the
 * range rests on the last marker — the final state — and the page shows everything. */
export function Timeline({
  markers,
  value,
  onChange,
}: {
  markers: Marker[];
  value: number | null;
  onChange: (index: number) => void;
}) {
  if (markers.length === 0) return null;
  const current = value ?? markers.length - 1;
  const marker = markers[current];

  return (
    <div className="timeline">
      <div className="timeline-ticks" aria-hidden="true">
        {markers.map((m, index) => (
          <span
            key={`${m.ts}-${index}`}
            className={`tick ${m.kind}${index === current ? " current" : ""}`}
            title={`${m.ts} ${m.label}`}
          />
        ))}
      </div>
      <input
        type="range"
        min={0}
        max={markers.length - 1}
        step={1}
        value={current}
        aria-label="Match timeline"
        aria-valuetext={`${marker.ts} ${marker.label}`}
        onChange={(event) => onChange(Number(event.target.value))}
      />
      <p className="timeline-current">{`${marker.ts} · ${marker.label}`}</p>
    </div>
  );
}
