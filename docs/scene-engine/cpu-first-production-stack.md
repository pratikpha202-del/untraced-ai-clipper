# CPU-first animation and lip-sync stack

UNTRACED's owned Pillow renderer, rig/keyframe executor, camera pipeline and FFmpeg
encoder are the default production path. They run on ordinary Linux CPU workers and
do not require Colab, a paid API, or a GPU. The engine already supports local
character rigs, expression sprites, timed motion, parallax, transitions, audio
mixing and 9:16 MP4 export.

## Recommended runtime stack

| Stage | Default | Optional tool | Runtime boundary |
|---|---|---|---|
| Script and scene plan | UNTRACED scene compiler/checkpoints | none required | CPU |
| Character art | approved reusable layered PNG/SVG assets and rig manifests | Krita/OpenToonz authoring on desktop | authoring tools are not auto-run by hosted workers |
| Character motion | UNTRACED rig, IK, gait and keyframe renderer | Synfig/Blender adapters for existing project files | external adapters only when installed |
| Dialogue mouth motion | existing audio-envelope mode | Rhubarb Lip Sync CLI | CPU; binary must already be installed |
| Voice | existing approved narration/audio input | optional network TTS provider | network-dependent; not a guaranteed offline/free runtime |
| Camera/VFX | Pillow renderer and authored camera/effect tracks | OpenCV where already integrated | CPU |
| Final output | FFmpeg H.264/AAC | none required | CPU |

## Rhubarb Lip Sync

Rhubarb is an optional CPU CLI adapter. It is never downloaded automatically and
never replaces the existing amplitude-based mouth movement unless the project
explicitly selects it. Install the official binary on the render worker and expose
it as `rhubarb` on PATH or set `RHUBARB_BIN`.

Example project configuration:

```json
{
  "audio_lipsync": {
    "asset": "audio/narration.wav",
    "part_id": "mouth",
    "character_id": "CHAR_01",
    "recognizer": "rhubarb",
    "rhubarb_recognizer": "phonetic",
    "dialog_text": "Approved spoken dialogue for this character.",
    "rhubarb_map": {
      "X": "closed",
      "A": "closed",
      "F": "closed",
      "B": "half",
      "C": "half",
      "G": "half",
      "H": "half",
      "D": "open",
      "E": "open"
    }
  }
}
```

Use `pocketSphinx` for English speech. Use `phonetic` for Hindi, Marathi and other
non-English speech; it is language-independent but less precise, so provide the
approved spoken text when available. The mouth rig must contain either the standard
A-H/X artwork or at least a usable `half`/`open` state plus a closed/silence state.
Custom rig names must be mapped explicitly with `rhubarb_map`.

If Rhubarb is not installed or returns invalid timing, an explicitly requested
Rhubarb render fails with a clear error. It does not silently claim phoneme lip-sync
or fall back to approximate amplitude motion. Omit `recognizer` or set it to
`amplitude` to use the existing offline audio-envelope mode.

## Tools deliberately not in the CPU production path

- ComfyUI, SDXL, FLUX, SAM 2, LivePortrait, MuseTalk and RIFE are optional GPU
  workers only. They are not required dependencies and must not block a CPU render.
- Pollinations and Edge-TTS are remote network services, not local open-source
  runtimes or guaranteed unlimited-free dependencies. Keep them optional and never
  make project recovery depend on their availability.
- Animated Drawings, Synfig, Blender, Krita and OpenToonz are optional authoring or
  external-renderer integrations; do not claim a tool is active on a worker unless
  its executable is detected and a real render is verified.

## Production quality boundary

A successful unit test or PNG-sequence render proves technical execution, not
cinematic anime quality. Production acceptance still requires a real multi-scene
non-slideshow MP4 with narration, character identity/anatomy review, temporal
flicker/occlusion checks, audio synchronization, and a playable final artifact.
