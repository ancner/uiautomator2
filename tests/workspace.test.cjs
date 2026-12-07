const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const elements=new Map();
function element(){return {value:'4',textContent:'',className:'',clientWidth:800,clientHeight:500,children:[],append(...c){this.children.push(...c)},replaceChildren(...c){this.children=c},setAttribute(){},click(){this.onclick?.()}};}
const context=vm.createContext({console,crypto:require('node:crypto').webcrypto,Set,Map,JSON,queueMicrotask,confirm:()=>true,localStorage:{setItem(){},getItem(){return null},removeItem(){}},document:{querySelector:()=>({checked:true})}});
context.$=s=>{if(!elements.has(s))elements.set(s,element());return elements.get(s)};context.el=()=>element();context.clone=x=>JSON.parse(JSON.stringify(x));context.toast=()=>{};context.pollJob=()=>{};
vm.runInContext(`let graph=null,flowId=null,selected=null,selectedEdge=null,connecting=null,history=[],future=[],dirty=false,view={x:0,y:0,z:1},jobId=null,activeJob=null,nodeStates={},saving=false,launching=false;
function render(){} function properties(){} function checkpoint(){history.push(clone(graph));dirty=true;}
function loadGraphContents(data,id){graph=clone(data);flowId=id;selected=null;selectedEdge=null;connecting=null;history=[];future=[];dirty=false;view={x:0,y:0,z:1};nodeStates={};}
`,context);
vm.runInContext(fs.readFileSync('phoneflow/static/workspace.js','utf8'),context);
vm.runInContext(`
const a={name:'A',nodes:[{id:'s',type:'start',x:0,y:0},{id:'a',type:'log',params:{value:'hello'},x:50,y:50},{id:'b',type:'log',params:{value:'next'},x:80,y:200}],edges:[{source:'s',target:'a',port:'next'},{source:'a',target:'b',port:'next'}]};
openFlowTab(a,'A');const aKey=activeFlowTab;checkpoint();graph.name='A draft';view.x=123;selected='a';multiSelected=new Set(['a','b']);copyNodes();
openFlowTab({name:'B',nodes:[],edges:[]},'B');const bKey=activeFlowTab;pasteNodes();
`,context);
const read=s=>vm.runInContext(s,context);
assert.equal(read('graph.nodes.length'),2);assert.equal(read('graph.edges.length'),1);
assert.equal(read('graph.edges[0].source===graph.nodes[0].id'),true);
assert.equal(read('graph.nodes[0].id!=="a"'),true);
read("graph.nodes[0].params.value='changed';activateFlowTab(aKey)");
assert.equal(read('graph.name'),'A draft');assert.equal(read('dirty'),true);assert.equal(read('view.x'),123);assert.equal(read('history.length'),1);
assert.equal(read("graph.nodes.find(n=>n.id==='a').params.value"),'hello');
read("openFlowTab(a,'A')");assert.equal(read('flowTabs.length'),2);assert.equal(read('graph.name'),'A draft');
read('saving=true;activateFlowTab(bKey)');assert.equal(read('activeFlowTab'),read('aKey'));
read('saving=false;activateFlowTab(bKey)');assert.equal(read('graph.nodes.length'),2);
read('closeFlowTab(bKey)');assert.equal(read('flowTabs.length'),1);assert.equal(read('graph.name'),'A draft');
console.log('Workspace isolation, dirty state, clipboard, remapped edges, duplicate tabs and save guard passed.');
read("detachDeletedFlow('A')");
assert.equal(read('flowId'),null);assert.equal(read('dirty'),true);
assert.equal(read('graph.name'),'A draft（已删除副本）');
assert.equal(read('graph.nodes.length'),3);
assert.equal(read('flowTabs[0].flowId'),null);
console.log('Deleted flow detaches to an unsaved copy without losing draft nodes.');
read("openFlowTab({name:'C',nodes:[],edges:[]},'C');const cKey=activeFlowTab;moveFlowTab(cKey,aKey)");
assert.equal(read('flowTabs[0].key'),read('cKey'));
assert.equal(read('activeFlowTab'),read('cKey'));
read('activateFlowTab(aKey)');assert.equal(read('graph.name'),'A draft（已删除副本）');assert.equal(read('dirty'),true);
console.log('Tab reorder preserves the active tab and other drafts.');
