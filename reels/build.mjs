// Собирает страницу ролика: шаблон index.html + сценарий terms/<термин>.json → <термин>.html
// Обычно запускается из make.mjs. Отдельно: node build.mjs <термин>
import { readFile, writeFile } from "node:fs/promises";
import { buildScenes, esc, finalCard } from "./scenes.mjs";
import { timing } from "./timing.mjs";

export async function build(id) {
  const { term, lines, start, speechEnd, outro, final, total, file } = await timing(id);
  const template = await readFile("index.html", "utf8");
  const scenes = buildScenes(term, lines, final);
  const clip = (from, to) => `data-start="${from.toFixed(2)}" data-duration="${(to - from).toFixed(2)}"`;
  const end = start.at(-1);
  const cue = lines.at(-1).find(([w]) => w.toLowerCase().startsWith(term.final.cue.toLowerCase()));
  if (!cue) throw new Error(`${id}: в последней фразе нет слова «${term.final.cue}»`);
  // Строки призыва появляются на своих словах: кнопка, адрес сайта, о чём канал
  const outroAt = ["подписывайтесь", "finnews", "рассказываем"].map((word) => {
    const hit = outro.words.find(([w]) => w.toLowerCase().startsWith(word));
    if (!hit) throw new Error(`в призыве (terms/outro.json) нет слова «${word}»`);
    return hit[1];
  });

  const values = {
    title: esc(term.final.title.join(" ")),
    total: total.toFixed(3),
    head: clip(0, end + 0.7),
    caps: clip(start[1] - 0.15, end + 0.7),
    final: clip(final, total),
    audio: `${clip(0, total)} src="${file}-mix.wav"`,
    scenes: scenes.map((s, i) =>
      `<section id="s${i}" class="clip" ${clip(...s.clip)} data-track-index="${i + 1}">${s.html}</section>`).join("\n\n  "),
    answer: finalCard(term.final),
    data: JSON.stringify({ lines, scenes: scenes.map((s) => s.data), speechEnd, answerAt: cue[1], outroAt })
      .replaceAll("<", "\\u003c"), // текст пишет модель: «</script>» в нём не должен закрыть скрипт
  };
  await writeFile(`${id}.html`, template.replace(/\{\{(\w+)\}\}/g, (_, k) => {
    if (!(k in values)) throw new Error(`в шаблоне неизвестная вставка ${k}`);
    return values[k];
  }));
  return total;
}

if (process.argv[1]?.endsWith("build.mjs")) {
  try {
    for (const id of process.argv.slice(2)) console.log(`${id}.html: ${(await build(id)).toFixed(2)} с`);
  } catch (e) { // так finnews reel проверяет сценарий до озвучки и передаёт замечание модели
    console.error(e.message);
    process.exitCode = 1;
  }
}
