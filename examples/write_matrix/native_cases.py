"""Independent expected returns and business-table changes for the fixed in-memory q calls."""
from copy import deepcopy


def table(values):
    return [{"v": value} for value in values]


VALUES = table([1, 2, 3])
OTHER = table([10, 2, 30])
EVENTS = [{"sym":"A","time":1}, {"sym":"A","time":3}]
QUOTES = [{"sym":"A","time":0,"v":7},{"sym":"A","time":2,"v":8}]
BASE = dict(target=VALUES, other=OTHER, alias=VALUES, rootbook=VALUES, events=EVENTS, quotes=QUOTES)


def cases():
    result = []

    def add(name, family, trial, expr, kind, returned, *, changed=None, prepare="", initial=None, invoked=True):
        before = dict(deepcopy(BASE), **(initial or {}))
        after = dict(deepcopy(before), **(changed or {}))
        result.append(dict(function=".wm."+name, family=family, trial=trial, expression=expr, prepare=prepare,
                           invoked=invoked, before=before, after=after,
                           returned=dict(status="error" if kind is None else "ok",qtype=kind,value=returned)))

    for suffix, value, other in (("Update",table([2,3,4]),table([11,3,31])),
                                 ("Delete",table([1,3]),table([10,30]))):
        for prefix, style in (("literal","template"),("functionalNamed","functional")):
            fn=prefix+suffix
            add(fn,style+" "+suffix.lower(),"qualified literal",f".wm.{fn}[]",-11,".wm.target",changed={"target":value})
        for prefix, style in (("arg","template"),("functional","functional")):
            fn=prefix+suffix
            add(fn,style+" "+suffix.lower(),"argument table",f".wm.{fn}[.wm.target]",98,value)
            add(fn,style+" "+suffix.lower(),"argument symbol",f".wm.{fn}[`.wm.target]",-11,".wm.target",changed={"target":value})
        fn="alias"+suffix
        add(fn,"template "+suffix.lower(),"global holds table",f".wm.{fn}[]",98,value)
        add(fn,"template "+suffix.lower(),"global holds symbol",f".wm.{fn}[]",-11,".wm.other",
            prepare=".wm.alias:`.wm.other;",initial={"alias":".wm.other"},changed={"other":other})
        fn="value"+suffix
        add(fn,"template "+suffix.lower(),"inline table",f".wm.{fn}[]",98,value)
    add("bareTable","template update","global holds table",".wm.bareTable[]",98,table([2,3,4]))
    add("bareTable","template update","global holds symbol",".wm.bareTable[]",-11,".wm.other",
        prepare=".wm.target:`.wm.other;",initial={"target":".wm.other"},changed={"other":table([11,3,31])})
    add("relativeName","template update","root invocation",".wm.relativeName[]",-11,"rootbook",changed={"rootbook":table([2,3,4])})
    add("neverCalled","control flow","definition loaded only","`skipped",-11,"skipped",invoked=False)
    add("guard","control flow","false guard",".wm.guard[0b]",-7,23)
    add("guard","control flow","true guard",".wm.guard[1b]",-7,23,changed={"target":table([2,3,4])})
    for name, fn, kind, returned in (("insert","namedInsert",7,[3]),("upsert","namedUpsert",-11,".wm.target")):
        grown=table([1,2,3,4])
        add(fn,name,"qualified literal",f".wm.{fn}[]",kind,returned,changed={"target":grown})
        arg="arg"+name.capitalize()
        add(arg,name,"argument symbol",f".wm.{arg}[`.wm.target]",kind,returned,changed={"target":grown})
        add(arg,name,"argument table",f".wm.{arg}[.wm.target]",98 if name=="upsert" else None,
            grown if name=="upsert" else "type")
    joined=[dict(row,v=val) for row,val in zip(EVENTS,[7,8])]
    add("asofNamed","as-of join","this q version",".wm.asofNamed[]",-11,".wm.events",changed={"events":joined})
    add("invalidFunctionalDelete","functional delete","invalid general-empty delete spec",".wm.invalidFunctionalDelete[]",None,"type")
    return result
