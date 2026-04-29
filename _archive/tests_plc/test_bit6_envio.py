"""
Teste: BIT6 (REJEITADO) — confirmar que o PLC recebe o bit com exatidão.
Envia BIT6=TRUE UMA vez e lê de volta imediatamente para confirmar.
Heartbeat (BIT4) continua rodando normalmente durante o teste.
"""
import time
import snap7
from snap7.util import get_bool, set_bool

IP    = "10.9.86.129"
RACK  = 0
SLOT  = 1
DB    = 7000
SIZE  = 2

def ler_db():
    d = bytearray(c.db_read(DB, 0, SIZE))
    b4 = get_bool(d, 0, 4)
    b5 = get_bool(d, 0, 5)
    b6 = get_bool(d, 0, 6)
    b7 = get_bool(d, 0, 7)
    return d, b4, b5, b6, b7

c = snap7.client.Client()
c.connect(IP, RACK, SLOT)
print(f"Conectado ao PLC {IP}")

# --- Estado inicial ---
d, b4, b5, b6, b7 = ler_db()
print(f"\nEstado inicial: BIT4={b4} BIT5={b5} BIT6={b6} BIT7={b7}  (byte0=0x{d[0]:02X})")

# --- Limpar BIT5/BIT6 antes de começar ---
d, *_ = ler_db()
set_bool(d, 0, 5, False)
set_bool(d, 0, 6, False)
c.db_write(DB, 0, d)
time.sleep(0.1)
d, b4, b5, b6, b7 = ler_db()
print(f"Após limpeza:   BIT4={b4} BIT5={b5} BIT6={b6} BIT7={b7}  (byte0=0x{d[0]:02X})")

print("\n" + "="*55)
print("  ENVIANDO REJEIÇÃO (BIT6=TRUE, BIT5=FALSE) — 1x")
print("="*55)

t0 = time.time()

# Ler estado atual (preserva BIT4 do heartbeat)
d, *_ = ler_db()
byte0_antes = d[0]

# Escrever BIT5=FALSE, BIT6=TRUE (atômico — 1 write)
set_bool(d, 0, 5, False)
set_bool(d, 0, 6, True)
c.db_write(DB, 0, d)

t_escrita = (time.time() - t0) * 1000

# Ler de volta imediatamente
time.sleep(0.020)  # 20ms para prop
d2, b4, b5, b6, b7 = ler_db()
t_leitura = (time.time() - t0) * 1000

byte0_depois = d2[0]

print(f"\nByte0 antes da escrita : 0x{byte0_antes:02X}  ({byte0_antes:08b})")
print(f"Byte0 após escrita     : 0x{byte0_depois:02X}  ({byte0_depois:08b})")
print(f"\nResultado lido do PLC:")
print(f"  BIT4 (heartbeat)  = {b4}")
print(f"  BIT5 (aprovado)   = {b5}  (esperado: False)")
print(f"  BIT6 (rejeitado)  = {b6}  (esperado: True )")
print(f"  BIT7 (ACK do CLP) = {b7}")
print(f"\nTempo escrita: {t_escrita:.1f}ms")
print(f"Tempo leitura: {t_leitura:.1f}ms")

if b6 == True and b5 == False:
    print("\n✅ PASSOU — BIT6=TRUE confirmado no PLC (rejeição enviada corretamente)")
else:
    print(f"\n❌ FALHOU — BIT6={b6} BIT5={b5} (esperado BIT6=True BIT5=False)")

# Monitorar por 3s para ver se BIT7 sobe (CLP responde)
print("\nMonitorando BIT7 por 3 segundos (aguardando resposta do CLP)...")
t_mon = time.time()
bit7_recebido = False
while time.time() - t_mon < 3.0:
    d3, b4, b5, b6, b7 = ler_db()
    elapsed = (time.time() - t_mon) * 1000
    print(f"  [{elapsed:6.0f}ms] B4={int(b4)} B5={int(b5)} B6={int(b6)} B7={int(b7)}  byte0=0x{d3[0]:02X}")
    if b7:
        print(f"\n  ✅ BIT7=TRUE recebido do CLP em {elapsed:.0f}ms — CLP reconheceu a rejeição!")
        bit7_recebido = True
        break
    time.sleep(0.1)

if not bit7_recebido:
    print("\n  ℹ️  BIT7 não subiu em 3s — CLP não respondeu (ladder pode estar desabilitado)")

# Limpar ao sair
d, *_ = ler_db()
set_bool(d, 0, 5, False)
set_bool(d, 0, 6, False)
c.db_write(DB, 0, d)
c.disconnect()
print("\nLimpeza feita. Desconectado.")
