'use strict';
async function openTextPicker(node){
  await refreshDevices();
  const box=el('div'), devicesSelect=el('select'), capture=el('button','primary wide','获取当前手机画面并识别文字'), area=el('div');
  devicesSelect.setAttribute('aria-label','文字选取设备');
  const available=devices.filter(d=>d.state==='device'&&!d.busy);
  if(!available.length){box.append(el('p','notice','没有可用的在线手机。请连接手机并结束该手机正在执行的任务后重试。'));modal('从手机画面选取文字',box);return;}
  available.forEach(d=>{const o=el('option','',d.serial);o.value=d.serial;devicesSelect.append(o);});
  capture.onclick=wrap(async()=>{capture.disabled=true;capture.textContent='正在截图并识别…';try{
    const data=await api('/inspect-text',{serial:devicesSelect.value,language:node.params.language||'auto'});
    area.replaceChildren();const layout=el('div','inspect-layout'), image=el('img','phone-screen'), right=el('div'), target=el('input'), choices=el('div','element-list');
    image.src=data.image;image.alt='可点击选取文字的手机截图';target.setAttribute('aria-label','选取的目标文字');target.placeholder='点击截图或文字列表，也可编辑后使用';
    for(const line of data.lines){if(!line.text.trim())continue;const button=el('button','element-row',line.text);button.onclick=()=>{target.value=line.text;};choices.append(button);}
    image.onclick=e=>{const r=image.getBoundingClientRect(),scale=Math.min(r.width/data.width,r.height/data.height),x=(e.clientX-r.left-(r.width-data.width*scale)/2)/scale,y=(e.clientY-r.top-(r.height-data.height*scale)/2)/scale;
      const hits=data.lines.filter(l=>{const [a,b,c,d]=l.bounds;return x>=a&&x<=c&&y>=b&&y<=d;});
      if(hits.length)target.value=hits[0].text;else toast('该位置未识别到文字，请从列表选择或刷新画面',true);
    };
    const use=el('button','primary wide','使用选中文字');use.onclick=()=>{if(!target.value.trim())return toast('请先选择目标文字',true);if(!graph.nodes.includes(node))return toast('原节点已不存在，请重新打开',true);checkpoint();node.params.text=target.value.trim();render();properties();$('#modal').close();toast('目标文字已填入，可继续编辑');};
    right.append(el('p','hint',data.lines.length?'点击截图中的文字或列表选取整行，可删减为需要查找的词。':'未识别到文字，可刷新画面或手动填写。'),target,use,choices);layout.append(image,right);area.append(layout);
  }finally{capture.disabled=false;capture.textContent='刷新画面并识别文字';}});
  box.append(devicesSelect,capture,el('p','hint','只截图和识别，不点击手机。使用与流程相同的 OCR 引擎。'),area);modal('从手机画面选取文字',box);
}

function selectorEditor(node, field, label, value) {
  const names={resourceId:'资源 ID',className:'控件类名',packageName:'应用包名',description:'内容描述',descriptionContains:'描述包含',text:'精确文字',textContains:'包含文字',instance:'同条件序号（从 0 开始）',xpath:'XPath'};
  const rows=el('div');
  function draw(){
    rows.replaceChildren();
    for(const [key,val] of Object.entries(node.params[field.key]||value)){
      const row=el('div','selector-row'), select=el('select'), input=el('input');
      for(const [k,title] of Object.entries(names)){const o=el('option','',title);o.value=k;select.append(o);}
      select.value=key; select.setAttribute('aria-label','定位条件类型');
      input.value=val;input.type=key==='instance'?'number':'text';input.setAttribute('aria-label',names[key]);
      if(key==='instance'){input.min=0;input.step=1;}
      select.onchange=()=>{const current=node.params[field.key]||value;if(select.value!==key&&select.value in current){toast('此条件已存在',true);select.value=key;return;}checkpoint();const next={...current};delete next[key];next[select.value]=select.value==='instance'?0:String(val);node.params[field.key]=next;render();draw();};
      input.oninput=()=>{checkpoint();node.params[field.key]={...(node.params[field.key]||value),[key]:key==='instance'?Number(input.value):input.value};render();};
      const remove=el('button','','移除');remove.type='button';remove.onclick=()=>{checkpoint();const next={...(node.params[field.key]||value)};delete next[key];node.params[field.key]=next;render();draw();};
      row.append(select,input,remove);rows.append(row);
    }
  }
  const add=el('button','','＋ 组合条件');add.onclick=()=>{const current=node.params[field.key]||value;const key=Object.keys(names).find(k=>!(k in current)&&k!=='xpath');if(!key)return;checkpoint();node.params[field.key]={...current,[key]:key==='instance'?0:''};draw();render();};
  const pick=el('button','wide','⌖ 从手机画面选取');pick.onclick=wrap(()=>openInspector());
  label.append(rows,add,el('p','hint','组合条件需同时满足。输入框优先使用资源 ID，避免依赖当前文字；XPath 必须单独使用。'),pick);draw();
}

function paintInspect(area,data){
  area.replaceChildren();
  const layout=el('div','inspect-layout'), image=el('img','phone-screen');
  image.src=data.image;image.alt='当前手机屏幕';
  const right=el('div'), chosen=el('div','inspect-choices'), list=el('div','element-list'), hitsBox=el('div');
  const search=el('input');search.placeholder='搜索 ID、类名、文字或描述';search.setAttribute('aria-label','搜索手机控件');
  const editable=el('input');editable.type='checkbox';const filter=el('label','hint');filter.append(editable,document.createTextNode(' 只看输入框'));
  function choose(item){
    chosen.replaceChildren();
    chosen.append(el('strong','',item.editable?'输入框':item.className),el('p','notice',item.resourceId?`资源 ID：${item.resourceId}`:'该控件未暴露 resource-id。可检查同位置其他控件或父级；不要将父容器 ID 当作输入框 ID。'));
    const attrs=el('details'), summary=el('summary','','查看完整控件属性');attrs.append(summary);
    for(const [k,v] of Object.entries(item.attributes||{}))attrs.append(el('div','attribute-line',`${k}: ${v||'（空）'}`));chosen.append(attrs);
    for(const option of item.selectors||[]){
      const card=el('div','selector-choice'), b=el('button','',`使用${option.label}`);
      b.onclick=()=>{const n=graph.nodes.find(n=>n.id===selected);const field=n&&specs[n.type].fields.find(f=>f.type==='selector');if(!field)return toast('请先选中带“定位控件”的节点',true);checkpoint();n.params[field.key]=clone(option.selector);render();properties();toast('完整定位条件已填入当前节点');};
      card.append(b,el('div','attribute-line',JSON.stringify(option.selector)),el('small','',`当前快照匹配 ${option.count} 个。${option.warning||''}`));chosen.append(card);
    }
    if(item.parent!==null&&item.parent!==undefined){const parent=data.elements.find(e=>e.id===item.parent);if(parent){const b=el('button','','查看父级控件');b.onclick=()=>choose(parent);chosen.append(b);}}
  }
  function renderList(){list.replaceChildren();const q=search.value.toLowerCase();for(const item of data.elements){if(editable.checked&&!item.editable)continue;if(q&&![item.text,item.resourceId,item.description,item.className].join(' ').toLowerCase().includes(q))continue;const row=el('button','element-row',`${item.editable?'输入框 · ':''}${item.text||item.description||item.className||'无名称控件'}`);row.append(el('small','',item.resourceId||'resource-id：未提供'));row.onclick=()=>choose(item);list.append(row);}}
  search.oninput=renderList;editable.onchange=renderList;
  image.onclick=e=>{const r=image.getBoundingClientRect(),scale=Math.min(r.width/data.width,r.height/data.height),x=(e.clientX-r.left-(r.width-data.width*scale)/2)/scale,y=(e.clientY-r.top-(r.height-data.height*scale)/2)/scale;
    const hits=data.elements.filter(t=>{const [a,b,c,d]=t.bounds;return x>=a&&x<c&&y>=b&&y<d;}).sort((a,b)=>Number(b.editable)-Number(a.editable)||((a.bounds[2]-a.bounds[0])*(a.bounds[3]-a.bounds[1])-(b.bounds[2]-b.bounds[0])*(b.bounds[3]-b.bounds[1])));
    hitsBox.replaceChildren();if(!hits.length){chosen.replaceChildren(el('p','notice','该位置没有可访问控件，可尝试图片定位或坐标操作。'));return;}
    const options=el('select');options.setAttribute('aria-label','点击位置的候选控件');hits.forEach((item,i)=>{const o=el('option','',`${item.editable?'输入框 · ':''}${item.className} · ${item.resourceId||item.text||'无 ID'}`);o.value=i;options.append(o);});options.onchange=()=>choose(hits[Number(options.value)]);hitsBox.append(el('p','hint',`此处有 ${hits.length} 个控件，可切换查看，输入框优先。`),options);choose(hits[0]);
  };
  renderList();right.append(hitsBox,chosen,search,filter,list);layout.append(image,right);area.append(layout);
}
