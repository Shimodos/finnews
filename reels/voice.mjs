// Озвучка терминов через ElevenLabs: на каждый — mp3 и время каждого слова. Тратит кредиты.
// Ключ лежит в .env в корне проекта. Запуск: node --env-file=../.env voice.mjs <термин …>
// Другой голос: VOICE=viktoriya
import { mkdir, writeFile } from "node:fs/promises";
import { DEFAULT_VOICE, loadTerm } from "./timing.mjs";

const VOICES = {
  artem: "WTn2eCRCpoFAC50VD351", // Artem - Friendly & Professional
  viktoriya: "xcVbjGhhLIoKi3va6mAe", // Viktoriya Voloshina - Curious Educator
};
// Сначала новая модель; если она не отдаёт время слов — та, что в документации стоит по умолчанию.
const MODELS = ["eleven_v4", "eleven_multilingual_v2"];

const key = process.env.ELEVENLABS_API_KEY?.trim();
if (!key) {
  console.error("В .env нет ключа ELEVENLABS_API_KEY");
  process.exit(1);
}

const voiceName = process.env.VOICE || DEFAULT_VOICE;
if (!VOICES[voiceName]) throw new Error(`нет голоса «${voiceName}»`);

async function speak(voice, model, text) {
  const r = await fetch(
    `https://api.elevenlabs.io/v1/text-to-speech/${voice}/with-timestamps?output_format=mp3_44100_128`,
    {
      method: "POST",
      headers: { "xi-api-key": key, "Content-Type": "application/json" },
      body: JSON.stringify({ text, model_id: model }),
    },
  );
  if (r.ok) return r.json();
  const detail = (await r.text()).replaceAll(key, "***").slice(0, 400);
  throw Object.assign(new Error(`${model}: HTTP ${r.status} ${detail}`), { status: r.status });
}

// Время приходит по знакам; слово — от первого своего знака до последнего.
function toWords({ characters, character_start_times_seconds: from, character_end_times_seconds: to }) {
  const words = [];
  let word = null;
  characters.forEach((ch, i) => {
    if (/\s/.test(ch)) {
      word = null;
      return;
    }
    if (!word) words.push((word = { text: "", start: from[i], end: to[i] }));
    word.text += ch;
    word.end = to[i];
  });
  return words;
}

await mkdir("audio", { recursive: true });
const names = process.argv.slice(2);
const results = await Promise.allSettled(names.map(async (name) => {
  const { speech: text } = await loadTerm(name);
  for (const model of MODELS) {
    try {
      const data = await speak(VOICES[voiceName], model, text);
      if (!data.alignment) throw Object.assign(new Error(`${model}: нет времени слов`), { status: 400 });
      const words = toWords(data.alignment);
      const heard = words.map((w) => w.text).join(" ");
      if (heard !== text) throw new Error(`${model}: слова не совпали со сценарием: ${heard}`);
      await writeFile(`audio/${name}-${voiceName}.mp3`, Buffer.from(data.audio_base64, "base64"));
      await writeFile(`audio/${name}-${voiceName}.json`,JSON.stringify({ model, words }, null, 1));
      return `${name}: ${model}, слов ${words.length}, речь до ${words.at(-1).end.toFixed(2)} с`;
    } catch (e) {
      console.error(`${name} — ${e.message}`);
      if (![400, 422].includes(e.status)) throw e; // другая модель поможет, только если дело в модели
    }
  }
  throw new Error("ни одна модель не подошла");
}));
results.forEach((r, i) => console.log(r.status === "fulfilled" ? r.value : `${names[i]}: не вышло`));
if (results.some((r) => r.status === "rejected")) process.exitCode = 1;
