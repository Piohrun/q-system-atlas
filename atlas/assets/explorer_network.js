"use strict";
/* Layout is bounded by the number of routes on the current page. */
function atlasDrawProcessNetwork(parent, nodes, edges, layer) {
  if (!nodes.length) return;
  const ns = "http://www.w3.org/2000/svg";
  function svg(tag, attrs={}, text) {
    const item = document.createElementNS(ns,tag);
    for (const [name,value] of Object.entries(attrs)) item.setAttribute(name,String(value));
    if (text !== undefined) item.textContent = text;
    return item;
  }
  const n = nodes.length, w = 744, nw = 144, nh = 50;
  const first = edges[0];
  const fanOut = edges.length && edges.every(e => e.from === first.from && e.from !== e.to);
  const fanIn = edges.length && edges.every(e => e.to === first.to && e.to !== e.from);
  const rows = edges.length ? n-1 : Math.ceil(n/3);
  const h = Math.max(184, !edges.length ? rows*78+44 : fanOut || fanIn ? rows*76+55 : n > 2 ? Math.max(298,n*56+90) : 193);
  const positions = new Map();
  if (!edges.length) {
    const cols = Math.min(n,3);
    nodes.forEach((item,i) => positions.set(item.key,{x:(i%cols+.5)*w/cols,y:52+Math.floor(i/cols)*78}));
  } else if (fanOut || fanIn) {
    const hub = fanOut ? first.from : first.to;
    positions.set(hub,{x:fanOut ? 116 : w-116,y:h/2});
    const peers = nodes.filter(node=>node.key!==hub);
    peers.forEach((node,i) => positions.set(node.key,{x:fanOut ? w-116 : 116, y:h*(i+.5)/peers.length}));
  } else if (n===1 || n===2) {
    nodes.forEach((node,i) => positions.set(node.key,{x:n===1 ? w/2 : (i ? w-126 : 126),y:h/2+10}));
  } else {
    nodes.forEach((node,i) => {
      const angle = Math.PI + 2*Math.PI*i/n;
      positions.set(node.key,{x:w/2+(w/2-105)*Math.cos(angle),y:h/2+(h/2-50)*Math.sin(angle)});
    });
  }
  const frame=document.createElement("div");
  frame.className="pm-network-scroll";
  const drawing = svg("svg",{class:"pm-network " + layer,viewBox:"0 0 "+w+" "+h,
    role:"group","aria-labelledby":"pm-svg-title pm-svg-desc"});
  drawing.append(svg("title",{id:"pm-svg-title"},layer==="declared" ? "Declared IPC routes" : layer==="observed" ? "Observed message routes" : "Process inventory"),
    svg("desc",{id:"pm-svg-desc"},edges.length ? "Each node is one process identity. Follow a directed arrow to inspect its evidence or a node to inspect the process." :
      "Each node is one process identity. No connectivity is drawn in this inventory."));
  const marker=svg("marker",{id:"pm-svg-tip",viewBox:"0 0 10 10",refX:9,refY:5,markerWidth:7,markerHeight:7,orient:"auto"});
  marker.append(svg("path",{d:"M 1 0 L 10 5 L 1 10 z",class:"pm-tip"}));
  const defs=svg("defs"); defs.append(marker); drawing.append(defs);
  function anchor(href,label,kind) {
    const link=svg("a",{href:href,tabindex:0,"aria-label":label,class:kind}); link.append(svg("title",{},label));
    return link;
  }
  function port(p,q) {
    const dx=q.x-p.x,dy=q.y-p.y;
    const t=Math.min((nw/2+3)/Math.max(Math.abs(dx),.001),(nh/2+3)/Math.max(Math.abs(dy),.001));
    return {x:p.x+dx*t,y:p.y+dy*t};
  }
  function clip(text,limit) {
    const chars=Array.from(text);
    return chars.length<=limit ? text : chars.slice(0,limit-1).join("")+"…";
  }
  for (const edge of edges) {
    const p=positions.get(edge.from), q=positions.get(edge.to);
    let path, lx, ly;
    if (edge.from===edge.to) {
      const left=p.x-28, right=p.x+28, y=p.y-nh/2-3;
      path="M "+left+" "+y+" C "+(left-52)+" "+(y-47)+", "+(right+52)+" "+(y-47)+", "+right+" "+y;
      lx=p.x; ly=y-38;
    } else {
      const reverse=edges.some(other=>other.from===edge.to && other.to===edge.from);
      const dx=q.x-p.x,dy=q.y-p.y,len=Math.hypot(dx,dy);
      const bend=reverse ? 48 : 0;
      const mid={x:(p.x+q.x)/2-dy/len*bend, y:(p.y+q.y)/2+dx/len*bend};
      const start=port(p,mid), end=port(q,mid);
      path="M "+start.x+" "+start.y+" Q "+mid.x+" "+mid.y+", "+end.x+" "+end.y;
      lx=(start.x+2*mid.x+end.x)/4; ly=(start.y+2*mid.y+end.y)/4;
    }
    const link=anchor(edge.href,edge.title,"pm-svg-edge");
    const label=clip(edge.label,22), width=Math.max(45,Array.from(label).length*7.4+15);
    link.append(svg("path",{d:path,class:"pm-hit"}),svg("path",{d:path,class:"pm-stroke","marker-end":"url(#pm-svg-tip)"}),
      svg("rect",{x:lx-width/2,y:ly-10,width:width,height:20,rx:4,class:"pm-edge-label"}),
      svg("text",{x:lx,y:ly+4,"text-anchor":"middle"},label));
    drawing.append(link);
  }
  for (const node of nodes) {
    const p=positions.get(node.key);
    const link=anchor(node.href,node.title,"pm-svg-node");
    link.append(svg("rect",{x:p.x-nw/2,y:p.y-nh/2,width:nw,height:nh,rx:7}),
      svg("text",{x:p.x,y:p.y-4,"text-anchor":"middle",class:"pm-svg-caption"},node.caption),
      svg("text",{x:p.x,y:p.y+14,"text-anchor":"middle",class:"pm-svg-name"},clip(node.label,17)));
    drawing.append(link);
  }
  frame.append(drawing); parent.append(frame);
}
