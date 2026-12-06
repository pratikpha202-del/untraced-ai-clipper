# Automatic 2D Bundle Import and License Gate

## What this adds

Run `python -m untraced_2d_engine.asset_bundle_importer --url <pack-page-url>`
to fetch a public pack page from a supported source, inspect its visible license
declaration, locate a linked ZIP, validate/extract it, hash every file and write
`untraced_bundle_manifest.json`.

The first allow-listed sources are itch.io, Kenney, CraftPix, GameArt2D,
OpenGameArt, Freepik, Vecteezy, Humaaans and OpenPeeps. The allow-list permits
fetching pages; it does **not** grant a license to their content.

## License policy

- Automatically approve only explicit CC0-1.0, CC-BY-3.0/4.0 and OGA-BY-3.0/4.0 declarations.
- CC-BY records a ready-to-use attribution line.
- CC-BY-SA, custom site terms, unclear terms and pages with no exact grant are
  quarantined or blocked. NC, ND and personal-use-only restrictions are rejected.
- A free price, website name, search tag, or a broad statement such as "free
  download" is never license evidence.
- The importer does not download from login-only forms, bypass access controls,
  scrape hidden endpoints, or assume that every pack on a site shares one license.
- Do not redistribute imported source bundles as standalone packs unless the
  exact license expressly permits it.

## Supported import path

The initial automatic path supports a public HTTPS pack page with a visible,
machine-readable license declaration and a linked ZIP file. ZIP extraction is
bounded and rejects path traversal, oversized archives and excessive file counts.
Local ZIP import is available through the Python API `ingest_archive` when a
pack page offers a download flow the importer intentionally does not automate.

## Asset preparation and renderer handoff

Every file receives a SHA-256, byte size, MIME type and a role candidate. The
manifest intentionally leaves `animation_clips` empty: it never guesses frame
order, FPS, sprite-sheet grid, character identity, or background depth. A later
asset-QC/authoring step must approve those fields before renderer registry
handoff. This prevents a random PNG bundle from being treated as a ready-made
anime character rig.

## Source-specific notes

- Kenney and GameArt2D freebies often publish CC0 grants, but verify the exact
  pack page and do not apply a freebies license to paid items.
- itch.io creator terms are pack-specific.
- CraftPix freebie terms are custom terms and may prohibit redistribution of
  source files; they are not automatically treated as CC0.
- OpenGameArt items can be CC0, CC-BY, CC-BY-SA, GPL or other supported terms;
  inspect the exact submission license.
- Freepik/Vecteezy downloads may have attribution, account, template, or other
  restrictions. They remain blocked unless the exact pack grant is explicit.

The importer is intentionally conservative. If a page cannot be parsed or a
license is ambiguous, provide the exact pack URL and license evidence for review
rather than weakening the gate.
