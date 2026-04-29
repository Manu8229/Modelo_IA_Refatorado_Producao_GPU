"""
Teste raw: seta BIT4=TRUE + BIT5=TRUE fixos (sem heartbeat)
e monitora se CLP envia BIT7=TRUE em 30s.
Depois testa BIT6 da mesma forma.
"""
import snap7
import time
from snap7.util import get_bool, set_bool

IP = '10.9.86.129'
DB = 7000

c = snap7.client.Client()
c.connect(IP, 0, 1)
print(f"Conectado: {IP}")

def monitor(label, b4, b5, b6, duracao=30):
    d = bytearray(c.db_read(DB, 0, 2))
    set_bool(d, 0, 4, b4)
    set_bool(d, 0, 5, b5)
    set_bool(d, 0, 6, b6)
    c.db_write(DB, 0, d)
    print(f"\n=== {label}: B4={int(b4)} B5={int(b5)} B6={int(b6)} 0x{d[0]:02X} ===")

    prev = None
    t0 = time.time()
    respondeu = False
    while time.time() - t0 < duracao:
        d = bytearray(c.db_read(DB, 0, 2))
        s = f"B4={int(get_bool(d,0,4))} B5={int(get_bool(d,0,5))} B6={int(get_bool(d,0,6))} B7={int(get_bool(d,0,7))} 0x{d[0]:02X}"
        if s != prev:
            print(f"  [{(time.time()-t0)*1000:7.1f}ms] {s}")
            prev = s
        if get_bool(d, 0, 7):
            print(f"  *** BIT7=TRUE em {(time.time()-t0)*1000:.0f}ms - CLP RESPONDEU! ***")
            respondeu = True
            break
        time.sleep(0.05)

    if not respondeu:
        print(f"  TIMEOUT {duracao}s — CLP NAO respondeu com BIT7")

    # Limpar bits resultado
    d = bytearray(c.db_read(DB, 0, 2))
    set_bool(d, 0, 5, False)
    set_bool(d, 0, 6, False)
    c.db_write(DB, 0, d)
    time.sleep(1)
    return respondeu

# Teste 1: BIT4 ESTÁVEL TRUE + BIT5=TRUE (APROVADO)
monitor("APROVADO - BIT4 fixo TRUE", b4=True, b5=True, b6=False, duracao=30)

# Teste 2: BIT4 ESTÁVEL TRUE + BIT6=TRUE (REJEITADO)  
monitor("REJEITADO - BIT4 fixo TRUE", b4=True, b5=False, b6=True, duracao=30)

c.disconnect()
print("\nFim dos testes.")
