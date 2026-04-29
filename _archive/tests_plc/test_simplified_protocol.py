"""Teste do protocolo simplificado (5 passos) com workaround de ACK implicito."""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from plc_communicator import PLCCommunicator, PLCConfig
from config_loader import ConfigLoader
import time

def test_simplified_protocol():
    print("=" * 80)
    print("TESTE DO PROTOCOLO SIMPLIFICADO (5 PASSOS)")
    print("=" * 80)
    print()
    
    # Criar config PLC manualmente
    plc_config = PLCConfig(
        ip_address="10.9.86.129",
        rack=0,
        slot=1,
        db_number=7000,
        db_size=2,
        heartbeat_config={'enabled': True, 'interval_ms': 1000}
    )
    plc_config.bit_sistema_habilitado = 4
    plc_config.bit_peca_aprovada = 5
    plc_config.bit_peca_rejeitada = 6
    plc_config.bit_plc_pronto = 7
    
    plc_comm = PLCCommunicator(plc_config)
    
    try:
        print(f"[PLC] Conectando ao PLC {plc_config.ip_address}...")
        if not plc_comm.connect():
            print("[ERRO] Falha ao conectar")
            return False
        
        print("[OK] Conectado!")
        print()
        
        # Heartbeat sempre habilitado neste teste
        print("[HEARTBEAT] Aguardando estabilizar (2s)...")
        time.sleep(2)
        print()
        
        print("[ESTADO INICIAL]")
        print(f"  BIT4: {plc_comm.read_bit_sistema_habilitado()}")
        print(f"  BIT5: {plc_comm.read_bit_peca_aprovada()}")
        print(f"  BIT6: {plc_comm.read_bit_peca_rejeitada()}")
        print(f"  BIT7: {plc_comm.read_bit_plc_pronto()}")
        print()
        
        print("[TESTE 1] Enviando resultado APROVADO")
        print("-" * 80)
        start_time = time.time()
        
        success = plc_comm.send_inspection_result(approved=True)
        
        elapsed = (time.time() - start_time) * 1000
        print("-" * 80)
        
        if success:
            print(f"[OK] TESTE 1 PASSOU! Tempo: {elapsed:.0f}ms")
        else:
            print(f"[ERRO] TESTE 1 FALHOU! Tempo: {elapsed:.0f}ms")
        print()
        
        print("[WAIT] Aguardando 2 segundos...")
        time.sleep(2)
        print()
        
        print("[TESTE 2] Enviando resultado REJEITADO")
        print("-" * 80)
        start_time = time.time()
        
        success2 = plc_comm.send_inspection_result(approved=False)
        
        elapsed2 = (time.time() - start_time) * 1000
        print("-" * 80)
        
        if success2:
            print(f"[OK] TESTE 2 PASSOU! Tempo: {elapsed2:.0f}ms")
        else:
            print(f"[ERRO] TESTE 2 FALHOU! Tempo: {elapsed2:.0f}ms")
        print()
        
        print("[ESTADO FINAL]")
        print(f"  BIT4: {plc_comm.read_bit_sistema_habilitado()}")
        print(f"  BIT5: {plc_comm.read_bit_peca_aprovada ()}")
        print(f"  BIT6: {plc_comm.read_bit_peca_rejeitada()}")
        print(f"  BIT7: {plc_comm.read_bit_plc_pronto()}")
        print()
        
        print("=" * 80)
        print("RESUMO")
        print("=" * 80)
        t1 = "PASSOU" if success else "FALHOU"
        t2 = "PASSOU" if success2 else "FALHOU"
        print(f"  Teste 1: {t1} ({elapsed:.0f}ms)")
        print(f"  Teste 2: {t2} ({elapsed2:.0f}ms)")
        print()
        
        if success and success2:
            print("[SUCESSO] Todos os testes passaram!")
            return True
        else:
            print("[ERRO] Alguns testes falharam")
            return False
        
    except KeyboardInterrupt:
        print("\n[AVISO] Interrompido")
        return False
    
    except Exception as e:
        print(f"\n[ERRO] {e}")
        import traceback
        traceback.print_exc()
        return False
    
    finally:
        print("\n[PLC] Desconectando...")
        plc_comm.disconnect()
        print("[OK] Desconectado")

if __name__ == "__main__":
    success = test_simplified_protocol()
    sys.exit(0 if success else 1)
