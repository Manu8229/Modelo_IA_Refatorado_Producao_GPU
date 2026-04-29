#!/usr/bin/env python3
"""
Diagnóstico: Por que o CLP mostra 'aguardando feedback do sistema de inspeção'?

Verifica:
1. Estado dos bits ANTES, DURANTE e DEPOIS do handshake
2. Se BIT4 (heartbeat) permanece ativo todo o tempo
3. Se o CLP vê BIT5/BIT6 por tempo suficiente (50ms)
4. Timing exato de cada operação
5. Se há conflito heartbeat/handshake no BIT4
"""

import sys
import time
import struct

# Importar snap7 diretamente para leitura raw
try:
    import snap7
    from snap7.util import get_bool, set_bool
except ImportError:
    print("ERRO: snap7 não disponível")
    sys.exit(1)

PLC_IP = "10.9.86.129"
RACK = 0
SLOT = 1
DB = 7000
DB_SIZE = 2


def read_all_bits(client):
    """Lê todos os 8 bits do byte 0 do DB7000"""
    data = client.db_read(DB, 0, DB_SIZE)
    bits = {}
    for i in range(8):
        bits[i] = get_bool(data, 0, i)
    return bits, data


def bits_str(bits):
    """Formata bits para exibição"""
    return (f"BIT0={int(bits[0])} BIT1={int(bits[1])} BIT2={int(bits[2])} BIT3={int(bits[3])} "
            f"| BIT4={int(bits[4])} BIT5={int(bits[5])} BIT6={int(bits[6])} BIT7={int(bits[7])}")


def write_bit(client, bit_number, value):
    """Escreve um bit específico preservando os outros"""
    data = client.db_read(DB, 0, DB_SIZE)
    set_bool(data, 0, bit_number, value)
    client.db_write(DB, 0, data)


def write_bits_5_6(client, bit5, bit6):
    """Escreve BIT5 e BIT6 atomicamente preservando outros bits"""
    data = client.db_read(DB, 0, DB_SIZE)
    set_bool(data, 0, 5, bit5)
    set_bool(data, 0, 6, bit6)
    client.db_write(DB, 0, data)


def main():
    print("=" * 70)
    print("DIAGNÓSTICO: CLP 'aguardando feedback do sistema de inspeção'")
    print("=" * 70)
    
    # Conectar
    client = snap7.client.Client()
    try:
        client.connect(PLC_IP, RACK, SLOT)
    except Exception as e:
        print(f"ERRO ao conectar: {e}")
        sys.exit(1)
    
    print(f"✅ Conectado ao CLP {PLC_IP}\n")
    
    # ────────────────────────────────────────────────────────
    # PASSO 1: Estado inicial completo
    # ────────────────────────────────────────────────────────
    print("=" * 70)
    print("FASE 1: ESTADO INICIAL (antes de qualquer ação)")
    print("=" * 70)
    bits, _ = read_all_bits(client)
    print(f"  {bits_str(bits)}")
    print(f"  BIT4 (sistema_habilitado/heartbeat): {'TRUE' if bits[4] else 'FALSE'}")
    print(f"  BIT5 (peça_aprovada):                {'TRUE' if bits[5] else 'FALSE'}")
    print(f"  BIT6 (peça_rejeitada):               {'TRUE' if bits[6] else 'FALSE'}")
    print(f"  BIT7 (plc_pronto/ACK):               {'TRUE' if bits[7] else 'FALSE'}")
    
    # ────────────────────────────────────────────────────────
    # PASSO 2: Monitorar BIT4 para confirmar heartbeat padrão
    # ────────────────────────────────────────────────────────
    print("\n" + "=" * 70)
    print("FASE 2: Monitorando BIT4 por 3 segundos (heartbeat)")
    print("=" * 70)
    start = time.time()
    bit4_toggles = 0
    last_bit4 = bits[4]
    samples = []
    while time.time() - start < 3.0:
        bits_now, _ = read_all_bits(client)
        if bits_now[4] != last_bit4:
            bit4_toggles += 1
            last_bit4 = bits_now[4]
        samples.append((time.time() - start, bits_now[4], bits_now[7]))
        time.sleep(0.020)  # Sample a cada 20ms
    print(f"  BIT4 toggles em 3s: {bit4_toggles}")
    if bit4_toggles >= 2:
        print("  ✅ Heartbeat ATIVO e funcionando")
    else:
        print("  ⚠️ Heartbeat FRACO ou PARADO")
    
    # ────────────────────────────────────────────────────────
    # PASSO 3: Simular handshake APROVADO (SEM heartbeat manager - controle total)
    # ────────────────────────────────────────────────────────
    print("\n" + "=" * 70)
    print("FASE 3: Simular handshake APROVADO (controle direto snap7)")
    print("=" * 70)
    
    # Primeiro, setar BIT4 = TRUE (sistema habilitado)
    write_bit(client, 4, True)
    bits, _ = read_all_bits(client)
    print(f"  Após setar BIT4=TRUE: {bits_str(bits)}")
    
    # Setar BIT5 = TRUE (aprovado)
    t0 = time.time()
    write_bits_5_6(client, True, False)
    t1 = time.time()
    bits, _ = read_all_bits(client)
    print(f"  Após setar BIT5=TRUE:  {bits_str(bits)}  ({(t1-t0)*1000:.1f}ms)")
    
    # Monitorar resposta do CLP por 2 segundos
    print("\n  Monitorando resposta do CLP por 2 seg (BIT7 = ACK do CLP):")
    t_start = time.time()
    bit7_seen = False
    while time.time() - t_start < 2.0:
        bits, _ = read_all_bits(client)
        elapsed_ms = (time.time() - t_start) * 1000
        if bits[7] and not bit7_seen:
            print(f"    [{elapsed_ms:7.1f}ms] BIT7=TRUE! CLP respondeu ACK!")
            bit7_seen = True
        if elapsed_ms < 200 or int(elapsed_ms) % 500 < 25:
            if int(elapsed_ms) % 100 < 25:
                print(f"    [{elapsed_ms:7.1f}ms] {bits_str(bits)}")
        time.sleep(0.020)
    
    if not bit7_seen:
        print(f"    ⚠️ BIT7 nunca ficou TRUE em 2s - CLP não tem ACK para APROVADO")
    
    # Delay 50ms (como no código atual)
    print(f"\n  Aguardando 50ms (delay de scan)...")
    time.sleep(0.050)
    
    # Limpar BIT5/6
    write_bits_5_6(client, False, False)
    t2 = time.time()
    bits, _ = read_all_bits(client)
    print(f"  Após limpar BIT5/6: {bits_str(bits)}  (total handshake: {(t2-t0)*1000:.0f}ms)")
    
    # ────────────────────────────────────────────────────────
    # PASSO 4: Verificar estado APÓS handshake
    # ────────────────────────────────────────────────────────
    print("\n" + "=" * 70)
    print("FASE 4: Estado APÓS handshake (1 segundo de monitoramento)")
    print("=" * 70)
    
    t_start = time.time()
    while time.time() - t_start < 1.0:
        bits, _ = read_all_bits(client)
        elapsed_ms = (time.time() - t_start) * 1000
        if int(elapsed_ms) % 200 < 25:
            print(f"  [{elapsed_ms:7.1f}ms] {bits_str(bits)}")
        time.sleep(0.020)
    
    # ────────────────────────────────────────────────────────
    # PASSO 5: Mesma coisa para REJEITADO
    # ────────────────────────────────────────────────────────
    print("\n" + "=" * 70)
    print("FASE 5: Simular handshake REJEITADO (controle direto snap7)")
    print("=" * 70)
    
    # BIT4 TRUE
    write_bit(client, 4, True)
    
    # Setar BIT6 = TRUE (rejeitado)
    t0 = time.time()
    write_bits_5_6(client, False, True)
    t1 = time.time()
    bits, _ = read_all_bits(client)
    print(f"  Após setar BIT6=TRUE:  {bits_str(bits)}  ({(t1-t0)*1000:.1f}ms)")
    
    # Monitorar resposta do CLP por 2 segundos
    print("\n  Monitorando resposta do CLP por 2 seg (BIT7 = ACK do CLP):")
    t_start = time.time()
    bit7_seen = False
    while time.time() - t_start < 2.0:
        bits, _ = read_all_bits(client)
        elapsed_ms = (time.time() - t_start) * 1000
        if bits[7] and not bit7_seen:
            print(f"    [{elapsed_ms:7.1f}ms] BIT7=TRUE! CLP respondeu ACK!")
            bit7_seen = True
        if elapsed_ms < 200 or int(elapsed_ms) % 500 < 25:
            if int(elapsed_ms) % 100 < 25:
                print(f"    [{elapsed_ms:7.1f}ms] {bits_str(bits)}")
        time.sleep(0.020)
    
    if not bit7_seen:
        print(f"    ⚠️ BIT7 nunca ficou TRUE em 2s - CLP não tem ACK para REJEITADO")
    
    # Delay 50ms
    time.sleep(0.050)
    
    # Limpar
    write_bits_5_6(client, False, False)
    t2 = time.time()
    bits, _ = read_all_bits(client)
    print(f"  Após limpar BIT5/6: {bits_str(bits)}  (total handshake: {(t2-t0)*1000:.0f}ms)")
    
    # ────────────────────────────────────────────────────────
    # PASSO 6: Teste crítico - O que acontece se BIT4=FALSE durante handshake?
    # ────────────────────────────────────────────────────────
    print("\n" + "=" * 70)
    print("FASE 6: HIPÓTESE - CLP exige BIT4=TRUE contínuo durante handshake?")
    print("=" * 70)
    print("  Se heartbeat faz BIT4 toggle durante o handshake,")
    print("  o CLP pode ver BIT4=FALSE e gerar 'aguardando feedback'")
    
    # Simular: BIT4=TRUE, escrever resultado, BIT4 toggle para FALSE no meio
    write_bit(client, 4, True)
    time.sleep(0.020)
    bits, _ = read_all_bits(client)
    print(f"\n  Estado inicial: {bits_str(bits)}")
    
    # Setar BIT5 TRUE
    write_bits_5_6(client, True, False)
    bits, _ = read_all_bits(client)
    print(f"  BIT5=TRUE enviado: {bits_str(bits)}")
    
    # Simular heartbeat toggle: BIT4 = FALSE (como faria o heartbeat)
    time.sleep(0.010)
    write_bit(client, 4, False)
    bits, _ = read_all_bits(client)
    print(f"  BIT4=FALSE (heartbeat): {bits_str(bits)}")
    print(f"  ↑ AQUI o CLP vê BIT4=FALSE com BIT5=TRUE → possível causa do 'aguardando feedback'!")
    
    # Monitorar por 1 segundo
    t_start = time.time()
    bit7_seen = False
    while time.time() - t_start < 1.5:
        bits, _ = read_all_bits(client)
        elapsed_ms = (time.time() - t_start) * 1000
        if bits[7] and not bit7_seen:
            print(f"    [{elapsed_ms:7.1f}ms] BIT7=TRUE! CLP respondeu mesmo com BIT4=FALSE")
            bit7_seen = True
        time.sleep(0.020)
    
    if not bit7_seen:
        print(f"    ⚠️ CLP NÃO respondeu com BIT4=FALSE → CONFIRMA: BIT4 deve ser TRUE constante!")
    
    # Limpar tudo
    write_bits_5_6(client, False, False)
    write_bit(client, 4, False)
    
    # ────────────────────────────────────────────────────────
    # PASSO 7: Teste controle - BIT4 TRUE constante durante handshake
    # ────────────────────────────────────────────────────────
    print("\n" + "=" * 70)
    print("FASE 7: CONTROLE - BIT4=TRUE constante durante todo o handshake")
    print("=" * 70)
    
    write_bit(client, 4, True)
    time.sleep(0.020)
    
    t0 = time.time()
    write_bits_5_6(client, True, False)
    bits, _ = read_all_bits(client)
    print(f"  BIT4=TRUE + BIT5=TRUE: {bits_str(bits)}")
    
    # Manter BIT4 TRUE sem toggle
    t_start = time.time()
    bit7_seen = False
    while time.time() - t_start < 2.0:
        bits, _ = read_all_bits(client)
        elapsed_ms = (time.time() - t_start) * 1000
        if bits[7] and not bit7_seen:
            print(f"    [{elapsed_ms:7.1f}ms] BIT7=TRUE! CLP respondeu com BIT4=TRUE constante!")
            bit7_seen = True
            break
        if int(elapsed_ms) % 200 < 25:
            print(f"    [{elapsed_ms:7.1f}ms] {bits_str(bits)}")
        time.sleep(0.020)
    
    if not bit7_seen:
        print(f"    ⚠️ CLP também não respondeu com BIT4=TRUE constante")
        print(f"    → Problema NÃO é o heartbeat toggle do BIT4")
    else:
        print(f"    🔴 CLP SÓ RESPONDE com BIT4=TRUE constante!")
        print(f"    → Heartbeat toggle do BIT4 É A CAUSA do problema!")
    
    # Limpar tudo
    write_bits_5_6(client, False, False)
    write_bit(client, 4, False)
    
    # ────────────────────────────────────────────────────────
    # RESUMO
    # ────────────────────────────────────────────────────────
    print("\n" + "=" * 70)
    print("RESUMO DO DIAGNÓSTICO")
    print("=" * 70)
    
    bits_final, _ = read_all_bits(client)
    print(f"  Estado final: {bits_str(bits_final)}")
    
    client.disconnect()
    print("\n  CLP desconectado.")


if __name__ == "__main__":
    main()
