// Только чтение. Передайте функцию в среду Plugin API с подтверждёнными ID.
// Переходы, размеры фреймов и имена слоёв не меняются.
function collectLayout(root, bindings, containers = [], omit = []) {
  if (!root || !("children" in root)) throw Error("Нужен контейнер сценария");
  const byId = new Map();
  const open = new Set(containers);
  const excluded = new Set(omit);
  const results = [];
  const unexpected = [];
  const box = n => n && n.absoluteBoundingBox;
  const seen = new Set();

  for (const b of bindings) {
    if (!b.id || byId.has(b.id) || open.has(b.id) || excluded.has(b.id))
      throw Error("Неоднозначный ID экрана");
    byId.set(b.id, b);
  }

  function visible(n) {
    for (let p = n; p && p.type !== "PAGE"; p = p.parent) {
      if (p.visible === false || p.opacity === 0) return false;
    }
    return true;
  }

  function walk(node) {
    if (excluded.has(node.id)) return;
    if (byId.has(node.id)) {
      const bind = byId.get(node.id);
      const parent = node.parent;
      const caption = parent.children.find(c => c.id === bind.captionId);
      const allText = caption && (caption.type === "TEXT" ? [caption] :
        "findAll" in caption ? caption.findAll(n => n.type === "TEXT") : []);
      const text = (allText || []).filter(t => visible(t) && t.characters.trim() && box(t));
      const r = visible(node) && box(node);
      const row = {
        id: node.id, key: bind.key,
        actual: r ? [r.width, r.height] : null,
        caption: bind.captionId === undefined ? null : text.length > 0,
        grouped: !!caption && parent.type === "FRAME" && parent.layoutMode === "VERTICAL"
          && Array.isArray(parent.fills) && !parent.fills.some(p => p.visible !== false)
          && parent.children.findIndex(c => c.id === node.id)
            === parent.children.findIndex(c => c.id === caption.id) + 1
      };
      const top = text.length ? Math.min(...text.map(t => box(t).y)) : null;
      if (text.length && r) {
        row.own = r.y - Math.max(...text.map(t => box(t).y + box(t).height));
      }
      seen.add(node.id);
      results.push({ row, r, top });
      return; // Вложенные панели принадлежат уже найденному экрану.
    }
    if (open.has(node.id) && "children" in node) {
      for (const child of node.children) walk(child);
    } else {
      // Безопаснее запросить разбор кандидата, чем потерять его из-за ширины.
      unexpected.push({ id: node.id, key: null });
    }
  }

  for (const b of bindings) {
    if (b.captionId && (byId.has(b.captionId) || open.has(b.captionId)))
      throw Error("Подпись совпадает с экраном или группой");
    if (b.captionId) excluded.add(b.captionId);
  }
  for (const child of root.children) walk(child);
  for (const { row, r, top } of results) {
    if (!r || top === null) continue;
    // Наложение даёт отрицательный previous. Не отбрасывать такие случаи.
    const above = results.filter(q => q.r && q.row.id !== row.id && q.r.y <= r.y
      && q.r.x < r.x + r.width && q.r.x + q.r.width > r.x);
    row.previous = above.length
      ? top - Math.max(...above.map(q => q.r.y + q.r.height)) : null;
  }
  return {
    actual: results.map(v => v.row).concat(unexpected),
    unresolved: bindings.filter(b => !seen.has(b.id)).map(b => b.id)
  };
}
