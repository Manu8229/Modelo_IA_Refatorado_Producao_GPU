"""
Diagnóstico COMPLETO de comunicação PLC - DB7000
Testa: leitura de todos os bits, escrita+readback, persistência de bits,
e detecção de sobrescrita pelo PLC.

Executar SEPARADAMENTE (fechar qt_gui primeiro):
  python diag_plc_completo.py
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
    else:
        print(f"❌ Falha ao conectar ao PLC {PLC_IP}")
        sys.exit(1)

def read_all_bits(client, label=""):
    """Lê e exibe todos os 16 bits do DB7000"""
    data = client.db_read(DB_NUMBER, 0, DB_SIZE)
    bits = []
    print(f"\n{'='*60}")
    if label:
        print(f"  {label}")
    print(f"  DB{DB_NUMBER} Raw bytes: {list(data)}")
    print(f"  Byte 0: {data[0]:08b}  |  Byte 1: {data[1]:08b}")
    print(f"  {'─'*56}")
    
    for byte_idx in range(DB_SIZE):
        for bit_idx in range(8):
            val = get_bool(data, byte_idx, bit_idx)
            bit_num = byte_idx * 8 + bit_idx
            bits.append(val)
            
            # Nomes conhecidos
            names = {
                4: "Sistema Habilitado (Heartbeat)",
                5: "Peça Aprovada",
                6: "Peça Rejeitada", 
                7: "PLC Pronto (ACK)"
            }
            name = names.get(bit_num, "")
            marker = " ◄◄◄" if val and bit_num in (4, 5, 6, 7) else ""
            if name:
                print(f"  BIT {bit_num:2d} = {'TRUE ':5s} {name}{marker}" if val else f"  BIT {bit_num:2d} = {'FALSE':5s} {name}")
            else:
                if val:
                    print(f"  BIT {bit_num:2d} = {'TRUE ':5s}{marker}")
    
    print(f"{'='*60}")
    return data, bits

def test_write_readback(client, bit_number, value, label=""):
    """Escreve um bit e lê de volta imediatamente"""
    print(f"\n{'─'*60}")
    print(f"  TESTE: Escrevendo BIT {bit_number} = {value}  {label}")
    print(f"{'─'*60}")
    
    # Ler antes
    data_before = bytearray(client.db_read(DB_NUMBER, 0, DB_SIZE))
    byte_idx = bit_number // 8
    bit_idx = bit_number % 8
    val_before = get_bool(data_before, byte_idx, bit_idx)
    print(f"  ANTES:  BIT {bit_number} = {val_before}  (byte 0 = {data_before[0]:08b})")
    
    # Escrever
    set_bool(data_before, byte_idx, bit_idx, value)
    t_write = time.perf_counter()
    client.db_write(DB_NUMBER, 0, data_before)
    t_after_write = time.perf_counter()
    print(f"  ESCRITA: db_write() em {(t_after_write - t_write)*1000:.1f}ms")
    
    # Ler de volta IMEDIATAMENTE
    data_after = client.db_read(DB_NUMBER, 0, DB_SIZE)
    t_readback = time.perf_counter()
    val_after = get_bool(data_after, byte_idx, bit_idx)
    readback_ms = (t_readback - t_after_write) * 1000
    print(f"  READBACK (imediato, +{readback_ms:.1f}ms): BIT {bit_number} = {val_after}  (byte 0 = {data_after[0]:08b})")
    
    if val_after == value:
        print(f"  ✅ READBACK OK: valor persistiu")
    else:
        print(f"  ❌ READBACK FALHOU: escrito {value}, lido {val_after}")
        print(f"     → PLC pode estar sobrescrevendo byte 0!")
    
    # Ler novamente após 100ms
    time.sleep(0.1)
    data_100ms = client.db_read(DB_NUMBER, 0, DB_SIZE)
    val_100ms = get_bool(data_100ms, byte_idx, bit_idx)
    print(f"  LEITURA +100ms: BIT {bit_number} = {val_100ms}  (byte 0 = {data_100ms[0]:08b})")
    
    # Ler novamente após 500ms
    time.sleep(0.4)
    data_500ms = client.db_read(DB_NUMBER, 0, DB_SIZE)
    val_500ms = get_bool(data_500ms, byte_idx, bit_idx)
    print(f"  LEITURA +500ms: BIT {bit_number} = {val_500ms}  (byte 0 = {data_500ms[0]:08b})")
    
    # Ler novamente após 1s
    time.sleep(0.5)
    data_1s = client.db_read(DB_NUMBER, 0, DB_SIZE)
    val_1s = get_bool(data_1s, byte_idx, bit_idx)
    print(f"  LEITURA +1.0s:  BIT {bit_number} = {val_1s}  (byte 0 = {data_1s[0]:08b})")
    
    return val_after, val_100ms, val_500ms, val_1s

def test_persistence_monitor(client, bit_number, value, duration_s=5):
    """Escreve um bit e monitora se persiste por N segundos"""
    print(f"\n{'━'*60}")
    print(f"  TESTE PERSISTÊNCIA: BIT {bit_number} = {value} por {duration_s}s")
    print(f"{'━'*60}")
    
    # Escrever
    data = bytearray(client.db_read(DB_NUMBER, 0, DB_SIZE))
    byte_idx = bit_number // 8
    bit_idx = bit_number % 8
    set_bool(data, byte_idx, bit_idx, value)
    client.db_write(DB_NUMBER, 0, data)
    
    start = time.perf_counter()
    polls = 0
    flips = 0
    last_val = value
    
    while (time.perf_counter() - start) < duration_s:
        data = client.db_read(DB_NUMBER, 0, DB_SIZE)
        current = get_bool(data, byte_idx, bit_idx)
        elapsed_ms = (time.perf_counter() - start) * 1000
        polls += 1
        
        if current != last_val:
            flips += 1
            print(f"  ⚠️ FLIP #{flips} em +{elapsed_ms:.0f}ms: BIT {bit_number} mudou {last_val} → {current}  (byte0={data[0]:08b})")
            last_val = current
        
        time.sleep(0.05)  # 50ms polling
    
    print(f"  Resultado: {polls} leituras, {flips} mudanças")
    if flips > 0:
        print(f"  ❌ BIT {bit_number} NÃO PERSISTE — PLC está sobrescrevendo!")
    else:
        final = client.db_read(DB_NUMBER, 0, DB_SIZE)
        final_val = get_bool(final, byte_idx, bit_idx)
        if final_val == value:
            print(f"  ✅ BIT {bit_number} PERSISTIU por {duration_s}s")
        else:
            print(f"  ❌ BIT {bit_number} final = {final_val} (esperado {value})")
    
    return flips

def test_bit7_current(client):
    """Verifica se BIT7 está sendo controlado pelo PLC"""
    print(f"\n{'━'*60}")
    print(f"  MONITOR BIT 7 (ACK do PLC) por 5 segundos")
    print(f"{'━'*60}")
    
    start = time.perf_counter()
    readings = []
    while (time.perf_counter() - start) < 5:
        data = client.db_read(DB_NUMBER, 0, DB_SIZE)
        bit7 = get_bool(data, 0, 7)
        readings.append(bit7)
        time.sleep(0.05)
    
    trues = sum(readings)
    falses = len(readings) - trues
    print(f"  {len(readings)} leituras: {trues} TRUE, {falses} FALSE")
    if trues > 0:
        print(f"  ✅ BIT 7 está TRUE em algum momento — PLC pode estar respondendo")
    else:
        print(f"  ℹ️ BIT 7 sempre FALSE — PLC não está setando ACK")

def main():
    print("\n" + "█" * 60)
    print("  DIAGNÓSTICO COMPLETO PLC - DB7000")
    print("█" * 60)
    
    client = connect()
    
    # 1. Leitura inicial de todos os bits
    print("\n\n▶ TESTE 1: Leitura de todos os bits (estado atual)")
    read_all_bits(client, "ESTADO ATUAL DO DB7000")
    
    # 2. Monitor de BIT7 (ACK)
    print("\n\n▶ TESTE 2: Monitorando BIT 7 (ACK do PLC)")
    test_bit7_current(client)
    
    # 3. Teste write+readback BIT5 (Aprovado)
    print("\n\n▶ TESTE 3: Write + Readback BIT 5 (Peça Aprovada)")
    r1_imm, r1_100, r1_500, r1_1s = test_write_readback(client, 5, True, "(Aprovado → TRUE)")
    
    # 4. Teste persistência BIT5
    print("\n\n▶ TESTE 4: Persistência BIT 5 = TRUE por 5 segundos")
    flips5 = test_persistence_monitor(client, 5, True, 5)
    
    # 5. Limpar BIT5
    print("\n\n▶ TESTE 5: Limpando BIT 5 (voltando para FALSE)")
    test_write_readback(client, 5, False, "(Aprovado → FALSE)")
    
    # 6. Teste write+readback BIT6 (Rejeitado)
    print("\n\n▶ TESTE 6: Write + Readback BIT 6 (Peça Rejeitada)")
    r2_imm, r2_100, r2_500, r2_1s = test_write_readback(client, 6, True, "(Rejeitado → TRUE)")
    
    # 7. Teste persistência BIT6
    print("\n\n▶ TESTE 7: Persistência BIT 6 = TRUE por 5 segundos")
    flips6 = test_persistence_monitor(client, 6, True, 5)
    
    # 8. Limpar BIT6
    print("\n\n▶ TESTE 8: Limpando BIT 6")
    test_write_readback(client, 6, False, "(Rejeitado → FALSE)")
    
    # 9. Teste BIT4 (heartbeat) write+readback
    print("\n\n▶ TESTE 9: Write + Readback BIT 4 (Heartbeat)")
    r3_imm, r3_100, r3_500, r3_1s = test_write_readback(client, 4, True, "(Heartbeat → TRUE)")
    
    # 10. Persistência BIT4
    print("\n\n▶ TESTE 10: Persistência BIT 4 = TRUE por 3 segundos")
    flips4 = test_persistence_monitor(client, 4, True, 3)
    
    # 11. Estado final
    print("\n\n▶ TESTE 11: Estado final de todos os bits")
    read_all_bits(client, "ESTADO FINAL DO DB7000")
    
    # Sumário
    print("\n\n" + "█" * 60)
    print("  SUMÁRIO DO DIAGNÓSTICO")
    print("█" * 60)
    
    print(f"\n  BIT 4 (Heartbeat):  Readback imediato={'✅ OK' if r3_imm else '❌ FALHA'}, Flips={flips4}")
    print(f"  BIT 5 (Aprovado):   Readback imediato={'✅ OK' if r1_imm else '❌ FALHA'}, Flips={flips5}")
    print(f"  BIT 6 (Rejeitado):  Readback imediato={'✅ OK' if r2_imm else '❌ FALHA'}, Flips={flips6}")
    
    if not r1_imm or not r2_imm:
        print(f"\n  ⚠️ PROBLEMA DETECTADO: Escrita não persiste no readback imediato!")
        print(f"     → O PLC pode estar sobrescrevendo byte 0 no scan cycle")
        print(f"     → Solução: usar DB separado para PC→PLC e PLC→PC")
    elif flips5 > 0 or flips6 > 0:
        print(f"\n  ⚠️ PROBLEMA DETECTADO: Bits mudam após escrita!")
        print(f"     → PLC programa está modificando estes bits")
    else:
        print(f"\n  ✅ Comunicação parece funcionar corretamente")
    
    client.disconnect()
    print(f"\n  Desconectado do PLC.")
    print("█" * 60 + "\n")

if __name__ == "__main__":
    main()
