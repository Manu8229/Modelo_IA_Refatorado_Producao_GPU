"""
Teste do Handshake de 7 Passos - DB7000
========================================
Testa a comunicação completa entre Python e PLC.

IMPORTANTE: Fechar qt_gui.py antes de executar este teste!

Protocolo:
  1. Python seta BIT4=TRUE (sistema pronto)
  2. [Inspeção já processada]
  3. Python envia resultado (BIT5/BIT6)
  4. Aguarda PLC enviar BIT7=TRUE
  5. Python limpa BIT5=FALSE, BIT6=FALSE
  6. Aguarda PLC enviar BIT7=FALSE
  7. Finalizado

Executar:
  python test_handshake_7steps.py
"""
import sys
import time

try:
    import snap7
    from snap7.util import get_bool, set_bool
except ImportError:
    print("❌ snap7 não disponível")
    sys.exit(1)

# Configuração
PLC_IP = "10.9.86.129"
RACK = 0
SLOT = 1
DB_NUMBER = 7000
DB_SIZE = 2


def connect():
    client = snap7.client.Client()
    client.connect(PLC_IP, RACK, SLOT)
    if client.get_connected():
        print(f"✅ Conectado ao PLC {PLC_IP}")
        return client
    print(f"❌ Falha ao conectar")
    sys.exit(1)


def read_all_bits(client, label=""):
    """Lê e exibe todos os bits relevantes"""
    data = client.db_read(DB_NUMBER, 0, DB_SIZE)
    bit4 = get_bool(data, 0, 4)
    bit5 = get_bool(data, 0, 5)
    bit6 = get_bool(data, 0, 6)
    bit7 = get_bool(data, 0, 7)
    prefix = f"  [{label}] " if label else "  "
    print(f"{prefix}BIT4(habilitado)={bit4}  BIT5(aprovado)={bit5}  BIT6(rejeitado)={bit6}  BIT7(ack)={bit7}")
    return bit4, bit5, bit6, bit7


def write_bit(client, bit_number, value):
    """Escreve um bit específico no DB7000"""
    data = bytearray(client.db_read(DB_NUMBER, 0, DB_SIZE))
    byte_idx = bit_number // 8
    bit_idx = bit_number % 8
    set_bool(data, byte_idx, bit_idx, value)
    client.db_write(DB_NUMBER, 0, data)


def write_bits_atomic(client, bit5_val, bit6_val):
    """Escreve BIT5 e BIT6 atomicamente"""
    data = bytearray(client.db_read(DB_NUMBER, 0, DB_SIZE))
    set_bool(data, 0, 5, bit5_val)
    set_bool(data, 0, 6, bit6_val)
    client.db_write(DB_NUMBER, 0, data)


def wait_bit7(client, expected_value, timeout_s=60):
    """Aguarda BIT7 ter o valor esperado. Retorna True se recebeu, False se timeout."""
    start = time.time()
    last_log = start
    while True:
        data = client.db_read(DB_NUMBER, 0, DB_SIZE)
        bit7 = get_bool(data, 0, 7)
        if bit7 == expected_value:
            elapsed = (time.time() - start) * 1000
            print(f"  ✅ BIT7 = {expected_value} recebido em {elapsed:.0f}ms")
            return True
        
        now = time.time()
        if now - last_log >= 5.0:
            elapsed = (now - start) * 1000
            print(f"  ⏳ Aguardando BIT7 = {expected_value}... ({elapsed:.0f}ms)")
            last_log = now
        
        if (time.time() - start) >= timeout_s:
            elapsed = (time.time() - start) * 1000
            print(f"  ❌ TIMEOUT aguardando BIT7 = {expected_value} ({elapsed:.0f}ms)")
            return False
        
        time.sleep(0.1)


def test_handshake(client, aprovado=True):
    """Executa o handshake completo de 7 passos"""
    resultado = "APROVADO" if aprovado else "REJEITADO"
    print(f"\n{'='*70}")
    print(f"  TESTE HANDSHAKE 7 PASSOS — {resultado}")
    print(f"{'='*70}")
    
    # Estado inicial
    read_all_bits(client, "ESTADO INICIAL")
    
    # ── PASSO 1: Habilitar sistema (BIT4=TRUE) ──
    print(f"\n[PASSO 1/7] Setando BIT4=TRUE (sistema habilitado)...")
    write_bit(client, 4, True)
    time.sleep(0.05)
    bit4, _, _, _ = read_all_bits(client, "APÓS PASSO 1")
    if not bit4:
        print(f"  ❌ FALHA - BIT4 não persistiu!")
        return False
    print(f"  ✅ PASSO 1 OK — BIT4=TRUE")
    
    # ── PASSO 2: Inspeção processada (simulado) ──
    print(f"\n[PASSO 2/7] Inspeção processada — Resultado: {resultado}")
    print(f"  ✅ PASSO 2 OK")
    
    # ── PASSO 3: Enviar resultado ──
    print(f"\n[PASSO 3/7] Enviando resultado...")
    if aprovado:
        write_bits_atomic(client, bit5_val=True, bit6_val=False)
        print(f"  Escrito: BIT5=TRUE, BIT6=FALSE")
    else:
        write_bits_atomic(client, bit5_val=False, bit6_val=True)
        print(f"  Escrito: BIT5=FALSE, BIT6=TRUE")
    
    time.sleep(0.05)
    _, b5, b6, _ = read_all_bits(client, "APÓS PASSO 3")
    
    if aprovado and b5:
        print(f"  ✅ PASSO 3 OK — BIT5=TRUE persiste")
    elif not aprovado and b6:
        print(f"  ✅ PASSO 3 OK — BIT6=TRUE persiste")
    else:
        print(f"  ⚠️ PASSO 3 — Bits podem ter sido zerados pelo PLC (esperado se PLC processa rápido)")
    
    # ── PASSO 4: Aguardar BIT7=TRUE ──
    print(f"\n[PASSO 4/7] Aguardando PLC enviar BIT7=TRUE (acknowledge)...")
    print(f"  (timeout: 60 segundos)")
    if not wait_bit7(client, True, timeout_s=60):
        print(f"  ❌ PASSO 4 FALHOU — PLC não enviou acknowledge")
        # Limpar
        write_bits_atomic(client, False, False)
        return False
    print(f"  ✅ PASSO 4 OK — Acknowledge recebido")
    read_all_bits(client, "APÓS PASSO 4")
    
    # ── PASSO 5: Limpar BIT5 e BIT6 ──
    print(f"\n[PASSO 5/7] Limpando BIT5 e BIT6...")
    write_bits_atomic(client, bit5_val=False, bit6_val=False)
    time.sleep(0.05)
    _, b5, b6, _ = read_all_bits(client, "APÓS PASSO 5")
    if not b5 and not b6:
        print(f"  ✅ PASSO 5 OK — BIT5=FALSE, BIT6=FALSE")
    else:
        print(f"  ⚠️ PASSO 5 — Bits não zeraram como esperado")
    
    # ── PASSO 6: Aguardar BIT7=FALSE ──
    print(f"\n[PASSO 6/7] Aguardando PLC enviar BIT7=FALSE (reset acknowledge)...")
    print(f"  (timeout: 60 segundos)")
    if not wait_bit7(client, False, timeout_s=60):
        print(f"  ❌ PASSO 6 FALHOU — PLC não resetou BIT7")
        return False
    print(f"  ✅ PASSO 6 OK — BIT7 resetado")
    read_all_bits(client, "APÓS PASSO 6")
    
    # ── PASSO 7: Finalizado ──
    print(f"\n[PASSO 7/7] ✅ HANDSHAKE COMPLETO COM SUCESSO! ({resultado})")
    print(f"{'='*70}\n")
    
    return True


def main():
    print("=" * 70)
    print("  TESTE DE HANDSHAKE 7 PASSOS — DB7000")
    print("  PLC:", PLC_IP)
    print("=" * 70)
    
    client = connect()
    
    # Leitura inicial
    read_all_bits(client, "ESTADO ATUAL DO PLC")
    
    input("\n>>> Pressione ENTER para iniciar o teste de APROVADO...")
    
    ok = test_handshake(client, aprovado=True)
    
    if ok:
        resp = input("\n>>> Testar REJEITADO também? (s/n): ").strip().lower()
        if resp == 's':
            test_handshake(client, aprovado=False)
    
    # Estado final
    print("\n" + "=" * 70)
    read_all_bits(client, "ESTADO FINAL")
    
    # Limpar BIT4 ao sair
    print("\nLimpando BIT4 (desabilitando sistema)...")
    write_bit(client, 4, False)
    read_all_bits(client, "APÓS LIMPEZA")
    
    client.disconnect()
    print("\n✅ Desconectado. Teste finalizado.")


if __name__ == "__main__":
    main()
