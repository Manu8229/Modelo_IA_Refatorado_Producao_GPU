"""
Diagnóstico direto: Lê DB7000 (2 bytes) e mostra TODOS os 16 bits.
Permite verificar se o PLC está realmente enviando BIT 7.
"""
import time
try:
    import snap7
    from snap7.util import get_bool
    SNAP7_OK = True
except ImportError:
    SNAP7_OK = False
    print("❌ snap7 não disponível")

# Configuração do PLC
IP = "10.9.86.129"
RACK = 0
SLOT = 1
DB_NUMBER = 7000
DB_SIZE = 2

def main():
    if not SNAP7_OK:
        return
    
    client = snap7.client.Client()
    print(f"Conectando ao PLC {IP} (rack={RACK}, slot={SLOT})...")
    
    try:
        client.connect(IP, RACK, SLOT)
        print(f"✅ Conectado ao PLC!")
    except Exception as e:
        print(f"❌ Falha ao conectar: {e}")
        return
    
    print(f"\nLendo DB{DB_NUMBER} ({DB_SIZE} bytes)...")
    print(f"{'='*60}")
    
    try:
        for ciclo in range(30):  # 30 leituras, 1 por segundo
            db_data = bytearray(client.db_read(DB_NUMBER, 0, DB_SIZE))
            
            # Mostrar bytes brutos
            raw_hex = ' '.join(f'{b:02X}' for b in db_data)
            raw_bin = ' '.join(f'{b:08b}' for b in db_data)
            
            print(f"\n--- Leitura #{ciclo+1} @ {time.strftime('%H:%M:%S')} ---")
            print(f"  Bytes brutos (HEX): {raw_hex}")
            print(f"  Bytes brutos (BIN): {raw_bin}")
            print()
            
            # Mostrar cada bit individualmente
            for byte_idx in range(DB_SIZE):
                for bit_idx in range(8):
                    bit_number = byte_idx * 8 + bit_idx
                    value = get_bool(db_data, byte_idx, bit_idx)
                    
                    # Identificar bits conhecidos
                    label = ""
                    if bit_number == 4:
                        label = " ← Sistema Habilitado (heartbeat)"
                    elif bit_number == 5:
                        label = " ← Peça Aprovada"
                    elif bit_number == 6:
                        label = " ← Peça Rejeitada"
                    elif bit_number == 7:
                        label = " ← PLC Pronto/ACK  ★★★"
                    
                    marker = "🟢 TRUE " if value else "⚫ FALSE"
                    print(f"  Byte {byte_idx}, Bit {bit_idx} (bit_number={bit_number:2d}): {marker}{label}")
            
            print(f"\n  Resumo rápido:")
            bit4 = get_bool(db_data, 0, 4)
            bit5 = get_bool(db_data, 0, 5)
            bit6 = get_bool(db_data, 0, 6)
            bit7 = get_bool(db_data, 0, 7)
            print(f"    BIT4 (Sistema):  {'TRUE' if bit4 else 'FALSE'}")
            print(f"    BIT5 (Aprovada): {'TRUE' if bit5 else 'FALSE'}")
            print(f"    BIT6 (Rejeitada):{'TRUE' if bit6 else 'FALSE'}")
            print(f"    BIT7 (ACK/PLC):  {'TRUE' if bit7 else 'FALSE'}  ★★★")
            
            time.sleep(1)
            
    except KeyboardInterrupt:
        print("\n\nInterrompido pelo usuário.")
    except Exception as e:
        print(f"\n❌ Erro: {e}")
    finally:
        client.disconnect()
        print("\n📡 Desconectado do PLC.")

if __name__ == "__main__":
    main()
