"""
Teste focado: BIT6 (peca_rejeitada) é recebido pelo CLP toda vez?

Escreve BIT6=TRUE via snap7 direto, lê de volta em loop rápido,
confirma que o CLP recebe e responde com BIT7=TRUE.
Repete 10 vezes para garantir consistência.
"""

import snap7
from snap7.util import get_bool, set_bool
import time

PLC_IP   = "10.9.86.129"
RACK     = 0
SLOT     = 1
DB       = 7000
DB_SIZE  = 2

# Bits (índice dentro do byte 0)
BIT4_HB   = 4   # heartbeat / sistema habilitado
BIT5_APROV = 5  # peca aprovada
BIT6_REJ   = 6  # peca rejeitada
BIT7_ACK   = 7  # CLP acknowledge

REPETICOES = 10
POLL_MS    = 0.020   # poll a cada 20ms
MAX_WAIT_S = 10.0    # máximo espera por BIT7


def ler(c):
    d = bytearray(c.db_read(DB, 0, DB_SIZE))
    return d


def limpar(c):
    d = ler(c)
    set_bool(d, 0, BIT5_APROV, False)
    set_bool(d, 0, BIT6_REJ,   False)
    c.db_write(DB, 0, d)
    time.sleep(0.1)


def bit_str(d):
    b4 = int(get_bool(d, 0, BIT4_HB))
    b5 = int(get_bool(d, 0, BIT5_APROV))
    b6 = int(get_bool(d, 0, BIT6_REJ))
    b7 = int(get_bool(d, 0, BIT7_ACK))
    return f"B4={b4} B5={b5} B6={b6} B7={b7} [0x{d[0]:02X}]"


print("=" * 60)
print(f"  TESTE BIT6 (REJEIÇÃO) — {REPETICOES} repetições")
print("=" * 60)

c = snap7.client.Client()
c.connect(PLC_IP, RACK, SLOT)
print(f"  Conectado: {PLC_IP}")

# Estado inicial
d = ler(c)
print(f"  Estado inicial: {bit_str(d)}\n")

resultados = []

for i in range(1, REPETICOES + 1):
    print(f"--- Iteração {i:02d}/{REPETICOES} ---")

    # PASSO A: limpar BIT5/BIT6 (garantir estado limpo)
    limpar(c)
    d = ler(c)
    print(f"  [LIMPO]   {bit_str(d)}")

    # PASSO B: escrever BIT6=TRUE (rejeição)
    t0 = time.time()
    d = ler(c)
    set_bool(d, 0, BIT6_REJ, True)
    # NÃO toca BIT4 — preserva heartbeat/CLP
    c.db_write(DB, 0, d)
    t_escrita = (time.time() - t0) * 1000

    # Confirmar escrita imediata
    d_conf = bytearray(c.db_read(DB, 0, DB_SIZE))
    bit6_ok = get_bool(d_conf, 0, BIT6_REJ)
    print(f"  [ESCRITA] {bit_str(d_conf)}  ({t_escrita:.1f}ms)  BIT6={'✅' if bit6_ok else '❌ FALHOU'}")

    if not bit6_ok:
        print(f"  ❌ BIT6 não foi escrito! Abortando iteração.")
        resultados.append(("ESCRITA_FALHOU", None))
        continue

    # PASSO C: aguardar BIT7=TRUE do CLP
    print(f"  [AGUARDA] BIT7=TRUE do CLP...")
    t_start = time.time()
    ack_recebido = False
    t_ack = None

    while (time.time() - t_start) < MAX_WAIT_S:
        d = bytearray(c.db_read(DB, 0, DB_SIZE))
        elapsed = (time.time() - t_start) * 1000
        b6 = get_bool(d, 0, BIT6_REJ)
        b7 = get_bool(d, 0, BIT7_ACK)

        if b7:
            t_ack = elapsed
            ack_recebido = True
            print(f"  [ACK OK]  {bit_str(d)}  ({elapsed:.0f}ms)")
            break

        if not b6:
            print(f"  ⚠️  BIT6 sumiu antes do ACK! {bit_str(d)} ({elapsed:.0f}ms)")

        time.sleep(POLL_MS)

    if not ack_recebido:
        print(f"  ❌ TIMEOUT — CLP não respondeu com BIT7=TRUE em {MAX_WAIT_S}s")
        print(f"     Estado: {bit_str(bytearray(c.db_read(DB, 0, DB_SIZE)))}")
        resultados.append(("TIMEOUT", None))
        limpar(c)
        time.sleep(0.5)
        continue

    # PASSO D: limpar BIT6 (após ACK)
    limpar(c)
    d_apos = bytearray(c.db_read(DB, 0, DB_SIZE))
    print(f"  [LIMPO]   {bit_str(d_apos)}")

    # PASSO E: aguardar BIT7=FALSE (CLP confirma limpeza)
    t_start2 = time.time()
    baixou = False
    while (time.time() - t_start2) < MAX_WAIT_S:
        d = bytearray(c.db_read(DB, 0, DB_SIZE))
        if not get_bool(d, 0, BIT7_ACK):
            t_total = (time.time() - t_start2) * 1000 + t_ack
            print(f"  [FIM]     {bit_str(d)}  total={t_total:.0f}ms")
            baixou = True
            break
        time.sleep(POLL_MS)

    if not baixou:
        print(f"  ⚠️  BIT7 não baixou em {MAX_WAIT_S}s")

    resultados.append(("OK", t_ack))
    time.sleep(0.3)

c.disconnect()

# Resumo
print()
print("=" * 60)
print("  RESUMO")
print("=" * 60)
ok     = [r for r in resultados if r[0] == "OK"]
falhas = [r for r in resultados if r[0] != "OK"]

print(f"  APROVADOS:  {len(ok)}/{REPETICOES}")
print(f"  REPROVADOS: {len(falhas)}/{REPETICOES}")

if ok:
    tempos = [r[1] for r in ok]
    print(f"  Tempo ACK:  min={min(tempos):.0f}ms  max={max(tempos):.0f}ms  avg={sum(tempos)/len(tempos):.0f}ms")

for i, r in enumerate(resultados, 1):
    status = "✅" if r[0] == "OK" else "❌"
    detalhe = f"{r[1]:.0f}ms" if r[1] else r[0]
    print(f"    [{i:02d}] {status} {detalhe}")

print()
if len(ok) == REPETICOES:
    print("  ✅ BIT6 REJEIÇÃO — FUNCIONANDO 100%")
else:
    print(f"  ❌ BIT6 REJEIÇÃO — FALHOU {len(falhas)}/{REPETICOES} vezes")
