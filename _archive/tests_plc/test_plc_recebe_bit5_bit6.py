"""
Teste verificar se PLC está recebendo BIT5 e BIT6
Monitora o DB7000 em tempo real após escrever os bits
"""
import sys
import time

try:
    import snap7
    from snap7.util import get_bool, set_bool
except ImportError:
    print("❌ snap7 não disponível")
    sys.exit(1)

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
    print("❌ Falha ao conectar")
    sys.exit(1)

def read_bits(client):
    """Lê e retorna estado de todos os bits relevantes"""
    data = client.db_read(DB_NUMBER, 0, DB_SIZE)
    bit4 = get_bool(data, 0, 4)
    bit5 = get_bool(data, 0, 5)
    bit6 = get_bool(data, 0, 6)
    bit7 = get_bool(data, 0, 7)
    return bit4, bit5, bit6, bit7

def write_bits_atomic(client, bit5_val, bit6_val):
    """Escreve BIT5 e BIT6 atomicamente"""
    data = bytearray(client.db_read(DB_NUMBER, 0, DB_SIZE))
    set_bool(data, 0, 5, bit5_val)
    set_bool(data, 0, 6, bit6_val)
    client.db_write(DB_NUMBER, 0, data)

def monitor_realtime(client, duration_seconds=3):
    """Monitora bits em tempo real"""
    print(f"\n⏱️  Monitorando por {duration_seconds} segundos...")
    print(f"{'Tempo':>6} | BIT4 | BIT5 | BIT6 | BIT7")
    print("-" * 40)
    
    start = time.time()
    while (time.time() - start) < duration_seconds:
        elapsed_ms = int((time.time() - start) * 1000)
        b4, b5, b6, b7 = read_bits(client)
        print(f"{elapsed_ms:>5}ms | {int(b4):^4} | {int(b5):^4} | {int(b6):^4} | {int(b7):^4}")
        time.sleep(0.05)  # 50ms entre leituras

def main():
    print("=" * 70)
    print("  TESTE: PLC RECEBENDO BIT5/BIT6")
    print("=" * 70)
    
    client = connect()
    
    # Estado inicial
    print("\n📊 ESTADO INICIAL:")
    b4, b5, b6, b7 = read_bits(client)
    print(f"  BIT4={b4}  BIT5={b5}  BIT6={b6}  BIT7={b7}")
    
    # ====== TESTE 1: APROVADO (BIT5=TRUE, BIT6=FALSE) ======
    print("\n" + "=" * 70)
    print("  TESTE 1: ENVIANDO APROVADO (BIT5=TRUE, BIT6=FALSE)")
    print("=" * 70)
    
    input("\n>>> Pressione ENTER para enviar APROVADO...")
    
    print("\n✍️  Escrevendo: BIT5=TRUE, BIT6=FALSE")
    write_bits_atomic(client, True, False)
    print("✅ Escrita concluída")
    
    # Verificar imediatamente
    print("\n📸 Leitura imediata (5ms depois):")
    time.sleep(0.005)
    b4, b5, b6, b7 = read_bits(client)
    print(f"  BIT4={b4}  BIT5={b5}  BIT6={b6}  BIT7={b7}")
    
    if b5:
        print("  ✅ BIT5 = TRUE detectado!")
    else:
        print("  ❌ BIT5 = FALSE (zerado pelo PLC)")
    
    # Monitor em tempo real
    monitor_realtime(client, duration_seconds=5)
    
    print("\n📊 ESTADO FINAL DO TESTE 1:")
    b4, b5, b6, b7 = read_bits(client)
    print(f"  BIT4={b4}  BIT5={b5}  BIT6={b6}  BIT7={b7}")
    
    if b7:
        print("  ✅ PLC RESPONDEU COM BIT7=TRUE (acknowledge detectado!)")
    else:
        print("  ⚠️ BIT7=FALSE (PLC não enviou acknowledge)")
    
    # Limpar
    print("\n🧹 Limpando BIT5/BIT6...")
    write_bits_atomic(client, False, False)
    time.sleep(0.5)
    
    # ====== TESTE 2: REJEITADO (BIT5=FALSE, BIT6=TRUE) ======
    print("\n" + "=" * 70)
    print("  TESTE 2: ENVIANDO REJEITADO (BIT5=FALSE, BIT6=TRUE)")
    print("=" * 70)
    
    input("\n>>> Pressione ENTER para enviar REJEITADO...")
    
    print("\n✍️  Escrevendo: BIT5=FALSE, BIT6=TRUE")
    write_bits_atomic(client, False, True)
    print("✅ Escrita concluída")
    
    # Verificar imediatamente
    print("\n📸 Leitura imediata (5ms depois):")
    time.sleep(0.005)
    b4, b5, b6, b7 = read_bits(client)
    print(f"  BIT4={b4}  BIT5={b5}  BIT6={b6}  BIT7={b7}")
    
    if b6:
        print("  ✅ BIT6 = TRUE detectado!")
    else:
        print("  ❌ BIT6 = FALSE (zerado pelo PLC)")
    
    # Monitor em tempo real
    monitor_realtime(client, duration_seconds=5)
    
    print("\n📊 ESTADO FINAL DO TESTE 2:")
    b4, b5, b6, b7 = read_bits(client)
    print(f"  BIT4={b4}  BIT5={b5}  BIT6={b6}  BIT7={b7}")
    
    if b7:
        print("  ✅ PLC RESPONDEU COM BIT7=TRUE (acknowledge detectado!)")
    else:
        print("  ⚠️ BIT7=FALSE (PLC não enviou acknowledge)")
    
    # Limpar
    print("\n🧹 Limpando BIT5/BIT6...")
    write_bits_atomic(client, False, False)
    time.sleep(0.5)
    
    # ====== RESUMO ======
    print("\n" + "=" * 70)
    print("  RESUMO DOS TESTES")
    print("=" * 70)
    print("\n✅ Testes concluídos")
    print("📊 Você deve ter visto:")
    print("   • Se BIT5/BIT6 aparecem TRUE logo após escrever = PLC RECEBE")
    print("   • Se BIT7 muda para TRUE = PLC ESTÁ RESPONDENDO")
    print("   • Se bits são zerados rapidamente = PLC processa e limpa")
    print("\n💡 Se BIT7 nunca apareceu TRUE:")
    print("   → PLC precisa ser programado para setar BIT7 quando detectar BIT5/BIT6")
    print("=" * 70)
    
    client.disconnect()
    print("\n✅ Desconectado")

if __name__ == "__main__":
    main()
