# What a q team can reuse from existing tools

These probes call selected upstream implementations using synthetic inputs. The paths, process boundaries and graph edges are authored. All five checks ran twice with networking disabled. The retained JSON matched byte for byte across each pair. None of these tools is an Atlas runtime dependency. [Architecture decisions and source links](../../docs/design.md)

| Question | Input and observed result |
| --- | --- |
| Will a generic repository map resolve q when a reviewer adds the extension? | POLPROG CodeMap indexed two Python files and their import. Enabling the q extension added two q files with a literal load and function call. The Python import remained the only edge. |
| Will a metrics viewer keep an unresolved relationship? | CodeCharta's actual CC-JSON 2.x viewer converter resolved two node IDs to file paths and kept one scalar metric. It omitted a list-valued metric. Changing the target to an absent ID dropped the edge and emitted one warning. The separate Kotlin validation tool checks these references before visualization. |
| Can a tour be generated offline from an existing graph? | Understand Anything's deterministic path rules put `workers/publish.q` in Background Tasks, `db/write.q` in Data Layer, and `rdb/monitor.q` in Core. Its topology-based tour visited the publisher before the writer. Reversing only the supplied edge reversed their order. A directory name and a supplied edge were enough to produce these steps. Establishing which live q process owns those files requires additional evidence. |
| Can a logical process and its replicas be shown separately? | The compiled Structurizr core held two authored containers and one logical route. A component view scoped to the RDB included only its writer. A deployment view contained two distinct RDB instances pointing to the same container. This example instantiated only the receiver and the resulting deployment view had zero relationships. |
| Does the published q language server navigate an actual q reference? | Over JSON-RPC, q-lang-server 1.0.6 returned both function symbols from the caller and located the direct call in `src/calc.q` at line 1. Asking for the definition of implicit `x` in `value x` returned null. That request tests one editor lookup. It supplies no runtime dispatch observations. |

## Reproduce with staged sources

Use Python 3.12+, Git, a JDK supporting `--release 21`, Node.js and TypeScript 5.9.3 on the research machine. The run used Python 3.15.2, JDK 25.0.3 and Node.js 22.23.1. Supply checkouts containing the exact commits in [observed.json](observed.json). The driver reads committed objects and operates entirely in a new temporary directory. It compiles the complete Structurizr core and runs two Understand Anything modules and the CodeCharta converter after TypeScript type erasure. It calls CodeMap's Python scanner and analyzer directly. Browser UIs, packaged IDE extensions and server databases were outside this experiment.

Stage the three unmodified Maven Central JARs declared by the pinned [Structurizr core POM](https://github.com/structurizr/structurizr/blob/ad34036c5a1227535fc9adea9a0f97de5962189d/structurizr-core/pom.xml). [probe.py](probe.py) checks each JAR's SHA-256. The staging check also compared each file with the upstream checksum.

| Artifact | Staging source |
| --- | --- |
| `jackson-annotations-2.22.jar` | [Maven Central](https://repo.maven.apache.org/maven2/com/fasterxml/jackson/core/jackson-annotations/2.22/) |
| `jsr305-3.0.2.jar` | [Maven Central](https://repo.maven.apache.org/maven2/com/google/code/findbugs/jsr305/3.0.2/) |
| `commons-logging-1.4.0.jar` | [Maven Central](https://repo.maven.apache.org/maven2/commons-logging/commons-logging/1.4.0/) |

From the Atlas repository root, substitute the local checkout and JAR paths. The network namespace is optional for use and was active in both recorded runs.

```sh
unshare --user --map-root-user --net python3 examples/architecture_research/probe.py \
  --structurizr /staged/structurizr --codecharta /staged/codecharta \
  --codemap /staged/POLPROG-CodeMap --understand-anything /staged/Understand-Anything \
  --jars /staged/jars > /tmp/atlas-research.json
cmp /tmp/atlas-research.json examples/architecture_research/observed.json
```

## Reproduce the q language server check

Use the published Linux x86-64 glibc wheel from the [q-lang-server 1.0.6 release files](https://pypi.org/project/q-lang-server/1.0.6/#files). The driver checks its SHA-256, extracts its executable to a temporary directory, opens two synthetic q source files over stdio and requests document symbols and definitions using zero-based LSP positions. The wheel metadata declares Apache-2.0 and contains the corresponding license text. The author's public repository describes the server implementation as closed source. The binary and license payload remain upstream. [Author’s distribution notes](https://github.com/jshinonome/jshinonome/blob/36455c35b107805d37d7d576fc5222ac2b544fb6/README.md)

```sh
unshare --user --map-root-user --net python3 examples/architecture_research/qls_probe.py \
  /staged/q_lang_server-1.0.6-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl \
  > /tmp/atlas-qls.json
cmp /tmp/atlas-qls.json examples/architecture_research/qls-observed.json
```

The two original language-server runs also used a private temporary filesystem with the wheel, driver and operating-system runtime available. No Atlas source or application repository was mounted. [Retained LSP results](qls-observed.json)
