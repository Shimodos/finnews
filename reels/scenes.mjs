// Заготовки сцен: из описания в terms/*.json делают вёрстку и моменты, когда что загорается.
// Движение по этим моментам задаёт index.html. Виды: hook, circle, lines, steps, number.

export const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const br = (s) => esc(s).replaceAll("\n", "<br>");

// Линии для графиков: ширина 920, ноль — левый нижний угол, вверх — минус. label — где стоит подпись.
const SHAPES = {
  rise: { d: "M0 0C220 -20 340 -90 480 -160S740 -300 920 -390", label: [290, -320] },
  "rise-soft": { d: "M0 0C180 -30 320 -90 480 -160S760 -290 920 -360", label: [320, -280] },
  flat: { d: "M0 0C120 -12 220 6 340 -6S560 2 680 -10S820 -2 920 -12", label: [0, -90] },
  slow: { d: "M0 0C160 -10 300 -8 460 -30S740 -40 920 -70", label: [580, -140] },
  cliff: { d: "M0 -270C160 -280 320 -300 480 -300S590 -290 625 -180S720 -40 920 -30", label: [0, -355] },
  stairs: { d: "M0 -330H230V-285H460V-195H690V-70H920", label: [0, -410] },
  "average-short": { d: "M0 -170C110 -270 240 -345 380 -335S600 -230 700 -130S850 -40 920 -20", label: [500, -372] },
  "average-long": { d: "M0 -110C200 -160 400 -205 560 -215S820 -212 920 -200", label: [700, -275] },
};
const COLORS = { red: ["#d4412b", 14], grey: ["#a5a196", 8] };

// Все моменты сцены заданы словами («cue»): когда диктор произносит слово с таким началом
function clock(scene) {
  const said = scene.words;
  return (cue) => {
    const hit = said.find(([w]) => w.toLowerCase().startsWith(cue.toLowerCase()));
    if (!hit) throw new Error(`сцена ${scene.type}: в её фразах нет слова «${cue}»`);
    return hit[1];
  };
}

// События сцены должны звучать в том же порядке, в каком стоят на экране
function rising(scene, times, tail = 0) {
  if (times.some((t, i) => i && t <= times[i - 1])) throw new Error(`сцена ${scene.type}: слова-метки (cue) идут не по порядку речи`);
  if (scene.to - times.at(-1) < tail) throw new Error(`сцена ${scene.type}: последняя метка стоит слишком близко к концу сцены`);
  return times;
}

function plot(scene, at, x, y) {
  const series = scene.series.map((s) => {
    const shape = SHAPES[s.shape];
    if (!shape) throw new Error(`нет линии «${s.shape}», есть: ${Object.keys(SHAPES).join(", ")}`);
    const from = s.cue ? at(s.cue) : scene.from + (s.after ?? 0.5);
    const draws = s.draws
      ? s.draws.map(([cue, to, duration]) => [at(cue), duration, to, "power2.inOut"])
      : [[from, s.until === "end" ? scene.to - 0.4 - from : s.duration ?? 1.8, 1, s.until === "end" ? "none" : "power2.inOut"]];
    return { shape, color: s.color ?? "grey", text: s.label, draws,
      labelAt: s.labelCue ? at(s.labelCue) : s.labelAfter != null ? scene.from + s.labelAfter : draws[0][0] + 0.9 };
  });
  const paths = series.map((s) => {
    const [stroke, width] = COLORS[s.color];
    return `<path class="serie" pathLength="1000" d="${s.shape.d}" stroke="${stroke}" stroke-width="${width}"/>`;
  }).join("");
  const labels = series.map((s) => {
    const [lx, ly] = s.shape.label;
    return `<div class="note ${s.color}" style="left:${x + lx}px;top:${y + ly}px">${esc(s.text)}</div>`;
  }).join("");
  const mark = scene.mark ? `<circle class="mark" r="34" stroke="#171612" stroke-width="8"/>` : "";
  return {
    html: `<svg class="full" viewBox="0 0 1080 1920" fill="none" stroke-linecap="round" stroke-linejoin="round">
      <path d="M${x} ${y + 60}h920" stroke="#e6e3da" stroke-width="3"/><g transform="translate(${x} ${y})">${paths}${mark}</g></svg>
      ${labels}<div class="scheme" style="top:${y + 80}px">схема</div>`,
    data: { series: series.map(({ draws, labelAt }) => ({ draws, labelAt })), mark: scene.mark ? at(scene.mark) : null },
  };
}

const TYPES = {
  // Вопрос крупно во весь экран, под ним график или одно большое число
  hook(scene, at) {
    const size = scene.words.map(([w]) => w).join(" ").length > 54 ? 96 : 112;
    const head = `<div class="hook" style="font-size:${size}px"></div>`;
    if (!scene.series) {
      return { html: `${head}<div class="big">${esc(scene.big)}</div><div class="bignote">${esc(scene.note)}</div>`, data: { series: [] } };
    }
    const p = plot(scene, at, 80, 1390);
    return { html: head + p.html, data: p.data };
  },

  // Четыре причины, каждая тянет следующую
  circle(scene, at) {
    const spots = [[540, 460], [840, 760], [540, 1060], [240, 760]];
    if (scene.nodes.length !== 4) throw new Error("в круге должно быть ровно четыре плашки");
    const times = rising(scene, [...scene.nodes, scene.center].map((n) => at(n.cue)), 0.5);
    const arcs = ["M540 460A300 300 0 0 1 840 760", "M840 760A300 300 0 0 1 540 1060",
      "M540 1060A300 300 0 0 1 240 760", "M240 760A300 300 0 0 1 540 460"];
    return {
      html: `<svg class="full" viewBox="0 0 1080 1920" fill="none" stroke-linecap="round">
        <circle cx="540" cy="760" r="300" stroke="#e6e3da" stroke-width="12"/>
        <g stroke="#d4412b" stroke-width="12">${arcs.map((d) => `<path class="arc" pathLength="1000" d="${d}"/>`).join("")}</g>
        <g class="orbit"><circle cx="540" cy="460" r="22" fill="#171612"/></g></svg>
        ${scene.nodes.map((n, i) => `<div class="node" style="left:${spots[i][0]}px;top:${spots[i][1]}px">${br(n.text)}<b>${br(n.text)}</b></div>`).join("")}
        <div class="center">${esc(scene.center.text)}</div>`,
      data: { nodes: times.slice(0, 4), closed: times[4] },
    };
  },

  // Заголовок и одна-две линии: сравнение, расхождение, пересечение
  lines(scene, at) {
    const p = plot(scene, at, 80, 1020);
    return { html: `<div class="title2">${esc(scene.title)}</div>${p.html}`, data: p.data };
  },

  // Три-четыре события по порядку
  steps(scene, at) {
    const count = scene.steps.length;
    if (count < 3 || count > 4) throw new Error("шагов должно быть три или четыре");
    const gap = 700 / count;
    const y = (i) => 400 + gap * (i + 0.5);
    return {
      html: `<svg class="full" viewBox="0 0 1080 1920" fill="none" stroke-width="12" stroke-linecap="round">
        <path d="M135 ${y(0)}V${y(count - 1)}" stroke="#e6e3da"/>
        ${scene.steps.slice(1).map((_, i) => `<path class="rail" pathLength="1000" d="M135 ${y(i)}V${y(i + 1)}" stroke="#d4412b"/>`).join("")}</svg>
        ${scene.steps.map((s, i) => `<div class="step" style="top:${y(i)}px"><i>${i + 1}<b>${i + 1}</b></i><span>${br(s.text)}</span></div>`).join("")}`,
      data: { steps: rising(scene, scene.steps.map((s) => at(s.cue))) },
    };
  },

  // Показатель из двух чисел: одно делим на другое; клетки показывают, сколько раз второе входит в первое
  number(scene, at) {
    const { top, bottom, result, cells } = scene;
    rising(scene, [top.cue, bottom.cue, scene.divide, result.cue, cells.cue].map(at), 1.2);
    const row = (r, y) => `<div class="part" style="top:${y}px"><span>${br(r.label)}</span><b>${esc(r.value)}</b></div>`;
    return {
      html: `${row(top, 390)}${row(bottom, 630)}<div class="divide">÷</div>
        <div class="result"><b>${esc(result.value)}</b><span>${br(result.label)}</span></div>
        <div class="cells">${"<i></i>".repeat(cells.count)}</div><div class="scheme" style="top:1160px">условный пример</div>`,
      data: { top: at(top.cue), bottom: at(bottom.cue), divide: at(scene.divide), result: at(result.cue), cells: at(cells.cue) },
    };
  },
};

export function buildScenes(term, lines, final) {
  const used = term.scenes.reduce((n, s) => n + s.lines, 0);
  if (used !== lines.length - 1) throw new Error(`сцены занимают ${used} фраз, а нужно ${lines.length - 1}: последняя — для ответа`);
  let first = 0;
  return term.scenes.map((spec, i) => {
    const own = lines.slice(first, first + spec.lines);
    first += spec.lines;
    const last = i === term.scenes.length - 1;
    const scene = { ...spec, words: own.flat(), from: i ? own[0][0][1] : 0, to: lines[first][0][1] };
    if (!TYPES[spec.type]) throw new Error(`нет сцены «${spec.type}», есть: ${Object.keys(TYPES).join(", ")}`);
    const { html, data } = TYPES[spec.type](scene, clock(scene));
    const clip = [i ? scene.from - 0.05 : 0, last ? scene.to + 0.7 : scene.to + (i ? 0 : 0.1)];
    return { html, clip, data: { type: spec.type, from: scene.from, to: scene.to, last, ...data } };
  });
}

export function finalCard({ title, alt }) {
  const longest = Math.max(...title.map((s) => s.length));
  const size = longest <= 5 ? 300 : Math.min(158, Math.floor(920 / (0.58 * longest)));
  return `<div class="term fin" style="font-size:${size}px">${title.map(esc).join("<br>")}</div>
    <div class="alt fin" style="top:${870 + title.length * size + (size > 158 ? 70 : 29)}px">${esc(alt)}</div>`;
}
