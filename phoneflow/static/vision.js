'use strict';

// 图片模板的选取、裁剪与测试。所有测试接口仅截图/识别，不触发手机点击。
function templateField(node, label) {
  const preview = el('div', 'template-preview', '尚未选择图片模板');
  const button = el('button', 'wide', '选择 / 裁剪模板 · 测试匹配');
  button.onclick = wrap(() => openTemplateEditor(node));
  label.append(preview, button);
  if (node.params.template) {
    api('/templates/' + node.params.template).then(asset => {
      const img = el('img'); img.src = asset.image; img.alt = asset.name;
      preview.replaceChildren(img, el('span', '', `${asset.name} · ${asset.width} × ${asset.height}`));
    }).catch(error => { preview.textContent = error.message; });
  }
}

async function openTemplateEditor(node) {
  const box = el('div', 'template-editor');
  const savedRow = el('div', 'visual-row');
  const saved = el('select'); saved.setAttribute('aria-label', '已有图片模板');
  const useSaved = el('button', '', '使用选中模板');
  savedRow.append(saved, useSaved);
  const assetInfo = el('div', 'template-preview');
  const sourceRow = el('div', 'visual-row');
  const device = el('select'); device.setAttribute('aria-label', '模板截图设备');
  const capture = el('button', '', '截取手机画面');
  const upload = el('button', '', '上传图片');
  const demo = el('button', '', '使用演示截图');
  const file = el('input'); file.type = 'file'; file.accept = 'image/png,image/jpeg,image/webp'; file.hidden = true;
  sourceRow.append(device, capture, upload, demo, file);
  const note = el('p', 'hint', '在图片上拖出矩形框，裁剪图标。建议包含完整图标及少量周边，避免截入变化的文字。绿色框是匹配结果，红点是图标中心。');
  const stage = el('div', 'visual-stage');
  const canvas = el('canvas'); canvas.setAttribute('aria-label', '模板裁剪画布');
  const context = canvas.getContext('2d'); stage.append(canvas); stage.hidden = true;
  let source = null, sourceData = null, crop = null, pointer = null;
  const coords = el('div', 'crop-fields');
  const inputs = {};
  for (const [key, title] of [['x','左 X'],['y','上 Y'],['w','宽度'],['h','高度']]) {
    const label = selectField(title); const input = el('input'); input.type='number'; input.min='0'; input.step='1';
    inputs[key] = input; input.onchange = () => { if(crop){crop[key]=Number(input.value);draw();} };
    label.append(input); coords.append(label);
  }
  const refLabel = el('label', 'hint'); const reference = el('input'); reference.type='checkbox';
  refLabel.append(reference, document.createTextNode(' 来源是完整屏幕截图，记录其分辨率用于多手机适配'));
  const nameField = selectField('模板名称'); const name = el('input'); name.value='图标模板'; nameField.append(name);
  const actions = el('div', 'visual-row');
  const saveCrop = el('button', 'primary', '保存裁剪为模板');
  const setRegion = el('button', '', '用框选设置搜索区域');
  const test = el('button', '', '测试匹配（不点击）'); actions.append(saveCrop,setRegion,test);
  const status = el('p', 'notice', '选择模板和一张待识别截图后，可以测试当前节点的相似度、缩放和搜索区域设置。');
  const resultBox = el('div', 'visual-results');
  const tuning=el('div','crop-fields');
  for(const key of ['threshold','scale_min','scale_max']){
    const f=specs[node.type].fields.find(item=>item.key===key);
    const label=selectField(f.label);const input=el('input');input.type='number';input.step='.01';input.min=f.min;input.max=f.max;input.value=node.params[key]??f.default;
    input.oninput=()=>{checkpoint();node.params[key]=Number(input.value);render();properties();};label.append(input);tuning.append(label);
  }
  box.append(savedRow,assetInfo,sourceRow,note,stage,coords,refLabel,nameField,tuning,actions,status,resultBox);
  modal('图片模板 · 裁剪与识别测试', box);

  function apply(asset) {
    checkpoint(); node.params.template=asset.id; render(); properties();
    const img=el('img'); img.src=asset.image; img.alt=asset.name;
    assetInfo.replaceChildren(img,el('span','',`${asset.name} · ${asset.width} × ${asset.height}`));
    saved.value=asset.id;
  }
  async function refreshAssets() {
    const assets = await api('/templates'); saved.replaceChildren();
    saved.append(el('option','','选择已有模板…')); saved.firstChild.value='';
    for(const asset of assets){const option=el('option','',asset.name+` (${asset.width}×${asset.height})`);option.value=asset.id;saved.append(option);}
    saved.value=node.params.template||'';
    if(saved.value){const asset=await api('/templates/'+saved.value);const img=el('img');img.src=asset.image;img.alt=asset.name;assetInfo.replaceChildren(img,el('span','',asset.name));}
  }
  useSaved.onclick=wrap(async()=>{if(!saved.value)throw Error('请先选择一个模板');apply(await api('/templates/'+saved.value));toast('模板已应用，记得保存流程');});
  async function loadSource(data, isScreen, initialCrop=null) {
    const image=new Image();
    await new Promise((resolve,reject)=>{image.onload=resolve;image.onerror=()=>reject(Error('无法读取图片'));image.src=data;});
    if(image.width*image.height>24000000||Math.max(image.width,image.height)>8192)throw Error('图片尺寸超过限制');
    source=image;sourceData=data;reference.checked=isScreen;
    canvas.width=image.width;canvas.height=image.height;
    const factor=Math.min(1,520/image.width,390/image.height);canvas.style.width=Math.round(image.width*factor)+'px';canvas.style.height=Math.round(image.height*factor)+'px';
    crop=initialCrop||{x:0,y:0,w:Math.min(image.width,120),h:Math.min(image.height,120)};
    stage.hidden=false;resultBox.replaceChildren();draw();
  }
  function draw() {
    if(!source)return;
    context.clearRect(0,0,canvas.width,canvas.height);context.drawImage(source,0,0);
    context.strokeStyle='#07b584';context.lineWidth=Math.max(2,canvas.width/250);
    context.strokeRect(crop.x,crop.y,crop.w,crop.h);
    context.fillStyle='#00bf8030';context.fillRect(crop.x,crop.y,crop.w,crop.h);
    for(const key of Object.keys(inputs))inputs[key].value=Math.round(crop[key]);
  }
  function point(event){const r=canvas.getBoundingClientRect();return {x:Math.round(Math.max(0,Math.min(canvas.width,(event.clientX-r.left)*canvas.width/r.width))),y:Math.round(Math.max(0,Math.min(canvas.height,(event.clientY-r.top)*canvas.height/r.height)))};}
  canvas.onpointerdown=event=>{pointer=point(event);canvas.setPointerCapture(event.pointerId);};
  canvas.onpointermove=event=>{if(!pointer)return;const p=point(event);crop={x:Math.min(pointer.x,p.x),y:Math.min(pointer.y,p.y),w:Math.abs(pointer.x-p.x),h:Math.abs(pointer.y-p.y)};draw();};
  canvas.onpointerup=()=>{pointer=null;};canvas.onpointercancel=()=>{pointer=null;};
  function validCrop(){if(!source||!crop||!Object.values(crop).every(Number.isInteger)||crop.x<0||crop.y<0||crop.w<6||crop.h<6||crop.x+crop.w>source.width||crop.y+crop.h>source.height)throw Error('请在图片范围内选取至少 6×6 像素的区域');}
  upload.onclick=()=>file.click();
  file.onchange=wrap(async()=>{const chosen=file.files[0];if(!chosen)return;try{if(chosen.size>8000000)throw Error('图片文件不能超过 8 MB');const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(Error('读取文件失败'));reader.readAsDataURL(chosen);});name.value=chosen.name.replace(/\.[^.]+$/,'');await loadSource(data,false);}finally{file.value='';}});
  capture.onclick=wrap(async()=>{if(!device.value)throw Error('没有在线且空闲的手机');capture.disabled=true;try{const data=await api('/visual/capture',{serial:device.value});await loadSource(data.image,true);}finally{capture.disabled=false;}});
  demo.onclick=wrap(async()=>{const data=await api('/visual/demo');name.value='演示图标';await loadSource(data.image,true,data.crop);});
  saveCrop.onclick=wrap(async()=>{validCrop();if(crop.w>1600||crop.h>1600)throw Error('模板单边最多 1600 像素，请缩小裁剪区域');const cut=document.createElement('canvas');cut.width=crop.w;cut.height=crop.h;cut.getContext('2d').drawImage(source,crop.x,crop.y,crop.w,crop.h,0,0,crop.w,crop.h);const asset=await api('/templates',{name:name.value,image:cut.toDataURL('image/png'),reference:reference.checked?[source.width,source.height]:[]});apply(asset);await refreshAssets();toast('裁剪模板已保存并应用到节点');});
  setRegion.onclick=wrap(()=>{validCrop();checkpoint();Object.assign(node.params,{left:crop.x/source.width,top:crop.y/source.height,right:(crop.x+crop.w)/source.width,bottom:(crop.y+crop.h)/source.height});render();properties();toast('搜索区域已设置');});
  test.onclick=wrap(async()=>{if(!sourceData)throw Error('请先上传图片或截取手机画面');if(!node.params.template)throw Error('请先保存或选择一个模板');test.disabled=true;status.textContent='正在识别，测试不会点击手机…';try{const params={...defaultParams(node.type),...node.params};const result=await api('/visual/test',{image:sourceData,params});status.textContent=`找到 ${result.count} 个匹配；最佳相似度 ${result.best_score.toFixed(3)}，门槛 ${params.threshold}。结果按屏幕从上到下排列。`;resultBox.replaceChildren();const img=el('img');img.src=result.image;img.alt='图标匹配预览，绿色边框标示匹配区域';resultBox.append(img);for(let i=0;i<result.matches.length;i++){const item=result.matches[i];resultBox.append(el('p','hint',`#${i} · 相似度 ${item.score.toFixed(3)} · 中心 (${item.x}, ${item.y}) · 缩放 ${item.scale}`));}}catch(error){status.textContent='识别失败：'+error.message;throw error;}finally{test.disabled=false;}});
  await refreshAssets();
  try{const entries=await api('/devices');for(const item of entries.filter(d=>d.state==='device'&&!d.busy)){const option=el('option','',item.serial);option.value=item.serial;device.append(option);}if(!device.options.length){device.append(el('option','','没有在线手机，可上传图片'));device.firstChild.value='';}}catch(error){status.textContent='设备列表读取失败；仍可上传图片测试。'+error.message;}
}
