import { useEffect, useRef, useState } from "react";
import { buildAudioMixState } from "./audio-mix.ts";
import { languages } from "./languages.ts";
import { type TranslationState, useTranslation } from "./useTranslation.ts";

function AudioMixer({ value, onChange }: { value: number; onChange: (value: number) => void }) {
  const mix = buildAudioMixState(value);
  return (
    <div className="dock-section mix-control">
      <div className="mix-heading">
        <label className="range-label" htmlFor="audioMix">
          Audio mix
        </label>
        <span id="mixValue">{mix.valueLabel}</span>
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
        <span>{mix.originalLabel}</span>
        <span>{mix.translatedLabel}</span>
      </div>
    </div>
  );
}

function Diagnostics({ state }: { state: TranslationState }) {
  return (
    <dl className="diagnostics">
      <div>
        <dt>Capture</dt>
        <dd>{state.capture}</dd>
      </div>
      <div>
        <dt>WebRTC state</dt>
        <dd>{state.connection}</dd>
      </div>
      <div>
        <dt>Data channel</dt>
        <dd>{state.channel}</dd>
      </div>
      <div>
        <dt>Peak level</dt>
        <dd id="peakInputLevel">{state.peak.toFixed(3)}</dd>
      </div>
      <div>
        <dt>Remote audio</dt>
        <dd>
          <span id="outputAudioDeltas">{state.remoteTracks}</span> tracks
        </dd>
      </div>
      <div>
        <dt>Transcript</dt>
        <dd>{state.deltas} deltas</dd>
      </div>
      <div>
        <dt>Last event</dt>
        <dd>{state.lastEvent}</dd>
      </div>
    </dl>
  );
}

function LiveText({ text, transcript = false }: { text: string; transcript?: boolean }) {
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const node = panel.current;
    if (node && text) node.scrollTop = node.scrollHeight;
  }, [text]);
  return (
    <article>
      <h2>{transcript ? "Translated transcript" : "Event log"}</h2>
      <div
        ref={panel}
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
