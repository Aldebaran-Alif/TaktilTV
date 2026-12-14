// Runs in the page (MAIN world). Ported from VacuumTube's media-capabilities.js:
// Cobalt rejects absurd values like framerate=9999 in MediaSource.isTypeSupported; Chromium ignores
// those params and says yes to everything, so the TV player decides it's a weak device and caps quality.
const hdrDisplay = () => matchMedia("(dynamic-range: high)").matches;
const checks = {
  width: v => +v > 0 && +v <= 7680,
  height: v => +v > 0 && +v <= 4320,
  framerate: v => +v > 0 && +v <= 120, // 60 would trigger a 480p cap on 60fps videos at other speeds
  bitrate: v => +v > 0 && +v <= 200000000,
  eotf: v => v === "bt709" || ((v === "smpte2084" || v === "arib-std-b67") && hdrDisplay()),
  channels: v => +v > 0 && +v <= 8,
  cryptoblockformat: v => v === "subsample",
  "decode-to-texture": v => v === "true" || v === "false",
};
const isHdrCodec = c => {
  const p = c.split(".");
  const transfer = p[0] === "vp09" ? p[6] : p[0] === "av01" ? p[7] : undefined;
  return transfer === "16" || transfer === "18";
};

const original = MediaSource.isTypeSupported.bind(MediaSource);
MediaSource.isTypeSupported = type => {
  const [mime, ...params] = String(type).split(";").map(p => p.trim());
  const kept = [mime];
  for (const param of params) {
    const [k, ...rest] = param.split("=");
    const key = k.trim().toLowerCase();
    const value = rest.join("=").trim().replace(/^"|"$/g, "");
    if (key === "codecs") {
      if (!hdrDisplay() && value.split(",").some(c => isHdrCodec(c.trim()))) return false;
      kept.push(param);
    } else if (checks[key]) {
      if (!checks[key](value)) return false;
    } else {
      kept.push(param);
    }
  }
  return original(kept.join("; "));
};
