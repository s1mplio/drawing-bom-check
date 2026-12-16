import { useEffect, useMemo, useRef, useState } from "react";

// The hosted demo runs on Vercel, which accepts up to 4.5 MB per request.
const MAX_UPLOAD = 4 * 1024 * 1024;

const KIND_HELP = {
  stale_revision: "The drawing is an older revision than the BOM expects.",
  missing_in_bom: "A part shown on the drawing is not in the BOM.",
  missing_on_drawing: "A part in the BOM is not shown on the drawing.",
  qty_mismatch: "The drawing and the BOM give different quantities.",
  description_conflict: "One part number is described differently on different drawings.",
  no_bom: "No BOM lines were found for this drawing.",
  total_mismatch: "The quantity per top assembly doesn't equal the quantity per parent times how many of that parent the top assembly uses.",
};

async function readError(res) {
  try {
    const body = await res.json();
    return typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
  } catch {
    return `The server answered ${res.status}`;
  }
}

function DropZone({ label, hint, accept, multiple, files, onFiles }) {
  const input = useRef(null);
  const [over, setOver] = useState(false);
  const pick = (list) => {
    const arr = Array.from(list || []);
    if (arr.length) onFiles(multiple ? arr : [arr[0]]);
  };
  return (
    <div
      className={`drop ${over ? "over" : ""} ${files.length ? "filled" : ""}`}
      onClick={() => input.current.click()}
      onDragOver={(e) => { e.preventDefault(); setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files); }}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current.click()}
    >
      <input ref={input} type="file" accept={accept} multiple={multiple} hidden
        onChange={(e) => pick(e.target.files)} />
      <strong>{label}</strong>
      {files.length ? (
        <span className="picked">
          {files.length === 1 ? files[0].name : `${files.length} files selected`}
        </span>
      ) : (
        <span className="hint">{hint}</span>
      )}
    </div>
  );
}

const METHOD_LABEL = { name: "matched by name", content: "matched by contents", ai: "suggested by AI", you: "set by you" };

function ColumnMapper({ info, mapping, methods, onChange }) {
  const used = Object.values(mapping).filter(Boolean);
  return (
    <div className="mapper">
      <h3>Check the BOM columns</h3>
      <p className="fine">
        I matched {info.rows} rows' columns to the fields the check needs. Change any that look wrong.
      </p>
      <div className="maprows">
        {info.fields.map((f) => {
          const col = mapping[f.key] || "";
          const missing = f.required && !col;
          return (
            <label key={f.key} className={`maprow ${missing ? "missing" : ""}`}>
              <span className="field">
                {f.label}
                {!f.required && <em> optional</em>}
              </span>
              <select value={col} onChange={(e) => onChange(f.key, e.target.value || null)}>
                <option value="">{f.required ? "Choose a column" : "Not in this file"}</option>
                {info.columns.map((c) => (
                  <option key={c} value={c} disabled={used.includes(c) && c !== col}>{c}</option>
                ))}
              </select>
              <span className="how">
                {missing ? "needed" : col ? METHOD_LABEL[methods[f.key]] || "" : f.key === "drawing_rev" ? "revision check skipped" : ""}
              </span>
            </label>
          );
        })}
      </div>
      <div className="tablewrap preview">
        <table>
          <thead><tr>{info.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>
            {info.preview.map((r, i) => (
              <tr key={i}>{r.map((v, j) => <td key={j}>{v}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Stat({ value, label, tone }) {
  return (
    <div className={`stat ${tone || ""}`}>
      <span className="num">{value}</span>
      <span className="lbl">{label}</span>
    </div>
  );
}

function FlagCard({ flag, decision, onDecide }) {
  return (
    <article className={`card ${decision || ""}`}>
      <header>
        <span className={`tag k-${flag.kind}`}>{flag.label}</span>
        <strong>{flag.drawing_no}</strong>
        <span className="muted">{flag.title}</span>
      </header>
      <p className="msg">{flag.message}</p>
      <p className="help">{KIND_HELP[flag.kind]}</p>
      <div className="cols">
        <div>
          <h4>On the drawing</h4>
          {flag.crop ? (
            <img alt={`Row from ${flag.drawing_no}`} src={`data:image/png;base64,${flag.crop}`} />
          ) : (
            <div className="none">No matching row on the drawing</div>
          )}
          <code>{flag.drawing_value || "-"}</code>
        </div>
        <div>
          <h4>In the BOM</h4>
          <code className="bom">{flag.bom_value || "-"}</code>
        </div>
      </div>
      <footer>
        <button className={decision === "accept" ? "on accept" : ""} onClick={() => onDecide("accept")}>
          Real mistake
        </button>
        <button className={decision === "reject" ? "on reject" : ""} onClick={() => onDecide("reject")}>
          False alarm
        </button>
        {decision && <button className="link" onClick={() => onDecide(null)}>Undo</button>}
      </footer>
    </article>
  );
}

export default function App() {
  const [drawings, setDrawings] = useState([]);
  const [bom, setBom] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const [isSample, setIsSample] = useState(false);
  const [filter, setFilter] = useState("all");
  const [decisions, setDecisions] = useState({});
  const [bomInfo, setBomInfo] = useState(null);
  const [mapping, setMapping] = useState({});
  const [methods, setMethods] = useState({});
  const [reading, setReading] = useState(false);

  // When a BOM is picked, read its headers and suggest which column is which.
  useEffect(() => {
    setBomInfo(null); setMapping({}); setMethods({});
    if (!bom.length) return;
    let cancelled = false;
    (async () => {
      setReading(true); setError("");
      try {
        const form = new FormData();
        form.append("bom", bom[0]);
        const res = await fetch("/api/bom/columns", { method: "POST", body: form });
        if (!res.ok) throw new Error(await readError(res));
        const info = await res.json();
        if (!cancelled) { setBomInfo(info); setMapping(info.mapping); setMethods(info.method); }
      } catch (e) {
        if (!cancelled) setError(e.message || "Couldn't read the BOM");
      } finally {
        if (!cancelled) setReading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [bom]);

  const mappingReady = bomInfo && bomInfo.fields.every((f) => !f.required || mapping[f.key]);

  const run = async (sample) => {
    setBusy(true); setError(""); setResult(null); setDecisions({}); setFilter("all");
    try {
      let res;
      if (sample) {
        res = await fetch("/api/check/sample", { method: "POST" });
      } else {
        const total = [...drawings, ...bom].reduce((n, f) => n + f.size, 0);
        if (total > MAX_UPLOAD) {
          throw new Error(
            `These files add up to ${(total / 1048576).toFixed(1)} MB. The online demo takes up to 4 MB at a time, so upload fewer drawings per check.`
          );
        }
        const form = new FormData();
        drawings.forEach((f) => form.append("drawings", f));
        form.append("bom", bom[0]);
        form.append("mapping", JSON.stringify(mapping));
        res = await fetch("/api/check", { method: "POST", body: form });
      }
      if (!res.ok) throw new Error(await readError(res));
      setResult(await res.json());
      setIsSample(sample);
    } catch (e) {
      setError(e.message || "Something went wrong");
    } finally {
      setBusy(false);
    }
  };

  const kinds = useMemo(() => {
    const counts = {};
    (result?.flags || []).forEach((f) => { counts[f.kind] = counts[f.kind] || { label: f.label, n: 0 }; counts[f.kind].n++; });
    return counts;
  }, [result]);

  const shown = (result?.flags || []).filter((f) => filter === "all" || f.kind === filter);
  const reviewed = Object.values(decisions).filter(Boolean).length;

  const exportDecisions = () => {
    const rows = result.flags.map((f) => ({
      drawing: f.drawing_no, kind: f.kind, part: f.part_key, message: f.message,
      decision: decisions[f.id] || "not reviewed",
    }));
    const blob = new Blob([JSON.stringify(rows, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "review-decisions.json";
    a.click();
    URL.revokeObjectURL(a.href);
  };

  return (
    <div className="page">
      <header className="top">
        <h1>Drawing and BOM check</h1>
        <p>
          Upload engineering drawings and the bill of materials. The checker reads each drawing's
          title block and parts table, compares them with the BOM, and shows every mismatch next to
          the exact row on the drawing.
        </p>
      </header>

      <section className="panel">
        <div className="drops">
          <DropZone label="1. Drawings" hint="Drop PDF files here, or click to choose"
            accept=".pdf,application/pdf" multiple files={drawings} onFiles={(f) => { setDrawings(f); setResult(null); }} />
          <DropZone label="2. BOM" hint="One CSV or Excel file"
            accept=".csv,.xlsx,.xls" files={bom} onFiles={(f) => { setBom(f); setResult(null); }} />
        </div>
        {reading && <p className="fine">Reading the BOM columns...</p>}
        {bomInfo && (
          <ColumnMapper info={bomInfo} mapping={mapping} methods={methods}
            onChange={(key, col) => {
              setMapping((m) => ({ ...m, [key]: col }));
              setMethods((m) => ({ ...m, [key]: "you" }));
            }} />
        )}
        <div className="actions">
          <button className="primary" disabled={busy || !drawings.length || !mappingReady} onClick={() => run(false)}>
            {busy ? "Checking..." : "Run check"}
          </button>
          <button disabled={busy} onClick={() => run(true)}>Try with sample files</button>
          <a href="/api/sample.zip">Download sample files</a>
        </div>
        <p className="fine">
          The BOM can use any column names: you'll see which column was matched to which field and can change it. Drawings need a text
          layer (scans need the Azure reader described in the README). Files are checked and then
          deleted; nothing is stored. Up to 4 MB per check.
        </p>
        {error && <p className="error">{error}</p>}
      </section>

      {busy && <div className="loading"><span className="spin" /> Reading drawings and comparing with the BOM</div>}

      {result && (
        <>
          <section className="stats">
            <Stat value={result.summary.drawings} label="drawings read" />
            <Stat value={result.summary.part_lines} label="part lines" />
            <Stat value={result.summary.flags} label="mismatches" tone={result.summary.flags ? "warn" : "good"} />
            <Stat value={result.summary.clean} label="clean drawings" tone="good" />
          </section>

          {isSample && result.score && (
            <p className="score">
              The sample set has {result.score.planted} planted mistakes. The checker caught{" "}
              {result.score.caught} of them with {result.score.false_alarms.length} false alarms.
            </p>
          )}

          {(result.errors.length > 0 || result.bom_without_drawing.length > 0) && (
            <section className="notes">
              {result.errors.map((e) => <p key={e}>{e}</p>)}
              {result.bom_without_drawing.length > 0 && (
                <p>BOM has lines for drawings you didn't upload: {result.bom_without_drawing.join(", ")}</p>
              )}
            </section>
          )}

          {result.flags.length > 0 && (
            <section>
              <div className="bar">
                <div className="chips">
                  <button className={filter === "all" ? "chip on" : "chip"} onClick={() => setFilter("all")}>
                    All {result.flags.length}
                  </button>
                  {Object.entries(kinds).map(([k, v]) => (
                    <button key={k} className={filter === k ? "chip on" : "chip"} onClick={() => setFilter(k)}>
                      {v.label} {v.n}
                    </button>
                  ))}
                </div>
                <div className="progress">
                  Reviewed {reviewed} of {result.flags.length}
                  <button onClick={exportDecisions}>Export decisions</button>
                </div>
              </div>
              {shown.map((f) => (
                <FlagCard key={f.id} flag={f} decision={decisions[f.id]}
                  onDecide={(d) => setDecisions((prev) => ({ ...prev, [f.id]: d }))} />
              ))}
            </section>
          )}

          {result.flags.length === 0 && <p className="allgood">No mismatches found.</p>}

          <section>
            <h2>All drawings</h2>
            <div className="tablewrap">
              <table>
                <thead>
                  <tr><th>Drawing</th><th>Sheet</th><th>Title</th><th>Rev</th><th>BOM rev</th><th>Parts</th><th>Status</th></tr>
                </thead>
                <tbody>
                  {result.drawings.map((d) => (
                    <tr key={d.drawing_no}>
                      <td>{d.drawing_no}</td><td>{d.sheet || 1}</td><td>{d.title}</td><td>{d.revision}</td>
                      <td>{d.bom_revision || "-"}</td><td>{d.parts}</td>
                      <td><span className={`dot ${d.status}`} />{d.status === "ok" ? "Matches" : "Check"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}

      <footer className="foot">
        Built with React and FastAPI. Rules are plain code, so the same files always give the same result.{" "}
        <a href="https://github.com/s1mplio/drawing-bom-check">Source on GitHub</a>
      </footer>
    </div>
  );
}
