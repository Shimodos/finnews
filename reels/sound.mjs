// Звук ролика: сочиняет фоновую музыку под длину речи и сводит её с голосом → audio/<термин>-<голос>-mix.wav
// Музыка целиком считается здесь, чужих записей в ней нет. Запуск: node sound.mjs <термин>
import { execFileSync } from "node:child_process";
import { writeFile } from "node:fs/promises";
import { LEAD, timing } from "./timing.mjs";

const RATE = 48000;
const id = process.argv[2];
const { final, total, voiced, file, outro } = await timing(id);
const raw = `audio/${id}-music.wav`;

// Восемь тактов до финального экрана, на нём — разрешение в до мажор.
const BARS = [
  ["A2", "A3 C4 E4"], ["F2", "A3 C4 F4"], ["C3", "G3 C4 E4"], ["G2", "G3 B3 D4"],
  ["A2", "A3 C4 E4"], ["F2", "A3 C4 F4"], ["D3", "A3 D4 F4"], ["G2", "G3 B3 D4"],
];
const bar = final / BARS.length;
const n = Math.ceil(total * RATE);
const dry = [new Float32Array(n), new Float32Array(n)];
const wet = new Float32Array(n);

const NOTES = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
const hz = (note, octave = 0) => 440 * 2 ** ((NOTES[note[0]] + 12 * (+note[1] + 1 + octave) - 69) / 12);

function add(at, length, pan, send, wave) {
  const from = Math.round(at * RATE);
  const [l, r] = [Math.cos((pan + 1) * Math.PI / 4), Math.sin((pan + 1) * Math.PI / 4)];
  for (let i = 0; i < length * RATE && from + i < n; i++) {
    if (from + i < 0) continue;
    const v = wave(i / RATE);
    dry[0][from + i] += v * l;
    dry[1][from + i] += v * r;
    wet[from + i] += v * send;
  }
}
const sin = (f, t) => Math.sin(2 * Math.PI * f * t);

// Мягкий аккорд: плавно входит и выходит
function pad(at, length, notes, gain) {
  for (const note of notes) for (const [cents, pan] of [[-5, -0.6], [5, 0.6]]) {
    const f = hz(note) * 2 ** (cents / 1200);
    add(at, length + 0.5, pan, 0.3, (t) => {
      const env = Math.min(1, t / 0.5) * Math.min(1, Math.max(0, (length + 0.5 - t) / 0.7));
      return gain * env * (sin(f, t) + 0.35 * sin(2 * f, t) + 0.14 * sin(3 * f, t) + 0.05 * sin(4 * f, t));
    });
  }
}
// Короткая нота, похожая на маримбу
const pluck = (at, f, gain, pan, decay = 0.42) => add(at, decay * 5, pan, 0.45, (t) =>
  gain * Math.min(1, t / 0.004) * (Math.exp(-t / decay) * sin(f, t)
    + 0.28 * Math.exp(-t / (decay * 0.35)) * sin(3.93 * f, t) + 0.12 * Math.exp(-t / (decay * 0.6)) * sin(2 * f, t)));
const bass = (at, length, f, gain) => add(at, length, 0, 0, (t) =>
  gain * Math.min(1, t / 0.02) * Math.min(1, (length - t) / 0.08) * Math.exp(-t / 1.4) * (sin(f, t) + 0.4 * sin(2 * f, t)));
const kick = (at, gain) => add(at, 0.3, 0, 0.05, (t) =>
  gain * Math.min(1, t / 0.002) * Math.exp(-t / 0.09) * Math.sin(2 * Math.PI * (48 * t + 3.2 * (1 - Math.exp(-t / 0.03)))));

const PATTERN = [0, 2, 1, 2, 0, 2, 1, 2]; // какая нота аккорда звучит на каждой восьмой
BARS.forEach(([low, chord], b) => {
  const at = b * bar;
  const notes = chord.split(" ");
  const calm = b < 2; // первые два такта — вопрос: музыка почти стоит
  pad(at, bar, notes, 0.045);
  bass(at, bar * 0.48, hz(low), calm ? 0.10 : 0.16);
  if (!calm) bass(at + bar * 0.5, bar * 0.45, hz(low), 0.13);
  PATTERN.forEach((k, e) => {
    if (calm && e % 2) return;
    pluck(at + e * bar / 8, hz(notes[k], 1), (e % 4 ? 0.10 : 0.15), e % 2 ? 0.35 : -0.35);
  });
  if (b >= 2 && b < 7) [0, 0.25, 0.5, 0.75].forEach((q) => kick(at + q * bar, 0.22));
});
// Призыв подписаться: два спокойных такта, и на последнем слове снова до мажор
const half = (outro.end - 0.3 - outro.at) / 2;
[["F2", "A3 C4 F4"], ["G2", "G3 B3 D4"]].forEach(([low, chord], b) => {
  const at = outro.at + b * half;
  const notes = chord.split(" ");
  pad(at, half, notes, 0.045);
  bass(at, half * 0.9, hz(low), 0.13);
  [0, 2, 1, 2].forEach((k, e) => pluck(at + e * half / 4, hz(notes[k], 1), e ? 0.10 : 0.15, e % 2 ? 0.35 : -0.35));
});
pad(outro.end - 0.3, total - outro.end + 0.3, ["C4", "E4", "G4"], 0.06);
bass(outro.end - 0.3, 2, hz("C3"), 0.18);
pluck(outro.end - 0.3, hz("C5"), 0.15, 0, 0.9);
// Финал: аккорд и три ноты вверх, как линия логотипа
pad(final, outro.at - final, ["C4", "E4", "G4"], 0.06);
bass(final, 3, hz("C3"), 0.22);
kick(final, 0.3);
["C5", "E5", "G5", "C6"].forEach((note, i) => pluck(final + 0.2 + i * bar / 8, hz(note), 0.16, (i - 1.5) / 3, 0.9));

// Немного пространства: четыре затухающих повтора разной длины
const room = [new Float32Array(n), new Float32Array(n)];
[[0.0297, 0], [0.0371, 1], [0.0411, 0], [0.0437, 1]].forEach(([delay, side]) => {
  const d = Math.round(delay * RATE);
  const line = new Float32Array(n);
  let soft = 0;
  for (let i = d; i < n; i++) {
    soft += 0.35 * (line[i - d] - soft);
    line[i] = wet[i - d] + 0.8 * soft;
    room[side][i] += 0.22 * line[i];
  }
});

const pcm = Buffer.alloc(44 + n * 4);
pcm.write("RIFF", 0); pcm.writeUInt32LE(36 + n * 4, 4); pcm.write("WAVEfmt ", 8);
pcm.writeUInt32LE(16, 16); pcm.writeUInt16LE(1, 20); pcm.writeUInt16LE(2, 22); pcm.writeUInt32LE(RATE, 24);
pcm.writeUInt32LE(RATE * 4, 28); pcm.writeUInt16LE(4, 32); pcm.writeUInt16LE(16, 34);
pcm.write("data", 36); pcm.writeUInt32LE(n * 4, 40);
let peak = 0;
for (const s of [0, 1]) for (let i = 0; i < n; i++) peak = Math.max(peak, Math.abs(dry[s][i] + room[s][i]));
for (let i = 0; i < n; i++) for (const s of [0, 1]) {
  const fade = Math.min(1, (n - i) / (0.9 * RATE), i / (0.05 * RATE));
  pcm.writeInt16LE(Math.round((dry[s][i] + room[s][i]) / peak * 0.8 * fade * 32767), 44 + i * 4 + s * 2);
}
await writeFile(raw, pcm);

// Сведение: голос ровный и главный, музыка под речью приседает, общий уровень — под соцсети
const ffmpeg = (...args) => execFileSync("ffmpeg", ["-v", "error", "-y", ...args], { stdio: "inherit" });
const join = `[0:a]apad[a];[2:a]adelay=${Math.round((outro.at - LEAD) * 1000)}:all=1[b];[a][b]amix=inputs=2:normalize=0:duration=shortest`; // речь, за ней призыв
const voice = `${join},aresample=${RATE},loudnorm=I=-16:TP=-2:LRA=11,aresample=${RATE},aformat=channel_layouts=stereo,adelay=${LEAD * 1000}:all=1,apad=whole_dur=${total}`;
const music = "[1:a]highpass=f=45,volume=-13dB[m]"; // без loudnorm: он сглаживает финал и съедает конец файла
const duck = "sidechaincompress=threshold=0.02:ratio=3:attack=40:release=450";
if (!voiced) { // озвучки ещё нет — в черновике одна музыка
  ffmpeg("-i", raw, "-af", "highpass=f=45,volume=-10dB", "-ar", String(RATE), `${file}-mix.wav`);
} else ffmpeg("-i", `${file}.mp3`, "-i", raw, "-i", `${outro.file}.mp3`, "-filter_complex",
  `${voice},asplit[v][k];${music};[m][k]${duck}[d];[d]asplit[d1][d2];[v][d1]amix=inputs=2:normalize=0,volume=3dB,alimiter=limit=0.84:level=0[out]`,
  "-map", "[out]", "-ar", String(RATE), `${file}-mix.wav`, "-map", "[d2]", "-ar", String(RATE), `audio/${id}-music-ducked.wav`);
console.log(`${file}-mix.wav: ${total.toFixed(2)} с, ${voiced ? "голос и музыка" : "только музыка, озвучки ещё нет"}`);
