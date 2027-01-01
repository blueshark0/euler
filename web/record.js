import {$,dialog,html,link,modal,actions,icon,notify,close} from './ui.js'

function toWav(buffer){
  const size=buffer.length*2
  const view=new DataView(new ArrayBuffer(44+size))
  const text=(p,v)=>[...v].forEach((c,i)=>view.setUint8(p+i,c.charCodeAt()))
  const word=(p,v)=>view.setUint16(p,v,true)
  const number=(p,v)=>view.setUint32(p,v,true)
  text(0,'RIFF')
  number(4,36+size)
  text(8,'WAVEfmt ')
  number(16,16)
  word(20,1)
  word(22,1)
  number(24,buffer.sampleRate)
  number(28,2*buffer.sampleRate)
  word(32,2)
  word(34,16)
  text(36,'data')
  number(40,size)
  const samples=buffer.getChannelData(0)
  for(let i=0;i<samples.length;i++)view.setInt16(44+i*2,Math.round(32767*Math.max(-1,Math.min(1,samples[i]))),true)
  return new File([view.buffer],'voice.wav',{type:'audio/wav'})
}
export function recordMic(text,save){
  if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder||!window.AudioContext)throw new Error('当前浏览器无法直接录音，请改用 HTTPS 或上传 WAV、MP3 文件。')
  modal('录下这一句',`<div class="prose"><h3>${html(text)}</h3>
    <p>点击开始后开启麦克风，最长录制 30 秒。试听满意并选择使用后，才会保存到作品。</p>
    <div id="mic-player"></div></div>${actions('<button class="outline" id="capture">'+icon('microphone')+'开始录音</button>','<button class="primary" id="apply-take" disabled>使用这段录音</button>')}`)
  const btn=$('#capture'), apply=$('#apply-take'),player=$('#mic-player')
  let stream,recorder,previewUrl,timer,closed=false,recording
  const stop=()=>{
    if(recorder?.state==='recording') recorder.stop()
    stream?.getTracks().forEach(track=>track.stop())
    clearInterval(timer)
  }
  dialog.addEventListener('close',()=>{
    closed=true
    stop()
    if(previewUrl)URL.revokeObjectURL(previewUrl)
  },{once:true})
  btn.onclick=async()=>{
    if(recorder?.state==='recording'){
      stop()
      return
    }
    try{
      btn.disabled=true
      apply.disabled=true
      player.innerHTML=''
      $('.dialog-error').hidden=true
      stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true}})
      if(closed)return stop()
      recorder=new MediaRecorder(stream)
      const chunks=[]
      recorder.ondataavailable=e=>chunks.push(e.data)
      recorder.onstop=async()=>{
        stop()
        if(closed)return
        btn.disabled=true
        btn.textContent='重新录制'
        const ctx=new AudioContext()
        try{
          const blob=new Blob(chunks,{type:recorder.mimeType})
          const audio=await ctx.decodeAudioData(await blob.arrayBuffer())
          if(closed)return
          if(audio.duration<.3)throw new Error('too short')
          recording=toWav(audio)
          if(previewUrl)URL.revokeObjectURL(previewUrl)
          previewUrl=URL.createObjectURL(recording)
          player.innerHTML=`<audio controls src="${previewUrl}"></audio>`
          apply.disabled=false
        }catch{if(!closed)notify('录音太短或无法解码，请重录或上传文件。',true)}
        finally{await ctx.close();btn.disabled=false}
      }
      recorder.start()
      btn.disabled=false
      let now=0
      btn.textContent='停止录音 · 0 秒'
      timer=setInterval(()=>{
        btn.textContent='停止录音 · '+(++now)+' 秒'
        if(now>=30)stop()
      },1000)
    }catch{
      stop()
      btn.disabled=false
      if(!closed)notify('无法打开麦克风，请检查浏览器权限或改为上传录音。',true)
    }
  }
  apply.onclick=async()=>{
    btn.disabled=apply.disabled=true
    try{
      await save(recording)
      close()
    }catch(e){notify(e.message,true)}
    finally{btn.disabled=apply.disabled=false}
  }
}
