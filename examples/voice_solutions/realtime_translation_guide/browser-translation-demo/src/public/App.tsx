import { useLayoutEffect, useRef, useState } from "react";
import { languages } from "./languages.ts";
import { type TranslationState, useTranslation } from "./useTranslation.ts";

function AudioMixer({ value, onChange }: { value: number; onChange: (value: number) => void }) {
  return (
    <div className="dock-section mix-control">
      <div className="mix-heading">
        <label htmlFor="audioMix">Audio mix</label>
        <span id="mixValue">{`${value}% translated`}</span>
      </div>
      <input
        id="audioMix"
        type="range"
        min="0"
        max="100"
        value={value}
        onChange={(event) => onChange(event.currentTarget.valueAsNumber)}
      />
      <div className="mix-scale" aria-hidden="true">
        <span>{`Original ${100 - value}%`}</span>
        <span>{`Translated ${value}%`}</span>
      </div>
    </div>
  );
}

function Diagnostics({ state }: { state: TranslationState }) {
  const rows = {
    Capture: state.capture,
    "WebRTC state": state.connection,
    "Data channel": state.channel,
    "Peak level": <span id="peakInputLevel">{state.peak.toFixed(3)}</span>,
    "Remote audio": (
      <>
        <span id="outputAudioDeltas">{state.remoteTracks}</span> tracks
      </>
    ),
    Transcript: <>{state.deltas} deltas</>,
    "Last event": state.lastEvent,
  };
  return (
    <dl className="diagnostics">
      {Object.entries(rows).map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function LiveText({ text, transcript = false }: { text: string; transcript?: boolean }) {
  const panel = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  useLayoutEffect(() => {
    const node = panel.current;
    if (!text) follow.current = true;
    if (node && follow.current) node.scrollTop = node.scrollHeight;
  }, [text]);
  return (
    <article>
      <h2>{transcript ? "Translated transcript" : "Event log"}</h2>
      <div
        ref={panel}
        onScroll={({ currentTarget: node }) => {
          follow.current = node.scrollHeight - node.clientHeight - node.scrollTop <= 1;
        }}
        id={transcript ? "translatedTranscript" : "eventLog"}
        className={transcript ? "transcript" : "log"}
        aria-live="polite"
      >
        {text}
      </div>
    </article>
  );
}

export function App() {
  const [language, setLanguage] = useState("es");
  const { state, start, stop, mix, changeMix } = useTranslation();
  const indicator = state.error ? "error" : state.connection === "connected" ? "live" : "";
  return (
    <main className="shell">
      <section className="hero">
        <div>
          <p className="eyebrow">Browser demo</p>
          <h1>In-browser Realtime Translation</h1>
          <p className="summary">
            Capture audio from a browser tab, send it to Realtime Translation over WebRTC, and play translated
            speech back locally.
          </p>
        </div>
        <div className="status-card" aria-live="polite">
          <p className="panel-label">Session status</p>
          <div className="status-panel">
            <span className={`status-dot ${indicator}`} />
            <span id="statusText">{state.status}</span>
          </div>
        </div>
      </section>

      <section className="control-dock" aria-label="Translation controls">
        <div className="dock-section field">
          <label htmlFor="targetLanguage">Target language</label>
          <select
            id="targetLanguage"
            disabled={state.running}
            value={language}
            onChange={(event) => setLanguage(event.currentTarget.value)}
          >
            {Object.entries(languages).map(([code, name]) => (
              <option key={code} value={code}>
                {name}
              </option>
            ))}
          </select>
        </div>
        <AudioMixer value={mix} onChange={changeMix} />
        <div className="dock-section button-row">
          <button id="startButton" type="button" disabled={state.running} onClick={() => start(language)}>
            Choose tab to start translating
          </button>
          <button
            id="stopButton"
            type="button"
            className="secondary"
            disabled={!state.running}
            onClick={() => stop()}
          >
            Stop
          </button>
        </div>
      </section>

      <section className="meters" aria-label="Audio status">
        <div className="meter-card">
          <label htmlFor="inputMeter">Captured tab audio</label>
          <meter id="inputMeter" min="0" max="1" value={Math.min(1, state.level * 12)} />
        </div>
        <div className="meter-card">
          <label htmlFor="queueProgress">WebRTC connection</label>
          <progress id="queueProgress" max="1" value={state.iceConnected ? 1 : 0} />
        </div>
      </section>

      <section className="workspace">
        <article className="guide-card">
          <h2>How to test</h2>
          <ol>
            <li>
              Open the{" "}
              <a href="/source.html" target="_blank" rel="noopener">
                English sample
              </a>{" "}
              and play the recording.
            </li>
            <li>Return here and choose that tab from the browser picker.</li>
            <li>Enable tab audio in the picker, then listen for translation.</li>
          </ol>
          <Diagnostics state={state} />
        </article>
        <LiveText text={state.transcript} transcript />
        <LiveText text={state.log} />
      </section>
    </main>
  );
}
