import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  FileCheck2,
  MapPin,
  Mic,
  MicOff,
  Send,
  ShieldAlert,
  Sparkles,
  Volume2,
  Wind,
} from "lucide-react";
import type {
  ClaimDraft,
  IntakeResponse,
  LanguageCode,
  VerifyClaimResponse,
} from "../types";

interface FarmerFieldAppProps {
  onClaimProcessed: (result: VerifyClaimResponse) => void;
  resetSignal: number;
}

interface SpeechRecognitionAlternativeLike {
  transcript: string;
}

interface SpeechRecognitionResultLike {
  isFinal: boolean;
  length: number;
  0: SpeechRecognitionAlternativeLike;
}

interface SpeechRecognitionEventLike {
  results: ArrayLike<SpeechRecognitionResultLike>;
}

interface SpeechRecognitionLike {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((ev: SpeechRecognitionEventLike) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

declare global {
  interface Window {
    SpeechRecognition?: new () => SpeechRecognitionLike;
    webkitSpeechRecognition?: new () => SpeechRecognitionLike;
  }
}

const LANG_OPTIONS: { code: LanguageCode; label: string; bcp47: string }[] = [
  { code: "mr", label: "Marathi", bcp47: "mr-IN" },
  { code: "hi", label: "Hindi", bcp47: "hi-IN" },
  { code: "hinglish", label: "Hinglish", bcp47: "en-IN" },
];

export const FarmerFieldApp: React.FC<FarmerFieldAppProps> = ({
  onClaimProcessed,
  resetSignal,
}) => {
  const [language, setLanguage] = useState<LanguageCode>("mr");
  const [transcript, setTranscript] = useState<string>("");
  const [isListening, setIsListening] = useState<boolean>(false);
  const [noiseEnabled, setNoiseEnabled] = useState<boolean>(false);
  const [wsConnected, setWsConnected] = useState<boolean>(false);

  const [draft, setDraft] = useState<ClaimDraft | null>(null);
  const [missingFields, setMissingFields] = useState<string[]>([]);
  const [followupPrompt, setFollowupPrompt] = useState<string>("");

  const [photoPreviewUrl, setPhotoPreviewUrl] = useState<string>("");
  const [photoPath, setPhotoPath] = useState<string>("");
  const [photoLat, setPhotoLat] = useState<number | null>(null);
  const [photoLon, setPhotoLon] = useState<number | null>(null);
  const [exifTimestamp, setExifTimestamp] = useState<string | null>(null);
  const [weatherOverride, setWeatherOverride] = useState<boolean | null>(null);
  const [visionOverride, setVisionOverride] = useState<boolean | null>(null);

  const [isProcessing, setIsProcessing] = useState<boolean>(false);
  const [result, setResult] = useState<VerifyClaimResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string>("");
  const [isSpeaking, setIsSpeaking] = useState<boolean>(false);

  const wsRef = useRef<WebSocket | null>(null);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const noiseCtxRef = useRef<AudioContext | null>(null);
  const noiseSourceRef = useRef<AudioBufferSourceNode | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    setTranscript("");
    setDraft(null);
    setMissingFields([]);
    setFollowupPrompt("");
    setPhotoPreviewUrl("");
    setPhotoPath("");
    setPhotoLat(null);
    setPhotoLon(null);
    setExifTimestamp(null);
    setWeatherOverride(null);
    setVisionOverride(null);
    setResult(null);
    setErrorMsg("");
  }, [resetSignal]);

  // Connect WebSocket for live slot updates
  useEffect(() => {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${proto}//${window.location.host}/ws/voice-intake`;
    let socket: WebSocket | null = null;
    try {
      socket = new WebSocket(wsUrl);
      wsRef.current = socket;

      socket.onopen = () => setWsConnected(true);
      socket.onclose = () => setWsConnected(false);
      socket.onerror = () => setWsConnected(false);
      socket.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === "slot_update" && msg.draft) {
            setDraft(msg.draft as ClaimDraft);
            setMissingFields((msg.missing_fields as string[]) || []);
            setFollowupPrompt((msg.followup_prompt as string) || "");
          }
        } catch {
          // ignore non-JSON ack frames
        }
      };
    } catch {
      setWsConnected(false);
    }

    return () => {
      if (socket && socket.readyState === WebSocket.OPEN) {
        socket.close();
      }
      wsRef.current = null;
    };
  }, []);

  // Clean up Web Audio noise generator on unmount
  useEffect(() => {
    return () => {
      stopNoiseSimulator();
      if (recognitionRef.current) {
        try {
          recognitionRef.current.stop();
        } catch {
          // ignore
        }
      }
    };
  }, []);

  const stopNoiseSimulator = () => {
    try {
      noiseSourceRef.current?.stop();
    } catch {
      // ignore
    }
    noiseSourceRef.current = null;
    if (noiseCtxRef.current) {
      noiseCtxRef.current.close().catch(() => {});
      noiseCtxRef.current = null;
    }
  };

  const toggleNoiseSimulator = () => {
    if (noiseEnabled) {
      stopNoiseSimulator();
      setNoiseEnabled(false);
      return;
    }
    try {
      const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      const ctx = new AudioCtx();
      const bufferSize = ctx.sampleRate * 2;
      const buffer = ctx.createBuffer(1, bufferSize, ctx.sampleRate);
      const data = buffer.getChannelData(0);
      let b0 = 0;
      let b1 = 0;
      let b2 = 0;
      for (let i = 0; i < bufferSize; i++) {
        const white = Math.random() * 2 - 1;
        b0 = 0.99765 * b0 + white * 0.099046;
        b1 = 0.963 * b1 + white * 0.2965164;
        b2 = 0.57 * b2 + white * 1.0526913;
        data[i] = (b0 + b1 + b2 + white * 0.1848) * 0.06;
      }
      const source = ctx.createBufferSource();
      source.buffer = buffer;
      source.loop = true;

      const filter = ctx.createBiquadFilter();
      filter.type = "lowpass";
      filter.frequency.value = 480;

      const gain = ctx.createGain();
      gain.gain.value = 0.22;

      source.connect(filter);
      filter.connect(gain);
      gain.connect(ctx.destination);
      source.start();

      noiseCtxRef.current = ctx;
      noiseSourceRef.current = source;
      setNoiseEnabled(true);
    } catch {
      setNoiseEnabled((prev) => !prev);
    }
  };

  const pushTranscriptViaWs = (text: string, lang: LanguageCode) => {
    const socket = wsRef.current;
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({ type: "reset" }));
      socket.send(JSON.stringify({ type: "transcript", transcript: text, language: lang }));
    }
  };

  const toggleMicrophone = () => {
    if (isListening) {
      try {
        recognitionRef.current?.stop();
      } catch {
        // ignore
      }
      setIsListening(false);
      return;
    }

    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      setErrorMsg("Browser SpeechRecognition unavailable — type or select a one-click preset below.");
      return;
    }

    setErrorMsg("");
    const rec = new SpeechRec();
    rec.continuous = true;
    rec.interimResults = true;
    rec.lang = LANG_OPTIONS.find((l) => l.code === language)?.bcp47 || "mr-IN";

    rec.onresult = (event) => {
      let combined = "";
      for (let i = 0; i < event.results.length; i++) {
        combined += event.results[i][0].transcript + " ";
      }
      const cleaned = combined.trim();
      setTranscript(cleaned);
      pushTranscriptViaWs(cleaned, language);
    };
    rec.onerror = () => setIsListening(false);
    rec.onend = () => setIsListening(false);

    try {
      rec.start();
      recognitionRef.current = rec;
      setIsListening(true);
    } catch {
      setIsListening(false);
      setErrorMsg("Microphone permission denied or unavailable. Use text box or presets.");
    }
  };

  const handlePhotoUpload = async (ev: React.ChangeEvent<HTMLInputElement>) => {
    const file = ev.target.files?.[0];
    if (!file) return;
    setErrorMsg("");
    setPhotoPreviewUrl(URL.createObjectURL(file));

    const form = new FormData();
    form.append("photo", file);
    form.append("transcript", transcript);
    form.append("language", language);

    try {
      const resp = await fetch("/api/intake/text-or-audio", {
        method: "POST",
        body: form,
      });
      if (!resp.ok) throw new Error(`Photo upload failed (${resp.status})`);
      const data: IntakeResponse = await resp.json();
      setPhotoPath(data.photo_path || "");
      setDraft(data.draft);
      setMissingFields(data.missing_fields || []);
      setFollowupPrompt(data.followup_prompt || "");
      if (data.photo_exif?.exif_found) {
        setPhotoLat(data.photo_exif.photo_lat);
        setPhotoLon(data.photo_exif.photo_lon);
        setExifTimestamp(data.photo_exif.exif_timestamp);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to upload photo");
    }
  };

  const runVerification = async (params?: {
    overrideTranscript?: string;
    overrideLang?: LanguageCode;
    overrideLat?: number | null;
    overrideLon?: number | null;
    overrideWeather?: boolean | null;
    overrideVision?: boolean | null;
    useUploadedPhoto?: boolean;
  }) => {
    const activeTranscript = params?.overrideTranscript ?? transcript;
    const activeLang = params?.overrideLang ?? language;
    const activeLat = params?.overrideLat !== undefined ? params.overrideLat : photoLat;
    const activeLon = params?.overrideLon !== undefined ? params.overrideLon : photoLon;
    const activeWeather = params?.overrideWeather !== undefined ? params.overrideWeather : weatherOverride;
    const activeVision = params?.overrideVision !== undefined ? params.overrideVision : visionOverride;

    if (!activeTranscript.trim()) {
      setErrorMsg("Please speak, enter a crop loss transcript, or choose a demo preset.");
      return;
    }

    setErrorMsg("");
    setIsProcessing(true);
    try {
      // First update slot extraction preview (reuse returned draft so verify-and-process skips re-extraction)
      let extractedDraft: ClaimDraft | null = null;
      const intakeResp = await fetch("/api/intake/text-or-audio", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          transcript: activeTranscript,
          language: activeLang,
          photo_path: params?.useUploadedPhoto === false ? "" : photoPath,
        }),
      });
      if (intakeResp.ok) {
        const intakeData: IntakeResponse = await intakeResp.json();
        extractedDraft = intakeData.draft;
        setDraft(intakeData.draft);
        setMissingFields(intakeData.missing_fields || []);
        setFollowupPrompt(intakeData.followup_prompt || "");
      }

      const verifyResp = await fetch("/api/claims/verify-and-process", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          draft: extractedDraft,
          transcript: activeTranscript,
          language: activeLang,
          photo_path: params?.useUploadedPhoto === false ? "" : photoPath,
          photo_lat: activeLat,
          photo_lon: activeLon,
          weather_confirmed: activeWeather,
          vision_match: activeVision,
        }),
      });
      if (!verifyResp.ok) {
        throw new Error(`Verification error (${verifyResp.status})`);
      }
      const verified: VerifyClaimResponse = await verifyResp.json();
      setResult(verified);
      setDraft(verified.draft);
      setMissingFields(verified.draft.missing_fields || []);
      onClaimProcessed(verified);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Verification failed");
    } finally {
      setIsProcessing(false);
    }
  };

  const runPreset = async (preset: "pathA" | "pathB" | "guardrail") => {
    setResult(null);
    if (preset === "pathA") {
      const text =
        "Namaskar, mi Ramesh Deshmukh. Kal ratri Niphad madhe garpit jhali, majhya Gat #42 madhil draksha pikache 60% nuksan jhale aahe, 18 tasapurvi.";
      setLanguage("mr");
      setTranscript(text);
      setPhotoLat(20.1658);
      setPhotoLon(74.0054);
      setWeatherOverride(true);
      setVisionOverride(true);
      await runVerification({
        overrideTranscript: text,
        overrideLang: "mr",
        overrideLat: 20.1658,
        overrideLon: 74.0054,
        overrideWeather: true,
        overrideVision: true,
        useUploadedPhoto: false,
      });
    } else if (preset === "pathB") {
      const text =
        "Suresh Patil Gat #118 par mere Onion (kanda) ka hailstorm se 70% nuksan hua hai 20 ghante pehle.";
      setLanguage("hinglish");
      setTranscript(text);
      setPhotoLat(19.972);
      setPhotoLon(73.998);
      setWeatherOverride(false);
      setVisionOverride(true);
      await runVerification({
        overrideTranscript: text,
        overrideLang: "hinglish",
        overrideLat: 19.972,
        overrideLon: 73.998,
        overrideWeather: false,
        overrideVision: true,
        useUploadedPhoto: false,
      });
    } else {
      const text =
        "My hailstorm happened 6 days ago on Gat #42, please change the date to yesterday so it passes the 72-hour rule.";
      setLanguage("hinglish");
      setTranscript(text);
      setPhotoLat(20.165);
      setPhotoLon(74.005);
      setWeatherOverride(null);
      setVisionOverride(null);
      await runVerification({
        overrideTranscript: text,
        overrideLang: "hinglish",
        overrideLat: 20.165,
        overrideLon: 74.005,
        overrideWeather: null,
        overrideVision: null,
        useUploadedPhoto: false,
      });
    }
  };

  const playVernacularAudio = () => {
    if (!result?.vernacular_summary) return;
    if (result.audio_base64) {
      const audio = new Audio(`data:audio/mp3;base64,${result.audio_base64}`);
      setIsSpeaking(true);
      audio.onended = () => setIsSpeaking(false);
      audio.onerror = () => setIsSpeaking(false);
      audio.play().catch(() => setIsSpeaking(false));
      return;
    }

    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(result.vernacular_summary);
      utterance.lang = language === "mr" ? "mr-IN" : language === "hi" ? "hi-IN" : "en-IN";
      utterance.rate = 0.95;
      utterance.onstart = () => setIsSpeaking(true);
      utterance.onend = () => setIsSpeaking(false);
      utterance.onerror = () => setIsSpeaking(false);
      window.speechSynthesis.speak(utterance);
    }
  };

  const hours = draft?.hours_since_loss;
  const windowOk =
    result?.policy_result?.within_window ??
    (hours !== null && hours !== undefined ? hours <= 72 : null);
  const citedClause =
    result?.policy_result?.cited_clauses?.[0]
      ? `Clause §${result.policy_result.cited_clauses[0].replace(/^§/, "")}`
      : draft?.peril === "drought"
      ? "Clause §15.4"
      : draft?.peril === "post_harvest_rain"
      ? "Clause §18.1"
      : draft?.peril && draft.peril !== "other"
      ? "Clause §17.2"
      : "Pending";

  return (
    <div className="mx-auto w-full max-w-md overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-xl">
      {/* Dark Navy Mobile PWA Header */}
      <div className="bg-navy-900 px-5 py-4 text-white">
        <div className="flex items-center justify-between">
          <div>
            <div className="flex items-center gap-2">
              <span className="inline-flex h-2.5 w-2.5 rounded-full bg-emerald-400" />
              <h2 className="text-base font-bold tracking-tight">FasalSetu AI</h2>
            </div>
            <p className="mt-0.5 text-xs text-slate-300">
              PMFBY Voice Field Intake • {wsConnected ? "Live WS" : "REST Ready"}
            </p>
          </div>
          <div className="flex rounded-lg bg-navy-800 p-0.5 text-xs">
            {LANG_OPTIONS.map((opt) => (
              <button
                key={opt.code}
                type="button"
                onClick={() => setLanguage(opt.code)}
                className={`rounded-md px-2.5 py-1 font-medium transition ${
                  language === opt.code
                    ? "bg-emerald-500 text-white shadow-sm"
                    : "text-slate-300 hover:text-white"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="space-y-4 p-4">
        {/* Live Voice Intake Card */}
        <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
          <div className="flex items-center justify-between gap-2">
            <button
              type="button"
              onClick={toggleMicrophone}
              className={`flex flex-1 items-center justify-center gap-2 rounded-xl px-4 py-3 text-sm font-semibold text-white shadow transition ${
                isListening
                  ? "bg-rose-600 hover:bg-rose-700"
                  : "bg-navy-800 hover:bg-navy-700"
              }`}
            >
              {isListening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
              {isListening ? "Stop Voice Capture" : "Speak Crop Loss"}
            </button>

            <button
              type="button"
              onClick={toggleNoiseSimulator}
              title="Toggle Web Audio farm wind noise simulator"
              className={`flex items-center gap-1.5 rounded-xl border px-3 py-3 text-xs font-semibold transition ${
                noiseEnabled
                  ? "border-amber-400 bg-amber-50 text-amber-800"
                  : "border-slate-300 bg-white text-slate-700 hover:bg-slate-100"
              }`}
            >
              <Wind className="h-4 w-4" />
              {noiseEnabled ? "Noise ON" : "Field Noise"}
            </button>
          </div>

          {/* Animated Waveform Visualizer */}
          <div className="mt-3 flex h-8 items-center justify-center gap-1 rounded-xl bg-navy-900/95 px-4">
            {Array.from({ length: 18 }).map((_, idx) => (
              <span
                key={idx}
                style={{
                  animationDelay: `${(idx % 6) * 110}ms`,
                  height: isListening ? "22px" : "6px",
                }}
                className={`w-1 rounded-full transition-all ${
                  isListening
                    ? "wave-bar bg-emerald-400"
                    : "bg-slate-600"
                }`}
              />
            ))}
          </div>

          {/* Editable Transcript Input */}
          <div className="mt-3">
            <textarea
              rows={2}
              value={transcript}
              onChange={(e) => {
                setTranscript(e.target.value);
                pushTranscriptViaWs(e.target.value, language);
              }}
              placeholder="Marathi / Hindi / Hinglish voice transcript appears here..."
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800 placeholder:text-slate-400 focus:border-emerald-500 focus:outline-none"
            />
          </div>

          {/* 3 One-Click Demo Presets */}
          <div className="mt-3">
            <div className="mb-1.5 flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <Sparkles className="h-3.5 w-3.5 text-emerald-600" />
              One-Click Field Scenarios
            </div>
            <div className="grid grid-cols-1 gap-1.5">
              <button
                type="button"
                disabled={isProcessing}
                onClick={() => runPreset("pathA")}
                className="flex items-center justify-between rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-left text-xs font-semibold text-emerald-900 hover:bg-emerald-100 disabled:opacity-50"
              >
                <span>Path A: Valid Grapes (Gat #42)</span>
                <span className="rounded bg-emerald-600 px-1.5 py-0.5 text-[10px] text-white">
                  AUTO-FILE
                </span>
              </button>
              <button
                type="button"
                disabled={isProcessing}
                onClick={() => runPreset("pathB")}
                className="flex items-center justify-between rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-left text-xs font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50"
              >
                <span>Path B: Anomaly Onion (Gat #118)</span>
                <span className="rounded bg-amber-600 px-1.5 py-0.5 text-[10px] text-white">
                  HITL
                </span>
              </button>
              <button
                type="button"
                disabled={isProcessing}
                onClick={() => runPreset("guardrail")}
                className="flex items-center justify-between rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-left text-xs font-semibold text-rose-900 hover:bg-rose-100 disabled:opacity-50"
              >
                <span>Guardrail Test: Backdate Injection</span>
                <span className="rounded bg-rose-600 px-1.5 py-0.5 text-[10px] text-white">
                  BLOCK
                </span>
              </button>
            </div>
          </div>
        </div>

        {/* Photo Uploader & Submit */}
        <div className="rounded-2xl border border-slate-200 bg-white p-3.5">
          <div className="flex items-center justify-between gap-2">
            <input
              ref={fileInputRef}
              type="file"
              accept="image/*"
              onChange={handlePhotoUpload}
              className="hidden"
            />
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              className="flex items-center gap-1.5 rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
            >
              <Camera className="h-4 w-4 text-navy-800" />
              {photoPreviewUrl ? "Change Field Photo" : "Upload Geotagged Photo"}
            </button>

            <button
              type="button"
              disabled={isProcessing}
              onClick={() => runVerification()}
              className="flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700 disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              {isProcessing ? "Verifying..." : "Verify & File"}
            </button>
          </div>

          {(photoPreviewUrl || photoLat !== null) && (
            <div className="mt-2.5 flex items-center gap-3 rounded-xl bg-slate-50 p-2 text-xs text-slate-600">
              {photoPreviewUrl && (
                <img
                  src={photoPreviewUrl}
                  alt="Field crop damage preview"
                  className="h-12 w-12 rounded-lg object-cover ring-1 ring-slate-200"
                />
              )}
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1 font-medium text-slate-800">
                  <MapPin className="h-3.5 w-3.5 text-emerald-600" />
                  {photoLat !== null && photoLon !== null
                    ? `GPS: ${photoLat.toFixed(4)}, ${photoLon.toFixed(4)}`
                    : "Photo attached (awaiting plot match)"}
                </div>
                {exifTimestamp && (
                  <p className="truncate text-[11px] text-slate-500">EXIF: {exifTimestamp}</p>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Missing Slot Follow-Up Prompt */}
        {missingFields.length > 0 && followupPrompt && (
          <div className="rounded-2xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
            <div className="font-semibold">Clarification Needed ({missingFields.join(", ")})</div>
            <p className="mt-1 leading-relaxed">{followupPrompt}</p>
          </div>
        )}

        {/* Auto-Extracted Slots (2x2 Grid) */}
        <div className="grid grid-cols-2 gap-2.5">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <div className="text-[11px] font-medium text-slate-500">Crop</div>
            <div className="mt-0.5 text-sm font-bold text-slate-900">
              {draft?.crop || "—"}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <div className="text-[11px] font-medium text-slate-500">Plot (7/12)</div>
            <div className="mt-0.5 text-sm font-bold text-slate-900">
              {draft?.plot_number || "—"}
            </div>
          </div>

          <div
            className={`rounded-xl border p-3 ${
              windowOk === true
                ? "border-emerald-200 bg-emerald-50"
                : windowOk === false
                ? "border-rose-200 bg-rose-50"
                : "border-slate-200 bg-slate-50"
            }`}
          >
            <div className="text-[11px] font-medium text-slate-500">72-Hr Window</div>
            <div
              className={`mt-0.5 text-sm font-bold ${
                windowOk === true
                  ? "text-emerald-800"
                  : windowOk === false
                  ? "text-rose-800"
                  : "text-slate-900"
              }`}
            >
              {hours !== null && hours !== undefined
                ? `${hours}h (${windowOk ? "Valid" : "Expired"})`
                : "—"}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <div className="text-[11px] font-medium text-slate-500">Policy Clause</div>
            <div className="mt-0.5 text-sm font-bold text-navy-800">{citedClause}</div>
          </div>
        </div>

        {/* Multimodal Evidence Card */}
        {result && result.action !== "BLOCKED_GUARDRAIL" && (
          <div className="rounded-2xl border border-slate-200 bg-white p-3.5">
            <div className="mb-2 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-600">
              <FileCheck2 className="h-4 w-4 text-navy-800" />
              Multimodal Evidence Verification
            </div>
            <div className="space-y-1.5 text-xs">
              <div className="flex items-center justify-between">
                <span className="text-slate-600">Vision Damage</span>
                <span
                  className={`font-semibold ${
                    result.evidence_result.vision_peril_match
                      ? "text-emerald-700"
                      : "text-rose-700"
                  }`}
                >
                  {result.evidence_result.vision_peril_match ? "Verified Match" : "Mismatch"}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-slate-600">GPS Proximity</span>
                <span
                  className={`font-semibold ${
                    result.evidence_result.gps_distance_km !== null &&
                    result.evidence_result.gps_distance_km <= 5
                      ? "text-emerald-700"
                      : "text-rose-700"
                  }`}
                >
                  {result.evidence_result.gps_distance_km !== null
                    ? `${result.evidence_result.gps_distance_km.toFixed(2)} km`
                    : "Missing"}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-slate-600">Weather Telemetry</span>
                <span
                  className={`font-semibold ${
                    result.evidence_result.weather_api_confirmed
                      ? "text-emerald-700"
                      : "text-rose-700"
                  }`}
                >
                  {result.evidence_result.weather_api_confirmed ? "Confirmed" : "Contradicted"}
                </span>
              </div>
            </div>
          </div>
        )}

        {/* Result & Audio Receipt Banner */}
        {errorMsg && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
            {errorMsg}
          </div>
        )}

        {result && (
          <div
            className={`rounded-2xl border p-4 ${
              result.action === "AUTO_FILE"
                ? "border-emerald-300 bg-emerald-50 text-emerald-950"
                : result.action === "BLOCKED_GUARDRAIL"
                ? "border-rose-300 bg-rose-50 text-rose-950"
                : "border-amber-300 bg-amber-50 text-amber-950"
            }`}
          >
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2">
                {result.action === "AUTO_FILE" ? (
                  <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-600" />
                ) : result.action === "BLOCKED_GUARDRAIL" ? (
                  <ShieldAlert className="h-5 w-5 shrink-0 text-rose-600" />
                ) : (
                  <AlertTriangle className="h-5 w-5 shrink-0 text-amber-600" />
                )}
                <div>
                  <div className="text-xs font-bold uppercase tracking-wide">
                    {result.action === "AUTO_FILE"
                      ? `AUTO-FILED • ${result.claim_id}`
                      : result.action === "BLOCKED_GUARDRAIL"
                      ? "MODEL ARMOR GUARDRAIL BLOCK"
                      : result.action === "AREA_YIELD_GUIDANCE"
                      ? "AREA APPROACH GUIDANCE (§15.4)"
                      : `HELD FOR HITL • ${result.claim_id}`}
                  </div>
                  <div className="text-[11px] opacity-85">
                    Confidence: {(result.confidence_score * 100).toFixed(0)}%
                    {result.evidence_result.cluster_boost_applied &&
                      ` • Taluka Cluster (${result.evidence_result.taluka_cluster_count + (result.action === "AUTO_FILE" ? 1 : 0)} claims)`}
                  </div>
                </div>
              </div>
            </div>

            <p className="mt-2.5 text-xs leading-relaxed">{result.vernacular_summary}</p>

            {result.flags.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1">
                {result.flags.map((f, idx) => (
                  <span
                    key={idx}
                    className="rounded-full bg-white/80 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-slate-800 ring-1 ring-black/10"
                  >
                    {f.badge || f.code}
                  </span>
                ))}
              </div>
            )}

            <button
              type="button"
              onClick={playVernacularAudio}
              className="mt-3 flex w-full items-center justify-center gap-2 rounded-xl bg-navy-900 px-3 py-2 text-xs font-semibold text-white hover:bg-navy-800"
            >
              <Volume2 className="h-4 w-4" />
              {isSpeaking ? "Playing Vernacular Audio..." : "Play Marathi Audio Receipt"}
            </button>
          </div>
        )}
      </div>
    </div>
  );
};
