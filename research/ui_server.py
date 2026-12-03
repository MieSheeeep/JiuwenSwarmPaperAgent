"""零外部依赖的本地 Web 控制台（纯 Python 标准库）。

启动：python -m research ui [--port 8080] [--no-browser]
仅监听 127.0.0.1，页面与 API 均由 ThreadingHTTPServer 提供。
"""
import json
import re
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / 'output' / 'runs'
FIXTURE = ROOT / 'tests' / 'fixtures' / 'sample_literature_pack.json'
NAME_RE = re.compile(r'^[A-Za-z0-9._-]{1,80}$')
STUDIES = ('pilot_pruning', 'digits')
JOBS = {}
JOBS_LOCK = threading.Lock()


def _now():
    return datetime.now(timezone.utc).isoformat()


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _safe_run_dir(name):
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        return None
    candidate = (RUNS / name).resolve()
    try:
        candidate.relative_to(RUNS.resolve())
    except ValueError:
        return None
    return candidate if candidate.is_dir() else None


def _runs_index():
    rows = []
    if not RUNS.is_dir():
        return rows
    for path in RUNS.iterdir():
        if not path.is_dir():
            continue
        trace = _read_json(path / 'generation_trace.json')
        if not isinstance(trace, dict):
            continue
        verification = _read_json(path / 'verification' / 'verification_report.json') or {}
        stages = trace.get('stages') or []
        rows.append({
            'name': path.name,
            'mtime': path.stat().st_mtime,
            'study': trace.get('study'),
            'writer_mode': trace.get('writer_mode'),
            'orchestrator_mode': trace.get('orchestrator_mode'),
            'pdf_compile_mode': trace.get('pdf_compile_mode'),
            'verification': verification.get('overall_status', trace.get('verification')),
            'stages_completed': sum(1 for stage in stages if stage.get('status') == 'completed'),
            'stages_total': len(stages),
            'fallback_reasons': len(trace.get('fallback_reasons') or []),
            'has_paper': (path / 'paper.md').is_file(),
        })
    rows.sort(key=lambda row: row['mtime'], reverse=True)
    return rows


def _run_detail(name):
    directory = _safe_run_dir(name)
    if directory is None:
        return None
    trace = _read_json(directory / 'generation_trace.json') or {}
    verification = _read_json(directory / 'verification' / 'verification_report.json') or {}
    summary = _read_json(directory / 'evidence' / 'summary.json') or {}
    claims = _read_json(directory / 'evidence' / 'claim_register.json') or {}
    files = {}
    for relative in ('GENERATION_REPORT.md', 'paper.md', 'paper.tex'):
        path = directory / relative
        if path.is_file():
            files[relative] = path.read_text(encoding='utf-8', errors='replace')[:120000]
    return {'name': name, 'trace': trace, 'verification': verification,
            'scope': summary.get('scope', {}), 'claims': claims.get('claim_count', 0),
            'files': files,
            'exists': {relative: (directory / relative).is_file()
                       for relative in ('GENERATION_REPORT.md', 'paper.md', 'paper.tex')}}


def _job_view(job):
    return {key: job.get(key) for key in
            ('id', 'status', 'study', 'mode', 'output_dir', 'started_at', 'ended_at',
             'elapsed', 'returncode', 'log_tail')}


def _start_job(payload):
    study = payload.get('study')
    mode = payload.get('mode', 'offline')
    compile_pdf = bool(payload.get('compile_pdf'))
    if study not in STUDIES:
        raise ValueError('Unsupported study')
    if mode not in ('offline', 'online'):
        raise ValueError('Unsupported mode')
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    name = 'ui_' + study + '_' + stamp
    output = RUNS / name
    suffix = 2
    while output.exists():
        name = 'ui_' + study + '_' + stamp + '_' + str(suffix)
        output = RUNS / name
        suffix += 1
    command = [sys.executable, '-m', 'research', 'generate', '--study', study,
               '--literature-file', str(FIXTURE), '--output-dir', str(output)]
    if mode == 'online':
        command.append('--enable-model')
    if compile_pdf:
        command.append('--compile-pdf')
    job = {'id': uuid.uuid4().hex[:12], 'status': 'running', 'study': study, 'mode': mode,
           'output_dir': str(output.relative_to(ROOT)), 'started_at': _now(),
           'ended_at': None, 'elapsed': 0.0, 'returncode': None, 'log_tail': ''}
    with JOBS_LOCK:
        JOBS[job['id']] = job

    def runner():
        started = time.monotonic()
        try:
            proc = subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True,
                                  encoding='utf-8', errors='replace', timeout=1800)
            job['returncode'] = proc.returncode
            job['status'] = 'completed' if proc.returncode == 0 else 'failed'
            job['log_tail'] = ((proc.stdout or '') + (proc.stderr or ''))[-4000:]
        except Exception as error:
            job['status'] = 'failed'
            job['log_tail'] = type(error).__name__ + ': ' + str(error)
        job['ended_at'] = _now()
        job['elapsed'] = round(time.monotonic() - started, 1)

    threading.Thread(target=runner, daemon=True).start()
    return job


class Handler(BaseHTTPRequestHandler):
    server_version = 'PaperAgentUI/1.0'

    def log_message(self, *args):
        pass

    def _send(self, status, body, content_type='application/json; charset=utf-8'):
        data = body.encode('utf-8') if isinstance(body, str) else body
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def _json(self, payload, status=200):
        self._send(status, json.dumps(payload, ensure_ascii=False))

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path in ('/', '/index.html'):
            self._send(200, INDEX_HTML, 'text/html; charset=utf-8')
            return
        if path == '/api/doctor':
            try:
                from research.runtime_probe import probe_runtime
                self._json(probe_runtime(do_api_probe=False))
            except Exception as error:
                self._json({'error': type(error).__name__ + ': ' + str(error)}, 500)
            return
        if path == '/api/runs':
            self._json({'runs': _runs_index()})
            return
        match = re.fullmatch(r'/api/run/([A-Za-z0-9._-]{1,80})', path)
        if match:
            detail = _run_detail(match.group(1))
            if detail is None:
                self._json({'error': 'run not found'}, 404)
            else:
                self._json(detail)
            return
        match = re.fullmatch(r'/api/job/([A-Za-z0-9]{1,32})', path)
        if match:
            with JOBS_LOCK:
                job = JOBS.get(match.group(1))
            if job is None:
                self._json({'error': 'job not found'}, 404)
            else:
                self._json(_job_view(job))
            return
        self._json({'error': 'not found'}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != '/api/generate':
            self._json({'error': 'not found'}, 404)
            return
        try:
            length = min(int(self.headers.get('Content-Length', '0')), 20000)
            payload = json.loads(self.rfile.read(length).decode('utf-8') or '{}')
            if not isinstance(payload, dict):
                raise ValueError('JSON object required')
            job = _start_job(payload)
            self._json(_job_view(job), 202)
        except (ValueError, json.JSONDecodeError) as error:
            self._json({'error': str(error)}, 400)


def create_server(port=8080):
    """优先使用请求端口；被占用时自动回退到后续端口，最终由系统分配。"""
    if port == 0:
        return ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    last_error = None
    for candidate in range(port, min(port + 10, 65536)):
        try:
            return ThreadingHTTPServer(('127.0.0.1', candidate), Handler)
        except OSError as error:
            last_error = error
    try:
        return ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    except OSError:
        raise last_error


def serve(port=8080, open_browser=True):
    server = create_server(port)
    actual = server.server_address[1]
    address = 'http://127.0.0.1:' + str(actual)
    if actual != port:
        print('Port ' + str(port) + ' unavailable; using ' + str(actual), flush=True)
    print(address, flush=True)
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(address)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


INDEX_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Paper Agent Console</title>
<style>
:root{--blue:#1a4f8b;--blue2:#2f6fb5;--bg:#f5f8fd;--card:#fff;--line:#dbe5f1;
--ok:#1f8a4c;--warn:#b7791f;--fail:#c53030;--muted:#6b7c93;--ink:#1c2b3a}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.6 "Segoe UI","Microsoft YaHei",system-ui,sans-serif}
header{background:linear-gradient(135deg,#143e6e,#2f6fb5);color:#fff;padding:16px 22px}
header h1{margin:0;font-size:20px;letter-spacing:.5px}
header p{margin:4px 0 0;opacity:.8;font-size:12px}
.statusbar{display:flex;gap:10px;flex-wrap:wrap;margin-top:12px}
.status{background:rgba(255,255,255,.14);border:1px solid rgba(255,255,255,.25);
padding:4px 12px;border-radius:14px;font-size:12px}
.status b{font-weight:600;margin-left:6px}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;background:#9fb3c8}
.dot.ok{background:#4ade80}.dot.off{background:#94a3b8}
main{display:grid;grid-template-columns:330px minmax(0,1fr) minmax(0,1fr);gap:16px;padding:16px;max-width:1800px;margin:0 auto}
@media(max-width:1200px){main{grid-template-columns:1fr}}
.panel{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;box-shadow:0 2px 8px rgba(26,79,139,.05)}
.panel h2{margin:0 0 12px;font-size:15px;color:var(--blue);border-left:4px solid var(--blue2);padding-left:8px}
label{display:block;font-size:12px;color:var(--muted);margin:10px 0 4px}
select,input[type=text]{width:100%;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:#fbfdff;color:var(--ink)}
button{width:100%;margin-top:14px;padding:11px;border:0;border-radius:9px;background:var(--blue);color:#fff;font-size:14px;cursor:pointer}
button:disabled{background:#9fb3c8;cursor:not-allowed}
button.secondary{background:#fff;color:var(--blue);border:1px solid var(--blue2)}
.row{display:flex;gap:8px;align-items:center}
.row label{margin:0;font-size:13px;color:var(--ink)}
.checks{margin-top:10px;display:flex;flex-direction:column;gap:6px}
.checks label{display:flex;align-items:center;gap:8px;color:var(--ink);margin:0;font-size:13px}
.checks input{width:auto}
.meta{font-size:12px;color:var(--muted);margin-top:10px;white-space:pre-wrap}
.runs{max-height:260px;overflow:auto;margin-top:8px}
.run-item{padding:9px 10px;border:1px solid var(--line);border-radius:8px;margin-bottom:8px;cursor:pointer;background:#fbfdff}
.run-item:hover{border-color:var(--blue2);background:#f0f6ff}
.run-item.active{border-color:var(--blue);box-shadow:inset 3px 0 0 var(--blue2)}
.run-title{font-weight:600;font-size:13px;color:var(--blue)}
.run-sub{font-size:11px;color:var(--muted);margin-top:2px}
.stages{display:grid;gap:6px}
.stage{display:flex;justify-content:space-between;align-items:center;padding:6px 10px;border-radius:7px;background:#f7faff;border:1px solid var(--line);font-size:12px}
.stage .badge{padding:1px 8px;border-radius:9px;font-size:11px}
.badge.ok{background:#e6f5ec;color:var(--ok)}
.badge.warn{background:#fdf3e3;color:var(--warn)}
.badge.fail{background:#fdeaea;color:var(--fail)}
.badge.muted{background:#eef2f7;color:var(--muted)}
.cards{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:6px}
.card{border:1px solid var(--line);border-radius:10px;padding:10px 12px;background:#fbfdff}
.card .name{font-size:12px;color:var(--muted)}
.card .val{font-size:15px;font-weight:700;margin-top:2px}
.card.pass{border-left:4px solid var(--ok)}
.card.warn{border-left:4px solid var(--warn)}
.card.fail{border-left:4px solid var(--fail)}
.facts{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:12px;font-size:12px}
.fact{background:#f7faff;border:1px solid var(--line);border-radius:8px;padding:8px}
.fact b{display:block;color:var(--blue);font-size:11px;margin-bottom:2px;word-break:break-all}
.tabs{display:flex;gap:8px;margin-bottom:10px;flex-wrap:wrap}
.tab{padding:6px 12px;border:1px solid var(--line);border-radius:8px;background:#fbfdff;color:var(--muted);cursor:pointer;font-size:12px}
.tab.active{background:var(--blue);color:#fff;border-color:var(--blue)}
pre{margin:0;padding:12px;background:#0f1b28;color:#d6e4f0;border-radius:10px;overflow:auto;max-height:620px;font:12px/1.6 Consolas,monospace;white-space:pre-wrap;word-break:break-word}
.hint{font-size:12px;color:var(--muted)}
.empty{padding:20px;text-align:center;color:var(--muted);font-size:13px}
.toast{position:fixed;right:18px;bottom:18px;background:var(--blue);color:#fff;padding:10px 14px;border-radius:9px;opacity:0;transition:.2s;font-size:13px}
.toast.show{opacity:1}
</style>
</head>
<body>
<header>
  <h1>JiuwenSwarm Paper Agent 控制台</h1>
  <p>零外部依赖 · 本地 127.0.0.1 · 生成、质检与产物预览</p>
  <div class="statusbar" id="doctor"><span class="status">正在自检…</span></div>
</header>
<main>
  <section class="panel">
    <h2>任务启动</h2>
    <label for="study">研究任务</label>
    <select id="study">
      <option value="pilot_pruning">pilot_pruning（剪枝决策审计）</option>
      <option value="digits">digits（数字可靠性）</option>
    </select>
    <label>运行模式</label>
    <div class="row">
      <label><input type="radio" name="mode" value="offline" checked> 离线确定性</label>
      <label><input type="radio" name="mode" value="online"> 在线大模型</label>
    </div>
    <div class="checks">
      <label><input type="checkbox" id="compilePdf"> 编译 PDF（--compile-pdf）</label>
    </div>
    <button id="btnGenerate">生成科研论文</button>
    <div class="meta" id="jobState">空闲。点击按钮后后台生成，不阻塞页面。</div>
    <h2 style="margin-top:18px">历史运行</h2>
    <button class="secondary" id="btnRefresh" style="margin-top:0">刷新列表</button>
    <div class="runs" id="runs"><div class="empty">暂无运行</div></div>
  </section>

  <section class="panel">
    <h2>11 阶段状态机</h2>
    <div class="stages" id="stages"><div class="empty">选择一次运行查看轨迹</div></div>
    <h2 style="margin-top:18px">四层质检</h2>
    <div class="cards" id="layers"><div class="empty" style="grid-column:1/-1">暂无质检数据</div></div>
    <div class="facts" id="facts"></div>
    <div class="meta" id="modeNote"></div>
  </section>

  <section class="panel">
    <h2>产物预览</h2>
    <div class="tabs">
      <div class="tab active" data-file="GENERATION_REPORT.md">全过程报告</div>
      <div class="tab" data-file="paper.md">论文 Markdown</div>
      <div class="tab" data-file="paper.tex">LaTeX 源码</div>
    </div>
    <pre id="preview">选择一次运行后显示内容。</pre>
  </section>
</main>
<div class="toast" id="toast"></div>
<script>
const $=s=>document.querySelector(s);
const state={run:null,file:'GENERATION_REPORT.md',job:null,timer:null};
function esc(v){return v==null?'—':String(v)}
function statusClass(v){return v==='ok'||v==='PASS'?'ok':(v==='PASS_WITH_WARNINGS'?'warn':(v==='FAIL'||v==='failed'?'fail':'muted'))}
function toast(msg){const t=$('#toast');t.textContent=msg;t.classList.add('show');setTimeout(()=>t.classList.remove('show'),2200)}
async function api(path,opts){const r=await fetch(path,opts);const j=await r.json();if(!r.ok)throw new Error(j.error||('HTTP '+r.status));return j}

async function loadDoctor(){
  try{
    const d=await api('/api/doctor');
    const apiOk=d.api&&d.api.configured;
    const sdkOk=d.openjiuwen&&d.openjiuwen.installed;
    const texOk=d.pdflatex&&d.pdflatex.available;
    $('#doctor').innerHTML=
      `<span class="status"><span class="dot ok"></span>Python<b>${esc(d.python&&d.python.version)}</b></span>`+
      `<span class="status"><span class="dot ${apiOk?'ok':'off'}"></span>API Key<b>${apiOk?'已配置':'未配置'}</b></span>`+
      `<span class="status"><span class="dot ${sdkOk?'ok':'off'}"></span>openjiuwen<b>${sdkOk?'已安装':'未安装'}</b></span>`+
      `<span class="status"><span class="dot ${texOk?'ok':'off'}"></span>pdflatex<b>${texOk?'可用':'不可用'}</b></span>`;
  }catch(e){$('#doctor').innerHTML='<span class="status">自检失败：'+esc(e.message)+'</span>'}
}

async function loadRuns(){
  try{
    const data=await api('/api/runs');
    const box=$('#runs');
    if(!data.runs.length){box.innerHTML='<div class="empty">暂无运行</div>';return}
    box.innerHTML='';
    data.runs.forEach(run=>{
      const el=document.createElement('div');
      el.className='run-item'+(state.run===run.name?' active':'');
      el.innerHTML=`<div class="run-title"></div><div class="run-sub"></div>`;
      el.querySelector('.run-title').textContent=run.name;
      el.querySelector('.run-sub').textContent=
        `${run.study||'—'} · ${run.verification||'—'} · ${run.stages_completed}/${run.stages_total||11} 阶段`+
        (run.fallback_reasons?` · ${run.fallback_reasons} 条降级`:'');
      el.onclick=()=>loadRun(run.name);
      box.appendChild(el);
    });
  }catch(e){$('#runs').innerHTML='<div class="empty">'+esc(e.message)+'</div>'}
}

function stageBadge(status){
  const cls=status==='completed'?'ok':(status==='failed'?'fail':'muted');
  return `<span class="badge ${cls}">${esc(status)}</span>`;
}
function renderTrace(trace){
  const stages=(trace&&trace.stages)||[];
  const box=$('#stages');
  if(!stages.length){box.innerHTML='<div class="empty">该运行没有阶段轨迹</div>';return}
  box.innerHTML='';
  stages.forEach(s=>{
    const el=document.createElement('div');el.className='stage';
    el.innerHTML=`<span>${esc(s.name)}</span><span>${stageBadge(s.status)}·${esc(s.duration_sec)}s</span>`;
    box.appendChild(el);
  });
  $('#modeNote').textContent=
    `writer_mode=${esc(trace.writer_mode)} · orchestrator_mode=${esc(trace.orchestrator_mode)} · `+
    `pdf_compile_mode=${esc(trace.pdf_compile_mode)} · 模型调用 ${esc(trace.model_calls)} 次`+
    (trace.fallback_reasons&&trace.fallback_reasons.length?
      `\n降级原因：${trace.fallback_reasons.map(x=>x.stage+'/'+x.code).join('；')}`:'\n无降级');
}
function renderLayers(v,detail){
  const box=$('#layers');
  if(!v||!v.layers){box.innerHTML='<div class="empty" style="grid-column:1/-1">暂无质检数据</div>';return}
  const labels={L1_evidence_stats:'L1 证据统计',L2_abstract:'L2 摘要审计',L3_review_compliance:'L3 隔离冷审',L4_publication_audit:'L4 ICLR 源码'};
  box.innerHTML='';
  Object.entries(v.layers).forEach(([key,layer])=>{
    const cls=layer.status==='PASS'?'pass':(layer.status==='PASS_WITH_WARNINGS'?'warn':'fail');
    let note='';
    const d=layer.diagnostics||{};
    if(key==='L1_evidence_stats')note=`orphan=${d.orphan_count==null?'—':d.orphan_count}`;
    if(key==='L2_abstract')note=`words=${d.word_count==null?d.extracted_words:d.word_count}`;
    if(key==='L3_review_compliance')note=`isolation=${d.isolation_recorded?'yes':'no'}`;
    if(key==='L4_publication_audit')note=`pdf=${d.pdf_present?'yes':'no'}`;
    const el=document.createElement('div');el.className='card '+cls;
    el.innerHTML=`<div class="name"></div><div class="val"></div><div class="run-sub"></div>`;
    el.querySelector('.name').textContent=labels[key]||key;
    el.querySelector('.val').textContent=layer.status;
    el.querySelector('.run-sub').textContent=note;
    box.appendChild(el);
  });
  const scope=(detail&&detail.scope)||{};
  const facts=$('#facts');
  const items=[
    ['数据集',scope.empirical_dataset_count],
    ['条件数',scope.regimes],
    ['结果行数',scope.saved_rows],
    ['论断绑定',detail&&detail.claims],
  ];
  facts.innerHTML='';
  items.forEach(([k,val])=>{const el=document.createElement('div');el.className='fact';el.innerHTML=`<b>${k}</b>${esc(val)}`;facts.appendChild(el)});
  const trace=(detail&&detail.trace)||{};
  const hashes=[['analysis sha256',trace.stages&&trace.stages.find(s=>s.name==='analysis')? null:null]];
  const analysis=trace.stages&&trace.stages.find(s=>s.name==='analysis');
  const fact=document.createElement('div');fact.className='fact';fact.style.gridColumn='1/-1';
  fact.innerHTML=`<b>analysis SHA-256</b>${esc(analysis&&analysis.artifact)}`;
  facts.appendChild(fact);
}
function renderPreview(){
  const files=(state.runDetail&&state.runDetail.files)||{};
  const text=files[state.file];
  $('#preview').textContent=text||('该运行没有 '+state.file);
}
async function loadRun(name){
  try{
    const d=await api('/api/run/'+encodeURIComponent(name));
    state.run=name;state.runDetail=d;
    renderTrace(d.trace||{});renderLayers(d.verification,d);renderPreview();
    document.querySelectorAll('.run-item').forEach(el=>{
      el.classList.toggle('active',el.querySelector('.run-title').textContent===name);
    });
  }catch(e){toast('加载失败：'+e.message)}
}

async function startJob(){
  const btn=$('#btnGenerate');btn.disabled=true;
  const mode=document.querySelector('input[name=mode]:checked').value;
  const payload={study:$('#study').value,mode,compile_pdf:$('#compilePdf').checked};
  try{
    const job=await api('/api/generate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    state.job=job.id;btn.disabled=true;
    $('#jobState').textContent='运行中：'+job.output_dir+'（已耗时 0s）';
    const started=Date.now();
    state.timer=setInterval(async()=>{
      const j=await api('/api/job/'+state.job);
      const elapsed=((Date.now()-started)/1000).toFixed(0);
      $('#jobState').textContent=
        `状态：${j.status} · ${j.output_dir}\n耗时 ${elapsed}s`+(j.returncode!=null?` · 退出码 ${j.returncode}`:'');
      if(j.status!=='running'){
        clearInterval(state.timer);state.timer=null;btn.disabled=false;
        toast(j.status==='completed'?'生成完成':'生成失败');
        await loadRuns();
        const runs=await api('/api/runs');
        const latest=runs.runs.find(r=>r.name===j.output_dir.split('/').pop());
        if(latest)await loadRun(latest.name);
        if(j.status==='failed'&&j.log_tail)$('#jobState').textContent+='\n'+j.log_tail.slice(-600);
      }
    },1500);
  }catch(e){btn.disabled=false;toast('启动失败：'+e.message)}
}

document.querySelectorAll('.tab').forEach(tab=>{
  tab.onclick=()=>{document.querySelectorAll('.tab').forEach(t=>t.classList.remove('active'));
    tab.classList.add('active');state.file=tab.dataset.file;renderPreview()};
});
$('#btnGenerate').onclick=startJob;
$('#btnRefresh').onclick=loadRuns;
loadDoctor();loadRuns();
</script>
</body>
</html>
"""