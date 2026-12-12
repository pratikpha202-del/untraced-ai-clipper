import test from "node:test";
import assert from "node:assert/strict";
import { buildBackgroundOnlyImagePrompt } from "../src/telegram.js";

test("background-only image prompt strips named characters and human actions", () => {
  const prompt = buildBackgroundOnlyImagePrompt({
    location: "Ancient Takshashila University courtyard",
    image_prompt: "Mira and students walk through the courtyard while a guru teaches them beneath a banyan tree."
  }, {
    visual_style: "premium hand-drawn 2D anime",
    characters: [{ id: "mira", name: "Mira" }, { id: "guru", name: "Guru" }]
  });
  assert.match(prompt, /Takshashila University courtyard/);
  assert.match(prompt, /banyan tree/);
  assert.match(prompt, /EMPTY ENVIRONMENT/);
  assert.match(prompt, /character PNGs will be composited later/);
  assert.doesNotMatch(prompt, /\\bMira\\b|\\bGuru\\b|walk through|teaches them/i);
});
