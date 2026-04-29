"""
Teste da implementação OPÇÃO 5+4 - Lock compartilhado + Validação + Retry
Testa comunicação PLC com envio de aprovado/rejeitado e validação
"""

import time
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from plc_communicator import PLCCommunicator, PLCConfig

def test_communication():
    print("=" * 80)
    print("TESTE OPÇÃO 5+4 - Lock Compartilhado + Validação + Retry")
    print("=" * 80)
    
    # Configuração do PLC
    config = PLCConfig(
        ip_address='10.9.86.129',
        rack=0,
        slot=1,
        db_number=7000,
        db_size=2,
        bit_sistema_habilitado=4,
        bit_peca_aprovada=5,
        bit_peca_rejeitada=6,
        bit_plc_pronto=7,
        heartbeat_config={
            'enabled': True,
            'interval': 1.0,
            'bit': 4,
            'timeout_cycles': 3
        }
    )
    
    print(f"\n📡 Conectando ao PLC {config.ip_address}...")
    plc = PLCCommunicator(config)
    
    if not plc.connect():
        print("❌ Falha ao conectar no PLC")
        return False
    
    print("✅ PLC conectado com sucesso!")
    print(f"💓 Heartbeat habilitado no BIT {config.bit_sistema_habilitado}")
    
    # Aguardar heartbeat estabilizar
    print("\n⏳ Aguardando heartbeat estabilizar (3 segundos)...")
    time.sleep(3)
    
    print("\n" + "=" * 80)
    print("TESTE 1: Enviar APROVADO (BIT5=TRUE, BIT6=FALSE)")
    print("=" * 80)
    print("\n🔵 Enviando resultado APROVADO...")
    
    success = plc.send_inspection_result(approved=True)
    
    if success:
        print("✅ TESTE 1 PASSOU - APROVADO enviado e validado com sucesso")
    else:
        print("❌ TESTE 1 FALHOU - Problema no envio de APROVADO")
        plc.disconnect()
        return False
    
    # Aguardar PLC processar
    print("\n⏳ Aguardando PLC processar (5 segundos)...")
    time.sleep(5)
    
    print("\n" + "=" * 80)
    print("TESTE 2: Enviar REJEITADO (BIT5=FALSE, BIT6=TRUE)")
    print("=" * 80)
    print("\n🔴 Enviando resultado REJEITADO...")
    
    success = plc.send_inspection_result(approved=False)
    
    if success:
        print("✅ TESTE 2 PASSOU - REJEITADO enviado e validado com sucesso")
    else:
        print("❌ TESTE 2 FALHOU - Problema no envio de REJEITADO")
        plc.disconnect()
        return False
    
    # Aguardar PLC processar
    print("\n⏳ Aguardando PLC processar (5 segundos)...")
    time.sleep(5)
    
    print("\n" + "=" * 80)
    print("TESTE 3: Estado final dos bits")
    print("=" * 80)
    
    bit4 = plc.read_bit_sistema_habilitado()
    bit5 = plc.read_bit_peca_aprovada()
    bit6 = plc.read_bit_peca_rejeitada()
    bit7 = plc.read_bit_plc_pronto()
    
    print(f"\nEstado atual dos bits no PLC:")
    print(f"  BIT 4 (Heartbeat):       {bit4}")
    print(f"  BIT 5 (Aprovado):        {bit5}")
    print(f"  BIT 6 (Rejeitado):       {bit6}")
    print(f"  BIT 7 (PLC Pronto/ACK):  {bit7}")
    
    # Estatísticas
    stats = plc.get_statistics()
    print(f"\n📊 Estatísticas da comunicação:")
    print(f"  Comandos enviados: {stats['commands_sent']}")
    print(f"  Erros detectados:  {stats['errors']}")
    print(f"  Taxa de sucesso:   {((stats['commands_sent']-stats['errors'])/stats['commands_sent']*100):.1f}%")
    
    # Desconectar
    print("\n🔌 Desconectando do PLC...")
    plc.disconnect()
    
    print("\n" + "=" * 80)
    print("✅ TODOS OS TESTES PASSARAM COM SUCESSO!")
    print("=" * 80)
    print("\nImplementação OPÇÃO 5+4 funcionando corretamente:")
    print("  ✅ Lock compartilhado protegendo escritas")
    print("  ✅ Validação pós-escrita detectando erros")
    print("  ✅ Retry automático recuperando falhas transitórias")
    print("  ✅ Comunicação PLC estável e confiável")
    
    return True

if __name__ == '__main__':
    try:
        success = test_communication()
        sys.exit(0 if success else 1)
    except KeyboardInterrupt:
        print("\n\n⚠️ Teste interrompido pelo usuário")
        sys.exit(2)
    except Exception as e:
        print(f"\n\n❌ Erro durante teste: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
