import test from "node:test";
import assert from "node:assert/strict";
import { parseJson, pcmToWav, splitForSpeech } from "../src/production.js";

test("parses plain and fenced JSON model responses", () => {
  assert.deepEqual(parseJson('{"ok":true}', "test"), { ok: true });
  assert.deepEqual(parseJson('```json\n{"ok":true}\n```', "test"), { ok: true });
});

test("rejects malformed JSON instead of saving an invalid production pack", () => {
  assert.throws(() => parseJson("not json", "test"), /invalid test JSON/);
});

test("splits narration into bounded chunks without dropping text", () => {
  const source = ("A sentence. ").repeat(30);
  const chunks = splitForSpeech(source, 80);
  assert.ok(chunks.length > 1);
  assert.ok(chunks.every((chunk) => chunk.length <= 80));
  assert.equal(chunks.join(" "), source.trim());
});

test("wraps PCM narration bytes in a valid mono 16-bit WAV header", () => {
  const pcm = new Uint8Array([1, 2, 3, 4]);
  const wav = pcmToWav(pcm, 24000, 1, 16);
  assert.equal(wav.length, 48);
  assert.equal(new TextDecoder().decode(wav.slice(0, 4)), "RIFF");
  assert.equal(new TextDecoder().decode(wav.slice(8, 12)), "WAVE");
  assert.equal(new DataView(wav.buffer).getUint32(24, true), 24000);
  assert.equal(new DataView(wav.buffer).getUint32(40, true), 4);
});
