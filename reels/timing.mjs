// Сценарий термина (terms/<термин>.json) и время каждого слова в нём.
// Есть озвучка audio/<термин>-<голос>.json — время берётся из неё, нет — прикидывается по длине слов.
import { existsSync } from "node:fs";
import { readFile } from "node:fs/promises";

export const DEFAULT_VOICE = "artem"; // выбор пользователя, 23.12.2026
export const LEAD = 0.3; // пауза до первого слова
const TAIL = 2.2; // сколько держится последний кадр после речи

// Слово в сценарии может писаться и читаться по-разному: 50{пятьдесят}, P/E{пи-и}
const token = (raw) => {
  const m = raw.match(/^(.*?)\{(.+?)\}(.*)$/);
  return m ? { show: m[1] + m[3], say: m[2] + m[3] } : { show: raw, say: raw };
};

export async function loadTerm(id) {
  const term = JSON.parse(await readFile(`terms/${id}.json`, "utf8"));
  const tokens = term.lines.map((line) => line.split(" ").map(token));
  return { ...term, tokens, speech: tokens.map((line) => line.map((t) => t.say).join(" ")).join(" ") };
}

// Темп снят с озвучки Artem: около 0,064 с на знак, между фразами примерно треть секунды
function estimate(tokens) {
  let t = 0;
  return tokens.flatMap((line) => line.map(({ say }) => {
    const start = t;
    const end = start + (say.length + 1) * 0.064;
    t = end + (/[.?!]$/.test(say) ? 0.33 : /[,—:]$/.test(say) ? 0.12 : 0);
    return { text: say, start, end };
  }));
}

export async function timing(id, voice = DEFAULT_VOICE) {
  const term = await loadTerm(id);
  const file = `audio/${id}-${voice}`;
  const voiced = existsSync(`${file}.json`);
  const words = voiced ? JSON.parse(await readFile(`${file}.json`, "utf8")).words : estimate(term.tokens);
  let i = 0;
  const lines = term.tokens.map((line) => line.map(({ show, say }) => {
    const w = words[i++];
    if (w?.text !== say) throw new Error(`${id}: в озвучке «${w?.text}», в сценарии «${say}» — озвучьте заново`);
    return [show, +(w.start + LEAD).toFixed(3)];
  }));
  const speechEnd = words.at(-1).end + LEAD;
  const start = lines.map((line) => line[0][1]);
  return {
    term, voiced, file, lines, start, speechEnd,
    final: start.at(-1) - 0.2, // здесь красный круг закрывает кадр
    total: Math.ceil((speechEnd + TAIL) * 30) / 30,
  };
}
