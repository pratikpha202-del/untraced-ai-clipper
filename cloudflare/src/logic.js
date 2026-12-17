export function parseStoryRequest(input) {
  const raw = String(input || "").trim();
  const isCommand = /^\/(?:story|script)(?:@\w+)?(?:\s|$)/i.test(raw);
  const value = raw.replace(/^\/(?:story|script)(?:@\w+)?\s*/i, "").trim();
  const parts = value.split("|").map((part) => part.trim());
  const languages = { english: "English", hindi: "Hindi", marathi: "Marathi" };
  const languageAliases = {
    english: "English", en: "English", hindi: "Hindi", hi: "Hindi", marathi: "Marathi", mr: "Marathi",
    "हिंदी": "Hindi", "हिन्दी": "Hindi", "मराठी": "Marathi", "अंग्रेज़ी": "English"
  };
  const explicitLanguage = parts.length > 1 ? languageAliases[parts[1].toLowerCase()] : null;
  // Detect the requested OUTPUT language, not merely the language used to chat.
  // Users often write Romanized Marathi/Hinglish such as "Hindi madhe banav".
  const normalized = value.toLowerCase().replace(/[’']/g, "");
  const detectedLanguage = /(?:मराठी(?:त|मध्ये)?|मराठीत|marathi(?:\s*(?:madhe|madhye|mein|me))?|mr\s*(?:madhe|madhye))/i.test(normalized) ? "Marathi"
    : /(?:हिंदी|हिन्दी|हिंदी\s*में|hindi(?:\s*(?:madhe|madhye|mein|me))?|हिंदी\s*मध्ये)/i.test(normalized) ? "Hindi"
    : /(?:english\s*(?:madhe|madhye|mein|me)|in\s+english)/i.test(normalized) ? "English"
    : /मराठी|मराठीत|महाराष्ट्र|आहेस|करूया|कथा/i.test(value) ? "Marathi"
    : /हिंदी|हिन्दी|में बनाओ|कहानी|बनाओ|बताओ/i.test(value) ? "Hindi" : null;
  const language = explicitLanguage || detectedLanguage || (isCommand ? "English" : "Hindi");
  const durationCandidate = parts.length > 2 ? parts[2].replace(/\s/g, "") : "";
  const durationMatch = durationCandidate.match(/^(2-3|5-7|7-15|\d{1,2})$/);
  const inlineDuration = value.match(/(?:duration|length|minutes?|mins?|min|मिनट)\s*[:=]?\s*(2-3|5-7|7-15|\d{1,2})/i)
    || value.match(/\b(2-3|5-7|7-15|\d{1,2})\s*(?:min|mins|minutes)\b/i);
  const requested = durationMatch?.[1] || inlineDuration?.[1] || "5-7";
  const ranges = { "2-3": [2, 3], "5-7": [5, 7], "7-15": [7, 15] };
  const legacy = Number.parseInt(requested, 10);
  const fixed = Math.min(15, Math.max(2, Number.isFinite(legacy) ? legacy : 6));
  const durationRange = ranges[requested] || [fixed, fixed];
  const minutes = (durationRange[0] + durationRange[1]) / 2;
  const durationLabel = durationRange[0] === durationRange[1] ? String(durationRange[0]) : String(durationRange[0]) + "-" + String(durationRange[1]);
  const brief = parts[0] || "";
  const topic = brief.split(/\n|[.!?。！？]/, 1)[0].trim().slice(0, 180);
  if (!topic) throw new Error("Topic missing. Send a topic, story idea, or plain-language instruction. Example: /story Lost city | Hindi | 5-7");
  const seriesRequested = /\b(series|serial|episodes?|parts?|multi[- ]part|saga)\b|श्रृंखला|कड़ी|भागों|किस्तों|एपिसोड/i.test(value);
  const countMatch = value.match(/(?:\b(\d{1,2})\s*[- ]?(?:parts?|episodes?)\b|\b(?:parts?|episodes?)\s*[:=]?\s*(\d{1,2})|(?:भाग|कड़ी)\s*(\d{1,2}))/i);
  const partCount = seriesRequested ? Math.min(8, Math.max(2, Number(countMatch?.[1] || countMatch?.[2] || countMatch?.[3] || 5))) : 1;
  return { topic, brief, language, minutes, durationRange, durationLabel, seriesRequested, partCount, autoInterpreted: !isCommand || parts.length === 1 };
}
export function slugify(value) {
  return String(value).trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || "untitled-project";
}
export function createProjectManifest(topic, now = new Date()) {
  const stamp = now.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
  const uniqueSuffix = globalThis.crypto?.randomUUID ? globalThis.crypto.randomUUID().slice(0, 8) : Math.random().toString(36).slice(2, 10);
  const projectId = `${stamp}-${slugify(topic)}-${uniqueSuffix}`;
  const sceneCount = 70;
  const scenes = Array.from({ length: sceneCount }, (_, index) => {
    const number = index + 1;
    return {
      scene: number,
      filename: `scene_${String(number).padStart(3, "0")}.png`,
      prompt: `Create a cinematic 2D illustrated scene for a YouTube documentary about: ${topic}. Scene ${number} of ${sceneCount}. Maintain one consistent visual art direction, coherent character design, detailed environment, clean composition, no text, no logos. 16:9 landscape image.`,
      status: "waiting_for_google_flow_export"
    };
  });
  return {
    project_id: projectId, topic, created_at: now.toISOString(), status: "assets_pending",
    fixed_providers: {
      images: "Google Flow via local connector (download + R2 upload)",
      voice: "Google AI Studio / Gemini TTS API"
    },
    scenes
  };
}
export function splitMessage(text, maxLength = 3500) {
  let rest = String(text || "");
  if (!rest) return [" "];
  const chunks = [];
  while (rest.length > maxLength) {
    let cut = rest.lastIndexOf("\n", maxLength);
    if (cut < Math.floor(maxLength * 0.55)) cut = rest.lastIndexOf(" ", maxLength);
    if (cut < Math.floor(maxLength * 0.55)) cut = maxLength;
    chunks.push(rest.slice(0, cut));
    rest = rest.slice(cut).trimStart();
  }
  if (rest) chunks.push(rest);
  return chunks;
}
export function buildScriptPrompt(topic, language, minutes, durationLabel = String(minutes), requestOptions = {}) {
  const words = Math.round(minutes * 135);
  const brief = String(requestOptions.brief || topic).trim();
  const seriesRequested = Boolean(requestOptions.seriesRequested);
  const partCount = Math.min(8, Math.max(2, Number(requestOptions.partCount) || 5));
  const seriesPartNumber = Math.max(1, Math.floor(Number(requestOptions.seriesPartNumber) || 1));
  const briefForMode = (brief + " " + topic).toLowerCase();
  const indicFictionCue = /काल्पनिक|कथा|गोष्ट/.test(briefForMode);
  const indicFactualCue = /इतिहास|वैज्ञानिक|विज्ञान|प्राचीन|पुरातत्त्व|पुरातत्व|समुद्राखाली|समुद्र|अंतराळ|इतिहासावर आधारित/.test(briefForMode);
  const explicitFiction = indicFictionCue || /\\b(fiction|fictional|make[- ]?believe|imaginary|fantasy story|novel|short story|kahani|kahaani|kalpanik|kalpit|fictional story)\\b/.test(briefForMode);
  const explicitFactual = indicFactualCue || /\\b(documentary|study|research|educational|explainer|true history|real history|historical facts|scientific facts|science explainer|evidence based|fact check|itihas|vigyan|pracheen|puratatva|samudra|antaral|sachchi kahani)\\b/.test(briefForMode);
  const factualTopic = /\\b(history|historical|ancient|archaeology|archaeological|civilization|empire|war|scientific|science|physics|biology|chemistry|astronomy|space|ocean|underwater city|black holes?|planets?|evolution|genetics|climate|medical|human body|discovery|real event|real person)\\b/.test(briefForMode);
  const requestedMode = String(requestOptions.contentMode || "").trim().toLowerCase();
  const contentMode = requestedMode === "fiction" || requestedMode === "story" ? "fiction"
    : requestedMode === "documentary" || requestedMode === "factual" || requestedMode === "educational" ? "factual"
    : explicitFiction ? "fiction" : (explicitFactual || factualTopic) ? "factual" : "creative";
  const factualGuidance = contentMode === "factual"
    ? "\nFACTUAL DOCUMENTARY / HISTORY / SCIENCE MODE (MANDATORY): Treat this as a real-world factual script, not an invented story. Preserve established historical and scientific facts. Base claims on reliable, widely accepted evidence and any source/research context supplied with the request. Never invent people, events, discoveries, archaeological sites, dates, measurements, statistics, quotations, studies, experiments, or citations. Separate confirmed facts from scholarly interpretations, hypotheses, disputed claims, myths and legends. State uncertainty plainly; do not present a theory as proven or a legend as history. If the title or premise contains an unverified claim (for example, a supposedly discovered ancient city), do not accept that premise as true—explain what is actually documented and what remains unconfirmed. If a detail cannot be stated confidently from reliable evidence, omit it or clearly qualify it rather than guessing. Prefer a narrower accurate script over a dramatic but misleading one. Do not fabricate source names or pretend research was performed."
    : contentMode === "fiction"
      ? "\nFICTION / STORY MODE (MANDATORY): Write an original fictional narrative that follows the user's requested story, genre, characters and emotional arc. You may invent characters, events, dialogue, settings and twists as creative fiction, but keep the fictional world internally consistent. Do not present invented events, quotations, people or scientific claims as real-world facts. If real historical or scientific details are used as background, keep those details accurate and distinguish them from invented plot elements."
      : "\nCONTENT MODE: This is a creative general-audience script. Follow the user's requested form. Do not invent real-world facts or present speculation as established truth; if the brief concerns real history, science or current events, use factual documentary standards.";
  const continuity = String(requestOptions.seriesContinuityContext || "").trim();
  const seriesGuidance = seriesRequested
    ? "\nSERIES MODE: This is a connected " + partCount + "-part series. Write ONLY Part 1 now, not the whole series. Establish the central mystery/story, introduce key people and stakes, build a clear narrative arc, and end on a compelling unresolved but fair cliffhanger that naturally leads into Part 2. Do not falsely claim the whole mystery is solved. Preserve a concise internal continuity plan for later parts, but do not print headings or production notes in the narration."
    : seriesPartNumber > 1
      ? "\nCONNECTED SERIES CONTINUATION: Write ONLY Part " + seriesPartNumber + " of an existing connected " + partCount + "-part series. Continue directly from the previous approved part without recapping the whole story or restarting the premise. Resolve the previous cliffhanger naturally, preserve established character identities, relationships, locations, chronology, facts and tone, and advance the overall narrative with new meaningful developments. End with a fair cliffhanger that leads into the next part, except when this is the final part, which must deliver a satisfying complete resolution. Never speak or print the part number or a chapter heading.\nPREVIOUS PART CONTINUITY (authoritative):\n" + continuity
      : "\nSTANDALONE MODE: Treat this as one complete, satisfying story unless the user's brief clearly asks for a connected continuation.";
  return "Create a complete, original YouTube narration script from the user's message below. First understand the intent, subject, requested format, genre, audience and constraints; do not treat the message as only a title if it contains instructions." +
    "\nUSER MESSAGE / CREATIVE BRIEF:\n" + brief +
    "\nWorking topic: " + topic +
    "\nLanguage: " + language + ". Style: engaging, cinematic documentary/storytelling for a broad audience." +
    "\nTarget duration: " + durationLabel + " minutes, approximately " + words + " spoken words." +
    seriesGuidance +
    "\nGENRE RANGE: Support romance, comedy, action/adventure, mystery, thriller, horror, emotional/family drama, mythology/folklore, fantasy, science fiction, motivation, historical fiction, documentary and educational storytelling. Follow an explicitly requested genre. If none is specified, infer the strongest natural fit from the topic and brief; vary the choice and NEVER default to horror. Do not force horror elements into unrelated subjects." +
    factualGuidance +
    "\nIf the brief is incomplete, intelligently fill creative gaps only when the selected mode allows invention. For factual subjects, never fill evidence gaps with imagination; distinguish verified facts, plausible theories and folklore." +
    "\nMANDATORY OPENING HOOK: The first spoken line must be a powerful, topic-specific 3–5 second hook that also expresses the core promise of the video title. It must be spoken verbatim as the first audio line and drive the opening visual; never rely on a silent title card alone. Start with the surprising moment, emotional punch, high-stakes question, sharp contrast or strongest verified fact—not a greeting, title explanation, channel intro, generic setup or slow build. If the supplied brief is only a title or the draft lacks a hook, create the hook from the topic before the narration begins. The hook must fit the selected genre, create curiosity without misleading clickbait, and lead naturally into the story. Reveal the topic through the hook itself where possible; never put a bland introduction before it." +
    "\nWrite one coherent, continuous narration with natural transitions. NEVER speak chapter/part/section numbers or labels such as Chapter Five, Part 2, Introduction, Conclusion, or समापन. Do not print section headings; internal scene segmentation is handled separately." +
    "\nKeep the content engaging throughout with concrete details, useful context, examples, emotional pacing, and no padding or repeated points. Preserve factual accuracy and qualify uncertain claims." +
    "\nAUDIENCE RETENTION DESIGN (MANDATORY): Before drafting, silently create 3 genuinely different hook candidates (for example: a startling verified detail, a high-stakes question, and an emotional contradiction); choose the strongest one for this exact topic and discard the others. Never print the alternatives. The chosen hook must create a clear curiosity gap and make a truthful promise that the video actually fulfils." +
    "\nRETENTION THROUGH THE WHOLE STORY: Do not treat the hook as the only interesting part. Build a deliberate sequence of story beats: hook, context/stakes, first meaningful reveal, complication or counterpoint, deeper reveal, emotional or intellectual peak, and satisfying payoff. Adapt this structure to the genre; do not force a mystery structure onto comedy, romance, educational or other subjects." +
    "\nCURIOSITY LOOPS: Open a small number of specific questions early, then answer each one before opening or deepening the next. At natural beat changes (roughly every 20–40 seconds in long-form narration, adjusted to the story), introduce a meaningful new fact, consequence, imageable detail, reversal, decision or unanswered question. Resolve promised questions; do not stack vague teasers or leave important claims unanswered." +
    "\nANTI-DROP-OFF PACING: Remove greetings, generic introductions, repeated explanations, filler phrases, long lists and irrelevant background. Every paragraph must do at least one job: advance events, clarify stakes, reveal useful information, deepen emotion, create a vivid mental image, or deliver a payoff. Vary sentence length and emotional intensity; use concise transitions and occasional pattern interrupts only when they feel natural. Never write fake urgency such as \"you won't believe what happens next\" or \"wait until the end\"." +
    "\nGENRE-SPECIFIC INTEREST: Mystery/thriller = clues, competing explanations and fair reveals; history/documentary = verified details, human stakes and evidence-versus-theory; science/education = surprising question, clear explanation, concrete example and practical meaning; emotional/drama = relatable desire, conflict, choice and consequence; comedy = setup, escalation and payoff; romance = chemistry, obstacle and emotional change; adventure/action = goal, escalating obstacles and earned resolution. Choose only the pattern that fits the requested genre." +
    "\nSCENE VALUE: Write narration so each paragraph can inspire a distinct visual beat. Avoid describing the same setting or repeating the same fact across consecutive beats. Include specific people, objects, locations, actions or changes where supported by the topic, without adding visual directions to the spoken text." +
    "\nPAYOFF AND HONESTY: The ending must deliver the strongest answer, reveal, emotional resolution or useful takeaway promised by the opening. A twist must be supported by earlier clues; do not manufacture a twist, exaggerate evidence, withhold a simple answer just to stretch runtime, or invent facts to make the story exciting." +
    "\nLANGUAGE AND GRAMMAR QA: Write in clean, idiomatic, grammatically correct " + language + ". For Marathi, use natural contemporary Marathi (not Hindi sentence structure or literal English translation), correct gender/number/case agreement, verb forms, postpositions, punctuation and spoken word choice. Prefer clear, everyday Marathi that sounds natural when read aloud. Proofread the complete narration for grammar, spelling, repeated words, awkward phrasing and pronunciation ambiguity before returning it. Do not sacrifice grammar for rhyme or dramatic effect." +
    "\nVOICE PERFORMANCE MAP: Shape each paragraph for spoken performance. Mark emotional intent through the actual wording and punctuation, not bracketed stage directions: curiosity, wonder, tension, empathy, surprise and relief should rise and fall naturally with the story. Keep the hook immediately gripping and do not flatten every paragraph into the same tone." +
    "\nNO SPOKEN BRANDING: The narration is story-first. Never say or print UNTRACED, UNTRACED AI Studio, the channel name, the studio name, or any brand slogan anywhere in the spoken narration, opening hook, CTA, or final sentence. Do not add a branded sign-off. Branding may appear only as a separate visual end card, never as voiceover." +
    "\nEnd with a satisfying topic-specific payoff (or the series cliffhanger when in series mode), then a short, natural SPOKEN CTA. The CTA must be part of the narration text so the same narrator TTS voice audibly speaks it; never make it visual-only or silent. Match the target output: YouTube long = Like, Subscribe, and turn on notifications; YouTube Shorts = Like and Subscribe; Instagram/Facebook Reels = Follow, Like, and Share; Facebook teaser = Follow and watch the full story on YouTube. Keep the invitation concise, in the script language, and after the content payoff (never before a suspense climax). Do not add a channel-name sign-off or promotional branding to the spoken ending." +
    "\nIf the story contains characters, do not collapse their dialogue into narrator prose. Character dialogue must remain separate speaker-assigned scene dialogue downstream; preserve clear speaker attribution and emotional intent." +
    "\nOutput ONLY speakable narration text. Do not include camera directions, markdown tables, timestamps, production notes, or spoken headings. Keep it natural to speak aloud. Aim for the requested length.";
}
