// Только чтение в Figma Plugin API. Передайте узлы проверяемых экранов или блоков.
// Учитываем видимость слоёв и родителей. Перекрытия и обрезку проверьте на снимке.
async function collectBindings(roots) {
  if (!Array.isArray(roots) || !roots.length || roots.some(n => !n || !n.id || n.removed))
    throw Error("Нужны существующие корневые узлы");
  const unique = [...new Map(roots.map(n => [n.id, n])).values()];
  const seen = new Map(), instances = new Map(), masters = new Map(), indices = new Map();
  const visible = n => n.visible !== false && n.opacity !== 0;
  function walk(n, owner) {
    if (seen.has(n.id) || !visible(n)) return;
    if (n.type === "INSTANCE") owner = n;
    if (owner) instances.set(owner.id, owner);
    seen.set(n.id, {n, owner});
    for (const child of n.children || []) walk(child, owner);
  }
  for (const root of unique) {
    let owner = null, shown = true;
    for (let p = root.parent; p && p.type !== "PAGE"; p = p.parent) {
      if (!visible(p)) shown = false;
      if (!owner && p.type === "INSTANCE") owner = p;
    }
    if (shown) walk(root, owner);
  }
  if (!seen.size) throw Error("Нет видимых узлов для проверки");
  const pending = [...instances.values()];
  for (let i = 0; i < pending.length; i += 24) {
    await Promise.all(pending.slice(i, i + 24).map(async n => {
      try { masters.set(n.id, await n.getMainComponentAsync()); }
      catch { masters.set(n.id, null); }
    }));
  }
  // У импортированного компонента ID слоёв могут отличаться от ID в экземпляре.
  // Сравним отдельно только однозначные вложенные пути внутри того же источника.
  const pathMatches = new Set();
  function matchPath(n, owner, main) {
    if (!main.remote || !main.key) return null;
    const path = [];
    for (let p = n; p?.id !== owner.id; p = p.parent) {
      if (!p || !p.parent || !p.name || p.type === "INSTANCE") return null;
      path.push(p);
    }
    let candidate = main;
    for (const part of path.reverse()) {
      const same = c => c.type === part.type && c.name === part.name;
      const source = (candidate.children || []).filter(same);
      if (source.length !== 1 || part.parent.children.filter(same).length !== 1) return null;
      candidate = source[0];
    }
    // У прямого потомка требуем второй признак — тот же непустой состав
    // видимых детей. Лист с одним совпавшим названием остаётся неизвестным.
    if (path.length < 2) {
      const shape = layer => (layer.children || []).filter(visible).map(c => [c.type, c.name]);
      const children = shape(n);
      if (!children.length || JSON.stringify(children) !== JSON.stringify(shape(candidate))) return null;
    }
    pathMatches.add(n.id);
    return candidate;
  }
  function original(n, owner) {
    const main = owner && masters.get(owner.id);
    if (!main || n.id === owner.id) return main;
    const prefix = (owner.id.startsWith("I") ? "" : "I") + owner.id + ";";
    if (!n.id.startsWith(prefix)) return null;
    if (!indices.has(main.id)) {
      const byId = new Map();
      function index(node) {
        byId.set(node.id, node);
        if (node.type !== "INSTANCE") for (const c of node.children || []) index(c);
      }
      index(main);
      indices.set(main.id, byId);
    }
    const src = indices.get(main.id).get(n.id.slice(prefix.length));
    if (src) return src.type === n.type ? src : null;
    return matchPath(n, owner, main);
  }
  const summary = {visible: seen.size, texts: 0, instances: 0, manualBackgrounds: 0,
    withoutTextStyle: 0, lost: 0, unknown: 0, unbound: 0, changed: 0, bound: 0};
  const fields = {}, byPath = {}, examples = [], groups = new Map();
  function record(n, field, code) {
    summary[code]++;
    const f = fields[field] || (fields[field] = {});
    f[code] = (f[code] || 0) + 1;
    const viaPath = pathMatches.has(n.id);
    if (viaPath) {
      const p = byPath[field] || (byPath[field] = {});
      p[code] = (p[code] || 0) + 1;
    }
    if (code !== "bound" && f[code] <= 3) examples.push({id: n.id, field, code, viaPath});
  }
  // null — свойство нельзя сравнить, "" — явное отсутствие привязки.
  function binding(n, field) {
    if (!n) return null;
    const color = field === "color" || field === "background";
    const style = color ? n.fillStyleId : n.textStyleId;
    if (typeof style !== "string") return null;
    if (field === "textStyle") return style;
    if (color) {
      if (style) return style;
      if (!Array.isArray(n.fills)) return null;
      const paints = n.fills.filter(visible);
      if (!paints.length) return "";
      if (paints.length !== 1 || paints[0].type !== "SOLID") return null;
      if (paints[0].boundVariables?.color?.id) return paints[0].boundVariables.color.id;
    } else if (typeof n[field] === "symbol") return null;
    const value = n.boundVariables?.[color ? "fills" : field];
    if (!value) return style;
    const aliases = Array.isArray(value) ? value : [value];
    if (!aliases.length) return style;
    return aliases.every(a => a?.id && a.id === aliases[0].id) ? aliases[0].id : null;
  }
  for (const {n, owner} of seen.values()) {
    if (n.type === "INSTANCE") {
      summary.instances++;
      if (!masters.get(n.id)) record(n, "component", "unknown");
    }
    if (n.type === "COMPONENT" && !n.remote && n.parent?.type !== "COMPONENT_SET" &&
        n.children.length >= 2) {
      const key = [n.layoutMode, Math.round(n.width), Math.round(n.height),
        ...n.children.map(c => c.type)].join("/");
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(n.id);
    }
    const text = n.type === "TEXT";
    if (!text && !["FRAME", "COMPONENT", "INSTANCE", "RECTANGLE"].includes(n.type)) continue;
    const src = original(n, owner);
    if (text) {
      summary.texts++;
      if (n.textStyleId === "") summary.withoutTextStyle++;
    } else {
      const solid = layer => Array.isArray(layer?.fills) &&
        layer.fills.some(p => visible(p) && p.type === "SOLID");
      if (!solid(n) && !solid(src)) continue;
      if (solid(n) && binding(n, "background") === "") summary.manualBackgrounds++;
    }
    for (const field of text ? ["textStyle", "color", "fontSize", "fontWeight"] : ["background"]) {
      const val = binding(n, field), before = owner ? binding(src, field) : "";
      const code = val === null || before === null ? "unknown" :
        !val ? (before ? "lost" : "unbound") : before && val !== before ? "changed" : "bound";
      record(n, field, code);
    }
  }
  const info = unique.map(n => {
    const m = masters.get(n.id);
    const unresolved = !seen.has(n.id) || (n.type === "INSTANCE" && (!m?.key || typeof m.remote !== "boolean"));
    const source = unresolved ? "unknown" : !m ? "none" : m.remote ? "remote" : "local";
    const result = {id: n.id, type: n.type, source, key: m?.key || null,
      setKey: m?.parent?.type === "COMPONENT_SET" ? m.parent.key : null};
    if (!unresolved) result.root = source === "remote" ? m.key : null;
    return result;
  });
  return {roots: info, summary, fields, byPath, examples, duplicates: [...groups.values()].filter(g => g.length > 1)};
}
