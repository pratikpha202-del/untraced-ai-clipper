import test from "node:test";
import assert from "node:assert/strict";
import { handleImageWorkerRequest } from "../src/image-worker.js";

const REFERENCE_PNG = "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAAAJ0lEQVR4nO3NMQEAAAjDMMC/52ECvlRA00lSj83nHAAAAAAAAOCuBRctBCzRpB8qAAAAAElFTkSuQmCC";
const jsonRequest = (path, body) => new Request("https://image-worker" + path, {
  method: "POST",
  headers: { "content-type": "application/json" },
  body: JSON.stringify(body)
});
const referenceBody = (extra = {}) => ({
  prompt: "Keep the same anime character identity",
  reference_image_base64: REFERENCE_PNG,
  reference_mime_type: "image/png",
  ...extra
});

test("image worker rejects requests outside its internal generation endpoints", async () => {
  const response = await handleImageWorkerRequest(new Request("https://image-worker/", { method: "GET" }), {});
  assert.equal(response.status, 404);
});

test("image worker validates prompt before calling Workers AI", async () => {
  let called = false;
  const response = await handleImageWorkerRequest(jsonRequest("/generate", { prompt: " " }), {
    AI: { run: async () => { called = true; return { image: "abc" }; } }
  });
  assert.equal(response.status, 400);
  assert.equal(called, false);
});

test("image worker preserves the existing FLUX Schnell scene-image route", async () => {
  let args;
  const response = await handleImageWorkerRequest(jsonRequest("/generate", {
    prompt: "A cinematic anime scene", steps: 99
  }), { AI: { run: async (...values) => { args = values; return { image: "base64-image" }; } } });
  assert.equal(response.status, 200);
  assert.deepEqual(args, ["@cf/black-forest-labs/flux-1-schnell", {
    prompt: "A cinematic anime scene", steps: 4
  }]);
  assert.deepEqual(await response.json(), { image: "base64-image" });
});

test("background-only generation can use a reusable background reference without character inputs", async () => {
  let model, options;
  const response = await handleImageWorkerRequest(jsonRequest("/generate-background", {
    prompt: "Empty ancient university courtyard, no people",
    background_reference: { image_base64: REFERENCE_PNG, mime_type: "image/png" }
  }), { AI: { run: async (...args) => { [model, options] = args; return { image: "portrait-background" }; } } });
  assert.equal(response.status, 200);
  assert.equal(model, "@cf/black-forest-labs/flux-2-klein-4b");
  const form = await new Response(options.multipart.body, {
    headers: { "content-type": options.multipart.contentType }
  }).formData();
  assert.equal(form.get("prompt"), "Empty ancient university courtyard, no people");
  assert.equal(form.get("width"), "576");
  assert.equal(form.get("height"), "1024");
  const reference = form.get("input_image_0");
  assert.equal(reference.type, "image/png");
  assert.equal(btoa(String.fromCharCode(...new Uint8Array(await reference.arrayBuffer()))), REFERENCE_PNG);
  assert.deepEqual(await response.json(), { image: "portrait-background" });
});

test("reference generation sends the canonical PNG as multipart input to FLUX.2 Klein", async () => {
  let model, options;
  const response = await handleImageWorkerRequest(jsonRequest("/generate-reference", referenceBody()), {
    AI: { run: async (...args) => {
      [model, options] = args;
      return { image: "generated-image" };
    } }
  });
  assert.equal(response.status, 200);
  assert.equal(model, "@cf/black-forest-labs/flux-2-klein-4b");
  assert.equal(options.multipart.contentType.startsWith("multipart/form-data; boundary="), true);
  const multipart = new Response(options.multipart.body, {
    headers: { "content-type": options.multipart.contentType }
  });
  const form = await multipart.formData();
  assert.equal(form.get("prompt"), "Keep the same anime character identity");
  assert.equal(form.get("width"), "512");
  assert.equal(form.get("height"), "512");
  const reference = form.get("input_image_0");
  assert.equal(reference.type, "image/png");
  const referenceBytes = new Uint8Array(await reference.arrayBuffer());
  let referenceBinary = "";
  for (const byte of referenceBytes) referenceBinary += String.fromCharCode(byte);
  assert.equal(btoa(referenceBinary), REFERENCE_PNG);
  assert.deepEqual(await response.json(), { image: "generated-image" });
});

test("scene stylization passes the original PNG reference to FLUX.2 Klein", async () => {
  let model, options;
  const response = await handleImageWorkerRequest(jsonRequest("/stylize-scene", referenceBody({
    prompt: "Restyle as a hand-drawn 2D anime frame; preserve scene composition",
  })), { AI: { run: async (...args) => { [model, options] = args; return { image: "anime-frame" }; } } });
  assert.equal(response.status, 200);
  assert.equal(model, "@cf/black-forest-labs/flux-2-klein-4b");
  const multipart = await new Response(options.multipart.body, {
    headers: { "content-type": options.multipart.contentType }
  }).formData();
  assert.equal(multipart.get("prompt"), "Restyle as a hand-drawn 2D anime frame; preserve scene composition");
  const reference = multipart.get("input_image_0");
  assert.equal(reference.type, "image/png");
  assert.equal(btoa(String.fromCharCode(...new Uint8Array(await reference.arrayBuffer()))), REFERENCE_PNG);
  assert.deepEqual(await response.json(), { image: "anime-frame" });
});

test("scene stylization rejects MIME/signature mismatch and oversized inputs before provider use", async () => {
  let called = false;
  for (const body of [
    referenceBody({ reference_mime_type: "image/gif" }),
    referenceBody({ reference_mime_type: "image/jpeg" }),
    referenceBody({ reference_image_base64: "A".repeat(8_000_001) }),
  ]) {
    const response = await handleImageWorkerRequest(jsonRequest("/stylize-scene", body), {
      AI: { run: async () => { called = true; return { image: "x" }; } }
    });
    assert.equal(response.status, 400);
  }
  assert.equal(called, false);
});

test("reference generation rejects unsupported or malformed images before provider use", async () => {
  let called = false;
  for (const body of [
    referenceBody({ reference_mime_type: "image/gif" }),
    referenceBody({ reference_image_base64: btoa("not-png") })
  ]) {
    const response = await handleImageWorkerRequest(jsonRequest("/generate-reference", body), {
      AI: { run: async () => { called = true; return { image: "x" }; } }
    });
    assert.equal(response.status, 400);
  }
  assert.equal(called, false);
});

test("reference generation rejects dimensions at or above the documented 512px limit", async () => {
  const tooWideBytes = Uint8Array.from(atob(REFERENCE_PNG), (character) => character.charCodeAt(0));
  tooWideBytes[16] = 0;
  tooWideBytes[17] = 0;
  tooWideBytes[18] = 2;
  tooWideBytes[19] = 0;
  let tooWideBinary = "";
  for (const byte of tooWideBytes) tooWideBinary += String.fromCharCode(byte);
  const tooWidePng = btoa(tooWideBinary);
  const response = await handleImageWorkerRequest(jsonRequest("/generate-reference", referenceBody({
    reference_image_base64: tooWidePng
  })), { AI: { run: async () => ({ image: "x" }) } });
  assert.equal(response.status, 400);
});

test("both generation routes return the dedicated free Neuron exhaustion pause signal", async () => {
  for (const path of ["/generate", "/generate-background", "/generate-reference", "/generate-references", "/stylize-scene"]) {
    const body = path === "/generate" ? { prompt: "A scene" }
      : path === "/generate-references"
        ? { prompt: "A multi-character scene", reference_images: [{ image_base64: REFERENCE_PNG, mime_type: "image/png" }] }
        : referenceBody({ prompt: path === "/stylize-scene" ? "Anime stylization" : "A rig part" });
    const response = await handleImageWorkerRequest(jsonRequest(path, body), {
      AI: { run: async () => { throw new Error("AiError: you have used up your daily free allocation of 10,000 neurons"); } }
    });
    assert.equal(response.status, 429);
    assert.equal((await response.json()).error, "workers_ai_daily_neuron_limit");
  }
});

test("image worker does not misclassify unrelated provider errors as free Neuron exhaustion", async () => {
  const response = await handleImageWorkerRequest(jsonRequest("/generate", { prompt: "A scene" }), {
    AI: { run: async () => { throw new Error("temporary provider outage"); } }
  });
  assert.equal(response.status, 502);
  assert.deepEqual(await response.json(), {
    error: "image_generation_failed",
    provider: "Cloudflare Workers AI FLUX.1 schnell",
    provider_error: "temporary provider outage",
    provider_code: null,
    retryable: true
  });
});

test("character rig visual QC uses the free Workers AI Moondream vision model", async () => {
  const jpeg = new Uint8Array(120);
  jpeg[0] = 0xff; jpeg[1] = 0xd8; jpeg[2] = 0xff;
  jpeg[118] = 0xff; jpeg[119] = 0xd9;
  let model, options;
  const response = await handleImageWorkerRequest(jsonRequest("/inspect-character-rig", {
    contact_sheet_base64: btoa(String.fromCharCode(...jpeg)),
    mime_type: "image/jpeg",
    character_name: "Mira",
    identity_summary: "Long dark hair; cream kurta; silver hair clip"
  }), {
    AI: { run: async (...args) => {
      [model, options] = args;
      return { answer: '{"status":"pass"}' };
    } }
  });
  assert.equal(response.status, 200);
  assert.equal(model, "@cf/moondream/moondream3.1-9B-A2B");
  assert.equal(options.task, "query");
  assert.equal(options.image.startsWith("data:image/jpeg;base64,"), true);
  assert.match(options.question, /joint overlap\/alignment/);
  assert.equal(options.reasoning, true);
  assert.deepEqual(await response.json(), {
    answer: '{"status":"pass"}',
    model: "@cf/moondream/moondream3.1-9B-A2B",
    provider: "Cloudflare Workers AI Moondream 3.1"
  });
});

test("character rig visual QC rejects malformed contact sheets before provider use", async () => {
  let called = false;
  const response = await handleImageWorkerRequest(jsonRequest("/inspect-character-rig", {
    contact_sheet_base64: btoa("not-a-jpeg".padEnd(120, "x")),
    mime_type: "image/jpeg",
    character_name: "Mira",
    identity_summary: "Locked identity"
  }), { AI: { run: async () => { called = true; return { answer: "{}" }; } } });
  assert.equal(response.status, 400);
  assert.equal(called, false);
});

test("character rig visual QC pauses at the daily free Neuron limit without fallback", async () => {
  const jpeg = new Uint8Array(120);
  jpeg[0] = 0xff; jpeg[1] = 0xd8; jpeg[2] = 0xff;
  jpeg[118] = 0xff; jpeg[119] = 0xd9;
  const response = await handleImageWorkerRequest(jsonRequest("/inspect-character-rig", {
    contact_sheet_base64: btoa(String.fromCharCode(...jpeg)),
    mime_type: "image/jpeg",
    character_name: "Mira",
    identity_summary: "Locked identity"
  }), {
    AI: { run: async () => { throw new Error("you have used up your daily free allocation of 10,000 neurons"); } }
  });
  assert.equal(response.status, 429);
  assert.equal((await response.json()).error, "workers_ai_daily_neuron_limit");
});


test("multi-character scene generation sends each canonical PNG to FLUX.2 Klein", async () => {
  let model, options;
  const response = await handleImageWorkerRequest(jsonRequest("/generate-references", {
    prompt: "Two locked anime characters in one cinematic frame",
    reference_images: [
      { image_base64: REFERENCE_PNG, mime_type: "image/png" },
      { image_base64: REFERENCE_PNG, mime_type: "image/png" },
    ],
  }), { AI: { run: async (...args) => { [model, options] = args; return { image: "scene-frame" }; } } });
  assert.equal(response.status, 200);
  assert.equal(model, "@cf/black-forest-labs/flux-2-klein-4b");
  const form = await new Response(options.multipart.body, {
    headers: { "content-type": options.multipart.contentType }
  }).formData();
  for (const field of ["input_image_0", "input_image_1"]) {
    const reference = form.get(field);
    assert.equal(reference.type, "image/png");
    assert.equal(btoa(String.fromCharCode(...new Uint8Array(await reference.arrayBuffer()))), REFERENCE_PNG);
  }
  assert.deepEqual(await response.json(), { image: "scene-frame" });
});

test("master asset background reference combines with locked character references", async () => {
  let model, options;
  const response = await handleImageWorkerRequest(jsonRequest("/generate-references", { prompt: "Use final input only as environment reference", reference_images: [{ image_base64: REFERENCE_PNG, mime_type: "image/png" }], background_reference: { image_base64: REFERENCE_PNG, mime_type: "image/png" } }), { AI: { run: async (...args) => { [model, options] = args; return { image: "scene-with-library-background" }; } } });
  assert.equal(response.status, 200); assert.equal(model, "@cf/black-forest-labs/flux-2-klein-4b");
  const form = await new Response(options.multipart.body, { headers: { "content-type": options.multipart.contentType } }).formData();
  assert.equal(form.get("input_image_0").type, "image/png"); assert.equal(form.get("input_image_1").type, "image/png");
  assert.deepEqual(await response.json(), { image: "scene-with-library-background" });
});
test("master asset background reference works alone and rejects malformed files", async () => {
  let called = false;
  const accepted = await handleImageWorkerRequest(jsonRequest("/generate-references", { prompt: "Create scene", background_reference: { image_base64: REFERENCE_PNG, mime_type: "image/png" } }), { AI: { run: async () => { called = true; return { image: "background-guided" }; } } });
  assert.equal(accepted.status, 200); assert.equal(called, true); called = false;
  const rejected = await handleImageWorkerRequest(jsonRequest("/generate-references", { prompt: "Create scene", background_reference: { image_base64: "not-image", mime_type: "image/png" } }), { AI: { run: async () => { called = true; return { image: "x" }; } } });
  assert.equal(rejected.status, 400); assert.equal(called, false);
});

test("multi-character generation rejects missing, excessive or invalid reference sets before provider use", async () => {
  let called = false;
  const bodies = [
    { prompt: "Scene", reference_images: [] },
    { prompt: "Scene", reference_images: Array.from({ length: 5 }, () => ({ image_base64: REFERENCE_PNG, mime_type: "image/png" })) },
    { prompt: "Scene", reference_images: [{ image_base64: "not-png", mime_type: "image/png" }] },
  ];
  for (const body of bodies) {
    const response = await handleImageWorkerRequest(jsonRequest("/generate-references", body), {
      AI: { run: async () => { called = true; return { image: "x" }; } }
    });
    assert.equal(response.status, 400);
  }
  assert.equal(called, false);
});


test("scene visual QC uses the free Workers AI Moondream vision model", async () => {
  let model, options;
  const response = await handleImageWorkerRequest(jsonRequest("/inspect-scene", {
    image_base64: REFERENCE_PNG,
    mime_type: "image/png",
    qc_prompt: "Check locked anime character identity, anatomy and scene accuracy. Return strict JSON."
  }), {
    AI: { run: async (...args) => {
      [model, options] = args;
      return { answer: '{"pass":true,"issues":[],"correction_prompt":"","confidence":0.92}' };
    } }
  });
  assert.equal(response.status, 200);
  assert.equal(model, "@cf/moondream/moondream3.1-9B-A2B");
  assert.equal(options.task, "query");
  assert.equal(options.image, "data:image/png;base64," + REFERENCE_PNG);
  assert.match(options.question, /locked anime character identity/);
  assert.equal(options.reasoning, true);
  assert.deepEqual(await response.json(), {
    answer: '{"pass":true,"issues":[],"correction_prompt":"","confidence":0.92}',
    model: "@cf/moondream/moondream3.1-9B-A2B",
    provider: "Cloudflare Workers AI Moondream 3.1"
  });
});

test("scene visual QC rejects malformed images and empty prompts before provider use", async () => {
  let called = false;
  for (const body of [
    { image_base64: "not-an-image", mime_type: "image/png", qc_prompt: "Check this" },
    { image_base64: REFERENCE_PNG, mime_type: "image/png", qc_prompt: "" }
  ]) {
    const response = await handleImageWorkerRequest(jsonRequest("/inspect-scene", body), {
      AI: { run: async () => { called = true; return { answer: "{}" }; } }
    });
    assert.equal(response.status, 400);
  }
  assert.equal(called, false);
});

test("scene visual QC reports the free daily Neuron quota without paid fallback", async () => {
  const response = await handleImageWorkerRequest(jsonRequest("/inspect-scene", {
    image_base64: REFERENCE_PNG, mime_type: "image/png", qc_prompt: "Inspect image"
  }), {
    AI: { run: async () => { throw new Error("you have used up your daily free allocation of 10,000 neurons"); } }
  });
  assert.equal(response.status, 429);
  assert.equal((await response.json()).error, "workers_ai_daily_neuron_limit");
});


test("character rig visual QC retries a transient empty model answer and then succeeds", async () => {
  const jpeg = new Uint8Array(120);
  jpeg[0] = 0xff; jpeg[1] = 0xd8; jpeg[2] = 0xff;
  jpeg[118] = 0xff; jpeg[119] = 0xd9;
  let calls = 0;
  const response = await handleImageWorkerRequest(jsonRequest("/inspect-character-rig", {
    contact_sheet_base64: btoa(String.fromCharCode(...jpeg)),
    mime_type: "image/jpeg",
    character_name: "Mira",
    identity_summary: "Locked identity"
  }), {
    AI: { run: async () => {
      calls += 1;
      return calls < 2 ? { answer: "" } : { answer: '{"status":"pass"}' };
    } }
  });
  assert.equal(response.status, 200);
  assert.equal(calls, 2);
  assert.equal((await response.json()).answer, '{"status":"pass"}');
});

test("character rig visual QC stops after three empty answers with a retryable error", async () => {
  const jpeg = new Uint8Array(120);
  jpeg[0] = 0xff; jpeg[1] = 0xd8; jpeg[2] = 0xff;
  jpeg[118] = 0xff; jpeg[119] = 0xd9;
  let calls = 0;
  const response = await handleImageWorkerRequest(jsonRequest("/inspect-character-rig", {
    contact_sheet_base64: btoa(String.fromCharCode(...jpeg)),
    mime_type: "image/jpeg",
    character_name: "Mira",
    identity_summary: "Locked identity"
  }), {
    AI: { run: async () => { calls += 1; return { answer: "  " }; } }
  });
  assert.equal(response.status, 502);
  assert.equal(calls, 3);
  assert.deepEqual(await response.json(), { error: "empty_character_qc_answer", retryable: true });
});


test("image worker exposes bounded safe provider diagnostics for character reference failures", async () => {
  const response = await handleImageWorkerRequest(jsonRequest("/generate-reference", referenceBody()), {
    AI: { run: async () => { throw Object.assign(new Error("Model rejected multipart input: invalid image tensor"), { code: "AI_BAD_INPUT" }); } }
  });
  assert.equal(response.status, 502);
  assert.deepEqual(await response.json(), {
    error: "image_generation_failed",
    provider: "Cloudflare Workers AI FLUX.2 Klein 4B",
    provider_error: "Model rejected multipart input: invalid image tensor",
    provider_code: "AI_BAD_INPUT",
    retryable: true
  });
});

test("image worker redacts credentials and long tokens from provider diagnostics", async () => {
  const response = await handleImageWorkerRequest(jsonRequest("/generate", { prompt: "A scene" }), {
    AI: { run: async () => { throw new Error("Bearer abcdefghijklmnopqrstuvwxyz0123456789; api_key=supersecretvalue"); } }
  });
  const body = await response.json();
  assert.equal(response.status, 502);
  assert.equal(body.provider_error.includes("supersecretvalue"), false);
  assert.equal(body.provider_error.includes("abcdefghijklmnopqrstuvwxyz0123456789"), false);
});
