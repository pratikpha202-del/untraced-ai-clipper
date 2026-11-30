from faster_whisper import WhisperModel

def transcribe_video(audio_path):
    model = WhisperModel("base", device="cpu", compute_type="int8")
    segments, info = model.transcribe(audio_path)

    subtitles = []
    for segment in segments:
        subtitles.append({
            "start": segment.start,
            "end": segment.end,
            "text": segment.text.strip()
        })

    return subtitles