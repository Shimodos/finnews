// Собирает ролик целиком: звук → страница → MP4 в renders/. Запуск: node make.mjs <термин>
// Озвучка (voice.mjs) запускается отдельно, потому что тратит кредиты; без неё выйдет черновик с одной музыкой.
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { availableParallelism } from "node:os";
import { build } from "./build.mjs";

const id = process.argv[2];
if (!id || !existsSync(`terms/${id}.json`)) {
  console.error("Укажите термин: имя файла из папки terms без .json");
  process.exit(1);
}
// Берём установленный Chrome, чтобы HyperFrames не скачивал свой (команда finnews reel передаёт путь
// сама); статистику не отправляем
const chrome = "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe";
const env = { ...process.env, HYPERFRAMES_NO_TELEMETRY: "1", DO_NOT_TRACK: "1", HYPERFRAMES_SKIP_SKILLS: "1" };
if (!env.HYPERFRAMES_BROWSER_PATH && existsSync(chrome)) env.HYPERFRAMES_BROWSER_PATH = chrome;

const run = (args) => {
  const { status } = spawnSync(process.execPath, args, { stdio: "inherit", env });
  if (status !== 0) process.exit(status ?? 1);
};
run(["sound.mjs", id]);
console.log(`${id}: ${(await build(id)).toFixed(2)} с`);
run(["node_modules/hyperframes/bin/hyperframes.mjs", "render", ".", "-c", `${id}.html`,
  "-o", `renders/${id}.mp4`, "-w", process.env.WORKERS || String(Math.min(6, availableParallelism()))]);
