"""
Teste de diagnóstico: monitora TODOS os bits do DB7000 em tempo real
para identificar o estado exato de cada bit e detectar qualquer mudança.
"""

import snap7
import time
from snap7.util import get_bool

# Configurações do PLC
PLC_IP = "10.9.86.129"
RACK = 0
SLOT = 1
DB_NUMBER = 7000

def read_all_bits(plc_client):
    """Lê todos os 2 bytes (16 bits) do DB7000"""
    try:
        data = plc_client.db_read(DB_NUMBER, 0, 2)
        
        # Extrair todos os bits dos 2 bytes
        bits = {}
        for byte_idx in range(2):
            for bit_idx in range(8):
                bit_number = byte_idx * 8 + bit_idx
                value = get_bool(data, byte_idx, bit_idx)
                bits[bit_number] = value
        
        return bits
    except Exception as e:
        print(f"❌ Erro lendo bits: {e}")
        return None

def format_bits(bits, highlight_bits=[4, 5, 6, 7]):
    """Formata bits para exibição, destacando os bits importantes"""
    if bits is None:
        return "❌ Erro de leitura"
    
    result = []
    for bit_num in range(16):
        value = bits[bit_num]
        symbol = "■" if value else "□"
        
        if bit_num in highlight_bits:
            # Bits importantes em destaque
            if bit_num == 4:
                result.append(f"BIT4(HEARTBEAT):{symbol}")
            elif bit_num == 5:
                result.append(f"BIT5(APROVADO):{symbol}")
            elif bit_num == 6:
                result.append(f"BIT6(REJEITADO):{symbol}")
            elif bit_num == 7:
                result.append(f"BIT7(ACK_PLC):{symbol}")
        else:
            result.append(f"B{bit_num}:{symbol}")
    
    return " | ".join(result)

def detect_changes(old_bits, new_bits):
    """Detecta e reporta mudanças nos bits"""
    if old_bits is None or new_bits is None:
        return []
    
    changes = []
    for bit_num in range(16):
        if old_bits[bit_num] != new_bits[bit_num]:
            old_val = "TRUE" if old_bits[bit_num] else "FALSE"
            new_val = "TRUE" if new_bits[bit_num] else "FALSE"
            
            bit_name = {
                4: "BIT4(HEARTBEAT)",
                5: "BIT5(APROVADO)",
                6: "BIT6(REJEITADO)",
                7: "BIT7(ACK_PLC)"
            }.get(bit_num, f"BIT{bit_num}")
            
            changes.append(f"  🔄 {bit_name}: {old_val} → {new_val}")
    
    return changes

def write_bit_atomic(plc_client, byte_idx, bit_idx, value):
    """Escreve um bit específico sem afetar outros bits"""
    try:
        # Lê o byte atual
        data = bytearray(plc_client.db_read(DB_NUMBER, byte_idx, 1))
        
        # Modifica apenas o bit desejado
        if value:
            data[0] |= (1 << bit_idx)  # Set bit
        else:
            data[0] &= ~(1 << bit_idx)  # Clear bit
        
        # Escreve de volta
        plc_client.db_write(DB_NUMBER, byte_idx, bytes(data))
        return True
    except Exception as e:
        print(f"❌ Erro escrevendo bit [{byte_idx}.{bit_idx}]: {e}")
        return False

def main():
    print("=" * 80)
    print("🔍 MONITOR DE BITS DB7000 - DIAGNÓSTICO COMPLETO")
    print("=" * 80)
    print(f"PLC: {PLC_IP}, Rack {RACK}, Slot {SLOT}, DB {DB_NUMBER}")
    print()
    
    # Conectar ao PLC
    plc_client = snap7.client.Client()
    
    try:
        print(f"🔌 Conectando ao PLC {PLC_IP}...")
        plc_client.connect(PLC_IP, RACK, SLOT)
        print("✅ Conectado com sucesso!")
        print()
        
        # Estado inicial
        print("📊 ESTADO INICIAL:")
        initial_bits = read_all_bits(plc_client)
        print(format_bits(initial_bits))
        print()
        
        # Perguntar ao usuário o que fazer
        print("OPÇÕES DE TESTE:")
        print("1 - Enviar BIT5=TRUE (peça aprovada) e monitorar")
        print("2 - Enviar BIT6=TRUE (peça rejeitada) e monitorar")
        print("3 - Apenas monitorar sem enviar nada")
        print("4 - Limpar todos os bits (BIT5, BIT6, BIT7)")
        
        # Usar opção 1 por padrão para testes automatizados
        import sys
        if len(sys.argv) > 1:
            choice = sys.argv[1]
            print(f"\nUsando opção de linha de comando: {choice}")
        else:
            choice = input("\nEscolha uma opção (1-4): ").strip()
        print()
        
        if choice == "1":
            print("📤 Enviando BIT5=TRUE (peça aprovada)...")
            if write_bit_atomic(plc_client, 0, 5, True):
                print("✅ BIT5 enviado com sucesso!")
            print()
        elif choice == "2":
            print("📤 Enviando BIT6=TRUE (peça rejeitada)...")
            if write_bit_atomic(plc_client, 0, 6, True):
                print("✅ BIT6 enviado com sucesso!")
            print()
        elif choice == "4":
            print("🧹 Limpando BIT5, BIT6, BIT7...")
            write_bit_atomic(plc_client, 0, 5, False)
            write_bit_atomic(plc_client, 0, 6, False)
            write_bit_atomic(plc_client, 0, 7, False)
            print("✅ Bits limpos!")
            print()
        
        # Monitoração contínua
        print("🔍 INICIANDO MONITORAMENTO CONTÍNUO (15 segundos)...")
        print("Observando mudanças em todos os bits a cada 200ms")
        print("-" * 80)
        
        previous_bits = read_all_bits(plc_client)
        start_time = time.time()
        monitor_duration = 15  # segundos
        poll_interval = 0.2  # 200ms
        
        change_count = 0
        
        while time.time() - start_time < monitor_duration:
            current_bits = read_all_bits(plc_client)
            elapsed = time.time() - start_time
            
            # Detectar mudanças
            changes = detect_changes(previous_bits, current_bits)
            
            if changes:
                change_count += 1
                print(f"\n[{elapsed:.1f}s] 🔔 MUDANÇAS DETECTADAS:")
                for change in changes:
                    print(change)
                print(f"Estado atual: {format_bits(current_bits)}")
            else:
                # Mostrar estado atual a cada 2 segundos mesmo sem mudança
                if int(elapsed) % 2 == 0 and elapsed - int(elapsed) < poll_interval:
                    print(f"[{elapsed:.1f}s] {format_bits(current_bits)}")
            
            previous_bits = current_bits
            time.sleep(poll_interval)
        
        print()
        print("-" * 80)
        print(f"✅ Monitoramento concluído! Total de mudanças detectadas: {change_count}")
        print()
        
        # Estado final
        print("📊 ESTADO FINAL:")
        final_bits = read_all_bits(plc_client)
        print(format_bits(final_bits))
        print()
        
        # Resumo BIT7
        bit7_initial = initial_bits[7] if initial_bits else None
        bit7_final = final_bits[7] if final_bits else None
        
        print("=" * 80)
        print("📋 RESUMO BIT7 (ACK DO PLC):")
        print(f"  Estado inicial: {'TRUE' if bit7_initial else 'FALSE'}")
        print(f"  Estado final: {'TRUE' if bit7_final else 'FALSE'}")
        
        if bit7_initial == bit7_final and not bit7_initial:
            print("  ⚠️ BIT7 permaneceu FALSE durante todo o teste!")
            print("  ❌ CONCLUSÃO: PLC não está setando BIT7 em resposta a BIT5/BIT6")
        elif bit7_final:
            print("  ✅ BIT7 está TRUE no final do teste!")
        
        print("=" * 80)
        
    except Exception as e:
        print(f"❌ Erro: {e}")
        import traceback
        traceback.print_exc()
    
    finally:
        if plc_client.get_connected():
            plc_client.disconnect()
            print("\n🔌 Desconectado do PLC")

if __name__ == "__main__":
    main()
