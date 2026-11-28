/**
 * Dependency-free Code 128 B encoder for catalog barcode previews.
 *
 * Mirrors backend/core/code128.py so the value rendered in Product Details is
 * the same symbol the backend QA decoder reads back from the saved barcode.
 */

// Bar/space module widths for symbols 0-106; the final entry is the Stop pattern.
const CODE128_WIDTHS = `
212222 222122 222221 121223 121322 131222 122213 122312 132212 221213
221312 231212 112232 122132 122231 113222 123122 123221 223211 221132
221231 213212 223112 312131 311222 321122 321221 312212 322112 322211
212123 212321 232121 111323 131123 131321 112313 132113 132311 211313
231113 231311 112133 112331 132131 113123 113321 133121 313121 211331
231131 213113 213311 213131 311123 311321 331121 312113 312311 332111
314111 221411 431111 111224 111422 121124 121421 141122 141221 112214
112412 122114 122411 142112 142211 241211 221114 413111 241112 134111
111242 121142 121241 114212 124112 124211 411212 421112 421211 212141
214121 412121 111143 111341 131141 114113 114311 411113 411311 113141
114131 311141 411131 211412 211214 211232 2331112
`.trim().split(/\s+/);

const START_B = 104;
const QUIET_ZONE = 10;
const BAR_COLOR = "#0b1c30";

function modulesFor(value) {
  const widths = CODE128_WIDTHS[value];
  const modules = [];
  for (let index = 0; index < widths.length; index += 1) {
    const module = index % 2 === 0 ? 1 : 0;
    for (let count = 0; count < Number(widths[index]); count += 1) {
      modules.push(module);
    }
  }
  return modules;
}

const START_B_MODULES = modulesFor(START_B);
const STOP_MODULES = modulesFor(106);
const VALUE_MODULES = new Map();
for (let value = 0; value < 106; value += 1) {
  VALUE_MODULES.set(modulesFor(value).join(""), value);
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#x27;");
}

export function code128Modules(value, quietZone = QUIET_ZONE) {
  const text = String(value ?? "");
  if (!text) throw new Error("A barcode value is required.");
  if ([...text].some((character) => {
    const code = character.charCodeAt(0);
    return code < 32 || code > 126;
  })) {
    throw new Error("Code 128 B supports printable ASCII characters only.");
  }

  const values = [...text].map((character) => character.charCodeAt(0) - 32);
  const checksum = (
    START_B + values.reduce((total, weight, index) => total + weight * (index + 1), 0)
  ) % 103;

  const modules = Array(quietZone).fill(0);
  modules.push(...START_B_MODULES);
  values.forEach((symbol) => modules.push(...modulesFor(symbol)));
  modules.push(...modulesFor(checksum));
  modules.push(...STOP_MODULES);
  modules.push(...Array(quietZone).fill(0));
  return modules;
}

export function code128Svg(value, moduleWidth = 2, barHeight = 34, quietZone = QUIET_ZONE) {
  const modules = code128Modules(value, quietZone);
  const totalWidth = modules.length * moduleWidth;
  const svgHeight = barHeight + 14;
  const bars = [];
  let index = 0;
  while (index < modules.length) {
    if (modules[index] === 0) {
      index += 1;
      continue;
    }
    const start = index;
    while (index < modules.length && modules[index] === 1) index += 1;
    bars.push(
      `<rect x="${start * moduleWidth}" y="0" width="${(index - start) * moduleWidth}" height="${barHeight}" fill="${BAR_COLOR}"/>`,
    );
  }
  const label = escapeHtml(value);
  return (
    `<svg xmlns="http://www.w3.org/2000/svg" width="${totalWidth}" height="${svgHeight}" ` +
    `viewBox="0 0 ${totalWidth} ${svgHeight}" role="img" aria-label="Code 128 barcode ${label}" ` +
    `data-module-width="${moduleWidth}" shape-rendering="crispEdges">` +
    bars.join("") +
    `<text x="${totalWidth / 2}" y="${barHeight + 11}" text-anchor="middle" ` +
    `font-family="monospace" font-size="10" fill="${BAR_COLOR}">${label}</text></svg>`
  );
}

export function decodeModules(modules) {
  const bits = Array.from(modules);
  let start = 0;
  let end = bits.length;
  while (start < end && bits[start] === 0) start += 1;
  while (end > start && bits[end - 1] === 0) end -= 1;
  const core = bits.slice(start, end);
  if (core.length < 11 || core.slice(0, 11).join("") !== START_B_MODULES.join("")) {
    return [null, false];
  }

  let index = 11;
  const values = [];
  while (index < core.length) {
    const remaining = core.length - index;
    if (remaining === STOP_MODULES.length &&
        core.slice(index).join("") === STOP_MODULES.join("")) {
      break;
    }
    if (remaining < 11) return [null, false];
    const symbol = VALUE_MODULES.get(core.slice(index, index + 11).join(""));
    if (symbol === undefined) return [null, false];
    values.push(symbol);
    index += 11;
  }
  if (index !== core.length - STOP_MODULES.length || values.length === 0) {
    return [null, false];
  }

  const checksum = values.pop();
  const expected = (
    START_B + values.reduce((total, weight, position) => total + weight * (position + 1), 0)
  ) % 103;
  const text = values.map((value) => String.fromCharCode(value + 32)).join("");
  return [text, checksum === expected];
}

export function decodeSvg(svg) {
  const moduleMatch = svg.match(/data-module-width="(\d+)"/);
  const viewboxMatch = svg.match(/viewBox="0 0 (\d+) \d+"/);
  if (!moduleMatch || !viewboxMatch) return [null, false];
  const moduleWidth = Number(moduleMatch[1]);
  const totalModules = Number(viewboxMatch[1]) / moduleWidth;
  const modules = Array(totalModules).fill(0);
  const rectPattern = /<rect x="(\d+)" y="\d+" width="(\d+)" height="\d+"/g;
  let match = rectPattern.exec(svg);
  while (match) {
    const first = Number(match[1]) / moduleWidth;
    const last = Math.min(totalModules, (Number(match[1]) + Number(match[2])) / moduleWidth);
    for (let position = first; position < last; position += 1) modules[position] = 1;
    match = rectPattern.exec(svg);
  }
  return decodeModules(modules);
}
