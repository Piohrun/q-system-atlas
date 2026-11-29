"""Source candidates for ordinary resQ declarations in immutable, reviewed q blobs."""
from hashlib import md5
import json
import re

from .analyze import Source, analyze_file, field, line, local_names, parts, regular_symbol

# resQ's documented 2.x assertion exports. Unknown helpers remain unclassified.
DYADIC = set("""must musteq mustEqual mustmatch mustne mustNotEqual mustlt mustLessThan mustgt
mustGreaterThan mustlike mustin mustnin mustnmatch mustwithin mustthrow mustnotthrow mustmatchignoringorder
mustMatchIgnoringOrder mustincludecols mustmatchs mustMatchSnapshot mustmatchst mustMatchTextSnapshot
mustBeFasterThan mustAllocLessThan mustHaveBeenCalledWith""".split())
ASSERTIONS = DYADIC | {"mustdelta"}
CASES = {"should": 2, "it": 2, "shouldEach": 3}
MAX_FILE = 256 * 1024
MAX_TOTAL = 2 * 1024 * 1024
MAX_CASES = 4096
MAX_SITES = 64
MAX_EXECUTIONS = 4096
MAX_REPORT_SITES = 8192
# resQ keeps one test-identity algorithm and one documented DSL for a major release
# line and names the algorithm in its execution manifest. The frozen case-source
# corpus produced identical identities and declaration lines on 2.3.0 and 2.4.1.
SUPPORTED_RELEASE = re.compile(r"2\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:[-+][0-9A-Za-z.+-]+)?")
IDENTITY_ALGORITHM = "resq-test-case-id-v3"


def dsl_word(text, shadows):
    if text in shadows:
        return None
    for prefix in (".tst.dsl.", ".tst."):
        if text.startswith(prefix):
            return text[len(prefix):]
    return text


def literal(source, node):
    if node is None:
        return None
    if node.tag == "symbol":
        return regular_symbol(node)
    if node.tag in {"string", "char"}:
        raw = source.text(node)
        # JSON and q agree on these escapes. Other q escapes need an independent decoder.
        if not re.search(r'\\[^"\\nrt]', raw):
            try:
                return json.loads(raw)
            except ValueError:
                return None
    return None


def application(node):
    """Unwrap the supported bracket and trailing-lambda spellings without evaluating q."""
    if node is None or node.tag != "func_app":
        return None, []
    op = field(node, "function")
    bracket = field(node, "parameters")
    if bracket is not None:
        return op, parts(bracket)
    arg = field(node, "parameter1")
    if arg is not None and arg.tag == "func_definition":
        if op is not None and op.tag == "func_app" and field(op, "parameters") is not None:
            return field(op, "function"), [*parts(field(op, "parameters")), arg]
        return op, [arg]
    return None, []


def site(node):
    return dict(line=line(node), column=int(node.attrib["scol"])+1,
                end_line=int(node.attrib["erow"])+1, end_column=int(node.attrib["ecol"])+1)


def assertion_sites(source, fn, outer):
    result = []
    def visit(node, parent, shadows, contexts):
        if len(result) > MAX_SITES or node.tag in {"sql_expression", "table_definition"}:
            return
        if node.tag == "func_definition":
            body = field(node, "body")
            if body is not None:
                bound = shadows | local_names(source, body, field(node,"parameters"))
                nested = contexts if node is fn else [*contexts, "nested function body"]
                visit(body, None, bound, nested)
            return
        if node.tag == "func_app":
            op = field(node,"function")
            word = dsl_word(source.text(op), shadows) if op is not None and op.tag=="variable" else None
            bracket = field(node,"parameters")
            args = parts(bracket) if bracket is not None else []
            full = word in ASSERTIONS and len(args)==(3 if word=="mustdelta" else 2) and all(a is not None for a in args)
            # In unprocessed source the q grammar sees "a musteq b" as a[musteq[b]].
            # resQ binds this infix token using the actual argument on its left.
            left = field(parent,"function") if parent is not None else None
            infix = (word in DYADIC and bracket is None and field(node,"parameter1") is not None and
                     left is not None and left.tag not in {"built_in_func","assignment_func"} and
                     field(parent,"parameter1") is node and field(parent,"parameter2") is None)
            if full or infix:
                expression = parent if infix else node
                raw = source.text(expression)
                result.append(dict(name=source.text(op), expression=raw[:240], excerpt_truncated=len(raw)>240,
                                   context=contexts, **site(op)))
            control = source.text(op)
            if bracket is not None and control in {"if","while","do","$"}:
                for j,arg in enumerate(args):
                    if arg is not None:
                        visit(arg, bracket, shadows, [*contexts,"conditional or repeated expression"] if j else contexts)
                return
        for child in node:
            visit(child,node,shadows,contexts)
    visit(fn,None,outer,[])
    return result[:MAX_SITES], len(result)>MAX_SITES


def declarations(original, library):
    # The resQ loader evaluates assembled test text, including a column-zero closing brace.
    # The script grammar requires an indented continuation. Pad only isolated closing
    # braces on non-continued string lines and translate all resulting byte columns back.
    rows = original.split(b"\n")
    padded = set()
    for i,row in enumerate(rows):
        if re.fullmatch(rb"};?[ \t\r]*",row):
            padded.add(i)
    if padded:
        # An open quote crossing a physical line would make a brace inside text ambiguous.
        # q does not use multi-line bare strings in the supported declaration adapter.
        for row in rows:
            if len(re.findall(rb'(?<!\\)(?:\\\\)*"',row))%2:
                return {"reason":"Multiline or ambiguous q string in the resQ source."}
    data = b"\n".join((b" "+row if i in padded else row) for i,row in enumerate(rows))
    def extract(_, root):
        for node in root.iter():
            for row_key,col_key in (("srow","scol"),("erow","ecol")):
                if int(node.attrib[row_key]) in padded:
                    node.attrib[col_key]=str(max(0,int(node.attrib[col_key])-1))
        source = Source(original)
        found = []
        top = local_names(source,root,None)
        pending = list(root)
        while pending:
            node = pending.pop()
            if node.tag in {"func_definition","sql_expression","table_definition"}:
                continue
            lhs = field(node,"parameter1")
            if lhs is not None and lhs.tag=="variable" and source.text(field(node,"function")) in {":","::"}:
                top.add(source.text(lhs))
            pending.extend(node)
        def collect(suite,fn,shadows,depth):
            if depth>32 or len(found)>MAX_CASES:
                raise ValueError("The source exceeded the supported declaration limit.")
            body=field(fn,"body")
            if body is None: return
            bound=shadows | local_names(source,body,field(fn,"parameters"))
            for statement in body:
                op,args=application(statement)
                if op is None or op.tag!="variable" or not args or args[-1] is None or args[-1].tag!="func_definition":
                    continue
                word=dsl_word(source.text(op),bound)
                if word=="alt" and len(args)==1:
                    collect(suite,args[-1],bound,depth+1)
                if word in CASES and len(args)==CASES[word] and all(a is not None for a in args):
                    assertions,more=assertion_sites(source,args[-1],bound)
                    found.append(dict(suite=suite,title=literal(source,args[0]),constructor=word,
                                      assertions=assertions,assertions_truncated=more,**site(op)))
        for statement in root:
            if statement.tag!="progn": continue
            for item in statement:
                op,args=application(item)
                if op is None or op.tag!="variable" or len(args)!=2 or args[-1] is None or args[-1].tag!="func_definition":
                    continue
                name=source.text(op)
                if name in {".tst.desc",".tst.describe","describe"} and name not in top:
                    collect(literal(source,args[0]),args[-1],top,0)
        if len(found)>MAX_CASES:
            raise ValueError("The source exceeded the supported declaration limit.")
        return {"declarations":found}
    try:
        parsed=analyze_file(data,library,extractor=extract)
    except (ValueError, RecursionError):
        return {"reason":"The source exceeded the supported resQ declaration structure."}
    if "declarations" not in parsed:
        return {"reason":"The q grammar could not verify the resQ declaration structure."}
    return parsed


def unsupported_framework(info):
    """Explain why a report lies outside the resQ identity contract checked here."""
    version = info.get("framework_version")
    if not isinstance(version, str) or not SUPPORTED_RELEASE.fullmatch(version):
        return "The resQ source identity and DSL are checked for resQ 2.x reports. This report names another release line."
    algorithm = info.get("identity_algorithm")
    if algorithm is not None and algorithm != IDENTITY_ALGORITHM:
        return f"The report declares a test identity algorithm other than {IDENTITY_ALGORITHM}."
    return None


def check_parent_id(path, suite, title, info):
    # resQ 2.x's published non-security identity (v3) uses byte counts and the
    # literal title of the parent declaration, before formatting case numbers.
    def frame(tag, value):
        return b"(%d:%s:%d:%s)" % (len(tag),tag,len(value),value)
    payload = b"".join(frame(key,value.encode("utf-8")) for key,value in
                       ((b"file",path),(b"suite",suite),(b"description",title)))
    digest = md5(frame(b"resq-test-id-v3",payload),usedforsecurity=False).hexdigest()
    return info["test_id"]=="test_"+digest


def match(info, model, path=None):
    if "reason" in model:
        return {"state":"withheld","reason":model["reason"]}
    if info.get("invalid_line"):
        return {"state":"withheld","reason":"The reported declaration line is invalid."}
    suite,title=info["suite"],info["description"]
    if info.get("kind") not in {None, "test", "case"}:
        return {"state":"withheld","reason":"This resQ declaration kind is outside the supported source forms."}
    declarative=info["parameter_case"]
    if declarative:
        suffix=re.fullmatch(r"(.+) \[case [1-9][0-9]*\]",title)
        if not suffix:
            return {"state":"withheld","reason":"Unsupported declarative case title."}
        title=suffix[1]
    if path is not None:
        if reason := unsupported_framework(info):
            return {"state":"withheld","reason":reason}
        if not check_parent_id(path,suite,title,info):
            return {"state":"withheld","reason":"The reported parent test ID disagrees with the resQ v3 file, suite and title identity."}
    source=[d for d in model["declarations"] if d["suite"]==suite and d["title"] is not None]
    rows=[d for d in source if (d["constructor"]=="shouldEach")==declarative]
    suffix=re.fullmatch(r"(.+) \(([2-9]|[1-9][0-9]+)\)",title)
    def compatible(row):
        if row["title"]==title:
            return True
        return bool(suffix and row["title"]==suffix[1] and
                    any(d["title"]==row["title"] and d["line"]<row["line"] for d in source))
    candidates=[d for d in rows if compatible(d)]
    at=info.get("line")
    if at:
        candidates=[d for d in candidates if d["line"]==at]
    elif any(d["suite"] in {None,suite} and (d["suite"] is None or d["title"] is None) for d in model["declarations"]):
        return {"state":"withheld","reason":"A computed declaration could share this identity; a matching reported line is needed."}
    elif suffix and any(d["title"]==suffix[1] for d in source):
        return {"state":"withheld","reason":"Repeated title needs a matching reported declaration line."}
    if len(candidates)!=1:
        return {"state":"withheld","reason":("Multiple literal declarations match the reported case." if candidates else
                                             "No unique literal declaration agrees with the reported file, suite, title and supplied line.")}
    row=candidates[0]
    return dict(state="candidate", basis="reported declaration line and literal identity" if at else "unique supported literal file, suite and case title",
                declaration={k:v for k,v in row.items() if k not in {"assertions","assertions_truncated"}},
                assertions=row["assertions"],assertions_truncated=row["assertions_truncated"])


def attach(plan, snapshots, evidence, library):
    """Attach to referenced resQ executions only. Use one bounded parse per distinct blob."""
    cached={}
    remaining=MAX_TOTAL
    for side,snap in zip(("base","head"),snapshots):
        run=evidence.get(side) or {}
        reported={t["id"]:t["resq_source"] for t in run.get("tests",[]) if "resq_source" in t}
        scanned = 0
        remaining_sites = MAX_REPORT_SITES
        for test in plan["runs"][side]["tests"]:
            info=reported.get(test["id"])
            if not info: continue
            path=test["file"]
            oid=snap.blobs.get(path)
            receipt=dict(blob=oid,sha256=snap.hashes.get(path),reported_line=info.get("line"),
                         reported_assertions=info.get("asserts_run"))
            if run.get("revision_binding") not in {"resq-commit","ci-commit"}:
                result=dict(state="withheld",reason="The run does not identify a clean matching commit.")
            elif scanned >= MAX_EXECUTIONS:
                result=dict(state="withheld",reason="The run exceeded the test source execution budget.")
            elif not oid or path in snap.unreadable or path in snap.partial_sources:
                result=dict(state="withheld",reason="The complete test source is unavailable at this revision.")
            else:
                scanned += 1
                if oid not in cached:
                    data="\n".join(snap.source_lines[path]).encode("utf-8")
                    if len(data)>min(MAX_FILE,remaining):
                        cached[oid]={"reason":"Test source exceeded the declaration scan byte budget."}
                    else:
                        remaining-=len(data)
                        cached[oid]=declarations(data,library)
                # resQ hashed the path it reported, which a subdirectory run writes relative to that directory.
                result=match(info,cached[oid],info.get("reported_file",path))
                if result["state"]=="candidate":
                    sites=result["assertions"]
                    if len(sites)>remaining_sites:
                        result["assertions"]=sites[:remaining_sites]
                        result["assertions_truncated"]=True
                    remaining_sites-=len(result["assertions"])
            test["case_source"]=dict(receipt,**result)
