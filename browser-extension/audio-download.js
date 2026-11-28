// Capture generated WAV files from the Enzo-only AI Studio speech run.
const blissSpeechRun = location.pathname.endsWith('/generate-speech') &&
  new URLSearchParams(location.search).has('bliss_run');
const blissWavs = [];
let blissPickerShimInstalled = false;
const rememberWav = blob => {
  if (!(blob instanceof Blob) || blob.size < 1000 || blob.size > 24_000_000) return;
  blissWavs.push(blob);
  if (blissWavs.length > 12) blissWavs.shift();
};
const blissCreateURL = URL.createObjectURL;
if (blissSpeechRun) {
  URL.createObjectURL = function (blob) {
    const url = blissCreateURL.call(this, blob);
    rememberWav(blob);
    return url;
  };

  blissPickerShimInstalled = true;
}
window.addEventListener('message', event => {
  if (event.source !== window || event.origin !== location.origin ||
      event.data?.type !== 'bliss-enzo-shim-probe') return;
  window.postMessage({
    type: 'bliss-enzo-shim-status', id: event.data.id,
    ready: blissSpeechRun && blissPickerShimInstalled,
  }, location.origin);
});
let scheduled = [];
if (blissSpeechRun && typeof AudioBufferSourceNode !== 'undefined') {
  const start = AudioBufferSourceNode.prototype.start;
  AudioBufferSourceNode.prototype.start = function (...args) {
    const result = start.apply(this, args);
    if (this.buffer && scheduled.length < 8192) scheduled.push(this.buffer);
    return result;
  };
}
function joinedPlayback() {
  if (!scheduled.length) return null;
  const first=scheduled[0], channels=first.numberOfChannels, rate=first.sampleRate;
  const length=scheduled.reduce((n,b)=>n+b.length,0);
  if(length*channels*2>23999956 || scheduled.some(b=>b.sampleRate!==rate || b.numberOfChannels!==channels))return null;
  const joined=new AudioBuffer({length,numberOfChannels:channels,sampleRate:rate});
  let offset=0;
  for(const b of scheduled){
    for(let c=0;c<channels;c++)joined.copyToChannel(b.getChannelData(c),c,offset);
    offset+=b.length;
  }
  return joined;
}
function blissPlaybackWav() {
  const audio = joinedPlayback();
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
window.addEventListener('message', async event => {
  if (!blissSpeechRun || event.source!==window || event.origin!==location.origin) return;
  if(event.data?.type==='bliss-enzo-start'){scheduled=[];blissWavs.length=0;return;}
  if(event.data?.type!=='bliss-enzo-read-download')return;
  let buffer=null;
  try {buffer=await blissFindWav() || blissPlaybackWav();} finally {
    window.postMessage({type:'bliss-enzo-download-result',id:event.data.id,buffer},location.origin);
  }
});
