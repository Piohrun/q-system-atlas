const assert = require('node:assert/strict')
const path = require('node:path')
const fromBuild = name => require(path.join(process.argv[2], name + '.js'))

// These files and edges are hand-authored inputs to the viewers.
const files = ['workers/publish.q', 'db/write.q', 'rdb/monitor.q']
const ids = files.map(file => 'file:' + file)
const nodes = files.map((filePath, i) => ({id: ids[i], type: 'file', name: path.basename(filePath), filePath}))
const graph = {nodes, edges: [{source: ids[0], target: ids[1]}], layers: []}
const {detectLayers} = fromBuild('layer-detector')
const {generateHeuristicTour} = fromBuild('tour-generator')
graph.layers = detectLayers(graph)
const steps = generateHeuristicTour(graph).map(step => [step.title, step.nodeIds])
assert.deepEqual(steps, [
    ['Background Tasks', [ids[0]]], ['Core', [ids[2]]], ['Data Layer', [ids[1]]]
])
// With the same paths and nodes, reversing the single declared edge reorders the tour.
const reverse = generateHeuristicTour({...graph, edges: [{source: ids[1], target: ids[0]}]})
assert.deepEqual(reverse.map(step => step.title), ['Data Layer', 'Core', 'Background Tasks'])

const {mapCcJson2ToCCFile} = fromBuild('ccJson2ToCCFile')
const source = '0000000000000001'
const target = '0000000000000002'
const unknown = '0000000000000003'
const edge = {fromId: source, toId: target, attributes: {dependencies: 1}}
const file = {
    meta: {apiVersion: '2.1', projectName: 'synthetic-q'},
    files: [{id: '0000000000000000', type: 'Folder', name: 'src', children: [
        {id: source, type: 'File', name: 'publish.q'}, {id: target, type: 'File', name: 'write.q'}
    ]}],
    lenses: {metrics: {attributes: {[source]: {q_functions: 1, samples: [4, 8]}}},
             dependency: {edges: [edge]}}
}
const pair = {fileName: 'synthetic', fileSize: 0}
const convert = () => mapCcJson2ToCCFile(file, pair)
const mapped = convert()
assert.deepEqual(mapped.map.children[0].attributes, {q_functions: 1})
const endpoints = mapped.settings.fileSettings.edges.map(e => [e.fromNodeName, e.toNodeName])
assert.deepEqual(endpoints, [['/src/publish.q', '/src/write.q']])
file.lenses.dependency.edges[0] = {...edge, toId: unknown}
const warnings = []
const warn = console.warn
console.warn = message => warnings.push(message)
try {
    assert.equal(convert().settings.fileSettings.edges.length, 0)
} finally {
    console.warn = warn
}
assert.equal(warnings.length, 1)
assert.ok(warnings[0].includes(unknown))

console.log(JSON.stringify({
    understand_anything: {steps, reversed_titles: reverse.map(step => step.title)},
    codecharta: {resolved_endpoints: endpoints, scalar_metrics: mapped.map.children[0].attributes,
                 dangling_edges_kept: 0, dangling_edge_warnings: warnings.length}
}))
