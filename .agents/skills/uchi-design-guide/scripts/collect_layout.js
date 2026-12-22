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
  const notes = new Map();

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

  function readable(t) {
    const r = box(t);
    return visible(t) && t.characters.trim() && r && r.width > 0 && r.height > 0;
  }

  function walk(node) {
    if (excluded.has(node.id)) return;
    if (notes.has(node.id)) {
      notes.get(node.id).node = node; // Назначение проверим после обхода всех экранов.
      return;
    }
    if (byId.has(node.id)) {
      const bind = byId.get(node.id);
      const parent = node.parent;
      const caption = parent.children.find(c => c.id === bind.captionId);
      const allText = caption && (caption.type === "TEXT" ? [caption] :
        "findAll" in caption ? caption.findAll(n => n.type === "TEXT") : []);
      const text = (allText || []).filter(readable);
      const r = visible(node) && box(node);
      const row = {
        id: node.id, key: bind.key,
        actual: r ? [r.width, r.height] : null,
        caption: bind.captionId === undefined ? null : text.length > 0,
        grouped: !!caption && parent.type === "FRAME" && parent.layoutMode === "VERTICAL"
          && Array.isArray(parent.fills) && !parent.fills.some(p => p.visible !== false)
          && parent.children.findIndex(c => c.id === node.id)
            === parent.children.findIndex(c => c.id === caption.id) + 1,
        noteCount: 0, linkageIssues: []
      };
      if (bind.parentKey !== undefined) row.parentKey = bind.parentKey;
      const top = text.length ? Math.min(...text.map(t => box(t).y)) : null;
      if (text.length && r) {
        row.own = r.y - Math.max(...text.map(t => box(t).y + box(t).height));
      }
      seen.add(node.id);
      results.push({ row, r, top, block: r && {
        x: r.x, right: r.x + r.width, y: top === null ? r.y : Math.min(top, r.y),
        bottom: r.y + r.height
      } });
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
  for (const b of bindings) {
    if (b.noteIds !== undefined && !Array.isArray(b.noteIds))
      throw Error("Нужен список ID пояснений");
    for (const id of b.noteIds || []) {
      if (typeof id !== "string" || !id.trim() || byId.has(id) || open.has(id) || excluded.has(id))
        throw Error("Неоднозначный ID пояснения");
      if (!notes.has(id)) notes.set(id, { count: 0 });
      notes.get(id).count++;
    }
  }
  for (const child of root.children) walk(child);

  // ID в списке пояснений сам по себе не позволяет исключать объект из кандидатов.
  for (const note of notes.values()) {
    const n = note.node;
    if (!n || n.type === "TEXT") continue;
    const small = box(n) && results.some(q => q.r) &&
      results.every(q => !q.r || box(n).height < q.r.height / 2);
    if (!small || !["FRAME", "GROUP"].includes(n.type) || !n.children.length ||
        !n.children.every(t => t.type === "TEXT")) {
      unexpected.push({ id: n.id, key: null });
      note.unclassified = true;
    }
  }

  // Расстояние между краями. Отрицательное значение означает наложение.
  function distance(a, b) {
    const dx = Math.max(a.x - b.right, b.x - a.right);
    const dy = Math.max(a.y - b.bottom, b.y - a.bottom);
    return dx < 0 && dy < 0 ? Math.max(dx, dy) : Math.hypot(Math.max(0, dx), Math.max(0, dy));
  }

  function checkLinks({ row, r, block }) {
    const issues = new Set();
    if (row.parentKey !== undefined) {
      const parents = results.filter(q => q.row.key === row.parentKey);
      const p = parents[0];
      if (!row.parentKey || parents.length !== 1 || !p.r || p.row === row || !r) {
        issues.add("parent_unresolved");
      } else {
        if (block.y < p.block.bottom - 0.5) issues.add("state_not_below");
        const overlap = Math.min(block.right, p.block.right) - Math.max(block.x, p.block.x);
        if (overlap <= Math.min(r.width, p.r.width) / 2) issues.add("state_wrong_column");
      }
    }
    for (const id of new Set(byId.get(row.id).noteIds || [])) {
      const note = notes.get(id);
      const n = note.node;
      if (note.count !== 1 || note.unclassified) issues.add("note_ambiguous");
      if (!n) { issues.add("note_missing"); continue; }
      if (note.unclassified) continue;
      const texts = (n.type === "TEXT" ? [n] : n.children).filter(readable).map(box);
      if (!texts.length) { issues.add("note_hidden"); continue; }
      row.noteCount++;
      if (!block) { issues.add("note_ambiguous"); continue; }
      // Поля фрейма могут скрывать большое расстояние до самого пояснения.
      const bounds = {
        x: Math.min(...texts.map(t => t.x)), y: Math.min(...texts.map(t => t.y)),
        right: Math.max(...texts.map(t => t.x + t.width)),
        bottom: Math.max(...texts.map(t => t.y + t.height))
      };
      const own = distance(block, bounds);
      const other = Math.min(...results.filter(q => q.row !== row && q.block)
        .map(q => distance(q.block, bounds)));
      if (Math.min(own, other) < -0.5) issues.add("note_overlap");
      if (own > 64) issues.add("note_far");
      if (other < own - 0.5) issues.add("note_nearer_other");
      else if (Math.abs(other - own) <= 0.5) issues.add("note_ambiguous");
    }
    row.linkageIssues = Array.from(issues);
  }

  for (const item of results) {
    checkLinks(item);
    const { row, r, top } = item;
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
