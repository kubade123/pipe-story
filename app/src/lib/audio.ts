// Voice notes in the webview (M4): record Opus/WebM with MediaRecorder (the
// microphone is open only while recording), and convert any recording to the
// 16 kHz mono WAV that whisper.cpp reads. Nothing leaves the PC.

export const MAX_SECONDS = 600;

export interface Recording {
  blob: Blob;
  seconds: number;
  mime: string;
}

export interface Recorder {
  stop(): Promise<Recording>;
  cancel(): void;
  readonly started: number;
}

export function pickMime(): string {
  const want = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/webm"];
  const ok = typeof MediaRecorder !== "undefined" && typeof MediaRecorder.isTypeSupported === "function";
  return (ok && want.find((m) => MediaRecorder.isTypeSupported(m))) || "audio/webm";
}

export function extFor(mime: string): "webm" | "ogg" {
  return mime.startsWith("audio/ogg") ? "ogg" : "webm";
}

/** Opens the microphone and starts recording; stops by itself at maxSeconds. */
export async function startRecording(maxSeconds = MAX_SECONDS, onAutoStop?: () => void): Promise<Recorder> {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
  const mime = pickMime();
  const rec = new MediaRecorder(stream, { mimeType: mime, audioBitsPerSecond: 24000 });
  const chunks: Blob[] = [];
  rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
  const started = Date.now();
  const release = () => stream.getTracks().forEach((t) => t.stop());
  const done = new Promise<Recording>((resolve) => {
    rec.onstop = () => {
      release();
      resolve({ blob: new Blob(chunks, { type: mime }), seconds: Math.min(maxSeconds, Math.round((Date.now() - started) / 1000)), mime });
    };
  });
  rec.start(1000);
  const timer = setTimeout(() => {
    if (rec.state !== "inactive") {
      rec.stop();
      onAutoStop?.();
    }
  }, maxSeconds * 1000);
  return {
    started,
    async stop() {
      clearTimeout(timer);
      if (rec.state !== "inactive") rec.stop();
      return done;
    },
    cancel() {
      clearTimeout(timer);
      rec.onstop = null;
      if (rec.state !== "inactive") rec.stop();
      release();
    },
  };
}

/** 16-bit PCM mono WAV. */
export function wavBytes(samples: Float32Array, rate: number): Uint8Array {
  const out = new DataView(new ArrayBuffer(44 + samples.length * 2));
  const str = (o: number, s: string) => [...s].forEach((c, i) => out.setUint8(o + i, c.charCodeAt(0)));
  str(0, "RIFF");
  out.setUint32(4, 36 + samples.length * 2, true);
  str(8, "WAVEfmt ");
  out.setUint32(16, 16, true);
  out.setUint16(20, 1, true);
  out.setUint16(22, 1, true);
  out.setUint32(24, rate, true);
  out.setUint32(28, rate * 2, true);
  out.setUint16(32, 2, true);
  out.setUint16(34, 16, true);
  str(36, "data");
  out.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const v = Math.max(-1, Math.min(1, samples[i]));
    out.setInt16(44 + i * 2, v < 0 ? v * 0x8000 : v * 0x7fff, true);
  }
  return new Uint8Array(out.buffer);
}

/** Any audio the webview can decode (WebM/Ogg Opus, AAC m4a, WAV) -> 16 kHz mono WAV. */
export async function toWav16k(data: ArrayBuffer): Promise<Uint8Array> {
  const ctx = new AudioContext();
  try {
    const buf = await ctx.decodeAudioData(data.slice(0));
    const rate = 16000;
    const off = new OfflineAudioContext(1, Math.max(1, Math.ceil(buf.duration * rate)), rate);
    const src = off.createBufferSource();
    src.buffer = buf;
    src.connect(off.destination);
    src.start();
    const out = await off.startRendering();
    return wavBytes(out.getChannelData(0), rate);
  } finally {
    ctx.close().catch(() => {});
  }
}

export function toBase64(bytes: Uint8Array): string {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

export function fromBase64(b64: string): Uint8Array {
  const s = atob(b64);
  const out = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
  return out;
}

/** note-YYYYMMDDTHHMMSSZ-<8 hex>, the name the pipeline expects (docs/NOTES_FORMAT.md). */
export function newStem(now = new Date()): string {
  const t = now.toISOString().replace(/[-:]/g, "").replace(/\.\d+Z$/, "Z");
  const hex = Array.from(crypto.getRandomValues(new Uint8Array(4)), (b) => b.toString(16).padStart(2, "0")).join("");
  return `note-${t}-${hex}`;
}

export function mmss(sec: number): string {
  return `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, "0")}`;
}
