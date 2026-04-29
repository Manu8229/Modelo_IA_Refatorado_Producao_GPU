"""
test_plc_real_connection.py
===========================
Teste com CLP FÍSICO conectado (IP: 10.9.86.129)

Verifica:
  1. Conexão snap7 real ao CLP
  2. Heartbeat (BIT 4) continua toggling DURANTE o handshake
  3. Handshake completo: send_inspection_result(APROVADO) e send_inspection_result(REJEITADO)
  4. BIT 5 e BIT 6 são limpos após cada resultado
  5. Timing do handshake (deve ser < 3s com CLP respondendo)
  6. Stress: 5 ciclos consecutivos sem travar

Uso:
    python test_plc_real_connection.py
"""

import threading
import time
import sys

PASS = 0
FAIL = 0

# ─── helpers ────────────────────────────────────────────────────────────────

def ok(msg):
    global PASS
    PASS += 1
    print(f"  [PASS] {msg}")

def fail(msg):
    global FAIL
    FAIL += 1
    print(f"  [FAIL] {msg}")

def sep(title):
    print(f"\n{'='*65}")
    print(f"  {title}")
    print(f"{'='*65}")

# ─── verificar dependências ──────────────────────────────────────────────────

sep("PRÉ-VERIFICAÇÃO")

try:
    import snap7
    print(f"  snap7 disponível: {snap7.__version__}")
except ImportError:
    print("  ERRO: snap7 não instalado. Execute: pip install python-snap7")
    sys.exit(1)

try:
    from plc_communicator import PLCCommunicator, PLCConfig, PLCStatus
    print("  plc_communicator importado OK")
except ImportError as e:
    print(f"  ERRO: {e}")
    sys.exit(1)

# ─── configuração real ───────────────────────────────────────────────────────

PLC_IP  = "10.9.86.129"
DB_NUM  = 7000
DB_SIZE = 2

config = PLCConfig(
    ip_address             = PLC_IP,
    rack                   = 0,
    slot                   = 1,
    db_number              = DB_NUM,
    db_size                = DB_SIZE,
    bit_sistema_habilitado = 4,
    bit_peca_aprovada      = 5,
    bit_peca_rejeitada     = 6,
    bit_plc_pronto         = 7,
    acknowledge_timeout    = 3000,
    heartbeat_config = {
        "enabled":        True,
        "bit_number":     4,
        "interval_ms":    1000,
        "timeout_cycles": 3,
    },
)

# ─── TESTE 1: conexão ao CLP ─────────────────────────────────────────────────

sep("TESTE 1 – Conexão snap7 real")

plc = PLCCommunicator(config)
t0 = time.time()
connected = plc.connect()
elapsed_conn = (time.time() - t0) * 1000

if connected:
    ok(f"Conectado ao CLP {PLC_IP} em {elapsed_conn:.0f}ms")
else:
    fail(f"Falha ao conectar em {PLC_IP}")
    print("\n  Verifique:\n   - CLP ligado?\n   - Rede correta?\n   - IP {PLC_IP} acessível?")
    sys.exit(1)

time.sleep(1.5)  # Heartbeat precisa de ~1s para começar a circular

# ─── TESTE 2: heartbeat não bloqueia durante handshake ──────────────────────

sep("TESTE 2 – Heartbeat ativo durante send_inspection_result")

bit4_changes = []
monitor_running = True

def _monitor_bit4():
    """Monitora mudanças no BIT 4 a cada 200ms."""
    last = None
    while monitor_running:
        try:
            val = plc._read_bit(4)
            if val != last:
                bit4_changes.append((time.time(), val))
                last = val
        except Exception:
            pass
        time.sleep(0.2)

monitor_thread = threading.Thread(target=_monitor_bit4, daemon=True)
monitor_thread.start()

# Esperar heartbeat fazer ao menos 2 toggles antes do handshake
time.sleep(2.5)
changes_before = len(bit4_changes)

print(f"  Toggles BIT4 antes do handshake: {changes_before}")

# Disparar handshake numa thread separada (como a GUI faria)
handshake_result = {}
def _do_handshake():
    t = time.time()
    r = plc.send_inspection_result(True)
    handshake_result['ok']      = r
    handshake_result['elapsed'] = (time.time() - t) * 1000

hs_thread = threading.Thread(target=_do_handshake)
hs_thread.start()
hs_thread.join(timeout=10)  # máx 10s

monitor_running = False
monitor_thread.join(timeout=1)

changes_during = len(bit4_changes) - changes_before

print(f"  Toggles BIT4 durante handshake: {changes_during}")
print(f"  Heartbeat activo = {bool(plc._heartbeat and plc._heartbeat._running)}")

if changes_during >= 1:
    ok(f"BIT4 continuou toggling durante handshake ({changes_during} mudanças)")
else:
    fail("BIT4 NÃO mudou durante handshake — heartbeat pode ter ficado bloqueado")

# ─── TESTE 3: handshake APROVADO completo ───────────────────────────────────

sep("TESTE 3 – Handshake APROVADO (BIT 5)")

if handshake_result.get('ok') is True:
    ok(f"Handshake APROVADO completou com sucesso em {handshake_result['elapsed']:.0f}ms")
elif handshake_result.get('ok') is False:
    fail("Handshake APROVADO retornou FALSE (timeout/erro)")
else:
    fail("Handshake não completou dentro de 10s (thread travou?)")

time.sleep(1)

# ─── TESTE 4: BIT 5 e BIT 6 limpos após handshake ───────────────────────────

sep("TESTE 4 – BIT 5/6 limpos após handshake")

try:
    bit5 = plc._read_bit(5)
    bit6 = plc._read_bit(6)
    print(f"  BIT 5 (aprovada)  = {bit5}")
    print(f"  BIT 6 (rejeitada) = {bit6}")
    if not bit5 and not bit6:
        ok("BIT 5 e BIT 6 limpos (False) após handshake")
    else:
        fail(f"BIT 5={bit5} BIT 6={bit6} — algum bit ficou alto!")
except Exception as e:
    fail(f"Erro ao ler bits: {e}")

# ─── TESTE 5: handshake REJEITADO ───────────────────────────────────────────

sep("TESTE 5 – Handshake REJEITADO (BIT 6)")

time.sleep(0.5)
t0 = time.time()
result_rej = plc.send_inspection_result(False)
elapsed_rej = (time.time() - t0) * 1000

if result_rej:
    ok(f"Handshake REJEITADO completou com sucesso em {elapsed_rej:.0f}ms")
else:
    fail("Handshake REJEITADO falhou (timeout/erro)")

time.sleep(0.5)
try:
    bit5 = plc._read_bit(5)
    bit6 = plc._read_bit(6)
    print(f"  BIT 5 (aprovada)  = {bit5}")
    print(f"  BIT 6 (rejeitada) = {bit6}")
    if not bit5 and not bit6:
        ok("BIT 5 e BIT 6 limpos após REJEITADO")
    else:
        fail(f"BIT 5={bit5} BIT 6={bit6} — algum bit ficou alto!")
except Exception as e:
    fail(f"Erro ao ler bits: {e}")

# ─── TESTE 6: stress 5 ciclos consecutivos ──────────────────────────────────

sep("TESTE 6 – Stress: 5 ciclos consecutivos")

print("  Executando 5 ciclos (alternando APROVADO/REJEITADO)...")
stress_ok  = 0
stress_fail = 0
tempos = []

for i in range(5):
    approved = (i % 2 == 0)
    label = "APROVADO" if approved else "REJEITADO"
    t0 = time.time()
    r = plc.send_inspection_result(approved)
    elapsed = (time.time() - t0) * 1000
    tempos.append(elapsed)
    if r:
        stress_ok += 1
        print(f"    Ciclo {i+1}: {label} OK  ({elapsed:.0f}ms)")
    else:
        stress_fail += 1
        print(f"    Ciclo {i+1}: {label} FAIL ({elapsed:.0f}ms)")
    time.sleep(0.3)

if stress_fail == 0:
    ok(f"Todos os 5 ciclos completados. Médio: {sum(tempos)/len(tempos):.0f}ms")
else:
    fail(f"{stress_fail}/5 ciclos falharam")

# ─── TESTE 7: leitura do estado final ───────────────────────────────────────

sep("TESTE 7 – Estado final dos bits")

bits = {
    "BIT 4 (habilitado/heartbeat)": plc._read_bit(4),
    "BIT 5 (aprovada)":             plc._read_bit(5),
    "BIT 6 (rejeitada)":            plc._read_bit(6),
    "BIT 7 (plc_pronto/ACK)":       plc._read_bit(7),
}
for nome, val in bits.items():
    print(f"  {nome} = {val}")

bit5_final = bits["BIT 5 (aprovada)"]
bit6_final = bits["BIT 6 (rejeitada)"]
if not bit5_final and not bit6_final:
    ok("Estado final correto: BIT 5 e BIT 6 limpos")
else:
    fail(f"Estado final incorreto: BIT5={bit5_final} BIT6={bit6_final}")

# ─── DESCONECTAR ────────────────────────────────────────────────────────────

plc.disconnect()
print("\n  CLP desconectado.")

# ─── RESULTADO FINAL ────────────────────────────────────────────────────────

sep(f"RESULTADO: {PASS} PASS  |  {FAIL} FAIL")

if FAIL == 0:
    print("  ✅ TODOS OS TESTES PASSARAM — correção deadlock verificada com CLP REAL\n")
    sys.exit(0)
else:
    print(f"  ❌ {FAIL} TESTE(S) FALHARAM — verifique a comunicação\n")
    sys.exit(1)
