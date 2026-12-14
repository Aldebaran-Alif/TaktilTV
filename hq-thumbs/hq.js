// YouTube TV asks for low-res thumbnails (hqdefault 480x360); swap to hq720 (1280x720).
const LOW = /(https:\/\/i\.ytimg\.com\/vi(?:_webp)?\/[^/]+\/)(?:hq|mq|sd|)default\.(jpg|webp)[^"')]*/;
const ok = new Map(); // low url -> hq url, or null if hq720 doesn't exist

function upgrade(el, read, write) {
  const val = read(el);
  const m = val && val.match(LOW);
  if (!m) return;
  const hq = m[1] + "hq720." + m[2];
  const apply = () => ok.get(m[0]) && write(el, val.replace(m[0], ok.get(m[0])));
  if (ok.has(m[0])) return apply();
  const img = new Image();
  // Missing thumbnails come back as a 120x90 placeholder; keep the original then.
  img.onload = () => { ok.set(m[0], img.naturalWidth > 120 ? hq : null); apply(); };
  img.onerror = () => ok.set(m[0], null);
  img.src = hq;
}

const bg = el => upgrade(el, e => e.style.backgroundImage, (e, v) => (e.style.backgroundImage = v));
const src = el => upgrade(el, e => e.getAttribute("src"), (e, v) => e.setAttribute("src", v));

function scan(node) {
  if (node.nodeType !== 1) return;
  if (node.style && node.style.backgroundImage) bg(node);
  if (node.tagName === "IMG") src(node);
  node.querySelectorAll("[style*='ytimg'], img[src*='ytimg']").forEach(n => (n.tagName === "IMG" ? src(n) : bg(n)));
}

new MutationObserver(muts => {
  for (const m of muts) {
    if (m.type === "attributes") scan(m.target);
    else m.addedNodes.forEach(scan);
  }
}).observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: ["style", "src"] });
