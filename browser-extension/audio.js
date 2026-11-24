/* Enzo speech automation. Kept separate from the existing narration chat script. */
(() => {
  'use strict';
  if(globalThis.__blissEnzoAudioExtension===1)return;
  globalThis.__blissEnzoAudioExtension=1;
  const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const visible=e=>!!e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden';
  const label=e=>{
    const ids=e.getAttribute('aria-labelledby');
    const linked=ids?ids.split(/\s+/).map(id=>document.getElementById(id)?.textContent||'').join(' '):'';
    const associated=e.labels?[...e.labels].map(item=>item.innerText).join(' '):'';
    return (e.getAttribute('aria-label')||linked||associated||e.getAttribute('placeholder')||e.innerText||e.textContent||e.title||'').trim();
  };
  const documentId=crypto.randomUUID();
  const normalized=text=>(text||'').replace(/\s+/g,' ').trim();
  let cancelRequested=false;
  function queryOpenShadowTrees(selector){
    const matches=[];
    function visit(root){
      for(const element of root.querySelectorAll('*')){
        if(element.matches(selector))matches.push(element);
        if(element.shadowRoot)visit(element.shadowRoot);
      }
    }
    visit(document);
    return matches;
  }
  const nodes=(selector,test)=>queryOpenShadowTrees(selector).filter(e=>visible(e)&&test(label(e),e));
  const buttons='button,[role="button"],[role="option"],[role="radio"],[role="combobox"]';
  function fail(message){throw Error(message);}
  async function until(fn,timeout=180000){const end=Date.now()+timeout;while(Date.now()<end){if(cancelRequested)fail('Enzo audio generation was stopped.');const value=fn();if(value)return value;await wait(250);}fail('Google AI Studio speech controls were not ready. Check the Enzo Audio tab.');}
  function verifyDownloadGuard(timeout=3000){
    return new Promise((resolve,reject)=>{
      const id=crypto.randomUUID();
      const finish=ready=>{clearTimeout(timer);window.removeEventListener('message',receive);ready?resolve(true):reject(Error('The Enzo download guard is not active. Reload Bliss Narration and retry; nothing was submitted.'));};
      const receive=event=>{
        if(event.source===window&&event.origin===location.origin&&event.data?.type==='bliss-enzo-shim-status'&&event.data.id===id)finish(event.data.ready===true);
      };
      const timer=setTimeout(()=>{window.removeEventListener('message',receive);reject(Error('The Enzo download guard did not respond. Reload Bliss Narration and retry; nothing was submitted.'));},timeout);
      window.addEventListener('message',receive);
      window.postMessage({type:'bliss-enzo-shim-probe',id},location.origin);
    });
  }
  function clickOption(name){
    const options=nodes('[role="option"],[role="menuitem"],button,[role="button"]',(text)=>text===name||text.startsWith(`${name} `)||text.startsWith(`${name} ·`));
    if(options.length!==1)fail(`Could not identify the “${name}” option in Google AI Studio.`);
    options[0].click();
  }
  async function selectSingleSpeaker(){
    const choices=nodes('[role="radio"],button,[role="button"]',(text)=>/^Single-speaker audio$/i.test(text));
    if(choices.length===1&&choices[0].getAttribute('aria-checked')!=='true'&&choices[0].getAttribute('aria-pressed')!=='true')choices[0].click();
    await wait(150);
  }
  async function chooseEnzo(){
    const selected=await until(()=>{
      const controls=nodes('button,[role="button"],[role="combobox"],select',(text,e)=>
        /voice/i.test(text)||/voice/i.test(e.getAttribute('aria-label')||'')||/Speaker\s+1\s*[-—:]\s*\S+/i.test(normalized(text)));
      const speaker=controls.filter(e=>/Speaker\s+1\s*[-—:]\s*\S+/i.test(normalized([label(e),e.innerText,e.textContent].join(' '))));
      return speaker.length?speaker:(controls.length?controls:null);
    });
    let voiceControl=selected.find(e=>/\bEnzo\b/i.test(label(e))||e.value==='Enzo');
    if(!voiceControl){
      if(selected.length!==1)fail('Could not identify the single-speaker voice selector. Nothing was submitted.');
      voiceControl=selected[0];
      voiceControl.click();
      await until(()=>nodes('[role="option"],button,[role="button"]',(text)=>/^Enzo(?:\s|$)/i.test(text))[0]);
      clickOption('Enzo');
    }
    await wait(150);
    const controlState=[label(voiceControl),voiceControl.value,voiceControl.getAttribute('aria-valuetext'),voiceControl.getAttribute('data-value'),voiceControl.parentElement?.innerText].join(' ');
    if(!/\bEnzo\b/i.test(controlState))fail('Google AI Studio did not confirm Enzo as the selected voice. Nothing was submitted.');
  }
  function enzoPickerOpen(){
    return nodes(buttons,text=>/^Enzo\s*\(Current\)$/i.test(text)).length>0;
  }
  async function dismissEnzoPicker(){
    if(!enzoPickerOpen())return;
    const current=nodes(buttons,text=>/^Enzo\s*\(Current\)$/i.test(text))[0];
    const close=nodes(buttons,(text,e)=>
      [text,e.title,e.getAttribute('aria-label'),e.getAttribute('mattooltip')]
        .some(value=>/^close(?: panel| voice picker| speaker settings)?$/i.test(normalized(value))));
    for(let container=current.parentElement;container;container=container.parentElement||container.getRootNode().host){
      const matches=close.filter(button=>container.contains(button));
      if(matches.length!==1)continue;
      matches[0].click();
      for(let attempt=0;attempt<12&&enzoPickerOpen();attempt++)await wait(200);
      break;
    }
    if(enzoPickerOpen())fail('The Enzo picker could not be dismissed. Close the voice panel in AI Studio and retry.');
  }
  function setText(element,value){
    element.focus();
    if(element.matches('textarea,input')){
      const proto=element.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;
      element.select();
      if(!document.execCommand('insertText',false,value))Object.getOwnPropertyDescriptor(proto,'value').set.call(element,value);
    }else if(element.isContentEditable){element.textContent=value;}
    else fail('The speech script field is not editable. Nothing was submitted.');
    element.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:value}));
    element.dispatchEvent(new Event('change',{bubbles:true}));
    element.blur();
  }
  function findScriptField(){
    const fields=nodes('textarea,input,[contenteditable="true"]',(text,e)=>!e.disabled&&!e.readOnly&&/script|dialogue|speaker 1|speech block text|text to speak|spoken text|^text$/i.test(text));
    if(!fields.length)return null;
    if(fields.length!==1)fail('Could not identify one script field in the speech builder. Nothing was submitted.');
    return fields[0];
  }
  function findRun(){
    const matches=nodes(buttons,(text,e)=>{
      const names=[text,e.innerText,e.textContent].map(normalized);
      return names.some(name=>/\bRun\b|\bGenerate speech\b|\bGenerate audio\b/i.test(name)&&!/\bRun settings\b/i.test(name));
    });
    if(!matches.length)return null;
    if(matches.length!==1)fail('Could not identify the speech generation button. Nothing was submitted.');
    if(matches[0].disabled||matches[0].getAttribute('aria-disabled')==='true')return null;
    return matches[0];
  }
  async function prepare(payload){
    await selectSingleSpeaker();
    let field=findScriptField();
    if(!field){
      // AI Studio often renders the speech landing page after our run URL is
      // opened. Wait for the actual control instead of failing during that gap.
      const create=await until(()=>{
        const matches=nodes(buttons,(text,e)=>normalized(text).endsWith('Create new dialog')||
          normalized(e.innerText||e.textContent).endsWith('Create new dialog'));
        return matches.length?matches:null;
      });
      if(create.length!==1)fail('Could not identify one Create new dialog button. Nothing was submitted.');
      create[0].click();
      field=await until(()=>findScriptField());
    }
    reportProgress('selecting_voice');
    await chooseEnzo();
    await dismissEnzoPicker();
    field=await until(()=>findScriptField());
    reportProgress('entering_narration');
    setText(field,payload.narration);
    const value=field.value??field.innerText??field.textContent??'';
    if(value.trim()!==payload.narration.trim())fail('The full narration was not inserted into Google AI Studio. Nothing was submitted.');
    await until(()=>findRun());
    await verifyDownloadGuard();
    reportProgress('ready_to_submit');
    return {ready:true,voice:'Enzo'};
  }
  function alerts(){
    const messages=queryOpenShadowTrees('[role="alert"],[role="alertdialog"],mat-snack-bar-container,.error-message,[class*="error"],[class*="Error"]')
      .filter(visible).map(e=>normalized(e.innerText||e.textContent)).filter(Boolean);
    const errorPattern=/Http response at [^\n]*?level[^\n]*?http status code:\s*\d{3}|HTTP status code:\s*[45]\d\d/i;
    const visiblePageError=queryOpenShadowTrees('*').filter(visible)
      .map(e=>normalized(e.innerText||e.textContent)).filter(text=>errorPattern.test(text))
      .sort((a,b)=>a.length-b.length)[0];
    const responseError=normalized(document.body?.innerText||'').match(/Http response at [^\n]*?level[^\n]*?http status code:\s*\d{3}|HTTP status code:\s*[45]\d\d/i)?.[0];
    if(visiblePageError)messages.push(visiblePageError);
    if(responseError)messages.push(responseError);
    return [...new Set(messages)].join('\n').slice(0,1000);
  }
  function wavDuration(buffer){
    if(buffer.byteLength<44)return 0;
    const view=new DataView(buffer);
    const ascii=(offset,length)=>String.fromCharCode(...new Uint8Array(buffer,offset,length));
    if(ascii(0,4)!=='RIFF'||ascii(8,4)!=='WAVE')return 0;
    let offset=12,byteRate=0,dataSize=0;
    while(offset+8<=buffer.byteLength){
      const id=ascii(offset,4),size=view.getUint32(offset+4,true),start=offset+8;
      if(start+size>buffer.byteLength)break;
      if(id==='fmt '&&size>=12)byteRate=view.getUint32(start+8,true);
      if(id==='data')dataSize=size;
      offset=start+size+(size%2);
    }
    return byteRate>0&&dataSize>0?dataSize/byteRate:0;
  }
  async function audioBufferFrom(source){
    const embedded=source.match(/^data:audio\/(?:wav|wave);base64,([\s\S]+)$/i);
    if(embedded){
      const raw=atob(embedded[1]),bytes=new Uint8Array(raw.length);
      for(let offset=0;offset<raw.length;offset+=0x8000){
        const end=Math.min(raw.length,offset+0x8000);
        for(let index=offset;index<end;index++)bytes[index]=raw.charCodeAt(index);
      }
      return bytes.buffer;
    }
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),15000);
    try{const response=await fetch(source,{signal:controller.signal});if(!response.ok)fail('The generated audio could not be read from the speech preview.');return await response.arrayBuffer();}
    finally{clearTimeout(timer);}
  }
  function readDownloadButton(){
    return new Promise(resolve=>{
      const id=crypto.randomUUID();
      const finish=buffer=>{clearTimeout(timer);window.removeEventListener('message',receive);resolve(buffer);};
      const receive=event=>{
        if(event.source===window&&event.origin===location.origin&&event.data?.type==='bliss-enzo-download-result'&&event.data.id===id)finish(event.data.downloaded ? "downloaded" : event.data.buffer);
      };
      const timer=setTimeout(()=>finish(null),25000);
      window.addEventListener('message',receive);
      window.postMessage({type:'bliss-enzo-read-download',id},location.origin);
    });
  }
  async function captureAudio(){
    // Bound the browser-side wait so the app never stays busy for several
    // minutes if AI Studio's UI or download handoff breaks.
    const deadline=Date.now()+85000;
    let completedWithoutAudioAt=0;
    reportProgress('waiting_for_audio');
    while(Date.now()<deadline){
      if(cancelRequested)fail('Enzo audio generation was stopped.');
      const alert=alerts();
      if(/failed to generate|permission denied|quota|usage limit|something went wrong|internal error|http status code:\s*[45]\d\d|http response at .*level/i.test(alert))fail(`Google AI Studio speech generation failed: ${alert}`);
      // AI Studio exposes a short streaming preview before the final render.
      // Do not capture until its Run control is back (generation finished).
      const generationComplete=!!findRun();
      const media=queryOpenShadowTrees('audio').filter(e=>e.currentSrc||e.src).sort((a,b)=>b.duration-a.duration);
      const hasDownloadButton=generationComplete && nodes(buttons, (text,e) =>
        !e.disabled && e.getAttribute('aria-disabled') !== 'true' &&
        [text,e.title,e.getAttribute('aria-label')].some(value=>/^Download(?: audio| WAV)?$/i.test(normalized(value))))[0];
      if(hasDownloadButton){
        reportProgress('retrieving_audio');
        const buffer=await readDownloadButton();
        const clocks=queryOpenShadowTrees('*').filter(e=>e.childElementCount===0).map(e=>normalized(e.textContent)).filter(t=>/^\d+:\d{2}$/.test(t));
        const seconds=Math.max(0,...clocks.map(t=>t.split(':').reduce((v,n)=>60*v+Number(n),0)));
        const duration=buffer instanceof ArrayBuffer ? wavDuration(buffer) : 0;
        if(duration>=minimumAudioDuration && seconds && Math.abs(duration-seconds)<1.5){
          let binary='';
          const bytes=new Uint8Array(buffer);
          for(let i=0;i<bytes.length;i+=32768)binary+=String.fromCharCode(...bytes.subarray(i,i+32768));
          return {audio_base64:btoa(binary)};
        }
        hasDownloadButton.click();
        return {download_requested:true};
      }
      if(generationComplete&&!hasDownloadButton){
        if(!completedWithoutAudioAt)completedWithoutAudioAt=Date.now();
        else if(Date.now()-completedWithoutAudioAt>60000)fail('AI Studio finished without creating audio for Bliss to capture. Check the AI Studio error and retry.');
      }else completedWithoutAudioAt=0;
      await wait(500);
    }
    fail('No completed WAV audio appeared in Google AI Studio within 10 minutes. Check the tab before retrying.');
  }
  let busy=false;
  let activeCommandId='';
  function reportProgress(step){
    if(activeCommandId)chrome.runtime.sendMessage({type:'enzo-audio-progress',id:activeCommandId,step}).catch(()=>{});
  }
  let minimumAudioDuration=5;
  let baselineAudio=new Map();
  let baselineDownloads=new Set();
  let rejectedAudioSources=new Set();
  chrome.runtime.onMessage.addListener((message,sender,reply)=>{
    if(sender.id!==chrome.runtime.id||message.type!=='enzo-audio-command')return;
    if(message.action==='ping'){reply({ready:true,documentId,protocol:1});return;}
    if(message.action==='cancel'){
      if(busy&&activeCommandId===message.commandId){
        cancelRequested=true;
        const stop=nodes(buttons,text=>/^(?:Stop|Cancel) (?:generating|generation|speech)$/i.test(text))[0];
        stop?.click();
      }
      reply({cancelled:cancelRequested});
      return;
    }
    if(busy){reply({error:'An earlier Enzo Audio action is still running. Inspect the speech tab before retrying.'});return;}
    busy=true;
    cancelRequested=false;
    activeCommandId=message.commandId||'';
    (async()=>{
      if(message.action==='prepare'){
        const narration=String(message.payload?.narration||'');
        minimumAudioDuration=Math.max(5,narration.trim().split(/\s+/).filter(Boolean).length/12);
        reportProgress('preparing_speech');
        return prepare(message.payload||{});
      }
      if(message.action==='submit'){
        reportProgress('submitting_audio');
        await dismissEnzoPicker();
        const run=findRun();if(!run)fail('Google AI Studio has not enabled speech generation. Nothing was submitted.');
        rejectedAudioSources=new Set();
        baselineAudio=new Map(queryOpenShadowTrees('audio').map(e=>[e.currentSrc||e.src,Number.isFinite(e.duration)?e.duration:0]).filter(([src])=>src));
        baselineDownloads=new Set(nodes('a[download]',(text,e)=>/\.(?:wav|wave)$/i.test(e.download||e.href||text)).map(e=>e.href));
        window.postMessage({type:"bliss-enzo-start"},location.origin);
        run.click();
        try{
          await until(()=>!findRun()||
            nodes(buttons,text=>/^(Stop|Cancel) (generating|generation|speech)$/i.test(text)).length||
            queryOpenShadowTrees('audio').some(e=>{
              const source=e.currentSrc||e.src;
              return source&&!baselineAudio.has(source);
            }),8000);
        }catch{
          fail('AI Studio did not show that speech generation started after Run was clicked. Check the speech tab before retrying.');
        }
        reportProgress('waiting_for_audio');
        return {submitted:true};
      }
      if(message.action==='capture')return captureAudio();
      fail('Unknown Enzo Audio action.');
    })().then(reply,error=>reply({error:error.message})).finally(()=>{busy=false;activeCommandId='';});
    return true;
  });
})();
