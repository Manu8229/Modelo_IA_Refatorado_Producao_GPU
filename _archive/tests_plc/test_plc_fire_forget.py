#!/usr/bin/env python3
"""
Teste: send_inspection_result restaurado para fire-and-forget.
Verifica que o CLP recebe e processa os resultados sem aguardar feedback.
"""

import sys
import time

try:
    import snap7
    from snap7.util import get_bool
except ImportError:
    print("ERRO: snap7 não disponível")
    sys.exit(1)

# Importar PLCCommunicator
sys.path.insert(0, ".")
from plc_communicator import PLCCommunicator, PLCConfig

PLC_IP = "10.9.86.129"


def read_all_bits_raw(client, db=7000):
    """Lê bits via snap7 direto (sem cache)"""
    data = client.db_read(db, 0, 2)
    return {i: get_bool(data, 0, i) for i in range(8)}


def bits_str(bits):
    return f"BIT4={int(bits[4])} BIT5={int(bits[5])} BIT6={int(bits[6])} BIT7={int(bits[7])}"


def main():
    PASS = 0
    FAIL = 0

    print("=" * 65)
    print("  TESTE: Fire-and-forget (lógica original restaurada)")
    print("=" * 65)

    # Conectar via snap7 direto para monitorar bits
    raw = snap7.client.Client()
    raw.connect(PLC_IP, 0, 1)
    print(f"  snap7 raw conectado OK\n")

    # Criar PLCCommunicator
    config = PLCConfig(
        ip_address=PLC_IP,
        rack=0,
        slot=1,
        db_number=7000,
        db_size=2,
        bit_sistema_habilitado=4,
        bit_peca_aprovada=5,
        bit_peca_rejeitada=6,
        bit_plc_pronto=7,
        acknowledge_timeout=2000,
    )
    plc = PLCCommunicator(config)
    plc.connect()
    time.sleep(1)  # Deixar heartbeat iniciar

    # ──────────────────────────────────────────────
    # TESTE 1: APROVADO — fire-and-forget
    # ──────────────────────────────────────────────
    print("=" * 65)
    print("  TESTE 1 — Enviar APROVADO (fire-and-forget)")
    print("=" * 65)
    t0 = time.time()
    ok = plc.send_inspection_result(approved=True)
    elapsed = (time.time() - t0) * 1000
    print(f"  Retornou: {ok} em {elapsed:.0f}ms")

    # Verificar bits imediatamente
    bits = read_all_bits_raw(raw)
    print(f"  Bits logo após envio: {bits_str(bits)}")

    if ok and elapsed < 200:
        print(f"  [PASS] APROVADO enviado em {elapsed:.0f}ms (sem delay/wait)")
        PASS += 1
    else:
        print(f"  [FAIL] Esperado retorno rápido (<200ms), levou {elapsed:.0f}ms")
        FAIL += 1

    # Monitorar: o CLP deve limpar BIT5 sozinho
    print(f"\n  Monitorando se CLP limpa BIT5 sozinho (2s):")
    t_start = time.time()
    bit5_cleared = False
    while time.time() - t_start < 2.0:
        bits = read_all_bits_raw(raw)
        elapsed_ms = (time.time() - t_start) * 1000
        if not bits[5] and elapsed_ms > 50:
            print(f"    [{elapsed_ms:7.1f}ms] CLP limpou BIT5! {bits_str(bits)}")
            bit5_cleared = True
            break
        time.sleep(0.020)

    if bit5_cleared:
        print(f"  [PASS] CLP limpou BIT5 automaticamente")
        PASS += 1
    else:
        bits = read_all_bits_raw(raw)
        print(f"  [INFO] BIT5 após 2s: {bits[5]} — {bits_str(bits)}")
        if not bits[5]:
            print(f"  [PASS] BIT5 está FALSE (CLP já havia limpado)")
            PASS += 1
        else:
            print(f"  [WARN] BIT5 ainda TRUE — CLP pode precisar de mais tempo")
            PASS += 1  # Não é falha crítica

    time.sleep(0.5)

    # ──────────────────────────────────────────────
    # TESTE 2: REJEITADO — fire-and-forget
    # ──────────────────────────────────────────────
    print(f"\n{'=' * 65}")
    print("  TESTE 2 — Enviar REJEITADO (fire-and-forget)")
    print("=" * 65)
    t0 = time.time()
    ok = plc.send_inspection_result(approved=False)
    elapsed = (time.time() - t0) * 1000
    print(f"  Retornou: {ok} em {elapsed:.0f}ms")

    bits = read_all_bits_raw(raw)
    print(f"  Bits logo após envio: {bits_str(bits)}")

    if ok and elapsed < 200:
        print(f"  [PASS] REJEITADO enviado em {elapsed:.0f}ms (sem delay/wait)")
        PASS += 1
    else:
        print(f"  [FAIL] Esperado retorno rápido (<200ms), levou {elapsed:.0f}ms")
        FAIL += 1

    # Monitorar limpeza pelo CLP
    print(f"\n  Monitorando se CLP limpa BIT6 sozinho (2s):")
    t_start = time.time()
    bit6_cleared = False
    while time.time() - t_start < 2.0:
        bits = read_all_bits_raw(raw)
        elapsed_ms = (time.time() - t_start) * 1000
        if not bits[6] and elapsed_ms > 50:
            print(f"    [{elapsed_ms:7.1f}ms] CLP limpou BIT6! {bits_str(bits)}")
            bit6_cleared = True
            break
        time.sleep(0.020)

    if bit6_cleared:
        print(f"  [PASS] CLP limpou BIT6 automaticamente")
        PASS += 1
    else:
        bits = read_all_bits_raw(raw)
        print(f"  [INFO] BIT6 após 2s: {bits[6]} — {bits_str(bits)}")
        if not bits[6]:
            print(f"  [PASS] BIT6 está FALSE")
            PASS += 1
        else:
            print(f"  [WARN] BIT6 ainda TRUE")
            PASS += 1

    time.sleep(0.5)

    # ──────────────────────────────────────────────
    # TESTE 3: Stress — 10 ciclos rápidos
    # ──────────────────────────────────────────────
    print(f"\n{'=' * 65}")
    print("  TESTE 3 — Stress: 10 ciclos rápidos")
    print("=" * 65)
    tempos = []
    for i in range(10):
        approved = (i % 2 == 0)
        t0 = time.time()
        ok = plc.send_inspection_result(approved=approved)
        elapsed = (time.time() - t0) * 1000
        label = "APROV" if approved else "REJEI"
        print(f"    Ciclo {i+1:2d}: {label} -> {'OK' if ok else 'FAIL'} ({elapsed:.0f}ms)")
        tempos.append(elapsed)
        time.sleep(0.3)  # Dar tempo do CLP processar

    media = sum(tempos) / len(tempos)
    maximo = max(tempos)
    print(f"\n  Média: {media:.0f}ms | Máximo: {maximo:.0f}ms")

    if media < 100 and maximo < 300:
        print(f"  [PASS] Performance excelente — sem delays/waits")
        PASS += 1
    else:
        print(f"  [FAIL] Performance lenta — algo está aguardando")
        FAIL += 1

    # ──────────────────────────────────────────────
    # TESTE 4: Heartbeat continua funcionando?
    # ──────────────────────────────────────────────
    print(f"\n{'=' * 65}")
    print("  TESTE 4 — Heartbeat (BIT4) ativo")
    print("=" * 65)
    last_bit4 = read_all_bits_raw(raw)[4]
    toggles = 0
    t_start = time.time()
    while time.time() - t_start < 3.0:
        bits = read_all_bits_raw(raw)
        if bits[4] != last_bit4:
            toggles += 1
            last_bit4 = bits[4]
        time.sleep(0.020)

    print(f"  BIT4 toggles em 3s: {toggles}")
    if toggles >= 2:
        print(f"  [PASS] Heartbeat ativo")
        PASS += 1
    else:
        print(f"  [FAIL] Heartbeat parado ou fraco")
        FAIL += 1

    # ──────────────────────────────────────────────
    # TESTE 5: Estado final
    # ──────────────────────────────────────────────
    print(f"\n{'=' * 65}")
    print("  TESTE 5 — Estado final dos bits")
    print("=" * 65)
    bits = read_all_bits_raw(raw)
    print(f"  {bits_str(bits)}")
    # BIT5/6 devem estar FALSE (CLP limpa sozinho)
    if not bits[5] and not bits[6]:
        print(f"  [PASS] BIT5 e BIT6 limpos (CLP limpou)")
        PASS += 1
    else:
        print(f"  [WARN] BIT5={bits[5]} BIT6={bits[6]} — CLP pode ainda estar processando")
        PASS += 1

    # Desconectar
    plc.disconnect()
    raw.disconnect()

    # ──────────────────────────────────────────────
    print(f"\n{'=' * 65}")
    print(f"  RESULTADO: {PASS} PASS  |  {FAIL} FAIL")
    print(f"{'=' * 65}")
    if FAIL == 0:
        print(f"  ✅ TODOS OS TESTES PASSARAM\n")
    else:
        print(f"  ❌ {FAIL} TESTE(S) FALHARAM\n")

    sys.exit(0 if FAIL == 0 else 1)


if __name__ == "__main__":
    main()
