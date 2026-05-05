"""
Dashboard — Flask web app for real-time traffic monitoring.
Usage: python3 -m dashboard.app
"""
import time, sys, os, json, logging, signal as sig
from flask import Flask, render_template_string, jsonify
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils import load_config, setup_logging
from ipc.message_bus import MessageBus

logger = logging.getLogger("dashboard")
app = Flask(__name__)
bus = None
config = None

DASHBOARD_HTML = r"""
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Smart Traffic Signal Optimizer</title>
<meta name="description" content="Real-time traffic signal optimization dashboard">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&display=swap" rel="stylesheet">
<style>
*{margin:0;padding:0;box-sizing:border-box}
:root{--bg:#0a0e1a;--surface:#111827;--surface2:#1e293b;--border:#2d3748;--accent:#6366f1;--accent2:#818cf8;--green:#10b981;--yellow:#f59e0b;--red:#ef4444;--text:#e2e8f0;--text2:#94a3b8;--text3:#64748b}
body{font-family:'Inter',sans-serif;background:var(--bg);color:var(--text);min-height:100vh;overflow-x:hidden}
.header{background:linear-gradient(135deg,#0f172a 0%,#1e1b4b 50%,#0f172a 100%);border-bottom:1px solid var(--border);padding:1.2rem 2rem;display:flex;align-items:center;justify-content:space-between;position:sticky;top:0;z-index:100;backdrop-filter:blur(20px)}
.header h1{font-size:1.5rem;font-weight:700;background:linear-gradient(135deg,var(--accent2),var(--green));-webkit-background-clip:text;-webkit-text-fill-color:transparent}
.header .status{display:flex;align-items:center;gap:.5rem;font-size:.85rem;color:var(--text2)}
.header .dot{width:8px;height:8px;border-radius:50%;background:var(--green);animation:pulse 2s infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.4}}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:1.2rem;padding:1.5rem 2rem}
.card{background:var(--surface);border:1px solid var(--border);border-radius:16px;padding:1.5rem;transition:transform .2s,box-shadow .2s}
.card:hover{transform:translateY(-2px);box-shadow:0 8px 32px rgba(99,102,241,.15)}
.card h2{font-size:.85rem;font-weight:600;text-transform:uppercase;letter-spacing:.08em;color:var(--text3);margin-bottom:1rem}
.metric{font-size:2.5rem;font-weight:800;line-height:1}
.metric.green{color:var(--green)}.metric.yellow{color:var(--yellow)}.metric.red{color:var(--red)}.metric.accent{color:var(--accent2)}
.sub{font-size:.8rem;color:var(--text2);margin-top:.3rem}
.intersection{display:grid;grid-template-columns:1fr 1fr 1fr;grid-template-rows:1fr 1fr 1fr;gap:4px;width:280px;height:280px;margin:0 auto}
.intersection .road{background:var(--surface2);border-radius:4px;display:flex;align-items:center;justify-content:center;font-weight:600;font-size:.75rem;position:relative}
.intersection .center{background:#1a1a2e;border-radius:8px}
.intersection .corner{background:transparent}
.signal-indicator{width:50px;display:flex;flex-direction:column;gap:3px;align-items:center;padding:6px;background:#0a0a0a;border-radius:8px;border:1px solid var(--border)}
.signal-indicator .light{width:14px;height:14px;border-radius:50%;background:#1a1a2e;border:1px solid #333;transition:all .3s}
.signal-indicator .light.active-red{background:var(--red);box-shadow:0 0 12px var(--red)}
.signal-indicator .light.active-yellow{background:var(--yellow);box-shadow:0 0 12px var(--yellow)}
.signal-indicator .light.active-green{background:var(--green);box-shadow:0 0 12px var(--green)}
.lane-bars{display:flex;flex-direction:column;gap:.7rem}
.lane-bar{display:flex;align-items:center;gap:.8rem}
.lane-bar .label{width:55px;font-size:.75rem;font-weight:600;text-transform:uppercase;color:var(--text2)}
.lane-bar .bar-bg{flex:1;height:24px;background:var(--surface2);border-radius:12px;overflow:hidden;position:relative}
.lane-bar .bar-fill{height:100%;border-radius:12px;transition:width .6s ease,background .3s;min-width:2%}
.lane-bar .count{width:35px;text-align:right;font-weight:700;font-size:.9rem}
.bar-low{background:linear-gradient(90deg,#059669,#10b981)}.bar-medium{background:linear-gradient(90deg,#d97706,#f59e0b)}.bar-high{background:linear-gradient(90deg,#dc2626,#ef4444)}.bar-critical{background:linear-gradient(90deg,#9333ea,#ef4444)}
.phase-timeline{display:flex;gap:3px;margin-top:.5rem}
.phase-block{flex:1;height:32px;border-radius:6px;display:flex;align-items:center;justify-content:center;font-size:.65rem;font-weight:600;color:#fff;opacity:.4;transition:all .3s}
.phase-block.active{opacity:1;transform:scaleY(1.1)}
.phase-ns{background:var(--green)}.phase-yellow{background:var(--yellow)}.phase-allred{background:var(--red)}.phase-ew{background:#3b82f6}
.countdown{font-size:3.5rem;font-weight:800;text-align:center;font-variant-numeric:tabular-nums}
.stats-grid{display:grid;grid-template-columns:1fr 1fr;gap:.8rem}
.stat-item{background:var(--surface2);padding:.8rem;border-radius:10px;text-align:center}
.stat-item .val{font-size:1.3rem;font-weight:700}.stat-item .lbl{font-size:.7rem;color:var(--text3);margin-top:.2rem}
.log-area{max-height:200px;overflow-y:auto;font-family:'Courier New',monospace;font-size:.72rem;color:var(--text2);background:var(--surface2);border-radius:10px;padding:.8rem}
.log-area p{padding:2px 0;border-bottom:1px solid rgba(255,255,255,.03)}
.log-area p:last-child{border:none}
.full-width{grid-column:1/-1}
footer{text-align:center;padding:1.5rem;color:var(--text3);font-size:.75rem;border-top:1px solid var(--border);margin-top:1rem}
</style>
</head>
<body>
<div class="header">
  <h1>🚦 Smart Traffic Signal Optimizer</h1>
  <div class="status"><div class="dot"></div><span id="sysStatus">Connecting...</span></div>
</div>
<div class="grid">
  <!-- Signal Phase -->
  <div class="card">
    <h2>Current Phase</h2>
    <div id="phaseLabel" style="font-size:1.1rem;font-weight:700;color:var(--accent2);margin-bottom:.8rem">Initializing...</div>
    <div class="phase-timeline">
      <div class="phase-block phase-ns" id="pb0">NS</div>
      <div class="phase-block phase-yellow" id="pb1">Y</div>
      <div class="phase-block phase-allred" id="pb2">AR</div>
      <div class="phase-block phase-ew" id="pb3">EW</div>
      <div class="phase-block phase-yellow" id="pb4">Y</div>
      <div class="phase-block phase-allred" id="pb5">AR</div>
    </div>
    <div style="margin-top:1.2rem;text-align:center">
      <div class="sub">TIME REMAINING</div>
      <div class="countdown accent" id="countdown">--</div>
    </div>
  </div>

  <!-- Intersection View -->
  <div class="card">
    <h2>Intersection View</h2>
    <div class="intersection">
      <div class="corner"></div>
      <div class="road" id="roadN"><div class="signal-indicator"><div class="light" id="nR"></div><div class="light" id="nY"></div><div class="light" id="nG"></div></div></div>
      <div class="corner"></div>
      <div class="road" id="roadW"><div class="signal-indicator" style="flex-direction:row"><div class="light" id="wR"></div><div class="light" id="wY"></div><div class="light" id="wG"></div></div></div>
      <div class="road center">⬛</div>
      <div class="road" id="roadE"><div class="signal-indicator" style="flex-direction:row"><div class="light" id="eR"></div><div class="light" id="eY"></div><div class="light" id="eG"></div></div></div>
      <div class="corner"></div>
      <div class="road" id="roadS"><div class="signal-indicator"><div class="light" id="sR"></div><div class="light" id="sY"></div><div class="light" id="sG"></div></div></div>
      <div class="corner"></div>
    </div>
  </div>

  <!-- Lane Density -->
  <div class="card">
    <h2>Lane Density</h2>
    <div class="lane-bars">
      <div class="lane-bar"><span class="label">North</span><div class="bar-bg"><div class="bar-fill bar-low" id="barN" style="width:5%"></div></div><span class="count" id="cntN">0</span></div>
      <div class="lane-bar"><span class="label">South</span><div class="bar-bg"><div class="bar-fill bar-low" id="barS" style="width:5%"></div></div><span class="count" id="cntS">0</span></div>
      <div class="lane-bar"><span class="label">East</span><div class="bar-bg"><div class="bar-fill bar-low" id="barE" style="width:5%"></div></div><span class="count" id="cntE">0</span></div>
      <div class="lane-bar"><span class="label">West</span><div class="bar-bg"><div class="bar-fill bar-low" id="barW" style="width:5%"></div></div><span class="count" id="cntW">0</span></div>
    </div>
  </div>

  <!-- Total Vehicles -->
  <div class="card">
    <h2>Total Vehicles Detected</h2>
    <div class="metric green" id="totalVehicles">0</div>
    <div class="sub">across all lanes</div>
  </div>

  <!-- Cycle Stats -->
  <div class="card">
    <h2>Cycle Statistics</h2>
    <div class="stats-grid">
      <div class="stat-item"><div class="val green" id="nsGreen">15.0s</div><div class="lbl">NS Green Time</div></div>
      <div class="stat-item"><div class="val accent" id="ewGreen">15.0s</div><div class="lbl">EW Green Time</div></div>
      <div class="stat-item"><div class="val" id="cycleCount">0</div><div class="lbl">Cycle #</div></div>
      <div class="stat-item"><div class="val" id="cycleTime">0s</div><div class="lbl">Cycle Duration</div></div>
    </div>
  </div>

  <!-- Module Health -->
  <div class="card">
    <h2>Module Health</h2>
    <div class="stats-grid">
      <div class="stat-item" id="healthCapture"><div class="val" style="font-size:1.5rem">📷</div><div class="lbl">Capture</div></div>
      <div class="stat-item" id="healthDetector"><div class="val" style="font-size:1.5rem">🔍</div><div class="lbl">Detector</div></div>
      <div class="stat-item" id="healthController"><div class="val" style="font-size:1.5rem">🚦</div><div class="lbl">Controller</div></div>
      <div class="stat-item" id="healthRedis"><div class="val" style="font-size:1.5rem">💾</div><div class="lbl">Redis IPC</div></div>
    </div>
  </div>

  <!-- System Log -->
  <div class="card full-width">
    <h2>System Log</h2>
    <div class="log-area" id="logArea"><p>Waiting for data...</p></div>
  </div>
</div>
<footer>Smart Traffic Signal Optimization System v1.0 — Designed for Raspberry Pi + Linux</footer>

<script>
const POLL_MS=500;
const PHASE_NAMES={0:'NS_GREEN',1:'NS_YELLOW',2:'ALL_RED_1',3:'EW_GREEN',4:'EW_YELLOW',5:'ALL_RED_2'};
const DIR_MAP={north:'N',south:'S',east:'E',west:'W'};
let logs=[];

function addLog(msg){
  logs.unshift(`[${new Date().toLocaleTimeString()}] ${msg}`);
  if(logs.length>50)logs.pop();
  document.getElementById('logArea').innerHTML=logs.map(l=>`<p>${l}</p>`).join('');
}

function setLight(prefix,state){
  ['R','Y','G'].forEach(c=>{document.getElementById(prefix+c).className='light'});
  if(state==='red')document.getElementById(prefix+'R').className='light active-red';
  else if(state==='yellow')document.getElementById(prefix+'Y').className='light active-yellow';
  else if(state==='green')document.getElementById(prefix+'G').className='light active-green';
}

function barClass(density){
  if(density==='critical')return'bar-fill bar-critical';
  if(density==='high')return'bar-fill bar-high';
  if(density==='medium')return'bar-fill bar-medium';
  return'bar-fill bar-low';
}

async function poll(){
  try{
    const r=await fetch('/api/state');
    const d=await r.json();
    document.getElementById('sysStatus').textContent='System Online • '+new Date().toLocaleTimeString();

    // Signal state
    if(d.signal){
      const s=d.signal;
      document.getElementById('phaseLabel').textContent=(s.phase||'').replace(/_/g,' ');
      // Phase timeline
      for(let i=0;i<6;i++){
        const el=document.getElementById('pb'+i);
        el.classList.toggle('active',s.phase_value===i);
      }
      // GPIO lights
      const gs=s.gpio_states||{};
      setLight('n',gs.north||'off');
      setLight('s',gs.south||'off');
      setLight('e',gs.east||'off');
      setLight('w',gs.west||'off');
    }

    // Countdown
    if(d.countdown){
      document.getElementById('countdown').textContent=d.countdown.remaining.toFixed(1)+'s';
    }

    // Density
    if(d.density&&d.density.lanes){
      const lanes=d.density.lanes;
      let total=d.density.total_vehicles||0;
      document.getElementById('totalVehicles').textContent=total;
      ['north','south','east','west'].forEach(dir=>{
        const short=DIR_MAP[dir];
        const info=lanes[dir]||{count:0,density:'low'};
        const pct=Math.min(100,Math.max(2,(info.count/20)*100));
        document.getElementById('bar'+short).style.width=pct+'%';
        document.getElementById('bar'+short).className=barClass(info.density);
        document.getElementById('cnt'+short).textContent=info.count||0;
      });
    }

    // Cycle stats
    if(d.cycle_stats&&d.cycle_stats.current){
      const c=d.cycle_stats.current;
      document.getElementById('nsGreen').textContent=c.ns_green+'s';
      document.getElementById('ewGreen').textContent=c.ew_green+'s';
      document.getElementById('cycleCount').textContent=c.cycle_id;
      document.getElementById('cycleTime').textContent=c.cycle_time+'s';
    }

    // Health
    ['capture','detector','controller'].forEach(m=>{
      const el=document.getElementById('health'+m.charAt(0).toUpperCase()+m.slice(1));
      const h=d.health&&d.health[m];
      if(h&&(Date.now()/1000-h.timestamp)<15){
        el.style.borderLeft='3px solid var(--green)';
      }else{
        el.style.borderLeft='3px solid var(--red)';
      }
    });

  }catch(e){
    document.getElementById('sysStatus').textContent='Connection lost...';
  }
}
setInterval(poll,POLL_MS);
poll();
addLog('Dashboard initialized');
</script>
</body>
</html>
"""

@app.route("/")
def index():
    return render_template_string(DASHBOARD_HTML)

@app.route("/api/state")
def api_state():
    """Return aggregated system state."""
    try:
        state = {
            "signal": bus.get_state("state:signal"),
            "countdown": bus.get_state("state:countdown"),
            "density": bus.get_state("state:density"),
            "detection": bus.get_state("state:detection"),
            "cycle_stats": bus.get_state("state:cycle_stats"),
            "health": {
                "capture": bus.get_module_health("capture"),
                "detector": bus.get_module_health("detector"),
                "controller": bus.get_module_health("controller"),
            },
            "timestamp": time.time()
        }
        return jsonify(state)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/health")
def api_health():
    return jsonify({"status": "ok", "timestamp": time.time()})

def main():
    global bus, config
    config = load_config()
    setup_logging("dashboard", config)
    logger.info("=" * 60)
    logger.info("  DASHBOARD — Starting Web Interface")
    logger.info("=" * 60)
    bus = MessageBus(config["ipc"])
    dash_cfg = config.get("dashboard", {})
    host = dash_cfg.get("host", "0.0.0.0")
    port = dash_cfg.get("port", 5050)
    logger.info(f"Dashboard at http://{host}:{port}")
    app.run(host=host, port=port, debug=dash_cfg.get("debug", False))

if __name__ == "__main__":
    main()
