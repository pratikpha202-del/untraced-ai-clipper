# UNTRACED — owner's own voice (IndicF5)

## Decision
Use the owner's own voice as the primary signature narrator after explicit consent
and a private sample review. Use the official `ai4bharat/IndicF5` model, not
third-party fine-tunes with different licenses. The official model card lists
MIT licensing and Marathi/Hindi support. It requires text, reference audio, and
the exact transcript of that clip. It explicitly prohibits cloning without
the speaker's permission.

Official model: https://huggingface.co/ai4bharat/IndicF5

## Privacy and licensing guardrails
- Voice cloning is opt-in and consent-gated in code.
- Reference WAV and exact transcript stay on the local render machine; never
  commit voice samples, transcripts, model weights, or generated personal voice assets.
- No hosted inference, sample upload, or automatic model download.
- Review current model license, model card and dependency security before rollout.
- Do not promise zero-cost unlimited inference: local compute, storage and runtime are required.
- Only use the owner's voice or another speaker's voice with explicit consent.

## Recording guidance
When ready, provide a clean, dry recording in your own voice:
- WAV, mono, 24 kHz or 44.1/48 kHz; no music, reverb, background voices or heavy processing.
- Start with 30–60 seconds of natural Marathi speech. A 2–5 minute varied sample
  is preferable for evaluating consistency.
- Include conversational sentences, questions, longer sentences and names used in videos.
- Speak naturally at a steady microphone distance; do not whisper, shout or imitate.
- Provide the exact transcript, preserving the words actually spoken.
- Record Marathi first. Add separate Hindi/English samples if those are regular
  narration languages; do not assume one Marathi sample guarantees a natural
  multilingual accent.

## Dedicated local runtime
Keep this heavyweight model out of Cloudflare Workers and the lightweight web app.
Use a dedicated local render-runner environment and follow the official model
installation instructions:
```bash
conda create -n untraced-indicf5 python=3.10 -y
conda activate untraced-indicf5
pip install git+https://github.com/ai4bharat/IndicF5.git
pip install soundfile numpy
```

`services/indicf5_voice_clone.py` implements the existing
`DialogueAudioPipeline` synthesizer callable contract. Configure a local
profile with voice ID, WAV path, exact transcript and language. Pass
`consent_confirmed=True` only after the speaker has explicitly approved use.

## Production workflow
1. Owner supplies a sample and exact transcript.
2. Owner confirms it is their voice and approves cloning for UNTRACED narration.
3. Store it outside the repository in a private local voice-profile directory.
4. Generate a short Marathi test and listen for pronunciation, identity,
   pacing, artifacts and emotional range.
5. Make it the default narrator only after human approval.
6. Generate dialogue clips, then perform audio QC and scene/lip-sync alignment.

The adapter generates speech audio; it does not generate forced-alignment word
timestamps or phoneme/viseme events. Those remain separate pipeline gates.
An open model license does not guarantee YouTube monetization. YouTube evaluates
the originality and value of the finished channel/video, not merely the TTS brand.
