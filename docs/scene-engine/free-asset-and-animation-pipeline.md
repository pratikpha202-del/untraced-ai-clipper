# Free 2D Anime Asset and Animation Pipeline

## Purpose

Use reusable, legally compatible art and motion assets to enrich the owned UNTRACED 2D renderer. Downloading is an explicit asset-ingestion step; production rendering remains deterministic and offline. No source is assumed to be universally free or copyright-free.

## Candidate sources (verify each asset before use)

- [OpenGameArt](https://opengameart.org/): sprite sheets, frame sequences, effects and 2D art. Check each asset's exact license and attribution requirements.
- [itch.io free game assets](https://itch.io/game-assets/free): search for 2D character sprites, expressions and animation packs; verify creator terms, redistribution and commercial-use rights.
- [Pixabay videos](https://pixabay.com/videos/): possible motion overlays and loops; check the current content license and whether the clip is genuinely 2D anime rather than generic motion graphics.
- [Mixkit](https://mixkit.co/free-stock-video/): useful motion overlays; check the individual license and category terms. Do not assume its catalogue is anime-specific.
- [OpenToonz](https://opentoonz.github.io/) and [Tahoma2D](https://tahoma2d.org/): open-source 2D animation authoring tools. Prefer user-authored or explicitly licensed sample projects; export layered PNGs or frame sequences.
- [Krita](https://krita.org/): paint and frame-by-frame animation authoring; source artwork must still have documented provenance.
- [Blender Open Movies](https://studio.blender.org/films/): reusable project assets only where the specific project license permits the intended use. Grease Pencil is optional, not a replacement for hand-drawn 2D assets.
- VRoid Studio is primarily a 3D character tool. It may be used only for an explicitly approved toon-rendered reference workflow; it is not treated as a true 2D rig source.

## Additional bundle discovery sources

The following sources are approved as **discovery candidates**, not blanket license grants:

- [Kenney](https://kenney.nl/assets): strong first stop for CC0 game-art packs, props, modular parts and UI assets. Verify the license attached to the exact downloaded pack and preserve its source record.
- [CraftPix freebies](https://craftpix.net/freebies/): candidate 2D character, environment and sprite packs. Freebie terms may differ by pack and may restrict redistribution; verify before ingestion.
- [GameArt2D freebies](https://www.gameart2d.com/freebies.html): candidate character animations, tilesets and backgrounds. Check the exact pack's license and allowed commercial use.
- [itch.io 2D game assets](https://itch.io/game-assets/free/tag-2d): search terms include character sprite sheet, modular character, school, modern city, interior and parallax background. Creator-specific license is mandatory.
- [OpenGameArt](https://opengameart.org/): filter and record the exact CC0, CC-BY or other license per asset.
- [Freepik](https://www.freepik.com/) and [Vecteezy](https://www.vecteezy.com/): optional discovery sources only. A free download may require attribution or have restrictions on commercial use, modification, redistribution, or use inside a template/asset pack. Do not ingest until the exact license is approved.

No pack is labelled “100% free for every use” based only on the website or search filter. Do not redistribute downloaded packs as a standalone asset library unless the exact license permits it.

## Bundle manifest contract

A bundle is imported as local files plus a manifest; runtime rendering performs no web requests. Each pack must include:
- pack ID and version;
- source page URL, creator, exact license identifier, attribution text and review status;
- per-file relative path, SHA-256 and media type;
- character IDs and named animation clips (idle, walk, run, talk, jump) with source FPS and either ordered PNG frames or a sprite-sheet grid;
- background layers with explicit depth, draw order and optional parallax motion;
- explicit frame dimensions/grid/order; never infer sprite-sheet layout from image aspect ratio.

Example sprite-sheet clip:
```json
{
  "asset": "characters/hero/hero_actions.png",
  "columns": 6,
  "rows": 4,
  "frame_count": 22,
  "fps": 12,
  "order": "row_major",
  "loop": true
}
```

Example character registry with reusable action clips:
```json
{
  "characters": {
    "hero": {
      "expressions": {"neutral": "characters/hero/neutral.png"},
      "animation_clips": {
        "idle": {"frames": ["characters/hero/idle_01.png", "characters/hero/idle_02.png"], "fps": 6, "loop": true},
        "walk": {"sprite_sheet": {"asset": "characters/hero/walk.png", "columns": 4, "rows": 2, "frame_count": 8, "fps": 10, "loop": true}},
        "run": {"frames": ["characters/hero/run_01.png", "characters/hero/run_02.png"], "fps": 12, "loop": true},
        "talk": {"sprite_sheet": {"asset": "characters/hero/talk.png", "columns": 4, "rows": 2, "frame_count": 8, "fps": 8, "loop": true}},
        "jump": {"frames": ["characters/hero/jump_01.png", "characters/hero/jump_02.png"], "fps": 8, "loop": false}
      }
    }
  },
  "scenes": [{"sprites": [{"character_id": "hero", "clip": "walk", "x": 540, "y": 960}]}]
}
```

Example layered background scene:
```json
{
  "background_layers": [
    {"asset": "bg/sky.png", "depth": 0.05, "draw_order": 0},
    {"asset": "bg/buildings.png", "depth": 0.35, "draw_order": 1},
    {"asset": "bg/road.png", "depth": 0.85, "draw_order": 2}
  ]
}
```

The owned renderer supports transparent PNG sequences, grid-based PNG sprite sheets and separate depth-aware background PNG layers. All paths remain project-root constrained. Character art from a game-style pack is reusable animation material, not automatically a match for the UNTRACED hand-drawn anime visual contract; style/identity QC must approve it before production use.

## Accepted ingestion formats

1. Transparent PNG frame sequences with stable names and consistent canvas dimensions.
2. PNG sprite sheets with an explicit grid/frame manifest.
3. Layered transparent PNG parts for eyes, mouth, hair, body and props.
4. MP4/WebM overlays only when the renderer has an explicit alpha, chroma-key or blend-mode contract. Black-background clips must not be assumed to contain transparency.

Every imported asset must record source URL, creator, exact license identifier, attribution text where required, intended use, SHA-256, dimensions and review status. Reject unknown or incompatible licenses. Never auto-download or auto-include an asset based only on a search result.

## Renderer integration

- untraced_2d_engine/sprite_animation.py selects a PNG frame deterministically from source FPS, scene time, start offset and loop/hold behavior.
- engine.py accepts sprite.animation for a regular sprite. Example:

```json
{ "animation": { "frames": ["assets/hero/idle_001.png", "assets/hero/idle_002.png"], "fps": 12, "start_time": 0, "loop": true } }
```

- All frame paths pass through the existing project-root path guard; missing or escaping paths fail closed.
- Existing rig motion, deterministic idle motion, camera, parallax, effects, subtitles and phoneme-to-viseme timelines remain the primary native animation systems. PNG sequences are a reusable source format, not a substitute for authored body acting or rig animation.
- OpenCV/NumPy are not required for this first integration. The owned renderer uses Pillow and keeps the runtime dependency set small.

## Character life and dialogue

- Use the existing rig idle-motion channels for bounded breathing, hair/cloth sway and secondary motion; use rig expression/viseme states for face changes.
- Use the existing phoneme-to-viseme timeline when timed phoneme events are available. RMS amplitude mouth movement is a fallback only.
- Use the existing subtitle renderer for dialogue overlays. Text remains screen-space after camera movement; font availability and Devanagari shaping must be checked in the render environment.

## Camera and depth

- Use the native camera keyframes and background-layer depth values for zoom, pan and parallax.
- Background, character and foreground assets must be separate layers where parallax or occlusion is required. A flattened full-scene image cannot provide real independent depth.
- Camera edge fill, foreground occlusion masks and temporal continuity remain separate acceptance checks; a camera shake or zoom alone does not make a static scene animated.

## Validation

- Sequence timing tests cover source-FPS playback, loop/hold, start offsets and invalid manifests.
- Renderer integration tests verify that frames change at source FPS and that all paths remain inside the project root.
- Production acceptance still requires a real multi-scene render, audio mux, sampled-frame inspection and temporal visual QC. Passing unit tests alone does not prove an episode is complete.
