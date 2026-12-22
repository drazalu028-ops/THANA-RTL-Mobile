import os
import subprocess
import threading
import time
import numpy as np
from flask import Flask, render_template_string, jsonify, request

app = Flask(__name__)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WORK_DIR = os.path.join(BASE_DIR, "sim_workspace")
os.makedirs(WORK_DIR, exist_ok=True)

NATIVE_LIB_DIR = os.environ.get("ANDROID_NATIVE_LIB_DIR", "")
IVERILOG_BIN = os.path.join(NATIVE_LIB_DIR, "libiverilog.so") if NATIVE_LIB_DIR and os.path.exists(os.path.join(NATIVE_LIB_DIR, "libiverilog.so")) else "iverilog"
VVP_BIN = os.path.join(NATIVE_LIB_DIR, "libvvp.so") if NATIVE_LIB_DIR and os.path.exists(os.path.join(NATIVE_LIB_DIR, "libvvp.so")) else "vvp"

def parse_vcd_toggles(vcd_path):
    if not os.path.exists(vcd_path):
        return 0
    toggles = {}
    current_val = {}
    with open(vcd_path, 'r') as f:
        in_dump = False
        for line in f:
            line = line.strip()
            if not line:
                continue
            if line.startswith("$dumpvars") or line.startswith("#"):
                in_dump = True
                continue
            if in_dump and not line.startswith("$"):
                if line[0] in ('0', '1', 'x', 'z'):
                    val, sym = line[0], line[1:]
                elif line[0] == 'b':
                    parts = line.split()
                    if len(parts) == 2:
                        val, sym = parts[0], parts[1]
                    else:
                        continue
                else:
                    continue
                if sym in current_val and current_val[sym] != val:
                    toggles[sym] = toggles.get(sym, 0) + 1
                current_val[sym] = val
    return sum(toggles.values())

class LightweightRLVerifier:
    def __init__(self):
        self.q_table = np.zeros((4, 4))
        self.alpha = 0.3
        self.gamma = 0.8
        self.epsilon = 0.25
        self.state = 0

    def choose_action(self):
        if np.random.rand() < self.epsilon:
            return np.random.randint(0, 4)
        return int(np.argmax(self.q_table[self.state]))

    def generate_vectors(self, action):
        if action == 0:
            return [(0, 0, 0), (15, 15, 1), (15, 0, 1)]
        elif action == 1:
            return [(11, 7, 0), (7, 11, 0), (15, 1, 0)]
        elif action == 2:
            return [(10, 5, 0), (5, 10, 1), (12, 3, 0)]
        else:
            return [(int(np.random.randint(0, 16)), int(np.random.randint(0, 16)), int(np.random.randint(0, 2))) for _ in range(3)]

    def update(self, action, reward, next_state):
        best_next = np.max(self.q_table[next_state])
        self.q_table[self.state, action] += self.alpha * (reward + self.gamma * best_next - self.q_table[self.state, action])
        self.state = next_state

rl_agent = LightweightRLVerifier()

def run_verification_cycle(episodes=5):
    vcd_file = os.path.join(WORK_DIR, "waves.vcd")
    tb_file = os.path.join(WORK_DIR, "tb_thana.v")
    vvp_out = os.path.join(WORK_DIR, "sim.vvp")
    rtl_file = os.path.join(BASE_DIR, "challenges", "thana_alu.v")

    logs = []
    total_passes = 0
    total_checks = 0
    max_toggles = 0

    for ep in range(episodes):
        action = rl_agent.choose_action()
        vectors = rl_agent.generate_vectors(action)

        tb_code = f"""`timescale 1ns/1ps
module tb_thana;
    reg clk, rst_n, cin;
    reg [3:0] a_in, b_in;
    wire [3:0] sum_out, restored_a;
    wire cout_out;

    thana_reversible_alu dut (
        .clk(clk), .rst_n(rst_n), .cin(cin),
        .a_in(a_in), .b_in(b_in),
        .sum_out(sum_out), .cout_out(cout_out),
        .restored_a(restored_a)
    );

    always #5 clk = ~clk;

    initial begin
        $dumpfile("{vcd_file}");
        $dumpvars(0, tb_thana);
        clk = 0; rst_n = 0; cin = 0; a_in = 0; b_in = 0;
        #15 rst_n = 1;
"""
        for (a, b, c) in vectors:
            expected = a + b + c
            tb_code += f"""
        @(negedge clk);
        a_in = 4'd{a}; b_in = 4'd{b}; cin = 1'b{c};
        @(posedge clk); @(posedge clk); #1;
        if ({{cout_out, sum_out}} === 5'd{expected} && restored_a === 4'd{a})
            $display("PASS: %d + %d + %d = %d | Restored A = %d", a_in, b_in, cin, {{cout_out, sum_out}}, restored_a);
        else
            $display("FAIL: %d + %d + %d -> Got %d (Exp {expected}) | Restored A = %d", a_in, b_in, cin, {{cout_out, sum_out}}, restored_a);
"""
        tb_code += """
        #20 $finish;
    end
endmodule
"""
        with open(tb_file, "w") as f:
            f.write(tb_code)

        try:
            comp = subprocess.run([IVERILOG_BIN, "-o", vvp_out, rtl_file, tb_file], capture_output=True, text=True)
            if comp.returncode != 0:
                return {"status": "ERROR", "message": comp.stderr}

            sim = subprocess.run([VVP_BIN, vvp_out], capture_output=True, text=True)
            out_lines = sim.stdout.strip().splitlines()
        except FileNotFoundError:
            return {"status": "ERROR", "message": "Icarus Verilog (iverilog) not found in runtime environment."}

        ep_passes = sum(1 for l in out_lines if l.startswith("PASS"))
        ep_checks = len(out_lines)
        total_passes += ep_passes
        total_checks += ep_checks

        toggles = parse_vcd_toggles(vcd_file)
        max_toggles = max(max_toggles, toggles)

        reward = (toggles * 0.5) + (ep_passes * 10.0)
        next_state = (ep + 1) % 4
        rl_agent.update(action, reward, next_state)

        logs.append({
            "episode": ep + 1,
            "strategy": ["Corner Cases", "Carry Chain (11+7)", "Alternating Bits", "Random Fuzzing"][action],
            "vcd_toggles": toggles,
            "passed": f"{ep_passes}/{ep_checks}",
            "details": out_lines
        })

    return {
        "status": "SUCCESS",
        "vcd_generated": os.path.exists(vcd_file),
        "vcd_size_bytes": os.path.getsize(vcd_file) if os.path.exists(vcd_file) else 0,
        "accuracy": f"{(total_passes/max(1, total_checks))*100:.1f}%",
        "peak_toggles": max_toggles,
        "episodes": logs
    }

HTML_UI = """<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>THANA-RTL Mobile Verifier</title>
<style>
  body { font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 16px; }
  .card { background: #1e293b; border-radius: 12px; padding: 16px; margin-bottom: 16px; border: 1px solid #334155; }
  h2 { margin-top: 0; color: #38bdf8; font-size: 1.25rem; }
  button { width: 100%; padding: 14px; background: #0284c7; color: white; border: none; border-radius: 8px; font-size: 1rem; font-weight: bold; }
  .stat-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 12px; }
  .stat { background: #0f172a; padding: 10px; border-radius: 8px; text-align: center; }
  .stat span { display: block; font-size: 1.2rem; font-weight: bold; color: #4ade80; }
  pre { background: #020617; padding: 10px; border-radius: 8px; overflow-x: auto; font-size: 0.8rem; direction: ltr; text-align: left; color: #94a3b8; }
</style>
</head>
<body>
  <div class="card">
    <h2>⚡ THANA-RTL Mobile v1.0</h2>
    <p style="font-size:0.9rem; color:#94a3b8;">الوحدة: <code>thana_reversible_alu</code> (4-Bit Cuccaro + XY4 Shield)</p>
    <button onclick="runTest()">تشغيل التحقق وتوليد VCD</button>
    <div class="stat-grid" id="stats" style="display:none;">
      <div class="stat">الدقة المنطقية<span id="acc">-</span></div>
      <div class="stat">نبضات VCD<span id="tog">-</span></div>
      <div class="stat">حجم ملف VCD<span id="vsize">-</span></div>
      <div class="stat">حالة المحرك<span id="st">OK</span></div>
    </div>
  </div>
  <div id="output"></div>
<script>
async function runTest() {
  document.getElementById('output').innerHTML = '<div class="card">جاري المحاكاة وتوليد الموجات...</div>';
  const res = await fetch('/run');
  const data = await res.json();
  if (data.status === 'ERROR') {
    document.getElementById('output').innerHTML = `<div class="card"><pre>${data.message}</pre></div>`;
    return;
  }
  document.getElementById('stats').style.display = 'grid';
  document.getElementById('acc').innerText = data.accuracy;
  document.getElementById('tog').innerText = data.peak_toggles;
  document.getElementById('vsize').innerText = data.vcd_size_bytes + ' B';
  let html = '';
  data.episodes.forEach(ep => {
    html += `<div class="card">
      <strong>جولة RL #${ep.episode}</strong> — استراتيجية: ${ep.strategy}<br>
      <small>الاجتياز: ${ep.passed} | التغطية (Toggles): ${ep.vcd_toggles}</small>
      <pre>${ep.details.join('\\n')}</pre>
    </div>`;
  });
  document.getElementById('output').innerHTML = html;
}
</script>
</body>
</html>"""

@app.route("/")
def index():
    return render_template_string(HTML_UI)

@app.route("/run")
def run_endpoint():
    return jsonify(run_verification_cycle(episodes=5))

def start_server():
    app.run(host="127.0.0.1", port=8080, debug=False, use_reloader=False)

if __name__ == "__main__":
    start_server()
