#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Diagnóstico específico para BIT6 (peca_rejeitada).
Testa escrita e leitura do BIT6 em múltiplos cenários para
identificar se o CLP recebe o bit corretamente.

Testes:
1. Escrita direta com snap7 (sem heartbeat/monitor)
2. Escrita via PLCCommunicator com heartbeat ativo
3. Múltiplas escritas rápidas para detectar race condition
"""
import sys
import time
import threading
import snap7
from snap7.util import get_bool, set_bool

sys.path.insert(0, ".")
from plc_communicator import PLCCommunicator, PLCConfig

PLC_IP = "10.9.86.129"
DB = 7000
DB_SIZE = 2

HEARTBEAT_CONFIG = {
    "enabled": True,
    "bit_number": 4,
    "interval_ms": 1000,
    "timeout_cycles": 3,
    "auto_recovery": True,
    "log_each_beat": False,
}


def read_byte0_hex(client):
    """Lê byte 0 e retorna hex + bits individuais"""
    d = client.db_read(DB, 0, 1)
    b = d[0]
    bits = {i: bool(b & (1 << i)) for i in range(8)}
    return b, bits


def limpar_bits(client):
    """Limpa BIT5 e BIT6"""
    d = bytearray(client.db_read(DB, 0, 1))
    set_bool(d, 0, 5, False)
    set_bool(d, 0, 6, False)
    client.db_write(DB, 0, d)
    time.sleep(0.1)


def monitor_byte0(client, duration, label, stop_event=None):
    """Monitora byte 0 em tempo real"""
    prev = None
    start = time.time()
    while time.time() - start < duration:
        if stop_event and stop_event.is_set():
            break
        try:
            val, bits = read_byte0_hex(client)
            if val != prev:
                ts = (time.time() - start) * 1000
                b4 = int(bits[4])
                b5 = int(bits[5])
                b6 = int(bits[6])
                b7 = int(bits[7])
                mudancas = []
                if prev is not None:
                    prev_bits = {i: bool(prev & (1 << i)) for i in range(8)}
                    nomes = {4: 'HB', 5: 'APROV', 6: 'REJEI', 7: 'ACK'}
                    for i, nm in nomes.items():
                        if bits[i] != prev_bits[i]:
                            mudancas.append(f'{nm}:{"T" if bits[i] else "F"}')
                print(
                    f"  [{label}] {ts:7.1f}ms | byte0=0x{val:02X} | "
                    f"B4={b4} B5={b5} B6={b6} B7={b7} | {' '.join(mudancas)}",
                    flush=True,
                )
                prev = val
        except Exception:
            pass
        time.sleep(0.005)  # 5ms poll


def teste1_escrita_direta():
    """Teste 1: Escrita direta com snap7 SEM heartbeat"""
    print("\n" + "=" * 70)
    print("  TESTE 1: Escrita direta BIT6 via snap7 (SEM heartbeat/monitor)")
    print("=" * 70)

    client = snap7.client.Client()
    client.connect(PLC_IP, 0, 1)

    # Monitor em segunda conexão
    mon = snap7.client.Client()
    mon.connect(PLC_IP, 0, 1)

    limpar_bits(client)

    # Ler estado antes
    val_antes, bits_antes = read_byte0_hex(client)
    print(f"  ANTES: byte0=0x{val_antes:02X} | B5={int(bits_antes[5])} B6={int(bits_antes[6])} B7={int(bits_antes[7])}")

    # Iniciar monitor
    stop = threading.Event()
    t = threading.Thread(target=monitor_byte0, args=(mon, 5, "MON", stop), daemon=True)
    t.start()
    time.sleep(0.1)

    # Escrever BIT6=TRUE diretamente
    print(f"\n  >>> Escrevendo BIT6=TRUE...")
    d = bytearray(client.db_read(DB, 0, 1))
    set_bool(d, 0, 6, True)
    print(f"  >>> Byte a escrever: 0x{d[0]:02X}")
    client.db_write(DB, 0, d)

    # Verificar imediatamente
    val_depois, bits_depois = read_byte0_hex(client)
    print(f"  DEPOIS: byte0=0x{val_depois:02X} | B5={int(bits_depois[5])} B6={int(bits_depois[6])} B7={int(bits_depois[7])}")

    if bits_depois[6]:
        print(f"  [OK] BIT6=TRUE confirmado no PLC")
    else:
        print(f"  [FALHA!] BIT6 NÃO está TRUE após escrita!")

    # Aguardar CLP responder (BIT7)
    print(f"\n  Aguardando resposta do CLP (BIT7=TRUE)...")
    t0 = time.time()
    got_ack = False
    while time.time() - t0 < 5:
        _, b = read_byte0_hex(client)
        if b[7]:
            elapsed = (time.time() - t0) * 1000
            print(f"  [OK] CLP respondeu BIT7=TRUE em {elapsed:.0f}ms")
            got_ack = True
            break
        time.sleep(0.01)

    if not got_ack:
        print(f"  [TIMEOUT] CLP não respondeu BIT7=TRUE em 5s")

    # Limpar
    limpar_bits(client)
    time.sleep(1)
    stop.set()
    t.join(timeout=2)

    # Resultado
    if bits_depois[6] and got_ack:
        print(f"\n  === TESTE 1: PASS ===")
        return True
    else:
        print(f"\n  === TESTE 1: FAIL ===")
        return False

    client.disconnect()
    mon.disconnect()


def teste2_com_heartbeat():
    """Teste 2: Escrita via PLCCommunicator COM heartbeat ativo"""
    print("\n" + "=" * 70)
    print("  TESTE 2: Escrita BIT6 via PLCCommunicator (COM heartbeat)")
    print("=" * 70)

    config = PLCConfig(
        ip_address=PLC_IP, rack=0, slot=1,
        db_number=DB, db_size=DB_SIZE,
        bit_sistema_habilitado=4, bit_peca_aprovada=5,
        bit_peca_rejeitada=6, bit_plc_pronto=7,
        heartbeat_config=HEARTBEAT_CONFIG,
    )
    plc = PLCCommunicator(config)
    plc.connect()
    time.sleep(2)  # Heartbeat estabilizar

    # Monitor raw
    mon = snap7.client.Client()
    mon.connect(PLC_IP, 0, 1)

    limpar_bits(mon)

    stop = threading.Event()
    t = threading.Thread(target=monitor_byte0, args=(mon, 8, "MON", stop), daemon=True)
    t.start()
    time.sleep(0.1)

    # Enviar REJEITADO via PLCCommunicator
    print(f"\n  >>> Chamando send_inspection_result(approved=False)...")
    t0 = time.time()
    ok = plc.send_inspection_result(approved=False)
    elapsed = (time.time() - t0) * 1000
    print(f"\n  send_inspection_result retornou: {ok} em {elapsed:.0f}ms")

    # Verificar estado final
    time.sleep(0.5)
    val, bits = read_byte0_hex(mon)
    print(f"  Estado final: byte0=0x{val:02X} | B5={int(bits[5])} B6={int(bits[6])} B7={int(bits[7])}")

    if not bits[5] and not bits[6]:
        print(f"  [PASS] BIT5/BIT6 limpos corretamente (handshake completo)")
        result = True
    elif bits[6]:
        print(f"  [FAIL] BIT6 ainda TRUE (handshake não completou)")
        result = False
    else:
        print(f"  [???] Estado inesperado")
        result = False

    time.sleep(1)
    stop.set()
    t.join(timeout=2)
    plc.disconnect()
    mon.disconnect()

    status = "PASS" if result and ok else "FAIL"
    print(f"\n  === TESTE 2: {status} ===")
    return result and ok


def teste3_race_condition():
    """Teste 3: Escrita BIT6 com heartbeat agressivo (250ms) para forçar race condition"""
    print("\n" + "=" * 70)
    print("  TESTE 3: Race condition - Heartbeat 250ms + escrita BIT6")
    print("=" * 70)

    hb_fast = {
        "enabled": True,
        "bit_number": 4,
        "interval_ms": 250,  # 4x mais rápido que produção
        "timeout_cycles": 3,
        "auto_recovery": True,
    }
    config = PLCConfig(
        ip_address=PLC_IP, rack=0, slot=1,
        db_number=DB, db_size=DB_SIZE,
        bit_sistema_habilitado=4, bit_peca_aprovada=5,
        bit_peca_rejeitada=6, bit_plc_pronto=7,
        heartbeat_config=hb_fast,
    )
    plc = PLCCommunicator(config)
    plc.connect()
    time.sleep(1)

    mon = snap7.client.Client()
    mon.connect(PLC_IP, 0, 1)

    passes = 0
    fails = 0
    total = 5

    for i in range(total):
        limpar_bits(mon)
        time.sleep(0.3)

        print(f"\n  --- Envio {i + 1}/{total}: REJEITADO ---")
        stop = threading.Event()
        t = threading.Thread(target=monitor_byte0, args=(mon, 4, f"R{i+1}", stop), daemon=True)
        t.start()
        time.sleep(0.05)

        t0 = time.time()
        ok = plc.send_inspection_result(approved=False)
        elapsed = (time.time() - t0) * 1000

        val, bits = read_byte0_hex(mon)
        clean = not bits[5] and not bits[6]

        if ok and clean:
            print(f"  [PASS] Handshake OK em {elapsed:.0f}ms | byte0=0x{val:02X}")
            passes += 1
        else:
            print(f"  [FAIL] ok={ok} clean={clean} em {elapsed:.0f}ms | byte0=0x{val:02X}")
            fails += 1

        stop.set()
        t.join(timeout=2)
        time.sleep(0.5)

    plc.disconnect()
    mon.disconnect()

    print(f"\n  === TESTE 3: {passes}/{total} PASS, {fails}/{total} FAIL ===")
    return fails == 0


def main():
    print("=" * 70)
    print("  DIAGNÓSTICO BIT6 (peca_rejeitada) - DB7000.DBX0.6")
    print("=" * 70)

    r1 = teste1_escrita_direta()
    r2 = teste2_com_heartbeat()
    r3 = teste3_race_condition()

    print("\n" + "=" * 70)
    print("  RESUMO FINAL")
    print("=" * 70)
    print(f"  Teste 1 (snap7 direto):           {'PASS' if r1 else 'FAIL'}")
    print(f"  Teste 2 (PLCCommunicator):         {'PASS' if r2 else 'FAIL'}")
    print(f"  Teste 3 (race condition):           {'PASS' if r3 else 'FAIL'}")

    if r1 and not r2:
        print("\n  >>> DIAGNÓSTICO: Problema é no PLCCommunicator (heartbeat/monitor)")
    elif not r1:
        print("\n  >>> DIAGNÓSTICO: Problema é na comunicação snap7 ou mapeamento de bits")
    elif r1 and r2 and not r3:
        print("\n  >>> DIAGNÓSTICO: Race condition entre heartbeat e escrita de resultado")
    elif r1 and r2 and r3:
        print("\n  >>> DIAGNÓSTICO: Todos os testes PASS — verificar se CLP está processando corretamente")


if __name__ == "__main__":
    main()
