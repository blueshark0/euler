import {$,$$,app,dialog,state as s,icon,html,tip,link,pill,note,modal,actions,close,notify,api,setTitle,taskPath,file,current,at,seconds,touched} from './ui.js'
import {navigation,login,home,library,info,feedback,account,gallery,inputPreview} from './start.js'
import {chosenFact,workHead,versionList,renderTask,rewriteDialog,generateDialog,shotNames,willSubmit} from './editor.js'
import {recordMic} from './record.js'

let nextSave, saving, previewController, previewUrl, sound, lastSpeaker, poll, clockTimer, lastHash='', candidate, sequence=0, resetPicker=false, recordingShot
let conflict=false
let pendingClip
const setPage=hash=>{if(location.hash===hash)route();else location.hash=hash}
const setTop=()=>window.scrollTo({top:0,behavior:'instant'})
const rootURL=(id)=>'/api/tasks/'+id
const phaseFor=task=>task.state==='draft'?(task.draft.shots.length && !task.material_issues.length?2:1):3

function busy(on){
  s.busy=on
  document.body.classList.toggle('busy',on)
  app.setAttribute('aria-busy',String(on))
}
function stopVoice(){
  if(sound) {
    sound.onended=null
    sound.pause()
  }
  if(lastSpeaker)lastSpeaker.innerHTML=icon('speaker')+'试听'
  sound=lastSpeaker=null
}
function clearTimers(){
  clearTimeout(poll)
  clearInterval(clockTimer)
  previewController?.abort()
  stopVoice()
  if(previewUrl) URL.revokeObjectURL(previewUrl)
  previewUrl=null
}
function resetEntry(){
  s.photos.forEach(photo=>URL.revokeObjectURL(photo.preview))
  s.photos=[]
  s.entry={title:'',variant:'',fact:'',product_id:'',rights:false}
  s.tab='manual'
  s.matches=[]
  s.search=s.searchError=''
  s.mode='search'
}
async function loadShell(){
  s.user=await api('/api/session')
  if(!s.user.ready)throw new Error('工作台暂时无法保存作品，请联系管理员检查磁盘。')
  if(s.user.active) [s.health,s.works]=await Promise.all([api('/api/health'),api('/api/tasks')])
}
async function boot(){
  try{
    await loadShell()
    const messages={
      '#alliance-connected':'精选联盟授权已保存，可以选择商品了。',
      '#alliance-expired':'授权已超时或浏览器会话不一致，请从原空间重新发起。',
      '#alliance-error':'没有取得授权，请检查账号权限或重新连接。',
      '#alliance-cancel':'已取消授权，你还可以使用自己的商品图。'
    }
    const message=messages[location.hash]
    const success=location.hash==='#alliance-connected'
    if(message||location.hash==='#alliance'){
      s.tab='alliance'
      history.replaceState(null,'','#alliance')
    }
    await route()
    if(message)notify(message,!success)
  }catch(e){
    app.innerHTML=`<section class="sheet empty"><h1>工作台暂时不可用</h1><p>${html(e.message)}</p>${link('reload','重新连接','solid')}</section>`
  }
}
function activeTask(task){
  s.task=task
  s.page='work'
  s.phase=phaseFor(task)
  s.part='cover'
  s.view='video'
  s.version=0
  s.checks.clear()
  s.opened.clear()
  conflict=false
  s.dirty=false
}
async function route(){
  const routeId=++sequence
  if(s.user.active&&(s.dirty||saving)){
    try{await flush()}catch(e){
      history.replaceState(null,'',lastHash||'#new')
      return notify(e.message,true)
    }
  }
  clearTimers()
  close()
  try{
    const hash=location.hash
    if(!s.user.active){
      s.task=null
      navigation()
      setTitle('邀请试用')
      app.innerHTML=login()
      return
    }
    const target=hash.match(/^#work\/([a-f0-9]{12})$/)
    if(target){
      const data=await api(rootURL(target[1]))
      if(routeId!==sequence)return
      activeTask(data)
    }else{
      s.task=null
      s.page=hash==='#works'?'works':'new'
      s.phase=1
      if(s.page==='works'){
        s.works=await api('/api/tasks')
        if(routeId!==sequence)return
      }
    }
    lastHash=hash
    draw(true)
  }catch(e){
    if(!s.user.active)return
    notify(e.message,true)
    if(e.status===404)setPage('#works')
    else app.innerHTML=`<section class="empty sheet"><h2>暂时没有连上</h2><p>已保存的作品会保留。</p>${link('reload','重新加载','solid')}</section>`
  }
}
async function openCreated(task){
  close()
  resetEntry()
  s.works=await api('/api/tasks')
  lastHash='#work/'+task.id
  history.pushState(null,'',lastHash)
  activeTask(task)
  draw(true)
}
function draw(top=false){
  navigation()
  clearTimers()
  if(!s.task){
    setTitle(s.page==='works'?'我的作品':'创作商品视频')
    app.innerHTML=s.page==='works'?library():home()
    if(s.page==='works'&&s.works.some(w=>w.state==='running'))refreshWorks()
  }else{
    setTitle(s.task.draft.short_name||s.task.product.title)
    app.innerHTML=renderTask()
    if(s.phase===2&&!s.version) {
      blockers()
      refreshPreview()
    }
    if(s.task.state==='running')watch()
    if($('#player')&&s.view==='video'){
      const v=$('#player'),list=current().result.timeline
      const updateCue=()=>$$('.cue').forEach((button,i)=>{
        const {start_frame,frames}=list[i]
        button.classList.toggle('playing',v.currentTime*24>=start_frame&&v.currentTime*24<start_frame+frames&&!v.paused)
      })
      for(const name of ['play','pause','timeupdate'])v.addEventListener(name,updateCue)
    }
  }
  if(top)setTop()
}
function refreshWorks(){
  poll=setTimeout(async()=>{
    try{
      const list=await api('/api/tasks')
      if(s.page!=='works'||!s.user.active)return
      if(dialog.open)return refreshWorks()
      s.works=list
      app.innerHTML=library($('.library-tabs .selected')?.dataset.value)
      if(s.works.some(w=>w.state==='running')) refreshWorks()
    }catch{if(s.page==='works')refreshWorks()}
  },4000)
}
function watch(){
  const t=s.task, start=t.runs.at(-1).started
  const tick=()=>{if($('#elapsed'))$('#elapsed').textContent='本次已用 '+Math.max(0,Math.floor(Date.now()/1000-start))+' 秒'}
  tick()
  clockTimer=setInterval(tick,1000)
  const check=async()=>{
    if(t.id!==s.task?.id||s.task.state!=='running')return
    try{
      const data=await api(rootURL(t.id))
      if(t.id!==s.task?.id)return
      if(data.rev!==s.task.rev){
        s.task=data
        if(data.state!=='running'){
          s.phase=3
          s.view='video'
          api('/api/health').then(h=>s.health=h).catch(()=>{})
        }
        draw(data.state!=='running')
        return
      }
      poll=setTimeout(check,1400)
    }catch(e){
      if(!s.user.active)return
      if($('#elapsed'))$('#elapsed').textContent='正在恢复连接…'
      poll=setTimeout(check,4200)
    }
  }
  poll=setTimeout(check,1000)
}

async function refreshPreview(){
  if(!s.task||s.phase!==2||!$('#still'))return
  previewController?.abort()
  const controller=new AbortController()
  previewController=controller
  const currentRev=s.task.rev, target=$('#still'), tip=$('#still-tip')
  $$('.shot-tabs .tab').forEach(el=>{
    el.classList.toggle('selected',el.dataset.value===s.part)
    el.setAttribute('aria-pressed',String(el.dataset.value===s.part))
  })
  tip.hidden=false
  tip.textContent='正在更新预览…'
  try{
    const res=await fetch(taskPath()+'/preview/'+s.part+'?rev='+currentRev,{signal:controller.signal})
    if(!res.ok)throw new Error((await res.json()).error)
    const blob=await res.blob()
    if(controller.signal.aborted||s.task?.rev!==currentRev)return
    if(previewUrl)URL.revokeObjectURL(previewUrl)
    target.src=previewUrl=URL.createObjectURL(blob)
    target.alt=(s.part==='cover'?'封面':shotNames[+s.part[1]-1])+'排版预览'
    tip.hidden=true
    $('#preview-hint').textContent=s.part==='S1'&&at('shots.0.mode')==='h3'?'AI 开场生成前先展示原图排版':'静态预览 · 生成成片后可看完整动效'
  }catch(e){
    if(controller.signal.aborted)return
    target.removeAttribute('src')
    tip.textContent=e.message||'预览暂不可用'
  }
}
function blockers(){
  if(!s.task||!$('#blockers'))return
  const t=s.task, ai=at('shots.0.mode')==='h3',quota=s.health.quota
  const needsAI=willSubmit({failed:'retry',length:'resume'}[t.state]||'generate')
  const errors=t.issues.slice()
  if(needsAI&&quota&&!quota.h3.remaining)errors.push('今天的 AI 运镜次数已用完，请选择照片动效。')
  if(needsAI&&!s.health.h3)errors.push('AI 运镜暂时不可用，请选择照片动效。')
  if(quota&&!quota.video.remaining&&t.state!=='length'&&!t.result)errors.push('今天的视频制作次数已用完，明天再来吧。')
  for(const [k,v] of Object.entries(s.health.errors))if(['disk','media','font'].includes(k))errors.push(v)
  $$('.issue').forEach(el=>{
    const err=errors.find(e=>e.startsWith(el.dataset.issues+' · '))
    el.textContent=err?err.slice(5):''
  })
  const text=errors.filter(e=>!e.startsWith('S')).at(0)||errors[0]
  $('#blockers').innerHTML=text?note(text.replace(/^S([123])/,'第 $1 段'),'warn'):''
  const risk=[t.draft.title,...t.draft.shots.flatMap(shot=>[shot.overlay,shot.narration])].join(' ').match(/全网最低|第一名|百分之百|100[%％]有效|国家级|绝无|零风险|治愈|保证有效|永久有效|销量第一|最便宜|包治|根治/)
  if(risk)$('#blockers').innerHTML+=note('“'+risk[0]+'”可能涉及无法证实的宣传，请核查依据并按平台规范修改。','warn')
  $('#cost').innerHTML=icon('shield')+(ai?(needsAI?'确认后将使用 1 次 AI 运镜':'复用已有开场，不会重复提交 AI 运镜'):'只使用商品照片，不消耗 AI 运镜次数')
  return text
}
function markSaved(text){
  if($('#saved'))$('#saved').textContent=text
}
function assign(obj,path,value){
  const keys=path.split('.'), leaf=keys.pop()
  keys.reduce((p,k)=>p[k],obj)[leaf]=value
}
function dirty(){
  stopVoice()
  s.dirty=true
  markSaved('保存中…')
  clearTimeout(nextSave)
  nextSave=setTimeout(()=>flush().catch(e=>notify(e.message,true)),550)
}
function change(key,value){
  const d=s.task.draft
  if(at(key)===value)return
  assign(d,key,value)
  if(key==='title')s.part='cover'
  if(['short_name','variant'].includes(key)){
    d.licensed=false
    const license=$('[data-bind="licensed"]')
    if(license)license.checked=false
    if(key==='variant'){
      d.ai_licensed=false
      d.verified=[]
      for(const el of $$('[data-verify]'))el.checked=false
    }
  }
  if(key.startsWith('shots.')){
    const [,n,field]=key.split('.')
    const shot=d.shots[n]
    s.part=shot.shot_id
    if(field==='narration'){
      shot.subtitle=value
      const sub=$('[data-bind="shots.'+n+'.subtitle"]')
      if(sub)sub.value=value
      if(s.task.recordings[shot.shot_id]){
        delete s.task.recordings[shot.shot_id]
        if(d.voice==='recording'){
          const btn=$('#'+shot.shot_id+' [data-action=record]')
          if(btn)btn.innerHTML=icon('upload')+'传录音'
          const audition=$('#'+shot.shot_id+' [data-action=listen]')
          if(audition)audition.disabled=true
          notify('字幕已同步，请为新口播重新录音。')
        }
      }
    }
  }
  dirty()
}
function mergePending(saved,draft,base){
  for(const key of Object.keys(draft)){
    if(key==='shots'){
      for(const [i,shot] of draft.shots.entries()) {
        if(!saved.shots[i])continue
        for(const prop of Object.keys(shot))if(JSON.stringify(shot[prop])!==JSON.stringify(base.shots[i]?.[prop])) saved.shots[i][prop]=shot[prop]
      }
    }else if(JSON.stringify(draft[key])!==JSON.stringify(base[key]))saved[key]=draft[key]
  }
}
async function flush(){
  clearTimeout(nextSave)
  if(saving)await saving
  if(!s.dirty||!s.task)return
  if(conflict)throw new Error('作品在别处已更新，请复制未保存的文字并刷新。')
  const t=s.task, snapshot=structuredClone(t.draft)
  s.dirty=false
  saving=(async()=>{
    try{
      const data=await api(taskPath()+'/draft',{rev:t.rev,draft:snapshot},'PUT')
      if(t.id!==s.task?.id)return
      if(s.dirty)mergePending(data.draft,s.task.draft,snapshot)
      s.task=data
      s.checks.clear()
      if(data.version!==t.version){
        if($('.work-head'))$('.work-head').outerHTML=workHead()
        if($('#start'))$('#start').innerHTML=icon('film')+'生成视频'
        const archive=$('.archive')
        if(archive&&data.versions.length){
          archive.innerHTML='<small>回看旧版</small>'+versionList()
          archive.hidden=false
        }
        notify('改动已保存为 V'+data.version+'，旧版可以继续回看。')
      }
      if(!s.dirty){
        for(const key of ['licensed','ai_licensed']){
          const el=$('input[data-bind="'+key+'"]')
          if(el)el.checked=data.draft[key]
        }
        for(const el of $$('[data-verify]'))el.checked=data.draft.verified.includes(el.dataset.verify)
        markSaved('已保存')
        if($('#material-issues'))$('#material-issues').textContent=data.material_issues[0]||'信息已确认，生成脚本不会调用 AI 运镜。'
        blockers()
        refreshPreview()
      }
    }catch(e){
      if(!s.user.active)return
      s.dirty=true
      if(e.status===409){
        conflict=true
        modal('作品有更新',`<p class="hint">其他页面可能修改了这条作品。请先复制当前没保存的文案，再重新载入最新版本。</p>${actions(link('close','返回复制','outline'),link('reload','载入最新版本','primary'))}`)
      }
      markSaved('未保存')
      throw e
    }finally{saving=null}
  })()
  await saving
  if(s.dirty)await flush()
}
function syncPhotos(){
  if(!$('#drop'))return
  $('#drop').innerHTML=gallery()
  $('#showcase').outerHTML=inputPreview()
  $('.form-error').hidden=true
  s.entry.rights=false
  $('#manual [name="rights"]').checked=false
}
async function photoEntry(file){
  if(!/^image\/(png|jpeg|webp)$/.test(file.type))throw new Error('请选择 JPG、PNG 或 WebP 图片。苹果相册照片可先存为 JPEG。')
  if(file.size>20*1024*1024)throw new Error('单张照片不能超过 20 MB，请先缩小照片。')
  let preview=URL.createObjectURL(file)
  const picture=new Image()
  picture.src=preview
  try{
    await picture.decode()
    const {naturalWidth:w,naturalHeight:h}=picture
    if(Math.min(w,h)<240)throw new Error('照片太小，请使用短边至少 240 像素的清晰照片。')
    if(Math.max(w,h)>2880){
      const scale=2880/Math.max(w,h)
      const canvas=document.createElement('canvas')
      canvas.width=Math.round(w*scale)
      canvas.height=Math.round(h*scale)
      const ctx=canvas.getContext('2d',{alpha:false})
      ctx.fillStyle='#fff'
      ctx.fillRect(0,0,canvas.width,canvas.height)
      ctx.drawImage(picture,0,0,canvas.width,canvas.height)
      const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.95))
      if(!blob)throw new Error('当前浏览器无法缩小照片，请换一张。')
      file=new File([blob],'product.jpg',{type:blob.type})
      URL.revokeObjectURL(preview)
      preview=URL.createObjectURL(file)
    }
    return {file,preview}
  }catch(e){
    URL.revokeObjectURL(preview)
    throw new Error(e.name==='EncodingError'?'图片无法读取，请换一张清晰照片。':e.message)
  }
}
async function addPhotos(files,reset=false){
  if(!files.length)return
  if(files.length+(reset?0:s.photos.length)>3)throw new Error('一个视频最多放 3 张照片，请选同款商品的主图和细节图。')
  const picked=[]
  try{for(const file of files)picked.push(await photoEntry(file))}
  catch(e){picked.forEach(p=>URL.revokeObjectURL(p.preview));throw e}
  if(reset)s.photos.splice(0).forEach(p=>URL.revokeObjectURL(p.preview))
  s.photos.push(...picked)
  syncPhotos()
}
async function createManual(){
  if(!s.photos.length)throw new Error('请先上传至少一张商品图。')
  if(!s.entry.title.trim()||!s.entry.fact.trim())throw new Error('请填写商品名称和真实卖点。')
  const form=new FormData()
  for(const [name,value] of Object.entries(s.entry))form.append(name,value)
  s.photos.forEach((item,i)=>form.append('files',item.file,'photo-'+i+'.jpg'))
  $('#begin').textContent='正在整理照片和脚本…'
  try{await openCreated(await api('/api/manual',form))}
  finally{if($('#begin'))$('#begin').innerHTML='生成视频脚本 '+icon('arrow')}
}
async function findProducts(){
  const query=s.search.trim(),mode=s.mode
  try{
    const matches=await api('/api/products?mode='+mode+'&q='+encodeURIComponent(query))
    if(query!==s.search.trim()||mode!==s.mode||!s.user.active)return
    s.matches=matches
    s.searchError=''
  }catch(e){
    if(query!==s.search.trim()||mode!==s.mode||!s.user.active)return
    s.matches=[]
    s.searchError=e.message
  }
  draw()
}
function paintError(e){
  const box=!dialog.open&&($('#login-error')||$('.form-error'))
  if(!box)return notify(e.message||String(e),true)
  box.hidden=false
  box.textContent=e.message
  box.scrollIntoView({block:'nearest'})
}
async function doWork(job){
  if(s.busy)return
  busy(true)
  try{await job()}catch(e){paintError(e)}
  finally{busy(false)}
}
async function listen(button,sid){
  const wasPlaying=lastSpeaker===button&&sound
  stopVoice()
  if(wasPlaying)return
  lastSpeaker=button
  button.textContent='准备中…'
  try{
    const take=await api(taskPath()+'/listen/'+sid)
    if(button!==lastSpeaker)return
    sound=new Audio(file(take.file))
    sound.onended=stopVoice
    sound.onerror=()=>{stopVoice();notify('音频暂时无法播放。',true)}
    button.innerHTML=icon('pause')+'停止'
    await sound.play()
  }catch(e){stopVoice();throw e}
}
async function uploadTake(sid,file,id=s.task.id,rev=s.task.rev){
  if(!file)return
  if(s.task?.id!==id||s.task?.rev!==rev)throw new Error('作品有变化，请重新核对后上传。')
  const form=new FormData()
  form.append('file',file)
  const result=await api(rootURL(id)+'/recordings/'+sid+'?rev='+rev,form)
  if(s.task?.id!==id)return
  s.task=result
  draw()
  notify('录音已保存，可以试听了。')
}
async function template(angle){
  const t=s.task,mode=t.draft.shots[0]?.mode||'motion'
  if(t.material_issues.length)throw new Error(t.material_issues[0])
  candidate={...await api(taskPath()+'/template?angle='+angle+'&mode='+mode),angle}
  if(!t.draft.shots.length)return applyTemplate()
  modal('预览新脚本',`<div class="prose"><h3>${html(candidate.title)}</h3>
    ${candidate.shots.map((shot,i)=>`<p><b>${shotNames[i]}　</b>${html(shot.narration)}</p>`).join('')}
    <p class="fine">采用后会替换标题、分镜和提示词，已上传的录音需与新文案一致。</p></div>
    ${actions(link('close','保留原稿','outline'),link('adopt','采用新脚本','primary'))}`)
}
async function applyTemplate(){
  Object.assign(s.task.draft,candidate)
  if(candidate.shots[0].mode==='motion'&&s.task.draft.theme==='classic')s.task.draft.theme='warm'
  dirty()
  await flush()
  close()
  s.phase=2
  s.part='cover'
  draw(true)
}
async function launch(action,remote=''){
  stopVoice()
  const id=s.task.id
  try{
    const data=await api(taskPath()+'/run',{rev:s.task.rev,confirmed:true,action,remote})
    if(id!==s.task?.id)return
    s.task=data
    s.phase=3
    s.checks.clear()
    close()
    draw(true)
  }catch(e){
    if(e.status===409||!e.status){
      const data=await api(rootURL(id))
      if(data.rev!==s.task.rev){
        close()
        activeTask(data)
        draw(true)
        return
      }
    }
    throw e
  }
}
async function approve(){
  const body={rev:s.task.rev}
  for(const k of s.checks)body[k]=true
  s.task=await api(taskPath()+'/approve',body)
  draw()
  $('#video-download')?.scrollIntoView({block:'nearest'})
  notify('核对完成，可以下载了。')
}
function showPreview(){
  if(!matchMedia('(max-width: 800px)').matches){
    $('#preview')?.scrollIntoView({block:'nearest'})
    return
  }
  const panel=$('#preview')
  if(!panel)return
  const holder=panel.parentNode
  modal('排版预览','<div id="preview-slot"></div>','mobile-dialog')
  $('#preview-slot').append(panel)
  dialog.addEventListener('close',()=>{if(holder.isConnected)holder.append(panel)},{once:true})
}
async function changeVersion(value){
  s.version=Number(value)
  s.phase=s.version?3:phaseFor(s.task)
  s.view='video'
  s.checks.clear()
  draw(true)
}
async function handle(name,value,btn){
  if(name==='close'){close();return}
  if(name==='reload'){s.dirty=false;location.reload();return}
  if(name==='play-example'){
    const v=$('#showreel')
    v.controls=true
    $('.play-example').hidden=true
    v.onended=()=>{v.controls=false;$('.play-example').hidden=false}
    v.scrollIntoView({block:'nearest'})
    await v.play()
    return
  }
  if(['privacy','help','health'].includes(name))return info(name)
  if(name==='feedback')return feedback()
  if(name==='account'){
    s.health=await api('/api/health')
    return account()
  }
  if(name==='pick'||name==='pick-reset'){
    resetPicker=name==='pick-reset'
    $('#photos').click()
    return
  }
  if(name==='remove-photo'){
    URL.revokeObjectURL(s.photos.splice(+value,1)[0].preview)
    return syncPhotos()
  }
  if(name==='primary'){
    if(+value===0)return modal('主图',`<img class="enlarged" alt="商品主图" src="${s.photos[0].preview}">`,'large')
    const chosen=s.photos.splice(+value,1)[0]
    s.photos.unshift(chosen)
    return syncPhotos()
  }
  if(name==='tab'){
    s.tab=value
    lastHash=value==='alliance'?'#alliance':'#new'
    history.replaceState(null,'',lastHash)
    return draw()
  }
  if(name==='mode'){s.mode=value;s.search='';s.matches=[];s.searchError='';return draw()}
  if(name==='example-query'){s.search=s.mode==='id'?'9812345678901234567':'桌面';return findProducts()}
  if(name==='upload-json')return $('#upload').click()
  if(name==='example'||name==='box'){
    if(touched()&&!dialog.open){
      return modal('打开示例？',`<p>当前未提交的资料会清空。示例只用于体验，不会消耗 AI 运镜次数。</p>${actions(link('close','取消','outline'),link(name,'使用示例','primary'))}`)
    }
    return openCreated(await api(name==='box'?'/api/tasks':'/api/example',name==='box'?{source:'sample'}:{}))
  }
  if(name==='inspect'){
    const product=s.matches[Number(value)]
    s.fetching=product.product_id
    delete product.error
    btn.textContent='正在查看款式…'
    try{
      const records=await api('/api/products?mode=id&q='+encodeURIComponent(product.product_id))
      if(records.length!==1||records[0].product_id!==product.product_id)throw new Error('商品信息有变化，请重新查找。')
      if(s.matches[Number(value)]===product)s.matches[Number(value)]={...records[0],shop_name:product.shop_name}
    }catch(e){product.error=e.message}
    finally{s.fetching=null}
    if(s.user.active&&s.page==='new'){
      draw()
      $$('.match')[Number(value)]?.scrollIntoView({block:'nearest'})
    }
    return
  }
  if(name==='connect'){
    return modal('连接精选联盟',`<div class="prose"><p>接下来会打开巨量百应。请登录你有权使用的达人账号，确认应用和权限后再同意授权。</p>
    <p>完成后会回到这个作品空间。工作台只使用授权查询商品、款式与图片。你也可以在百应撤销授权。</p>
    ${touched()?note('离开将清空尚未导入的商品图片和文字。','warn'):''}</div>
    ${actions(link('close','暂不授权','outline'),link('authorize','去百应授权'+icon('arrow'),'primary'))}`)
  }
  if(name==='authorize'){
    const result=await api('/api/douyin/authorize',{})
    if(new URL(result.url).origin!=='https://buyin.jinritemai.com')throw new Error('授权地址异常，请联系管理员。')
    resetEntry()
    location.assign(result.url)
    return
  }
  if(name==='unlink'){
    return modal('断开此空间的连接？',`<p class="hint">会移除本空间保存的联盟凭据，已有作品保留。如需撤销平台授权，请同时前往百应的授权管理。</p>
    ${actions(link('close','取消','outline'),link('unlink-now','断开连接','danger'))}`)
  }
  if(name==='unlink-now'){
    await api('/api/douyin/disconnect',{})
    s.matches=[]
    s.search=s.searchError=''
    s.health=await api('/api/health')
    close()
    draw()
    return notify('已断开连接。')
  }
  if(name==='choose'){
    const [i,j]=value.split(',')
    const p=s.matches[i]
    if(touched()&&!dialog.open){
      return modal('改用选中的商品？',`<p>当前未提交的照片和资料会清空。已保存的作品不受影响。</p>${actions(link('close','取消','outline'),link('choose','使用这件商品','primary',value))}`)
    }
    const before=btn.innerHTML
    btn.textContent='正在整理商品素材…'
    try{
      return await openCreated(await api('/api/tasks',{source:s.health.catalog||(s.health.mock?'mock':''),product_id:p.product_id,sku_id:p.skus[j].sku_id}))
    }finally{btn.innerHTML=before}
  }
  if(name==='filter'){app.innerHTML=library(value);return}
  if(name==='delete'){
    const t=await api(rootURL(value))
    return modal('删除作品？',`<div class="prose"><p>将永久删除「${html(t.product.title)}」在本空间的素材、录音和全部版本。已经下载的文件不受影响，已用次数不会退回。</p></div>${actions(link('close','取消','outline'),link('confirm-delete','永久删除','danger',t.id+','+t.rev))}`)
  }
  if(name==='confirm-delete'){
    const [id,rev]=value.split(',')
    await api(rootURL(id)+'?rev='+rev,null,'DELETE')
    close()
    await route()
    return notify('作品已删除。')
  }
  await flush()
  if(name==='logout'){
    await api('/api/logout',{})
    resetEntry()
    location.replace(location.pathname)
    return
  }
  if(name==='new'||name==='works'){
    if(name==='new')s.tab='manual'
    return setPage('#'+name)
  }
  if(name==='zoom')return modal('查看大图',`<img class="enlarged" src="${file(value)}" alt="大图">`,'large')
  if(name==='edit'||name==='materials'||name==='review'){
    s.phase={materials:1,edit:2,review:3}[name]
    s.version=0
    s.view='video'
    draw(true)
    return
  }
  if(name==='correct'||name==='excerpt'){
    const correction=name==='correct'
    return modal(correction?'更正商品卖点':'摘录商品说明',`<form id="fact-form" data-method="${name}">
      ${correction?'<p class="hint">会更新第二段口播、字幕和画面大字。请再核对标题、开场和结尾。</p>':`<p>${html(s.task.product.description)}</p>`}
      <textarea rows="3" maxlength="50" name="fact" aria-label="商品卖点" placeholder="逐字填写一条真实信息" required>${correction?html(chosenFact()?.text):''}</textarea>
      ${correction?'<label class="checkbox"><input required type="checkbox">我已重新核实该信息。</label>':''}
      ${actions(link('close','取消','outline'),'<button class="primary">保存</button>')}</form>`)
  }
  if(name==='template')return template(value)
  if(name==='adopt')return applyTemplate()
  if(name==='rewrite')return rewriteDialog()
  if(name==='theme'){
    change('theme',value)
    if(value!=='classic'&&at('shots.0.mode')==='image')change('shots.0.mode','motion')
    s.part='cover'
    await flush()
    return draw()
  }
  if(name==='mode-shot'){
    if(value!=='h3')change('ai_licensed',false)
    change('shots.0.mode',value)
    await flush()
    draw()
    if(value==='h3')notify('生成前请确认首图的 AI 处理授权。')
    return
  }
  if(name==='listen')return listen(btn,value)
  if(name==='record'){recordingShot=value;pendingClip={id:s.task.id,rev:s.task.rev};$('#recording').click();return}
  if(name==='mic'){
    const t=s.task
    stopVoice()
    return recordMic(t.draft.shots.find(x=>x.shot_id===value).narration,take=>uploadTake(value,take,t.id,t.rev))
  }
  if(name==='part'){
    s.part=value
    refreshPreview()
    if(!dialog.open)showPreview()
    return
  }
  if(name==='preview')return showPreview()
  if(name==='generate'){
    if(s.task.state==='review'||s.task.state==='approved'){s.phase=3;return draw(true)}
    const issue=blockers()
    if(issue){$('#blockers').scrollIntoView({block:'center'});return}
    return generateDialog({failed:'retry',length:'resume'}[s.task.state]||'generate')
  }
  if(name==='resolve'){
    return modal('核对欧拉 Max 受理情况',`<p class="hint">先在欧拉 Max 的作品库查找上次提交。已受理时请输入原任务编号。</p>
      <input id="remote" maxlength="120" placeholder="原任务编号" aria-label="原任务编号">
      ${actions(link('continue','已核实未受理，重试','outline','retry_checked'),link('attach','继续取回','primary'))}`)
  }
  if(name==='attach')return launch('attach',$('#remote').value.trim())
  if(name==='continue')return generateDialog(value)
  if(name==='run'&&$('#confirm')?.checked)return launch(value)
  if(name==='current')return changeVersion(0)
  if(name==='view'){s.view=value;return draw()}
  if(name==='seek'){
    const point=current().result.timeline[+value].start_frame/24
    if(s.view!=='video'){s.view='video';draw()}
    const player=$('#player')
    player.currentTime=point
    player.scrollIntoView({block:'nearest'})
    return player.play()
  }
  if(name==='approve')return approve()
  if(name==='copy'){
    const d=s.task.draft
    const text=d.title+'\n\n'+d.shots.map(x=>x.narration).join('\n')
    try{await navigator.clipboard.writeText(text);notify('已复制标题和三段文案。')}
    catch{modal('复制文案',`<textarea readonly rows="8">${html(text)}</textarea>`);$('textarea',dialog).select()}
  }
}
document.addEventListener('click',e=>{
  const btn=e.target.closest('[data-action]')
  if(!btn||btn.disabled)return
  e.preventDefault()
  if(btn.dataset.action==='close')return close()
  doWork(()=>handle(btn.dataset.action,btn.dataset.value,btn))
})
document.addEventListener('input',e=>{
  const el=e.target
  if(el.closest('#manual')&&el.name){
    s.entry[el.name]=el.type==='checkbox'?el.checked:el.value
    if($('#cover-name'))$('#cover-name').textContent=s.entry.title||'你的商品名称'
    if($('#cover-variant'))$('#cover-variant').textContent=s.entry.variant||'图示款'
    if($('#length'))$('#length').textContent=s.entry.fact.length+'/50'
    $('.form-error').hidden=true
  }
  if(el.id==='query'){
    s.search=el.value
    s.matches=[]
    s.searchError=''
    $('.results').replaceChildren()
    $('#toast').hidden=true
  }
  if(el.matches('[data-bind]')&&el.matches('input[type="text"],input:not([type]),textarea'))change(el.dataset.bind,el.value)
})
document.addEventListener('toggle',e=>{
  const key=e.target.dataset?.panel
  if(!key||!e.target.isConnected)return
  if(e.target.open)s.opened.add(key)
  else s.opened.delete(key)
},true)
document.addEventListener('change',async e=>{
  const el=e.target,d=el.dataset
  if(el.id==='confirm'){$('#run').disabled=!el.checked;return}
  if(d.approval){
    if(el.checked)s.checks.add(d.approval)
    else s.checks.delete(d.approval)
    $('#approve').disabled=s.checks.size!==4
    return
  }
  if(el.type==='file'){
    const files=[...el.files]
    el.value=''
    if(!files.length)return
    return doWork(async()=>{
      if(el.id==='photos')return addPhotos(files,resetPicker)
      if(el.id==='recording')return uploadTake(recordingShot,files[0],pendingClip.id,pendingClip.rev)
      const form=new FormData()
      files.forEach(f=>form.append('files',f))
      await openCreated(await api('/api/samples',form))
    })
  }
  if(!s.task)return
  try{
    if(el.id==='voice'){
      change('voice',el.value)
      await flush()
      draw()
    }else if(el.id==='version'){
      await flush()
      await changeVersion(el.value)
    }else if(d.bind==='short_name'||d.bind==='variant'){
      await flush()
    }else if(d.bind && el.matches('select,input[type=checkbox],input[type=radio]')){
      const value=el.type==='checkbox'?el.checked:el.value
      change(d.bind,value)
      if(['main','detail','finish'].includes(d.bind)){
        for(const k of ['detail','finish'])if(k!==d.bind&&at(k)===value)change(k,'')
        change('licensed',false)
        change('ai_licensed',false)
      }
      if(el.matches('select')){
        await flush()
        draw()
      }
    }else if(d.verify){
      const set=new Set(at('verified'))
      if(el.checked)set.add(d.verify)
      else set.delete(d.verify)
      change('verified',[...set])
    }else if(d.seconds!==undefined){
      if(!el.checkValidity()||!el.value){
        el.value=at('shots.'+d.seconds+'.target_ms')/1000
        return notify('请输入有效的目标时长。',true)
      }
      change('shots.'+d.seconds+'.target_ms',Math.round(Number(el.value)*1000))
      await flush()
      draw()
    }else if(d.evidence!==undefined){
      change('shots.'+d.evidence+'.fact_ids',el.value?[el.value]:[])
      change('shots.'+d.evidence+'.advice',!el.value&&d.evidence!=='1')
    }
  }catch(err){notify(err.message,true)}
})
document.addEventListener('submit',e=>{
  e.preventDefault()
  const form=e.target
  const input=Object.fromEntries(new FormData(form))
  doWork(async()=>{
    if(form.id==='manual')return createManual()
    if(form.id==='login'){
      await api('/api/login',{code:input.code})
      await loadShell()
      if(location.hash.startsWith('#work'))history.replaceState(null,'','#works')
      return route()
    }
    if(form.id==='search'){
      const button=$('button',form),label=button.innerHTML
      button.textContent='查询中…'
      try{await findProducts()}finally{button.innerHTML=label}
      return
    }
    if(form.id==='feedback-form'){
      await api('/api/feedback',input)
      close()
      notify('已收到反馈，谢谢你帮我们改进。')
      return
    }
    if(form.id==='fact-form'){
      const correcting=form.dataset.method==='correct'
      s.task=await api(taskPath()+(correcting?'/fact':'/facts'),{rev:s.task.rev,text:input.fact,...(correcting?{verified:true}:{})},correcting?'PUT':'POST')
      close()
      draw()
      if(correcting)notify('第二段已更新，别忘了检查开场和结尾。')
    }
  })
})
document.addEventListener('expired',()=>{
  clearTimers()
  s.user={active:false,invited:true,notice:s.user.notice}
  s.dirty=false
  s.task=null
  s.works=[]
  resetEntry()
  route()
})
window.addEventListener('dragover',e=>{
  if(!e.dataTransfer.types.includes('Files'))return
  e.preventDefault()
  $('#drop')?.classList.add('hover')
})
window.addEventListener('dragleave',e=>{
  if(!e.relatedTarget)$('#drop')?.classList.remove('hover')
})
window.addEventListener('drop',e=>{
  e.preventDefault()
  if(!$('#drop')||dialog.open)return
  $('#drop').classList.remove('hover')
  doWork(()=>addPhotos([...e.dataTransfer.files]))
})
window.addEventListener('hashchange',route)
window.addEventListener('beforeunload',e=>{
  if(s.dirty||saving||touched()){
    e.preventDefault()
    e.returnValue=true
  }
})
document.addEventListener('visibilitychange',()=>{
  if(document.hidden&&s.dirty)flush().catch(()=>{})
  if(!document.hidden&&s.user.invited&&s.user.active){
    api('/api/session').then(next=>{
      if(!next.active||next.space!==s.user.space)document.dispatchEvent(new Event('expired'))
    }).catch(()=>{})
  }
})
dialog.addEventListener('close',()=>{if(!dialog.open)$('#dialog-body').innerHTML=''})
dialog.addEventListener('click',e=>{
  if(e.target===dialog&&e.clientX>0){
    const r=dialog.getBoundingClientRect()
    if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom) close()
  }
})
boot()
