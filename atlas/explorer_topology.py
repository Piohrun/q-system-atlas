"""Process-scoped declarations and source positions for the offline process map."""
from .deployment import _identity
from .index import APPLICATION_KINDS


def source_topology(snapshot, functions):
    mappings = snapshot.config.get("deployment", {}).get("ipc_aliases", {})
    declarations = {}
    for process, bindings in sorted(mappings.items()):
        for name, peer in sorted(bindings.items()):
            key = process, name
            identity = _identity(("ipc_aliases", process, name))
            declarations[key] = dict(process=process, peer=peer, binding=name,
                                     pointer=identity["pointer"], sites=[])
    gaps = []
    for owner in functions:
        groups = [("function body", owner["facts"])]
        groups.extend((part["phase"], part["facts"]) for part in owner.get("construction_inputs", ()))
        for phase, facts in groups:
            for fact in facts:
                asynchronous = fact["kind"] == "unresolved-peer"
                if not asynchronous and (not declarations or fact["kind"] not in APPLICATION_KINDS):
                    continue
                binding = fact.get("peer_binding") if asynchronous else fact["target"]
                for process in owner["processes"] or (None,):
                    route = declarations.get((process, binding))
                    if route is None and not asynchronous:
                        continue
                    site = dict(owner=owner["id"], line=fact["line"], column=fact["column"], phase=phase)
                    if fact.get("inactive_branch"):
                        site["inactive_branch"] = True
                    if route is not None:
                        site["role"] = "possible asynchronous send" if asynchronous else "application or lookup"
                        route["sites"].append(site)
                    else:
                        reason = ("No declared process covers this file." if process is None else
                                  "The handle is local or computed." if not binding else
                                  "This process has no alias for the handle.")
                        gaps.append(dict(site, process=process, expression=fact["target"], reason=reason))
    return dict(aliases=list(declarations.values()), unresolved_handles=gaps)
