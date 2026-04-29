import snap7
from snap7.util import get_bool, set_bool
import time

PLC_IP = '10.9.86.129'
RACK = 0
SLOT = 1
DB = 7000

c = snap7.client.Client()
c.connect(PLC_IP, RACK, SLOT)

# Lê estado inicial
d = bytearray(c.db_read(DB, 0, 2))
print(f'ANTES: byte0=0x{d[0]:02X} BIT4={get_bool(d,0,4)} BIT5={get_bool(d,0,5)} BIT6={get_bool(d,0,6)}')

# Escreve BIT6=TRUE, BIT5=FALSE (rejeitado)
set_bool(d, 0, 5, False)
set_bool(d, 0, 6, True)
c.db_write(DB, 0, d)
time.sleep(0.1)

# Lê estado após escrita
d2 = bytearray(c.db_read(DB, 0, 2))
print(f'ENVIADO: byte0=0x{d2[0]:02X} BIT4={get_bool(d2,0,4)} BIT5={get_bool(d2,0,5)} BIT6={get_bool(d2,0,6)}')

c.disconnect()
print('Teste concluído. Verifique o DB7000 no PLC: BIT6 deve estar TRUE.')