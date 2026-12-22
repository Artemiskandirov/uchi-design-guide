"""Сверить независимый перечень операций с планом. Вызывается из check_coverage."""

from collections import Counter

if __package__:
    from . import check_layout as layout
else:
    import check_layout as layout


# Для любого входа требуется решение о получении данных, даже у локального экрана.
REQUIRED = {
    "read": ("loading", "skeleton", "empty", "offline", "error", "partial", "retry", "refresh"),
    "write": ("pending", "success", "offline", "error", "retry", "duplicate", "back"),
    "action": ("result", "back"),
}


def text(value):
    return isinstance(value, str) and bool(value.strip())


def explained(value):
    return text(value) and value.strip().casefold().rstrip(".") not in {
        "?", "—", "-", "n/a", "нет", "не знаю", "неизвестно", "неприменимо",
        "не применимо", "не нужно", "todo", "tbd", "unknown", "",
    }


def inspect_scenario(scenario, planned, *, before=False, unverified=()):
    """План и перечень операций берутся из задания. Названия и пояснения не выводим."""
    issues = []
    direct = "planned" if before else "shown"
    counts = {"expected": 0, direct: 0, "reused": 0, "excluded": 0, "unresolved": 0}
    if not isinstance(scenario, dict) or not scenario:
        return {"issues": [{"issue": "missing_scenario"}], "states": counts}

    def flag(code, **where):
        issues.append({"issue": code, **where})

    def known(key):
        return text(key) and key in planned

    start = scenario.get("start")
    if not known(start):
        flag("missing_start")
    if not known(scenario.get("result")):
        flag("missing_result")
    if scenario.get("templateBefore") != "6:10":
        flag("template_not_opened")
    if not before and scenario.get("templateAfter") is not True:
        flag("template_not_compared")

    layouts, windows = scenario.get("layouts"), scenario.get("windows")
    if not isinstance(layouts, list) or not layouts or not all(text(k) for k in layouts):
        flag("missing_layouts")
        layouts = []
    if start not in layouts:
        flag("start_layout_missing")
    if len(set(layouts)) != len(layouts):
        flag("duplicate_layout")
    if not isinstance(windows, list) or not all(layout.size(w) for w in windows):
        flag("unknown_windows")
        windows = []
    if len({tuple(w) for w in windows}) != len(windows):
        flag("duplicate_window")

    variants = Counter()
    for i, (key, item) in enumerate(planned.items(), 1):
        if not item.get("base"):
            flag("unknown_window", plan=i)
        if item.get("caption_required", True) is not True:
            flag("caption_required", plan=i)
        if "parentKey" in item:
            owner = item["parentKey"]
            if not known(owner) or key == owner:
                flag("unknown_parent", plan=i)
            elif item.get("base") != planned[owner].get("base"):
                flag("state_window", plan=i)
        if "adaptiveOf" in item:
            anchor = item["adaptiveOf"]
            if anchor not in layouts or key == anchor or "parentKey" in item:
                flag("unknown_adaptive_owner", plan=i)
            elif item.get("base") not in windows:
                flag("undeclared_window", plan=i)
            elif item.get("base"):
                variants[anchor, tuple(item["base"])] += 1

    for pos, anchor in enumerate(layouts, 1):
        if not known(anchor) or "adaptiveOf" in planned[anchor]:
            flag("missing_layout_screen", layout=pos)
            continue
        for wi, size in enumerate(windows, 1):
            if planned[anchor].get("base") == size:
                continue
            n = variants[anchor, tuple(size)]
            if n != 1:
                flag("missing_adaptive" if not n else "duplicate_adaptive", layout=pos, window=wi)

    ops = scenario.get("operations")
    states = scenario.get("states")
    if not isinstance(ops, dict) or "entry" in ops or not all(text(k) for k in ops):
        flag("invalid_operations")
        ops = {}
    ops = {"entry": {"kind": "read", "step": start}, **ops}
    if not isinstance(states, dict):
        flag("missing_matrix")
        states = {}
    if set(states) - set(ops):
        flag("unmatched_operation")
    failure_uses = {}
    for oi, (name, operation) in enumerate(ops.items(), 1):
        if not isinstance(operation, dict) or not text(operation.get("kind")) or operation["kind"] not in REQUIRED:
            flag("unknown_operation", operation=oi)
            continue
        kind, step = operation["kind"], operation.get("step")
        if not known(step):
            flag("missing_step", operation=oi)
        elif planned[step].get("layout", step) not in layouts:
            flag("operation_layout_missing", operation=oi)
        decisions = states.get(name)
        if not isinstance(decisions, dict):
            flag("missing_operation_states", operation=oi)
            decisions = {}
        if set(decisions) - set(REQUIRED[kind]):
            flag("unknown_state", operation=oi)
        for state in REQUIRED[kind]:
            counts["expected"] += 1
            item = decisions.get(state)
            problem = "missing_state"
            target = item.get("ref") if isinstance(item, dict) else item
            if known(target) and state in ("offline", "error"):
                previous = failure_uses.setdefault(target, kind)
                if previous != kind:
                    flag("read_write_error_reused", operation=oi, state=state)
                    counts["unresolved"] += 1
                    continue
            if known(target) and target in unverified:
                flag("state_unverified", operation=oi, state=state)
                counts["unresolved"] += 1
                continue
            if text(item):
                if not known(item):
                    problem = "state_not_planned"
                elif state in ("loading", "skeleton", "empty", "offline", "error", "partial",
                               "refresh", "pending") and planned[item].get("parentKey") != step:
                    problem = "state_wrong_step"
                else:
                    counts[direct] += 1
                    continue
            elif isinstance(item, dict):
                if set(item) == {"ref", "note"} and known(item["ref"]) and explained(item["note"]):
                    counts["reused"] += 1
                    continue
                if set(item) == {"na"} and explained(item["na"]) and state not in ("success", "result"):
                    counts["excluded"] += 1
                    continue
                problem = "needs_answer" if "ask" in item else "unsupported_decision"
            flag(problem, operation=oi, state=state)
            counts["unresolved"] += 1
    return {"issues": issues, "states": counts}
