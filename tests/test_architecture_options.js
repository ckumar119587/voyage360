// Node.js 18+; tests the exact JavaScript embedded in the companion page.
'use strict';
const assert=require('node:assert/strict'), fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const {webcrypto}=require('node:crypto');
const html=fs.readFileSync(path.join(__dirname,'../web/architecture-options.html'),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
const context={module:{exports:{}},crypto:webcrypto,TextEncoder,Uint8Array,console};
vm.createContext(context);vm.runInContext(script,context);
const {evaluate,transferModel}=context.module.exports;
(async()=>{
 const expectations=[['healthy',0,0,0,true],['apply',1,1,0,true],['late',0,1,0,true],['missing',1,1,0,true],['unexpected',0,1,0,true],['same',0,0,1,true],['lag',0,0,0,false]];
 for(const [id,t,s,d,a] of expectations){const x=await evaluate(id);assert.equal(x.touched.length,t,id);assert.equal(x.sweep.length,s,id);assert.equal(x.domain.length,d,id);assert.equal(x.aligned,a,id);assert.equal(x.batch.length,3,id);assert.ok(!x.shore.G03&&!x.ship.G03,id);console.log('PASS',id)}
 const x=transferModel(20,128,190);assert.equal(x.time,1250);assert.equal(x.capacity,3.04);assert.ok(Math.abs(x.reduction-84.8)<1e-8);assert.equal(x.within,false);
 assert.equal(transferModel(0,128,190),null);assert.equal(transferModel(1,0,190),null);
 console.log('PASS raw transfer model and invalid input guards');
})().catch(e=>{console.error(e);process.exitCode=1});
