#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Teste definitivo: monitora bits em tempo real ENQUANTO envia resultado.
Verifica handshake 4 passos: seta BIT5/6 -> aguarda BIT7=ACK -> limpa BIT5/6.
Protocolo correctamente mimetiza configuracao de producao (heartbeat enabled).
"""
import sys, time, threading
import snap7
from snap7.util import get_bool, set_bool

sys.path.insert(0, ".")
from plc_communicator import PLCCommunicator, PLCConfig

PLC_IP = "10.9.86.129"
EVENTOS = []

# Configuracao de heartbeat identica a producao (config.yaml)
HEARTBEAT_CONFIG = {
    "enabled": True,
    "bit_number": 4,
    "interval_ms": 1000,
    "timeout_cycles": 3,
    "auto_recovery": True,
    "log_each_beat": False,
}

def monitor_bits(raw_client, duracao=10):
    """Thread: captura cada mudanca nos bits"""
    prev = None
    start = time.time()
    while time.time() - start < duracao:
        try:
            d = raw_client.db_read(7000, 0, 2)
            bits = tuple(get_bool(d, 0, i) for i in range(8))
            if bits != prev:
                ts_ms = (time.time() - start) * 1000
                nomes = {4: 'HB', 5: 'APROV', 6: 'REJEI', 7: 'ACK'}
                mudancas = []
                if prev:
                    for i, nm in nomes.items():
                        if bits[i] != prev[i]:
                            mudancas.append(f'{nm}:{"TRUE" if bits[i] else "FALSE"}')
                b = [int(x) for x in bits]
                msg = f"  [{ts_ms:8.1f}ms] B4={b[4]} B5={b[5]} B6={b[6]} B7={b[7]}  | {' '.join(mudancas)}"
                EVENTOS.append(msg)
                print(msg, flush=True)
                prev = bits
        except Exception:
            pass
        time.sleep(0.010)


def main():
    print("=" * 65)
    print("  TESTE: Handshake 4 passos com heartbeat ativo + monitor bits")
    print("=" * 65)

    # Monitor raw (segunda conexao apenas para leitura)
    raw = snap7.client.Client()
    raw.connect(PLC_IP, 0, 1)

    # Limpar estado residual antes de comecar
    d = raw.db_read(7000, 0, 2)
    b5 = get_bool(d, 0, 5)
    b6 = get_bool(d, 0, 6)
    if b5 or b6:
        print(f"  [LIMPEZA] BIT5={b5} BIT6={b6} residuais -> limpando...")
        set_bool(d, 0, 5, False)
        set_bool(d, 0, 6, False)
        raw.db_write(7000, 0, d)
        time.sleep(0.3)

    # PLCCommunicator com heartbeat (igual a producao)
    config = PLCConfig(
        ip_address=PLC_IP, rack=0, slot=1,
        db_number=7000, db_size=2,
        bit_sistema_habilitado=4, bit_peca_aprovada=5,
        bit_peca_rejeitada=6, bit_plc_pronto=7,
        acknowledge_timeout=2000,
        heartbeat_config=HEARTBEAT_CONFIG,
    )
    plc = PLCCommunicator(config)
    plc.connect()
    print("  PLCCommunicator conectado, aguardando heartbeat...\n")
    time.sleep(2)  # Deixar heartbeat estabilizar

    # ── TESTE 1: APROVADO ─────────────────────────────────────────
    print(f"\n{'='*65}")
    print("  ENVIANDO: APROVADO")
    print(f"{'='*65}")

    mon = threading.Thread(target=monitor_bits, args=(raw, 5), daemon=True)
    mon.start()
    time.sleep(0.1)

    t0 = time.time()
    ok = plc.send_inspection_result(approved=True)
    elapsed = (time.time() - t0) * 1000
    print(f"\n  send_inspection_result retornou: {ok} em {elapsed:.0f}ms")

    mon.join()

    # Verificar estado final
    d = raw.db_read(7000, 0, 2)
    b5 = get_bool(d, 0, 5)
    b6 = get_bool(d, 0, 6)
    b7 = get_bool(d, 0, 7)
    print(f"\n  Estado final: BIT5(APROV)={b5} BIT6(REJEI)={b6} BIT7(ACK)={b7}")

    if b7:
        print("  [!!!] CLP SET BIT7=TRUE (ACK) -> sistema DEVE ter limpado BIT5")
    if b5:
        print("  [FAIL] BIT5 ainda TRUE -> nao foi limpo, CLP aguarda feedback!")
    if not b5 and not b6:
        print("  [PASS] BIT5/BIT6 limpos corretamente")

    time.sleep(1)

    # ── TESTE 2: REJEITADO ────────────────────────────────────────
    EVENTOS.clear()
    # Limpar estado se necessário
    d = raw.db_read(7000, 0, 2)
    if get_bool(d, 0, 5) or get_bool(d, 0, 6):
        set_bool(d, 0, 5, False)
        set_bool(d, 0, 6, False)
        raw.db_write(7000, 0, d)
        time.sleep(0.2)

    print(f"\n{'='*65}")
    print("  ENVIANDO: REJEITADO")
    print(f"{'='*65}")

    mon2 = threading.Thread(target=monitor_bits, args=(raw, 5), daemon=True)
    mon2.start()
    time.sleep(0.1)

    t0 = time.time()
    ok = plc.send_inspection_result(approved=False)
    elapsed = (time.time() - t0) * 1000
    print(f"\n  send_inspection_result retornou: {ok} em {elapsed:.0f}ms")

    mon2.join()

    d = raw.db_read(7000, 0, 2)
    b5 = get_bool(d, 0, 5)
    b6 = get_bool(d, 0, 6)
    b7 = get_bool(d, 0, 7)
    print(f"\n  Estado final: BIT5(APROV)={b5} BIT6(REJEI)={b6} BIT7(ACK)={b7}")

    if b7:
        print("  [!!!] CLP SET BIT7=TRUE (ACK) -> sistema DEVE ter limpado BIT6")
    if b6:
        print("  [FAIL] BIT6 ainda TRUE -> nao foi limpo, CLP aguarda feedback!")
    if not b5 and not b6:
        print("  [PASS] BIT5/BIT6 limpos corretamente")

    plc.disconnect()
    raw.disconnect()

    print(f"\n{'='*65}")
    print("  CONCLUSAO:")
    print(f"{'='*65}")
    print("  [OK] Se BIT5/BIT6 foram limpos -> handshake funcionou corretamente")
    print("  [OK] Se BIT7 voltou a FALSE -> CLP confirmou o ciclo encerrado")
    print("  [FAIL] Se BIT5/BIT6 ainda TRUE -> handshake nao completou")


if __name__ == "__main__":
    main()
