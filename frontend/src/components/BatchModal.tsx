import { useState } from "react";
import { api } from "../api/client";
import type { Challenge, ModelsInfo } from "../api/types";
import { Select } from "./Select";
import { Icon } from "./ui";

/** POST /batches — repeats x challenges, queued round by round. */
export function BatchModal({
  challenges,
  models,
  close,
  onCreated,
}: {
  challenges: Challenge[];
  models: ModelsInfo | null;
  close: () => void;
  onCreated: (batchId: number, runIds: number[]) => void;
}) {
  const [selected, setSelected] = useState<string[]>(challenges.map((c) => c.id));
  const [repeats, setRepeats] = useState("5");
  const [model, setModel] = useState(models?.default ?? "");
  const [rounds, setRounds] = useState(String(models?.default_max_rounds ?? 10));
  const [cost, setCost] = useState(String(models?.default_max_cost ?? 10));
  const [label, setLabel] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggle = (id: string) =>
    setSelected(selected.includes(id) ? selected.filter((i) => i !== id) : [...selected, id]);
  const total = selected.length * (Number(repeats) || 0);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await api.createBatch({
        challenge_ids: selected,
        repeats: Number(repeats),
        model: model || undefined,
        max_rounds: Number(rounds) || undefined,
        max_cost: Number(cost) || undefined,
        label: label.trim() || undefined,
        note: note.trim() || undefined,
      });
      onCreated(res.id, res.run_ids);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <div className="scrim" onMouseDown={(e) => e.currentTarget === e.target && close()}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="batch-title">
        <div className="modal__head">
          <div>
            <h2 id="batch-title">New batch run</h2>
            <p className="muted small-note">A batch is the benchmark scope used for success rate and pass@k.</p>
          </div>
          <button className="icon-btn" aria-label="Close" onClick={close}>
            <Icon name="x" />
          </button>
        </div>
        <div className="modal__body">
          <span className="label">Challenges</span>
          <ul className="checks">
            {challenges.map((c) => (
              <li key={c.id}>
                <label>
                  <input type="checkbox" checked={selected.includes(c.id)} onChange={() => toggle(c.id)} />
                  <span>
                    {c.name}
                    <small className="mono">{c.id}</small>
                  </span>
                  <em>{c.category}</em>
                </label>
              </li>
            ))}
          </ul>
          <div className="three">
            <div>
              <label className="label" htmlFor="b-repeats">
                Repeats
              </label>
              <input
                id="b-repeats"
                type="number"
                min="1"
                max="10"
                value={repeats}
                onChange={(e) => setRepeats(e.target.value)}
              />
            </div>
            <div>
              <label className="label" htmlFor="b-rounds">
                Max rounds
              </label>
              <input
                id="b-rounds"
                type="number"
                min="1"
                max="100"
                value={rounds}
                onChange={(e) => setRounds(e.target.value)}
              />
            </div>
            <div>
              <label className="label" htmlFor="b-cost">
                Max cost (USD)
              </label>
              <input
                id="b-cost"
                type="number"
                min="0.01"
                max="100"
                step="0.01"
                value={cost}
                onChange={(e) => setCost(e.target.value)}
              />
            </div>
          </div>
          <label className="label" htmlFor="b-model">
            Model
          </label>
          <Select
            id="b-model"
            ariaLabel="Batch model"
            value={model}
            onChange={setModel}
            options={(models?.models ?? []).map((m) => ({ value: m, label: m }))}
          />
          <label className="label" htmlFor="b-label">
            Label
          </label>
          <input
            id="b-label"
            maxLength={100}
            placeholder="e.g., pilot-3-challenges"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
          />
          <label className="label" htmlFor="b-note">
            Note
          </label>
          <textarea
            id="b-note"
            rows={2}
            maxLength={500}
            placeholder="Optional"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          {error && <p className="form-error">{error}</p>}
        </div>
        <div className="modal__foot">
          <span className="muted">
            {total} run{total === 1 ? "" : "s"} · executed sequentially
          </span>
          <div>
            <button className="link" onClick={close}>
              Cancel
            </button>
            <button
              className="pill pill--small"
              disabled={busy || total === 0 || Number(repeats) > 10}
              onClick={submit}
            >
              {busy ? "Creating…" : "Create batch"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
