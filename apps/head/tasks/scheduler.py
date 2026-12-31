"""Schedule validated head and material tasks inside the isolated Python worker."""
from collections import defaultdict
from time import monotonic


def execute(host, nodes, links, roots, target, emit):
    """Compute each requested port once, preserving link order and branch selection."""
    inputs = defaultdict(dict)
    follow = defaultdict(list)
    for wire in links:
        src, dst = wire["from"], wire["to"]
        port = (src["node"], src["key"])
        if dst["key"] == "exec":
            follow[port].append((dst["node"], wire["id"]))
        else:
            inputs[dst["node"]][dst["key"]] = (*port, wire["id"])

    complete = {}
    active = set()

    def resolve(key, via):
        if key in complete:
            return
        if key in active:
            raise ValueError("检测到循环依赖")
        active.add(key)
        node = nodes[key]
        bindings = {}
        for pin, (source, slot, wire) in inputs[key].items():
            resolve(source, wire)
            if slot not in host.results[source]:
                raise ValueError("缺少上游输出 " + slot)
            bindings[pin] = (source, slot)
        if node["type"] != "start":
            emit(event="start", id=key, title=node["title"], link=via)
            before = monotonic()
            views, blocked = host.invoke(node, bindings)
            emit(event="finish", id=key, views=views, blocked=blocked,
                 ms=round((monotonic() - before) * 1000))
        complete[key] = None
        active.remove(key)

    starts = [k for k, n in nodes.items() if n["type"] == "start"]
    if target or not starts:
        for key in ([target] if target else roots):
            resolve(key, None)
    else:
        # Only explicit execution wires advance control flow. Resolving a data
        # dependency alone must never start an unrelated generation request.
        stack = [(key, None) for key in reversed(starts)]
        expanded = set()
        while stack:
            key, via = stack.pop()
            if key in expanded:
                continue
            expanded.add(key)
            resolve(key, via)
            port = "exec"
            if nodes[key]["type"] == "branch":
                port = "true" if host.results[key]["bool"] else "false"
            stack.extend(reversed(follow[key, port]))
    emit(event="done", activated=list(complete))
