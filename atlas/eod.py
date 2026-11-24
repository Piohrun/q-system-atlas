"""Describe the operands of native q partition-save helpers without evaluating them."""
from .analyze import literal_file_path, regular_symbol
from .index import labels

ROLES = {
    ".Q.dpft": ("directory", "partition", "sort_field", "table"),
    ".Q.dpt": ("directory", "partition", "table"),
    ".Q.dpfts": ("directory", "partition", "sort_field", "table", "enum_domain"),
    ".Q.dpts": ("directory", "partition", "table", "enum_domain"),
    ".Q.hdpf": ("notification", "directory", "partition", "sort_field"),
}
SCOPE = ("These source expressions identify possible partition saves. The actual table binding, physical root, "
         "persisted fields, row order, file changes and success depend on the q process and its filesystem.")


def operand(source, node):
    from .lineage import position, unparen
    if node is None:
        return {"form": "open projection slot"}
    value = unparen(node)
    text = source.text(node)
    result = dict(expression=text[:200], truncated=len(text)>200, form="runtime expression", **position(node))
    if (path := literal_file_path(value)) is not None:
        result.update(form="literal file handle", literal=path, address="absolute" if path.startswith("/") else "relative")
    elif (symbol := regular_symbol(value)) is not None:
        result.update(form="literal symbol", literal=symbol)
    elif value.tag in {"number","temporal"}:
        result.update(form="literal partition value", literal=source.text(value))
    elif value.tag=="table_definition":
        result["form"]="literal table value"
    elif text=="`::":
        result["form"]="literal local notification operand"
    return result


def fact(source, operator, node, args):
    from .lineage import position
    name = source.text(operator)
    roles = ROLES[name]
    if len(args) > len(roles):
        form = "unsupported arity"
    elif len(args) < len(roles) or any(a is None for a in args):
        form = "partial application"
    else:
        form = "fully supplied bracket expression"
    parameters = {role:operand(source, args[i] if i<len(args) else None) for i,role in enumerate(roles)}
    details = dict(helper=name, form=form, operands=parameters, supplied_slots=len(args), statement=position(node))
    if name==".Q.hdpf":
        details["table_selection"]="runtime root-table selection"
        details["additional_effects"]="The native helper can clear in-memory tables and request an HDB reload."
    else:
        details["table_selection"]="one table name supplied by argument"
    if "enum_domain" not in parameters:
        details["default_enum_domain"]="sym"
    return dict(kind="partition-save-source",target=name,eod=details,**position(operator))


def attach_function_guards(source, body, facts):
    """Reuse q's conditional paths for indexed helper sites, including untaken constant arms."""
    from .analyze import field, parts
    from .startup_facts import conditional_paths, inactive
    pending={(f["line"],f["column"]):f for f in facts if "eod" in f}
    if not pending:
        return
    def visit(node, guards):
        op=field(node,"function") if node.tag=="func_app" else None
        if op is not None:
            key=int(op.get("srow"))+1,int(op.get("scol"))+1
            if key in pending and guards:
                pending[key]["guards"]=guards
                if inactive(guards):
                    pending[key]["eod"]["inactive_branch"]=True
            args=field(node,"parameters")
            branches=conditional_paths(source,source.text(op),parts(args)) if args is not None else None
            if branches is not None:
                for child, conditions, _ in branches:
                    visit(child,[*guards,*conditions])
                return
        for child in node:
            visit(child,guards)
    visit(body,[])


def sites(snapshot, target=None):
    result = []
    declarations = {name: set() for name in ROLES}
    for name in ROLES:
        declarations[name].update(d["path"] for d in snapshot.groups.get(name, ()))
    for path, name in (*snapshot.runtime_bindings, *snapshot.duplicates):
        if name in ROLES:
            declarations[name].add(path)
    for path, statements in snapshot.top_level.items():
        for item in statements:
            if (name := item.get("literal_binding")) in ROLES:
                declarations[name].add(path)
            for fact in item.get("startup_facts", ()):
                if fact["kind"] == "replace-binding-by-name" and fact["target"] in ROLES:
                    declarations[fact["target"]].add(path)
    scoped = {name: [(p, labels(p, snapshot.config.get("processes", {}))) for p in sorted(paths)]
              for name, paths in declarations.items()}
    def collect(path, owner, processes, facts, phase):
        for item in facts:
            detail=item.get("eod")
            if not detail:
                continue
            keys={owner,path,detail["helper"]}
            for arg in detail["operands"].values():
                keys.update(arg.get(k) for k in ("literal","expression"))
            if target is not None and target not in keys:
                continue
            row=dict(detail,function=owner,path=path,processes=processes,phase=phase,blob=snapshot.blobs.get(path),
                     source_sha256=snapshot.hashes.get(path),**{k:item[k] for k in ("line","column","end_line","end_column")})
            alternatives = [p for p, roles in scoped[detail["helper"]]
                            if not roles or not processes or not set(processes).isdisjoint(roles)]
            if alternatives:
                row["binding_note"]="The examined source can replace this helper name in a compatible process."
                row["binding_paths"]=alternatives
            for k in ("guards","iterator_path"):
                if k in item:
                    row[k]=item[k]
            result.append(row)
    for definition in snapshot.definitions.values():
        p,owner,scopes=definition["path"],definition["name"],definition["processes"]
        collect(p,owner,scopes,definition["facts"],"function body")
        for arg in definition.get("construction_inputs",()):
            collect(p,owner,scopes,arg["facts"],"projection construction")
    for p,statements in snapshot.top_level.items():
        scopes=labels(p,snapshot.config.get("processes", {}))
        for st in statements:
            collect(p,"<top level>",scopes,st.get("startup_facts",()),"script load")
            if "lazy_view" in st:
                collect(p,st["lazy_view"],scopes,st.get("view_facts",()),"view evaluation")
    return sorted(result,key=lambda s:(s["path"],s["line"],s["column"],s["function"]))


def summary(site):
    args = " · ".join(k+"="+v.get("expression","(open)") for k,v in site["operands"].items())
    return f'{site["path"]}:{site["line"]}:{site["column"]} {site["function"]} · {site["helper"]} · {site["form"]} · {args}'
