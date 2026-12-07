# Review: proposed standalone fast engine

The submitted standalone prototype is not safe as a drop-in replacement for the
current UNTRACED production renderer. Keep it as a design reference only until
the following correctness and integration requirements are met.

## Confirmed correctness and operational risks

- The NumPy alpha blend's uint16 intermediate does not overflow: because
  alpha + (255 - alpha) is 255, the maximum weighted channel sum is 65025.
  However, shifting right by 8 divides by 256 rather than 255 and can darken
  fully opaque/transparent edge values by one. Use rounded division by 255
  (or an equivalent exact integer formulation), and test transparent, opaque,
  and half-alpha pixels against Pillow's reference output.
- The prototype launches one process and one FFmpeg encoder per scene with no
  concurrency cap tied to memory/CPU or provider limits. A long story can
  oversubscribe RAM, CPU, and encoder threads. Bound concurrency and use
  backpressure; do not submit every scene at once.
- It suppresses FFmpeg stderr and does not check the scene process return code.
  Broken pipes, missing libass/subtitle support, invalid inputs, or encoder
  failures can be reported as successful output. Capture bounded logs, close
  stdin safely, check return codes, and validate every segment with ffprobe.
- Stream-copy concatenation is only safe when all segment stream parameters,
  time bases, codec extradata, dimensions, frame rate, pixel format, and audio
  layout match. Validate compatibility and timestamps before using concat
  with -c copy; otherwise use a controlled re-encode fallback.
- The renderer still writes audio, ASS files, MP4 scene segments, and concat
  metadata to disk. It removes per-frame PNG writes, not all disk I/O.
- edge-tts calls a remote service and needs network access. It is not a local,
  offline, guaranteed-unlimited TTS engine and should not replace the
  project's configured/approved voice provider without an explicit policy.
- The example uses placeholder gradients and one flat character sprite. It
  does not implement layered character rigs, eye/mouth phoneme animation,
  depth parallax, subject tracking, or visual AI QC despite the broad feature
  claims.
- The standalone scene schema bypasses the current project compiler, locked
  character definitions, asset-path validation, per-scene durable checkpoints,
  transitions, QC/approval gates, and recovery workflow. It must not be wired
  directly into /produce.

## Safe integration sequence

1. Add an isolated frame-stream encoder behind the existing renderer interface;
   preserve current scene compilation, locked assets, transitions, QC, and
   approval semantics.
2. Add a bounded producer/consumer queue with one project coordinator and
   per-scene durable checkpoints. Keep project writes atomic and merge only the
   scene result being committed.
3. Add a verified segment manifest. Check codec and stream compatibility with
   ffprobe before stream-copy concatenation; otherwise fall back to re-encode.
4. Add failure injection tests for broken FFmpeg pipes, process termination,
   missing fonts/filters, partial scene output, retry/resume, and duplicate
   scene completion.
5. Benchmark the same approved project, resolution, FPS, CPU/RAM limits, and
   assets against the current renderer. Report scene composition time,
   encode time, peak memory, and total wall time separately.

No fixed 2-4 minute completion promise should be made before repeatable
end-to-end benchmarks on the actual deployment hardware.
