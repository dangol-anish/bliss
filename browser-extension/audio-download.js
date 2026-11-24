// Remember complete WAV blobs created by a Bliss speech run, including blobs
// used by AI Studio's custom player that has no HTML audio element.
const blissSpeechRun = location.pathname.endsWith('/generate-speech') &&
  new URLSearchParams(location.search).has('bliss_run');
const blissWavs = [];
const blissCreateURL = URL.createObjectURL;
if (blissSpeechRun) {
  URL.createObjectURL = function (blob) {
    const url = blissCreateURL.call(this, blob);
    if (blob instanceof Blob && blob.size >= 1000 && blob.size <= 24_000_000) {
      blissWavs.push(blob);
      if (blissWavs.length > 12) blissWavs.shift();
    }
    return url;
  };
}
let blissPlayback;
if (blissSpeechRun && typeof AudioBufferSourceNode !== 'undefined') {
  const start = AudioBufferSourceNode.prototype.start;
  AudioBufferSourceNode.prototype.start = function (...args) {
    if (this.buffer && (!blissPlayback || this.buffer.duration >= blissPlayback.duration)) {
      blissPlayback = this.buffer;
    }
    return start.apply(this, args);
  };
}
function blissPlaybackWav() {
  const audio = blissPlayback;
  if (!audio || audio.duration < 5) return null;
  const channels = audio.numberOfChannels;
  const size = audio.length * channels * 2;
  if (size > 24_000_000 - 44) return null;
  const data = new ArrayBuffer(44 + size);
  const view = new DataView(data);
  const tag = (offset, text) => [...text].forEach((ch, i) => view.setUint8(offset + i, ch.charCodeAt(0)));
  tag(0, 'RIFF'); view.setUint32(4, size + 36, true); tag(8, 'WAVE');
  tag(12, 'fmt '); view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); view.setUint16(22, channels, true);
  view.setUint32(24, audio.sampleRate, true); view.setUint32(28, audio.sampleRate * channels * 2, true);
  view.setUint16(32, channels * 2, true); view.setUint16(34, 16, true);
  tag(36, 'data'); view.setUint32(40, size, true);
  const samples = Array.from({ length: channels }, (_, channel) => audio.getChannelData(channel));
  for (let i = 0, offset = 44; i < audio.length; i++) {
    for (const channel of samples) {
      const value = Math.max(-1, Math.min(1, channel[i]));
      view.setInt16(offset, Math.round(value * (value < 0 ? 32768 : 32767)), true);
      offset += 2;
    }
  }
  return data;
}
async function blissFindWav() {
  for (const blob of [...blissWavs].sort((a, b) => b.size - a.size)) {
    const header = new Uint8Array(await blob.slice(0, 12).arrayBuffer());
    if (String.fromCharCode(...header).match(/^RIFF....WAVE$/s)) return blob.arrayBuffer();
  }
  return null;
}
// Capture the WAV produced by AI Studio's explicit Download button.
window.addEventListener('message', async event => {
  if (event.source !== window || event.origin !== location.origin ||
      event.data?.type !== 'bliss-enzo-read-download') return;
  if (!blissSpeechRun) return;
  const { id } = event.data;
  const cached = await blissFindWav() || blissPlaybackWav();
  if (cached) {
    window.postMessage({ type: 'bliss-enzo-download-result', id, buffer: cached }, location.origin);
    return;
  }
  const button = [...document.querySelectorAll('button')].find(e =>
    e.getClientRects().length && (e.getAttribute('aria-label') || e.title || e.innerText).trim() === 'Download');
  if (!button) return;
  let url;
  const blobs = new Map();
  const create = URL.createObjectURL;
  URL.createObjectURL = function (blob) {
    const result = create.call(this, blob);
    if (blob instanceof Blob) blobs.set(result, blob);
    return result;
  };
  const original = HTMLAnchorElement.prototype.click;
  const dispatch = HTMLAnchorElement.prototype.dispatchEvent;
  const saveSource = anchor => {
    if (!/^(blob:|data:audio\/|data:application\/octet-stream)/i.test(anchor.href)) return false;
    url = anchor.href;
    return true;
  };
  HTMLAnchorElement.prototype.dispatchEvent = function (event) {
    return event.type === 'click' && saveSource(this) ? false : dispatch.call(this, event);
  };
  HTMLAnchorElement.prototype.click = function (...args) {
    if (saveSource(this)) return;
    return original.apply(this, args);
  };
  // Some Studio builds write the WAV through the save picker instead of an anchor.
  // Supply an in-memory sink only for this explicitly requested capture.
  let completeWrite;
  const written = new Promise(resolve => { completeWrite = resolve; });
  const nativePicker = window.showSaveFilePicker;
  let usedPicker = false;
  if (typeof nativePicker === 'function') {
    window.showSaveFilePicker = async () => {
      usedPicker = true;
      const chunks = [];
      return {
        createWritable: async () => ({
          write: async value => { chunks.push(value?.type === 'write' ? value.data : value); },
          close: async () => completeWrite(await new Blob(chunks).arrayBuffer()),
        }),
      };
    };
  }
  let response;
  try {
    button.click();
    if (!url) url = [...blobs.keys()].find(key => /^(audio\/|application\/octet-stream)/i.test(blobs.get(key).type));
    if (usedPicker) response = written;
    else if (url) response = blobs.has(url) ? blobs.get(url).arrayBuffer() : fetch(url).then(r => r.arrayBuffer());
  } finally {
    HTMLAnchorElement.prototype.click = original;
    URL.createObjectURL = create;
    HTMLAnchorElement.prototype.dispatchEvent = dispatch;
    if (typeof nativePicker === 'function') window.showSaveFilePicker = nativePicker;
  }
  const buffer = response ? await Promise.race([response, new Promise(resolve => setTimeout(resolve, 2500, null))]) : null;
  if (buffer && buffer.byteLength <= 24_000_000) {
    window.postMessage({ type: 'bliss-enzo-download-result', id, buffer }, location.origin);
  }
});
