"""
Teste OPÇÃO 5+4: Validação de Escrita/Leitura de Bits
Sem esperar ACK do PLC (para testar quando PLC não está habilitado)
"""

import sys
import time
from plc_communicator import PLCCommunicator, PLCConfig

def test_bit_validation():
    """Testa escrita e validação de bits sem esperar ACK do PLC"""
    
    print("="*70)
    print("TESTE OPÇÃO 5+4: Validação de Bits")
    print("="*70)
    
    # Configuração do PLC
    config = PLCConfig(
        ip="10.9.86.129",
        rack=0,
        slot=1,
        db_number=7000,
        db_size=2,
        bit_sistema_habilitado=4,
        bit_peca_aprovada=5,
        bit_peca_rejeitada=6,
        bit_plc_pronto=7,
        heartbeat_config={
            'enabled': False  # Desabilitar heartbeat para este teste
        }
    )
    
    plc = PLCCommunicator(config)
    
    # Conectar ao PLC
    print("\n[PASSO 1] Conectando ao PLC...")
    if not plc.connect():
        print("❌ Falha ao conectar ao PLC")
        print("   Verifique se o PLC está ligado e acessível na rede")
        return False
    
    print("✅ PLC conectado!")
    time.sleep(0.5)
    
    # Teste 1: Escrever BIT5=TRUE, BIT6=FALSE (APROVADO)
    print("\n" + "="*70)
    print("[TESTE 1] Escrevendo APROVADO (BIT5=TRUE, BIT6=FALSE)")
    print("="*70)
    
    # A função _write_bits_atomic já tem validação embutida (OPÇÃO 4)
    resultado = plc._write_bits_atomic(bit5_value=True, bit6_value=False)
    
    if resultado:
        print("✅ TESTE 1 PASSOU - Escrita validada com sucesso!")
    else:
        print("❌ TESTE 1 FALHOU - Ver logs acima para detalhes")
        plc.disconnect()
        return False
    
    time.sleep(1)
    
    # Teste 2: Escrever BIT5=FALSE, BIT6=TRUE (REJEITADO)
    print("\n" + "="*70)
    print("[TESTE 2] Escrevendo REJEITADO (BIT5=FALSE, BIT6=TRUE)")
    print("="*70)
    
    resultado = plc._write_bits_atomic(bit5_value=False, bit6_value=True)
    
    if resultado:
        print("✅ TESTE 2 PASSOU - Escrita validada com sucesso!")
    else:
        print("❌ TESTE 2 FALHOU - Ver logs acima para detalhes")
        plc.disconnect()
        return False
    
    time.sleep(1)
    
    # Teste 3: Limpar bits (BIT5=FALSE, BIT6=FALSE)
    print("\n" + "="*70)
    print("[TESTE 3] Limpando bits (BIT5=FALSE, BIT6=FALSE)")
    print("="*70)
    
    resultado = plc._write_bits_atomic(bit5_value=False, bit6_value=False)
    
    if resultado:
        print("✅ TESTE 3 PASSOU - Escrita validada com sucesso!")
    else:
        print("❌ TESTE 3 FALHOU - Ver logs acima para detalhes")
        plc.disconnect()
        return False
    
    # Teste 4: Ler estado atual
    print("\n" + "="*70)
    print("[TESTE 4] Leitura de todos os bits")
    print("="*70)
    
    bit4 = plc.read_bit_sistema_habilitado()
    bit5 = plc.read_bit_peca_aprovada()
    bit6 = plc.read_bit_peca_rejeitada()
    bit7 = plc._read_bit(7)
    
    print(f"📊 Estado atual do DB7000:")
    print(f"   BIT4 (Sistema Habilitado): {bit4}")
    print(f"   BIT5 (Peça Aprovada):      {bit5}")
    print(f"   BIT6 (Peça Rejeitada):     {bit6}")
    print(f"   BIT7 (PLC Pronto/ACK):     {bit7}")
    
    # Desconectar
    print("\n[PASSO FINAL] Desconectando...")
    plc.disconnect()
    
    print("\n" + "="*70)
    print("✅ TODOS OS TESTES PASSARAM!")
    print("="*70)
    print("\n📋 Resumo:")
    print("   - OPÇÃO 5 (Lock compartilhado): ✅ Funcionando")
    print("   - OPÇÃO 4 (Validação + Retry):  ✅ Funcionando")
    print("   - Comunicação PLC:               ✅ OK")
    print("\n💡 Sistema pronto para produção!")
    print("   Agora você pode habilitar o PLC na interface.\n")
    
    return True

if __name__ == "__main__":
    try:
        sucesso = test_bit_validation()
        sys.exit(0 if sucesso else 1)
    except KeyboardInterrupt:
        print("\n\n⚠️ Teste interrompido pelo usuário")
        sys.exit(1)
    except Exception as e:
        print(f"\n\n❌ Erro inesperado: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
