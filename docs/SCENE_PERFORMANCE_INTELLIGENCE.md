# UNTRACED Scene Performance Intelligence

## Implemented in this module

- Full-script preservation using exact half-open source-character spans.
- Validation that scene spans cover every script character exactly once, in order.
- No fixed maximum scene or episode duration in this planning layer.
- Stable per-character voice IDs and language metadata.
- Dialogue beat text is matched in order to exact source-script spans; explicit offsets are checked against the original text.
- Emotion-to-voice direction mapping with intensity controls.
- Emotion-to-facial and body-acting direction mapping.
- Character-to-character reaction targets and reaction delay metadata.
- Environment ambience presets and authored sound-effect layers.
- Provider-neutral compiled output for future TTS, animation and audio adapters.

## Contract

A project supplies original_script, a characters dictionary and ordered scenes.
Each scene specifies script_start and script_end offsets into the original script. Non-empty beat text is located sequentially within that scene, or can supply explicit script_start/script_end offsets; either way, the exact source substring must match.
The spans must be contiguous from zero to the exact script length. Scene beats carry
relative timing, speaker, emotion, intensity, optional action and reaction targets.

compile_performance_project() returns the unchanged original script plus ordered
per-scene voice, acting and ambience cues.

## Not implemented by this module

This is a planning/compilation foundation, not a voice synthesizer, emotion-recognition
model, facial animator, physics solver, spatial-audio renderer or final video muxer.
Those integrations remain separate tasks. Voice direction values are abstract controls;
each TTS provider needs a tested adapter and language/voice availability checks.
