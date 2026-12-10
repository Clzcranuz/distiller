"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../web/app.js"), "utf8");
const bootstrap = source.lastIndexOf("\n(async()=>{");
assert.ok(bootstrap >= 0);
function find(node, predicate) {
  if (!node || typeof node !== "object") return null;
  if (predicate(node)) return node;
  for (const child of node.children || []) { const match=find(child,predicate); if(match)return match; }
  return null;
}
function context() {
  const result=vm.createContext({document:{querySelector:()=>({content:"test-token"})},setTimeout,clearTimeout});
  vm.runInContext(source.slice(0,bootstrap),result);
  vm.runInContext(`
    el=(tag,props={},...children)=>({tag,...props,children:children.flat(Infinity)});
    current={id:"PRIVATE_JOB",title:"Private",materials:[],evidence:[],draft:null,status:"COLLECTING"};
    globalThis.requests=[];
    api=async(url,body)=>{requests.push({url,body});return {};};
    refresh=async()=>{};notice=()=>{};
    busy=(_button,action)=>{globalThis.actionPromise=action();return actionPromise;};
  `,result);
  return result;
}
async function uploadStaysBound() {
  const ctx=context();
  vm.runInContext(`
    globalThis.FileReader=class{readAsDataURL(){globalThis.completeRead=()=>{this.result="data:text/plain;base64,cHJpdmF0ZQ==";this.onload();};}};
    globalThis.view=sourceSection();
  `,ctx);
  find(ctx.view,n=>n.type==="file").files=[{name:"private.txt",size:7}];
  find(ctx.view,n=>n.tag==="form").onSubmit({preventDefault(){}});
  assert.equal(typeof ctx.completeRead,"function");
  vm.runInContext('current={...current,id:"PUBLIC_JOB"};',ctx);
  ctx.completeRead();await ctx.actionPromise;
  assert.equal(ctx.requests[0].url,"/api/jobs/PRIVATE_JOB/materials");
}
async function candidateStaysBound() {
  const ctx=context();vm.runInContext("globalThis.view=draftSection();",ctx);
  let complete;
  find(ctx.view,n=>n.type==="file").files=[{size:100,text:()=>new Promise(resolve=>{complete=resolve;})}];
  find(ctx.view,n=>n.tag==="form").onSubmit({preventDefault(){}});
  assert.equal(typeof complete,"function");
  vm.runInContext('current={...current,id:"PUBLIC_JOB"};',ctx);
  complete(JSON.stringify({source_digest:"original-digest",draft:{}}));await ctx.actionPromise;
  assert.equal(ctx.requests[0].url,"/api/jobs/PRIVATE_JOB/draft");
}
async function qualityIgnoresOldNavigation() {
  const ctx=context();
  vm.runInContext(`
    globalThis.rendered=0;
    const build=el;
    el=(...args)=>({...build(...args),replaceChildren(...children){globalThis.rendered++;this.children=children;}});
    globalThis.view=draftSection();
    api=async(url)=>{requests.push({url});return new Promise(resolve=>{globalThis.finishReport=resolve;});};
  `,ctx);
  const check=find(ctx.view,n=>n.tag==="button"&&n.children.includes("檢查覆蓋與缺口"));
  assert.ok(check,"quality action must exist");
  check.onClick();
  vm.runInContext('current={...current,id:"PUBLIC_JOB"};navigationEpoch++;',ctx);
  ctx.finishReport({candidate_current:false,materials:[],models:[],uncited_evidence_ids:[],notice:"old report"});
  await ctx.actionPromise;
  assert.equal(ctx.requests[0].url,"/api/v1/jobs/PRIVATE_JOB/quality");
  assert.equal(ctx.rendered,0,"old navigation must not render a report");
}
async function qualityReportPassesNodesInsteadOfArrays() {
  const ctx=context();
  vm.runInContext(`
    const build=el;
    el=(...args)=>({...build(...args),replaceChildren(...children){
      if(children.some(Array.isArray))throw new Error("DOM replaceChildren would stringify an array");
      globalThis.renderedChildren=children;
    }});
    globalThis.view=draftSection();
    api=async()=>({candidate_current:true,cited_evidence:2,total_evidence:3,citation_coverage:2/3,
      current_evaluation_entries:0,historical_evaluation_entries:0,materials:[],
      models:[{title:"test model",notice:"same material"}],uncited_evidence_ids:[],notice:"not accuracy"});
  `,ctx);
  find(ctx.view,n=>n.tag==="button"&&n.children.includes("檢查覆蓋與缺口")).onClick();
  await ctx.actionPromise;
  assert.ok(ctx.renderedChildren.length>0);
}
(async()=>{
  for(const test of [uploadStaysBound,candidateStaysBound,qualityIgnoresOldNavigation,qualityReportPassesNodesInsteadOfArrays]){
    try{await test();console.log("PASS "+test.name);}
    catch(error){process.exitCode=1;console.error("FAIL "+test.name+" "+error.message);}
  }
})();
