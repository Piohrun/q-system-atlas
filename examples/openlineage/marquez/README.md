# Read Atlas field dependencies back from Marquez

In Marquez 0.51.1, an engineer can recover the original OpenLineage field relationship through the **dataset versions list**. Use `GET /api/v1/namespaces/{namespace}/datasets/{dataset}/versions`, then inspect each version’s `facets.columnLineage`. Its `fields` object records named outputs and their contributing inputs. Its `dataset` array carries indirect influences such as filtering or grouping. Percent-encode each HTTP path parameter, including slashes in the namespace.

On the synthetic grouped select, the listed version of `.risk.exposures` preserved both inputs to `gross` and their roles. The dataset details endpoint and the single-version details endpoint both returned HTTP 200 with an empty field facet. The stock column-lineage graph could not show these design-time relationships. All job documentation facets retained the original source citation. [Exporter and input](../../../docs/openlineage.md) · [Measured API and SQL outcomes](observed.json)

| Probe | Ordinary three-job stream | Separate grouped-select schema control |
| --- | --- | --- |
| POST complete JobEvents | All three returned HTTP 201 | One returned HTTP 201 |
| Jobs, datasets, execution runs in PostgreSQL | 3, 4, 0 | 1, 2, 0 |
| Independently stored dataset columns | 0 | 7 |
| Materialized column-lineage rows | 0 | 0 |
| Field graph for `.risk.exposures.gross` | HTTP 404, node missing | HTTP 200, empty graph |
| Versions list with full matching `columnLineage` | Three of three output facets | One of one output facets |

The ordinary select, join and update came directly from `qatlas openlineage`. The grouped-select control added an OpenLineage schema facet populated from `meta` on the two native q tables. Two q executions returned identical names and types. The control submitted a design-time JobEvent. It supplied neither a RunEvent nor an invented execution record. The release's JobEvent writer supplies an absent run ID to its dataset writer. Its source-field lookup requires a matching run-to-input mapping. These source details explain why adding schema records alone left the field graph empty in this experiment. [Native schema observation](observed-schema.json) · [Marquez JobEvent persistence](https://github.com/MarquezProject/marquez/blob/27a4a1357d9078bc4e6738524dfe5ba9d77aa2df/api/src/main/java/marquez/db/OpenLineageDao.java#L212) · [Run-scoped field lookup](https://github.com/MarquezProject/marquez/blob/27a4a1357d9078bc4e6738524dfe5ba9d77aa2df/api/src/main/java/marquez/db/DatasetFieldDao.java#L239)

The ordinary dataset lineage endpoint returned four dataset nodes and three job nodes. The raw event listing reported a total of three and an empty events array. The database held three raw JobEvents and three dataset facet records. For these design-time events, the versions list supplied the directly verified field readback. This qualification covers the pinned HTTP service and PostgreSQL. The web front end and other backend versions were outside the experiment.

## Inspect a captured field dependency offline

From the Atlas checkout, this command reads a real versions response without installing Marquez.

```sh
python3 - <<'PYTHON'
import json
from zipfile import ZipFile

with ZipFile("examples/openlineage/marquez/readbacks.zip") as capture:
    requests = json.loads(capture.read("ordinary-1/http.json"))
versions = requests["versions-.risk.exposures"]["body"]["versions"]
for version in versions:
    gross = version["facets"]["columnLineage"]["fields"]["gross"]
    for source in gross["inputFields"]:
        print(source["name"], source["field"])
PYTHON
```

The two rows are `.feed.trade px` and `.feed.trade size`. The capture also includes the underlying GET path and the complete response for inspection.

## Isolate file and process names

The two-file fixture gives `src/flows.q` and `src_2Fflows.q` identically named datasets. One source projects `price` and the other projects `size`. The default URI encoding represents the slash as `%2F`. On a fresh Marquez database the first POST returned HTTP 400 and the second returned HTTP 500. Parts of both jobs persisted under one normalized job namespace, and listing namespaces returned HTTP 500. This release rewrites unsupported characters to underscores during part of the ingest. An HTTP error can therefore accompany partial persistence. [Upstream normalization](https://github.com/MarquezProject/marquez/blob/27a4a1357d9078bc4e6738524dfe5ba9d77aa2df/api/src/main/java/marquez/db/OpenLineageDao.java#L833)

Choose `--scope-encoding base64url` when registering Atlas metadata in this Marquez release. The extra path segment and unpadded, URL-safe RFC 4648 encoding distinguish scope names with different original UTF-8 bytes. The documentation facet retains the original file or process name and Git position. A caller-supplied project URI must use characters preserved by the upstream normalizer. Each complete encoded namespace must fit its 1,024-character bound. Atlas rejects incompatible values before writing the event stream. This option creates a separate identity scheme for the project. Existing rows and references keep their original namespaces, so use a consistent scheme within a collection. [RFC 4648 §5](https://www.rfc-editor.org/rfc/rfc4648#section-5) · [Namespace size and character check](https://github.com/MarquezProject/marquez/blob/27a4a1357d9078bc4e6738524dfe5ba9d77aa2df/api/src/main/java/marquez/common/models/NamespaceName.java#L24)

Both base64url trials accepted both source files with HTTP 201. Each scope listed one job and two datasets, and the versions API returned the exact field dependency for that file. Its job description retained the original path and Git position. For this multi-colon project URN, dataset node lookup by `nodeId` still returned HTTP 404. The HTTPS prefix in the ordinary three-job experiment supported dataset graph navigation.

## Repeat the experiment

Stage the two published Linux/amd64 images before entering an offline environment. The API image contains Marquez 0.51.1 and Java 17.0.14. The database image contains PostgreSQL 14.25.

```sh
mkdir -p /tmp/atlas-marquez-images
skopeo copy --override-arch amd64 \
  docker://docker.io/marquezproject/marquez@sha256:0721c976cff17d8b14f7949d85d6dac9c7ea37cb9fe857caa19833730fcb1a50 \
  dir:/tmp/atlas-marquez-images/app-image
skopeo copy --override-arch amd64 \
  docker://docker.io/library/postgres@sha256:e7d9e6aac7fe3232f7661da103aebc0ce38b04105b46af5e9edd5ef6bc343f20 \
  dir:/tmp/atlas-marquez-images/db-image
python3 examples/openlineage/marquez/check.py --images /tmp/atlas-marquez-images \
  --state /tmp/atlas-marquez-state --out /tmp/atlas-marquez-proof
```

Use fresh paths for `--state` and `--out`. The Linux experiment needs rootless Podman, nsenter, Git, Python and the staged Atlas parser. It checks the two image manifests and the Marquez JAR digest. Each trial starts its own database in temporary memory, starts the API in the same loopback-only network, queries it there, and removes both containers. Each of the four modes runs twice in a fresh database. To repeat the native schema observation, run `q marquez/schema.q -q` from `examples/openlineage` with an available licensed q runtime and compare its JSON table fields to `observed-schema.json`. Search is disabled. The runner uses a dedicated Podman storage root and publishes no host ports. Container image removal at the end leaves the evidence files intact. Neither Marquez nor PostgreSQL is an Atlas dependency.

`observed.json` identifies the image, source, JAR, input stream and per-trial hashes. The reproduction directory retains full HTTP response bodies, exact submitted events, SQL counts and server logs. The [archived responses](readbacks.zip) include the input streams, responses and diagnostic excerpts from the eight qualification trials. Their clock readings and generated version IDs identify individual server instances; the measured outcomes agreed between repetitions.
