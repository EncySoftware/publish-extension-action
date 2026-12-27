# publish-extension-action

GitHub Action: publish an ENCY extension to the [ENCY Extension Store](https://apps.encycam.com).

Push a version tag in your extension repo — the workflow builds, packs and publishes. No files
are copied or uploaded by hand. See
[ency-extension-template](https://github.com/EncySoftware/ency-extension-template) for a
ready-to-fork repo wired to this action.

## What it does

1. **Pack**: by default the build-output folder is uploaded to the store backend, which
   builds the `.nupkg` itself (server-side packing — no tooling on the runner; the `version`
   from the git tag is stamped into the nuspec and the packed `package.info.json`).
   Alternatives: pass a ready `nupkg`, or pass `pack-cli` to pack on the runner with the ENCY CLI.
2. **Publish**: the staged package goes through `POST /extensions` (backend pushes to the feed).
   The token's subject becomes the extension **owner**; new extensions wait for moderation.

## Usage

```yaml
- name: Publish to the ENCY store
  id: publish
  uses: EncySoftware/publish-extension-action@v1
  with:
    token: ${{ secrets.ENCY_STORE_TOKEN }}
    folder: src/bin/Release          # build output (dotnet build, NOT publish); the backend packs it
    version: ${{ env.PKG_VERSION }}  # e.g. 1.2.3 from tag v1.2.3

- run: echo "Published ${{ steps.publish.outputs.card-url }}"
```

Or with a package you packed yourself:

```yaml
- uses: EncySoftware/publish-extension-action@v1
  with:
    token: ${{ secrets.ENCY_STORE_TOKEN }}
    nupkg: out/*.nupkg
```

## Inputs

| Input | Required | Default | Notes |
|---|---|---|---|
| `token` | yes | — | Store bearer token (Keycloak realm `licsys`). Keep it in a repo secret. |
| `nupkg` | no* | — | Path/glob of a ready `.nupkg` (newest match wins). |
| `folder` | no* | — | Build-output folder with `<Name>.dll` + `<Name>.settings.json` + `package.info.json` at its top. The backend packs it (server-side). Use `dotnet build` — `dotnet publish` drags SDK dlls into the output. Subfolders travel with their paths and are installed next to the dll in the same subfolders: localization files, satellite assemblies, native libraries. A manifest or a `.targets`/`.props` in a subfolder is refused. The `docs` subfolder is the extension's documentation, `.md` pages and `.png`/`.jpg` pictures, shown on the extension's docs page and not installed. Dot names (`.git`, `.DS_Store`) are left out; a link or a control character in a name stops the run. |
| `pack-cli` | no | — | Optional: pack on the runner with the ENCY CLI instead of server-side packing. |
| `version` | no | keep file value | Version stamped into the package (folder mode; typically from the git tag). |
| `licensed` | no | `false` | Publish as a paid extension. |
| `price` | no | — | Perpetual licence price in US dollars, e.g. `350`. Makes the version paid. See [Price](#price). |
| `monthly-price` | no | — | Monthly subscription price in US dollars. The yearly plan is ten monthly payments. |
| `trial-days` | no | store default | Trial length in days. |
| `summary` | no | — | The card's short description, 40–160 characters. See [Short description](#short-description). |
| `dry-run` | no | `false` | Pack + server-side validation (parse-nupkg), skip the publish step. |
| `api-base` | no | `https://apps.encycam.com/api` | Override for test environments. |

\* exactly one of `nupkg` / `folder`.

## Outputs

| Output | Example |
|---|---|
| `package-id` | `MyExtension` |
| `version` | `1.2.3` |
| `slug` | `myextension` |
| `card-url` | `https://apps.encycam.com/extension/myextension` |
| `submitted` | `true` when the store took the package without publishing it (HTTP 202); `slug` and `card-url` are then empty |
| `state` | with `submitted`: `SUBMITTED` waits for a moderator, `PENDING`/`SIGNED` to be signed; `FAILED`, `REJECTED`, `WITHDRAWN` will not be published as they are |

## Package requirements

The store validates on the server (`parse-nupkg` → 400 otherwise):

- `*.settings.json` + the extension `.dll` at the top of the package layout, as the pack CLI emits;
- `package.info.json` with `tags` containing the **`ency-extension` marker** — without it the
  catalog will not index the package;
- `sdkVersion` in `package.info.json` drives the "minimal ENCY version" shown on the card.

## Short description

```yaml
- uses: EncySoftware/publish-extension-action@v1
  with:
    folder: src/bin/Release
    version: ${{ env.PKG_VERSION }}
    summary: Mills a pocket of any shape in one operation, roughing and finishing included.
```

The line under the extension's name in the catalog. 40–160 characters and a few words about what the
extension does: not the name alone, not a template line, not all capitals. One that does not fit is
refused, and the error carries the store's draft to start from. The card keeps it through later
versions, so it is enough to send it once and again when it changes. Left out on a card that never had
one, the card shows the package's description cut at a word to 160 characters, and the run prints a
note saying so.

## Price

```yaml
- uses: EncySoftware/publish-extension-action@v1
  with:
    folder: src/bin/Release
    version: ${{ env.PKG_VERSION }}
    price: 350
    trial-days: 30
```

`price`, `monthly-price` and `trial-days` are the card's starting terms. The store puts them on the card
when the version is approved, and only what the card does not have yet: a price or a trial length
changed later under **My published** stays, and the run prints a note that the card keeps its own.
Leaving them out changes nothing, and nothing here takes a card off sale. Without any price a paid
card installs only by trial until a price is set under My published.

Selling needs your developer details with paid extensions requested, and a payout account with
Stripe (Account → Earnings). The first paid version's approval enables paid extensions for you.

## Consents the store checks

Two, and neither is an input of this action — they belong to the publisher and to the package:

- **Developer registration and the Developer Agreement**, once per publisher, done in a browser at
  `<store>/publish`: a short registration, then I Agree. Until then, a run is refused with 403
  and that link; the store's sentence
  is printed as the run's error, and the summary turns it into a button.
- **The Schedule A declaration**, with every submission, read from `reservedDomains` in
  `package.info.json` (Schedule B §B.3.2): `[]` is the answer "none" — the extension provides
  nothing Schedule A lists — and otherwise each area it does provide is a
  `{"domain", "entitlement", "capabilities"}` entry (`capabilities` optional), the entitlement being
  the licence Schedule A assigns to that area. The first run with an answer stops with a link to
  confirm it in the store; the summary turns it into a button. After that the store asks again only
  when the answer changes, when a new version of Schedule A comes into force, when the words of the
  statements change, or when a run is credited to someone else: once the repository is bound to the
  package (its first publication binds it), every run from it is credited to whoever bound it, so a
  colleague's run uses that person's confirmation. Without the key,
  the store publishes anyway **until 1 November 2026** and says so in an `X-Store-Warning` header,
  which this action prints as a run annotation and a line in the job summary. From that date it is
  a refusal instead. Areas and their licences:
  <https://encycam.com/legal/extension-store/reserved-functionality/>.

## Auth: token vs OIDC trusted publishing

- **First publish of a new extension** — a store token (any valid Keycloak `licsys` access
  token) in the `token` input. This publish also auto-registers the repository as the
  package's **trusted publisher**.
- **Every publish after that** — leave `token` empty and add `permissions: id-token: write`
  to the workflow: the action authenticates with the run's own GitHub OIDC token. No secrets,
  nothing expires, and the repository can publish only its own package. Owners manage the
  binding via `GET/PUT/DELETE /api/extensions/{slug}/trusted-publisher`.

## When the store is busy

A store that answers 503 or 429 with a `Retry-After` of up to 120 seconds is asked again after that
wait, up to three times for each request, and the step log says so. Any other refusal, a 502, a 504 or
a 503 without `Retry-After` included, fails the run at once.

## Moderation

A **new** extension (first publish of its packageId) lands hidden from the catalog until a
store moderator approves it; the card link from the action output already works, so you can
review and share it right away. New versions of an approved extension go live immediately.
A store that reviews every version before the catalog shows it answers **Submitted for review**
(HTTP 202) instead: the run stays green with a notice, `submitted` is `true`, and there is no card
link until a moderator approves it.
The action reports the GitHub repo + commit sha with each publish (provenance), and the
backend records them on the version for the audit trail.
