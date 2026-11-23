'use strict';
const get=id=>document.getElementById(id);
chrome.storage.local.get(['connectionNote','audioConnectionNote']).then(v=>{
  get('status').textContent=v.connectionNote||'Not connected yet.';
  get('audioStatus').textContent=v.audioConnectionNote||'Not connected yet.';
});
get('connect').addEventListener('click',async()=>{
  get('connect').disabled=true;
  try{
    const result=await chrome.runtime.sendMessage({type:'pair',code:get('code').value.trim()});
    if(result?.error)throw Error(result.error);
    if(result?.ok!==true)throw Error('The extension did not confirm pairing. Reload the extension and try a new code.');
    get('code').value='';get('status').textContent=`Paired to AI Studio tab ${result.tabId}: ${result.tabTitle}. Return to Bliss Narration to start or resume.`;
  }catch(error){get('status').textContent=error.message;}finally{get('connect').disabled=false;}
});
get('open').addEventListener('click',async()=>{
  const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
  const match=tab?.url?.match(/^https:\/\/aistudio\.google\.com(\/u\/\d+)?(?:\/|$)/);
  chrome.tabs.create({url:`https://aistudio.google.com${match?.[1]||'/u/0'}/prompts/new_chat`});
});
get('connectAudio').addEventListener('click',async()=>{
  get('connectAudio').disabled=true;
  try{
    const result=await chrome.runtime.sendMessage({type:'pair-enzo-audio',code:get('audioCode').value.trim()});
    if(result?.error)throw Error(result.error);
    if(result?.ok!==true)throw Error('The extension did not confirm Enzo Audio pairing. Generate a fresh code and try again.');
    get('audioCode').value='';
    get('audioStatus').textContent=`Paired to separate AI Studio speech tab: ${result.tabTitle}. Return to Bliss Enzo Audio.`;
  }catch(error){get('audioStatus').textContent=error.message;}finally{get('connectAudio').disabled=false;}
});
get('openAudio').addEventListener('click',async()=>{
  const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
  const account=tab?.url?.match(/^https:\/\/aistudio\.google\.com(\/u\/\d+)?(?:\/|$)/)?.[1]||'/u/0';
  chrome.tabs.create({url:`https://aistudio.google.com${account}/generate-speech?model=gemini-3.8-flash-tts`});
});
chrome.runtime.sendMessage({type:'wake'}).catch(()=>{});
