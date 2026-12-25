const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const ROOT=path.join(__dirname,'..'); const html=fs.readFileSync(path.join(ROOT,'index.html'),'utf8');
const start=html.indexOf('function mkVerdict('),end=html.indexOf('\nconst FINANCIAL_DB',start);
const sandbox={f:x=>String(x??'N/A'),getIndustryParams:()=>({name:'fixture'})}; vm.createContext(sandbox);
vm.runInContext(html.slice(start,end),sandbox);
const vd=(price,vals,tech)=>sandbox.mkVerdict(price,vals,tech,'test',{name:'fixture'},{});
const cheap={b:'低估 ✓',score:90,t:'10x',m:'fixture'};
const fair={b:'合理',score:50,t:'10x',m:'fixture'};
const expensive={b:'偏高 !',score:10,t:'10x',m:'fixture'};
assert.equal(vd(100,[],{rsi:20,kd:10}).t,'insufficient');
assert.equal(vd(100,[{b:'低估',score:NaN,t:'N/A'}],{rsi:20,kd:10}).t,'insufficient');
assert.equal(vd(null,[cheap],{rsi:20,kd:10}).t,'insufficient');
assert.equal(vd(100,[fair],{rsi:20,kd:10}).t,'insufficient');
assert.equal(vd(100,[fair],{rsi:90,kd:90}).t,'insufficient');
assert.equal(vd(100,[cheap],{rsi:20,kd:10}).t,'buy');
assert.equal(vd(100,[expensive],{rsi:90,kd:90}).t,'sell');
assert.equal(vd(100,[fair],{rsi:null,kd:null,macdHist:NaN,macdBull:true}).t,'hold');
console.log('PASS 8 verdict cases');
(async()=>{
 // Use synthetic token in local isolated process. Never call actual provider.
 let calls=0;
 process.env.FINNHUB_API_KEY='SYNTHETIC_TEST_ONLY';
 global.fetch=async(url,opts)=>{
   calls++;assert(!url.includes('SYNTHETIC_TEST_ONLY'));assert.equal(opts.headers['X-Finnhub-Token'],'SYNTHETIC_TEST_ONLY');
   return {ok:true,json:async()=>({metric:{peTTM:10,unexpected:'do not forward'}})};
 };
 const code=fs.readFileSync(path.join(ROOT,'api/finnhub-metric.js'),'utf8');
 const {default:handler}=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));
 function request(symbol,method='GET'){
   const res={headers:{},setHeader(k,v){this.headers[k]=v},status(n){this.statusCode=n;return this},json(data){this.body=data;return this}};
   return handler({method,query:{symbol}},res).then(()=>res);
 }
 assert.equal((await request('A','POST')).statusCode,405);
 assert.equal((await request(['A'])).statusCode,400);
 assert.equal((await request('A;')).statusCode,400);
 let r=await request('ABC');assert.equal(r.statusCode,200);assert.equal(r.body.metric.peTTM,10);assert(!('unexpected' in r.body.metric));
 r=await request('abc');assert.equal(r.statusCode,200);assert.equal(calls,1);
 for(let i=0;i<19;i++)assert.equal((await request('SYM'+i)).statusCode,200);
 assert.equal((await request('OTHER')).statusCode,429);assert.equal(calls,20);
 delete process.env.FINNHUB_API_KEY;
 assert.equal((await request('ABC')).statusCode,503);
 console.log('PASS proxy method, input, response allowlist, header secret isolation, cache, quota, no-key handling');
})().catch(e=>{console.error(e);process.exit(1)});
