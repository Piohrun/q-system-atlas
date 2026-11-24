"use strict";
const atlasProcessMap = (() => {
  const cached = new WeakMap();
  const PAGE = 8;
  const modes = ["declared", "observed", "gaps", "processes"];
  const names = {declared: "Declared aliases", observed: "Observed routes", gaps: "Evidence gaps", processes: "Processes"};

  function inventory(db) {
    if (cached.has(db)) return cached.get(db);
    const rt = db.runtime;
    const data = {
      declared: db.ipc_topology.aliases,
      observed: [],
      gaps: db.ipc_topology.unresolved_handles.map(site => ({type:"source", site})),
      processes: [],
      sources: new Map(),
      firstEvent: new Map(),
      roleIndex: new Map(),
      directions: [],
    };
    for (const [index, p] of db.processes.entries()) {
      if (!p.unassigned) {
        data.processes.push({type:"declared", name:p.name, index, namespaces:p.namespaces.length});
        data.roleIndex.set(p.name,index);
      }
    }
    const byEndpoints=new Map();
    for (const [index,alias] of data.declared.entries()) {
      const key=JSON.stringify([alias.process,alias.peer]);
      if (!byEndpoints.has(key)) byEndpoints.set(key,{sender:alias.process,recipient:alias.peer,aliases:[]});
      byEndpoints.get(key).aliases.push(index);
    }
    data.directions=Array.from(byEndpoints.values());
    if (rt) {
      for (const source of rt.sources) data.sources.set(source.id, source);
      const eventByInstance = new Map();
      const paired = new Set();
      const routes = new Map();
      for (const p of rt.processes) {
        data.processes.push({type:"recorded", name:p.label, instance:p.id, process:p});
        eventByInstance.set(p.id, new Map());
        if (!p.complete || p.missing || p.dropped) data.gaps.push({type:"stream", process:p});
      }
      for (const [i, e] of rt.events.entries()) {
        eventByInstance.get(e.process).set(e.seq, i);
        if (!data.firstEvent.has(e.process)) data.firstEvent.set(e.process, i);
      }
      for (const msg of rt.deliveries) {
        const key = JSON.stringify([msg.sender, msg.recipient]);
        if (!routes.has(key)) routes.set(key, {sender:msg.sender, recipient:msg.recipient, messages:[]});
        const send = eventByInstance.get(msg.sender).get(msg.send_seq);
        const receive = eventByInstance.get(msg.recipient).get(msg.receive_seq);
        paired.add(send);
        paired.add(receive);
        routes.get(key).messages.push({msg, send, receive});
      }
      data.observed = Array.from(routes.values());
      for (const [i, e] of rt.events.entries()) {
        if ((e.kind === "send" || e.kind === "receive") && !paired.has(i)) data.gaps.push({type:"event", event:e, index:i});
      }
    }
    cached.set(db, data);
    return data;
  }

  return function render(screen, db, parts, helpers, embedded) {
    const {el, a, fileLink, hasSourceBrowser} = helpers;
    const data = inventory(db);
    const initial = data.declared.length ? "declared" : data.observed.length ? "observed" :
      data.processes.length ? "processes" : data.gaps.length ? "gaps" : "declared";
    const mode = modes.includes(parts[0]) ? parts[0] : initial;
    const rows = data[mode];
    const route = (layer, page=0, index, detailPage=0) =>
      ["topology", layer, page, ...(index === undefined ? [] : [index, detailPage])].join("/");
    const integer = raw => /^\d+$/.test(raw || "") ? Number(raw) : 0;
    const directionCount=mode==="declared" ? data.directions.length : mode==="observed" ? data.observed.length : 0;
    const lastTextPage=Math.max(0,Math.ceil(rows.length/PAGE)-1);
    const number=Math.min(integer(parts[1]),Math.max(lastTextPage,Math.ceil(directionCount/6)-1));
    const textPage=Math.min(number,lastTextPage);
    const chosen = parts[2] === undefined ? null : /^\d+$/.test(parts[2]) ? Number(parts[2]) : -1;
    const root = el("section", undefined, "process-map");
    root.setAttribute("aria-label", "Process map");
    screen.append(root);
    const header = el("div", undefined, "pm-heading");
    header.append(el(embedded ? "h2" : "h1", "Process map"));
    if (embedded) header.append(a("Explore map", route(mode), "pm-more"));
    root.append(header);
    const tabs = el("nav", undefined, "pm-tabs");
    tabs.setAttribute("aria-label", "Process map evidence");
    for (const key of modes) {
      const link = a(names[key] + " (" + data[key].length + ")", route(key), "pm-tab");
      if (key === mode) link.setAttribute("aria-current", "true");
      tabs.append(link);
    }
    root.append(tabs);
    const trace = db.runtime;
    const descriptions = {
      declared:"Each arrow is a peer named in this revision’s .qatlas.json. Open an alias to inspect possible uses in q.",
      observed:trace ? "Reconciled sends and receives in " + trace.scenario + " · run " + trace.run_id + ". Endpoints are recorded process instances." :
        "A head trace supplies paired send and receive markers for one run.",
      gaps:"These source handles, unpaired markers and incomplete streams leave communication unconfirmed.",
      processes:"Declared roles group q source. Recorded instances belong to the selected run and retain their own identities.",
    };
    root.append(el("p", descriptions[mode], "pm-basis"));
    function pager(n, page, next, parent, size) {
      if (n <= size) return;
      const bar = el("nav", undefined, "pm-pagination");
      bar.setAttribute("aria-label", "Evidence pages");
      if (page > 0) bar.append(a("Previous", next(page-1)));
      bar.append(el("span", (page*size+1) + "–" + Math.min(n,(page+1)*size) + " of " + n));
      if ((page+1)*size<n) bar.append(a("Next", next(page+1)));
      parent.append(bar);
    }
    function cite(site) {
      const f = db.functions[site.owner];
      const location = f.path + ":" + site.line + ":" + site.column;
      const link = hasSourceBrowser ? fileLink(f.path, site.line, site.column) : a(location, "function/" + f.id + "/" + site.line + "/" + site.column);
      link.textContent = location;
      return link;
    }
    function eventLink(idx, word) {
      const e = trace.events[idx];
      return a(word + " " + e.process + " #" + e.seq, "at-event-" + idx);
    }
    function endpoint(idx, word) {
      const e = trace.events[idx];
      const source = data.sources.get(e.source);
      const label = el("span");
      label.append(eventLink(idx, word));
      if (hasSourceBrowser && source?.scope === "revision" && source.verified) {
        const link = fileLink(source.path, e.line);
        link.textContent = source.path + ":" + e.line;
        label.append(" (", link, ")");
      }
      return label;
    }
    const groupMatch = /^pair-(\d+)$/.exec(parts[2] || "");
    if (mode === "declared" && groupMatch) {
      const direction = data.directions[Number(groupMatch[1])];
      if (!direction) { root.append(el("p","This process pair is unavailable.","stale")); return; }
      root.append(a("Back to map",route(mode,number)),el("h2",direction.sender+" → "+direction.recipient));
      const items=direction.aliases;
      const ep=Math.min(integer(parts[3]),Math.ceil(items.length/PAGE)-1);
      const links=el("ul",undefined,"pm-evidence");
      for (const i of items.slice(ep*PAGE,(ep+1)*PAGE)) {
        const alias=data.declared[i], li=el("li");
        li.append(a(alias.binding,route(mode,number,i)),el("small",alias.sites.length+" source sites · .qatlas.json#"+alias.pointer));
        links.append(li);
      }
      root.append(links);
      pager(items.length,ep,p=>route(mode,number,parts[2],p),root,PAGE);
      return;
    }
    if (chosen !== null && (mode === "declared" || mode === "observed")) {
      const edge = rows[chosen];
      if (!edge) { root.append(el("p", "This route is unavailable in the current map.", "stale")); return; }
      root.append(a("Back to routes", route(mode, number)));
      const declared = mode === "declared";
      root.append(el("h2", declared ? edge.process + " → " + edge.peer : edge.sender + " → " + edge.recipient));
      const evidence = declared ? edge.sites : edge.messages;
      if (declared) {
        root.append(el("p", edge.binding + " · .qatlas.json#" + edge.pointer, "mono pm-pointer"));
        if (!evidence.length) root.append(el("p", "No supported source use matched this declared alias.", "hint"));
      }
      const ep = Math.min(integer(parts[3]), Math.max(0,Math.ceil(evidence.length/PAGE)-1));
      const detail = el("ul", undefined, "pm-evidence");
      for (const item of evidence.slice(ep*PAGE,(ep+1)*PAGE)) {
        const li = el("li");
        if (declared) {
          li.append(el("strong",item.role), document.createTextNode(" · " + db.functions[item.owner].name + " · " + item.phase + " · "), cite(item));
          if (item.inactive_branch) li.append(el("small","Literal inactive branch"));
        } else {
          const m = item.msg;
          li.append(el("strong", m.topic), document.createTextNode(" · message " + m.correlation +
            (m.connection ? " · connection " + m.connection : "")), el("br"),
            endpoint(item.send, "Send"), document.createTextNode(" → "), endpoint(item.receive,"Receive"));
        }
        detail.append(li);
      }
      root.append(detail);
      pager(evidence.length, ep, p => route(mode, number, chosen, p), root, PAGE);
      return;
    }
    const limit = embedded ? 3 : PAGE;
    const start = textPage*PAGE;
    const items = rows.slice(start, start+limit);
    if (!items.length) root.append(el("p", {
      declared:"No IPC aliases are declared at this revision.", observed:trace ? "This run has no reconciled deliveries." : "No head trace is attached.",
      gaps:"No unresolved handles, unmatched message markers or incomplete process streams are present in these inputs.",
      processes:"No process roles or recorded instances are available.",
    }[mode], "hint"));
    if (mode !== "gaps") {
      const nodes = new Map(), edges = [];
      function node(kind,name,display) {
        const key=JSON.stringify([kind,name]);
        if (!nodes.has(key)) {
          const declared=kind==="declared", event=data.firstEvent.get(name);
          const href=declared ? "architecture/"+data.roleIndex.get(name) : event===undefined ? "runtime" : "at-event-"+event;
          nodes.set(key,{key,href:"#"+href,label:name,caption:declared ? "Declared role" : "Recorded instance",
            title:(declared ? "Inspect declared process " : "Inspect recorded instance ")+name+(display && display!==name ? " · "+display : "")});
        }
        return key;
      }
      if (mode==="processes") {
        for (const p of items) node(p.type,p.type==="declared" ? p.name : p.instance,p.name);
      } else {
        const groups=mode==="declared" ? data.directions : data.observed;
        const size=embedded ? 3 : 6;
        const diagramPage=Math.min(number,Math.max(0,Math.ceil(groups.length/size)-1));
        for (const [i,g] of groups.slice(diagramPage*size,(diagramPage+1)*size).entries()) {
          const index=diagramPage*size+i, declared=mode==="declared";
          const label=declared ? g.aliases.length===1 ? data.declared[g.aliases[0]].binding : g.aliases.length+" aliases" :
            g.messages.length+(g.messages.length===1 ? " message" : " messages");
          const dest=declared ? g.aliases.length===1 ? g.aliases[0] : "pair-"+index : index;
          edges.push({from:node(mode,g.sender),to:node(mode,g.recipient),label,
            title:g.sender+" to "+g.recipient+", "+label+". Open evidence",href:"#"+route(mode,diagramPage,dest)});
        }
        if (!groups.length) {
          const kind=mode==="declared" ? "declared" : "recorded";
          for (const p of data.processes.filter(p=>p.type===kind).slice(0,limit)) node(kind,kind==="declared" ? p.name : p.instance,p.name);
        }
        if (groups.length>size) {
          const total=Math.ceil(groups.length/size);
          const controls=el("nav",undefined,"pm-pagination");
          controls.setAttribute("aria-label","Process diagram pages");
          if (!embedded && diagramPage>0) controls.append(a("Previous map page",route(mode,diagramPage-1)));
          controls.append(el("span","Directions "+(diagramPage*size+1)+"–"+Math.min(groups.length,(diagramPage+1)*size)+" of "+groups.length));
          if (embedded) controls.append(a("Open full map",route(mode)));
          else if (diagramPage+1<total) controls.append(a("Next map page",route(mode,diagramPage+1)));
          root.append(controls);
        }
      }
      atlasDrawProcessNetwork(root,Array.from(nodes.values()),edges,mode);
    }
    const graph = el("ul", undefined, "pm-graph");
    for (const [offset,item] of items.entries()) {
      const li = el("li");
      if (mode === "declared" || mode === "observed") {
        const declared = mode === "declared";
        const from = declared ? item.process : item.sender;
        const to = declared ? item.peer : item.recipient;
        const label = declared ? item.binding : item.messages.length + (item.messages.length === 1 ? " message" : " messages");
        const link = a("", route(mode, number, start+offset), "pm-route " + mode);
        link.setAttribute("aria-label", from + " to " + to + ", " + label + ". Open " + (declared ? "declaration and source" : "captured endpoints"));
        const node = value => {
          const element = el("span", undefined, "pm-node");
          element.append(el("small", declared ? "Process role" : "Instance"), el("strong", value));
          return element;
        };
        const wire = el("span", undefined, "pm-wire");
        wire.append(el("span", label), el("i"));
        wire.setAttribute("aria-hidden","true");
        link.append(node(from),wire,node(to));
        li.append(link);
      } else if (mode === "processes") {
        if (item.type === "declared") {
          li.append(a(item.name, "architecture/" + item.index, "pm-process"), el("small", "Declared role · " + item.namespaces + " namespaces"));
        } else {
          const anchor = data.firstEvent.get(item.instance);
          li.append(a(item.name + " · " + item.instance,anchor === undefined ? "runtime" : "at-event-"+anchor,"pm-process"),
            el("small","Recorded instance · " + (item.process.complete ? "finalized" : "incomplete")));
        }
      } else if (item.type === "source") {
        li.append(el("strong", item.site.expression), document.createTextNode(" · " + (item.site.process || "Unassigned file") + " · "), cite(item.site), el("small",item.site.reason));
      } else if (item.type === "event") {
        li.append(eventLink(item.index, "Unpaired " + item.event.kind), el("small",item.event.topic + (item.event.correlation ? " · message " + item.event.correlation : " · no correlation ID")));
      } else {
        li.append(a(item.process.id,"runtime"), el("small", (item.process.complete ? "Finalized" : "Incomplete") + " · " + item.process.missing + " missing sequence positions · " + item.process.dropped + " reported drops"));
      }
      graph.append(li);
    }
    const fallback=mode==="gaps" ? root : el("details",undefined,"pm-text-list");
    if (fallback!==root) { fallback.append(el("summary","Text view · "+names[mode]+" ("+rows.length+")")); root.append(fallback); }
    fallback.append(graph);
    if (embedded && rows.length > limit) fallback.append(a("View all " + rows.length,route(mode),"pm-more"));
    if (!embedded) pager(rows.length,textPage,p=>route(mode,p),fallback,PAGE);
    if (mode === "observed" || mode === "gaps") {
      const extra = (db.related || []).filter(r=>/^replay-[1-9][0-9]*\.html$/.test(r.href));
      if (extra.length) {
        const links=el("details"); links.append(el("summary","Other recorded runs (" + extra.length + ")"));
        for (const x of extra.slice(0, PAGE)) {
          const link=el("a",x.title,"pm-other"); link.href=x.href; links.append(link);
        }
        if (extra.length > PAGE) links.append(el("p","The Related artifacts navigation lists all recorded runs.","hint"));
        root.append(links);
      }
    }
  };
})();
