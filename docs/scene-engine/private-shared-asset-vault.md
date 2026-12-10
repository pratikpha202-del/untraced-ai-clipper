# Private shared asset vault

The scene planner accepts an optional `shared_assets_root` in addition to the current project's asset directory:

```python
plan_scene_assets(
    approved_script,
    project_assets_root,
    shared_assets_root=private_drive_mount / "UNTRACED_ASSET_VAULT",
)
```

Both roots use the existing `bundles/<pack-id>/untraced_bundle_manifest.json` layout. The planner searches project bundles and shared bundles, but never writes into the shared root. A shared bundle is eligible only when:

- its manifest says `license_status=approved`;
- its exact license ID is on the approved allow-list;
- every referenced file exists inside the bundle directory;
- every file's SHA-256 matches its manifest;
- animation clips have explicit reviewed frame lists, FPS and `qc_status=approved`.

The selected asset result includes `library_scope` (`project` or `shared`) and `pack_id`, so a renderer can preserve provenance and reuse the original file path. Ambiguous tag matches fail closed rather than selecting an arbitrary asset.

## Folder contract

Keep the private Drive vault outside the Git repository and mount it read-only for scene planning:

- `bundles/<pack-id>/` — imported, immutable source bundle;
- `untraced_bundle_manifest.json` — creator, source URL, exact license evidence, attribution, tags and file hashes;
- `quarantine/` — unapproved or unclear-license candidates (never searched by the production planner);
- `catalog.json` — optional human-readable inventory; manifests remain authoritative.

Do not put licensed asset binaries in Git. Do not upload packs to a public bucket or redistribute them as standalone archives unless the exact license permits it. Keep the original license text/source snapshot with each imported pack.

## Scope and limitations

This change adds cross-project lookup for imported image assets and explicitly approved animation clips. It does not automatically mount Google Drive or download assets: the deployment/Colab runner must pass the user's already-authorized private Drive mount as `shared_assets_root`. Character identity/rig reuse is handled by the separate private Character Library workflow. Audio libraries and timeline sound-effect placement remain a separate integration; storing an audio file in the vault does not imply the scene renderer can yet mix it automatically.

Only reuse an existing scene image when it is actually a reusable background/prop/character asset. Never treat a complete scene composition as a background behind a separately animated copy of the same character. Missing assets continue through the existing free-only generation/owned-animation routing; no paid fallback or slideshow fallback is introduced.
