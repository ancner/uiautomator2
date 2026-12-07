'use strict';
let flowTabs=[], activeFlowTab=null, nodeClipboard=null, multiSelected=new Set(), draggingFlowTab=null;
function moveFlowTab(source,target){
  if(source===target||workspaceBusy())return;
  const from=flowTabs.findIndex(t=>t.key===source),to=flowTabs.findIndex(t=>t.key===target);
  if(from<0||to<0)return;const [tab]=flowTabs.splice(from,1);flowTabs.splice(to,0,tab);renderFlowTabs();
}
function stashFlowTab(){
  const t=flowTabs.find(t=>t.key===activeFlowTab);if(!t||!graph)return;
  Object.assign(t,{graph,flowId,selected,selectedEdge,connecting,history,future,dirty,view:{...view},jobId,activeJob,nodeStates,multiSelected:[...multiSelected],mode:$('input[name=mode]:checked')?.value||'real',workers:$('#workers').value});
}
function renderFlowTabs(){
  const box=$('#flow-tabs');if(!box)return;box.replaceChildren();
  for(const t of flowTabs){const current=t.key===activeFlowTab;const name=current?graph?.name:t.graph.name;const row=el('div','flow-tab'+(current?' active':''));
    row.draggable=true;row.title='拖动调整标签顺序';row.ondragstart=e=>{draggingFlowTab=t.key;e.dataTransfer.setData('application/x-phoneflow-tab',t.key);e.dataTransfer.effectAllowed='move';};row.ondragover=e=>{if(draggingFlowTab){e.preventDefault();e.dataTransfer.dropEffect='move';row.classList.add('drag-over');}};row.ondragleave=()=>row.classList.remove('drag-over');row.ondrop=e=>{e.preventDefault();const source=draggingFlowTab;draggingFlowTab=null;row.classList.remove('drag-over');if(source)moveFlowTab(source,t.key);};row.ondragend=()=>{draggingFlowTab=null;document.querySelectorAll('.flow-tab.drag-over').forEach(n=>n.classList.remove('drag-over'));};
    const b=el('button','',(name||'未命名流程')+((current?dirty:t.dirty)?' ●':''));b.setAttribute('role','tab');b.setAttribute('aria-selected',String(current));b.onclick=()=>activateFlowTab(t.key);
    const close=el('button','','×');close.setAttribute('aria-label','关闭流程 '+(name||'未命名流程'));close.onclick=()=>closeFlowTab(t.key);row.append(b,close);box.append(row);
  }
}
function workspaceBusy(){if(saving||launching){toast('正在保存或启动任务，请稍候再切换流程',true);return true;}return false;}
function activateFlowTab(key){
  if(key===activeFlowTab||workspaceBusy())return;const t=flowTabs.find(t=>t.key===key);if(!t)return;stashFlowTab();activeFlowTab=key;
  ({graph,flowId,selected,selectedEdge,connecting,history,future,dirty,view,jobId,activeJob,nodeStates}=t);multiSelected=new Set(t.multiSelected||[]);
  $('#flow-name').value=graph.name;$('#save-state').textContent=dirty?'未保存':'已保存';$('#save-state').className=dirty?'badge dirty':'badge';
  const mode=document.querySelector(`input[name=mode][value="${t.mode||'real'}"]`);if(mode)mode.checked=true;$('#workers').value=t.workers||4;
  $('#logs').replaceChildren();$('#device-results').replaceChildren();$('#run-state').textContent=jobId?'正在读取任务…':'尚未运行';$('#stop').disabled=true;$('#start-run').disabled=false;
  render();properties();renderFlowTabs();if(flowId)localStorage.setItem('phoneflow.lastFlow',flowId);if(jobId)pollJob();
}
function openFlowTab(data,id){
  if(workspaceBusy())return;
  const exists=id&&flowTabs.find(t=>t.flowId===id);if(exists){activateFlowTab(exists.key);return;}
  stashFlowTab();activeFlowTab=crypto.randomUUID();flowTabs.push({key:activeFlowTab});multiSelected.clear();jobId=null;activeJob=null;
  loadGraphContents(data,id);dirty=!id;stashFlowTab();renderFlowTabs();$('#logs').replaceChildren();$('#device-results').replaceChildren();$('#run-state').textContent='尚未运行';$('#stop').disabled=true;$('#start-run').disabled=false;
}
function closeFlowTab(key){
  if(workspaceBusy())return;stashFlowTab();const t=flowTabs.find(t=>t.key===key);if(!t)return;
  if(t.dirty&&!confirm(`“${t.graph.name}”尚未保存。关闭会丢弃此标签的修改，是否关闭？`))return;
  const rest=flowTabs.filter(t=>t.key!==key);if(key===activeFlowTab&&rest.length)activateFlowTab(rest[rest.length-1].key);
  flowTabs=rest;if(!rest.length){activeFlowTab=null;graph=null;$('#new-flow').click();}renderFlowTabs();
}
function copyNodes(){
  const ids=multiSelected.size?multiSelected:new Set(selected?[selected]:[]);
  const nodes=graph.nodes.filter(n=>ids.has(n.id)&&n.type!=='start');if(!nodes.length)return toast('请先选中节点；Shift 点击可多选（开始节点不复制）',true);
  const copied=new Set(nodes.map(n=>n.id));nodeClipboard=clone({nodes,edges:graph.edges.filter(e=>copied.has(e.source)&&copied.has(e.target))});toast(`已复制 ${nodes.length} 个节点，可切换流程后粘贴`);
}
function pasteNodes(){
  if(!nodeClipboard)return toast('请先复制节点',true);if(graph.nodes.length+nodeClipboard.nodes.length>500)return toast('粘贴后节点超过 500 个',true);
  checkpoint();const data=clone(nodeClipboard),ids=new Map(data.nodes.map(n=>[n.id,'n'+crypto.randomUUID().replaceAll('-','').slice(0,12)]));
  const minX=Math.min(...data.nodes.map(n=>n.x)),minY=Math.min(...data.nodes.map(n=>n.y));
  const c=$('#canvas'),x=Math.max(20,(c.clientWidth/2-view.x)/view.z),y=Math.max(20,(c.clientHeight/2-view.y)/view.z);
  for(const n of data.nodes){n.id=ids.get(n.id);n.x=Math.min(5600,x+n.x-minX);n.y=Math.min(3600,y+n.y-minY);}
  for(const e of data.edges){e.source=ids.get(e.source);e.target=ids.get(e.target);}
  graph.nodes.push(...data.nodes);graph.edges.push(...data.edges);multiSelected=new Set(data.nodes.map(n=>n.id));selected=data.nodes[0].id;selectedEdge=null;connecting=null;render();properties();toast(`已粘贴 ${data.nodes.length} 个节点`);
}
function bindingsEditor(node,field,label,value){
  const rows=el('div');const data=()=>node.params[field.key]??value;
  function draw(){rows.replaceChildren();data().forEach((item,i)=>{const row=el('div','binding-row'),name=el('input'),path=el('input'),del=el('button','','移除');name.placeholder='变量名，如 user_id';name.setAttribute('aria-label',`变量名 ${i+1}`);name.value=item.name;path.placeholder='字段路径，如 data.id';path.setAttribute('aria-label',`字段路径 ${i+1}`);path.value=item.path;
    const change=()=>{checkpoint();node.params[field.key]=clone(data());node.params[field.key][i]={name:name.value,path:path.value};render();};name.oninput=change;path.oninput=change;del.onclick=()=>{checkpoint();node.params[field.key]=clone(data());node.params[field.key].splice(i,1);draw();render();};row.append(name,path,del);rows.append(row);});}
  const add=el('button','','＋ 添加变量');add.onclick=()=>{checkpoint();node.params[field.key]=[...clone(data()),{name:'',path:''}];draw();render();};label.append(el('p','hint',node.type==='json_extract'?'每行路径相对原始源数据，不是上方单字段的提取结果。路径留空保存完整源数据，缺失字段沿用本节点的报错/默认值设置。':'每行提取一个字段；路径留空保存整个 JSON。支持 data.items[0].id 和 /data/id。任一路径不存在则节点失败，不写入这些变量。'),rows,add);draw();
}

function detachDeletedFlow(id){
  stashFlowTab();
  for(const t of flowTabs){if(t.flowId!==id)continue;t.flowId=null;t.dirty=true;t.graph.name+='（已删除副本）';if(t.key===activeFlowTab){flowId=null;dirty=true;$('#flow-name').value=graph.name;$('#save-state').textContent='未保存';$('#save-state').className='badge dirty';}}
  if(localStorage.getItem('phoneflow.lastFlow')===id)localStorage.removeItem('phoneflow.lastFlow');
  renderFlowTabs();
}
