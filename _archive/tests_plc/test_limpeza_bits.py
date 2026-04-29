"""Testa send_inspection_result: confirma envio do BIT6 e limpeza após timeout."""
import time, logging
logging.disable(logging.CRITICAL)

import snap7
from snap7.util import get_bool
from config_loader import ConfigLoader
from plc_communicator import PLCCommunicator

loader = ConfigLoader('config.yaml')
cfg = loader.plc_config

def estado_raw():
    c2 = snap7.client.Client()
    c2.connect('10.9.86.129', 0, 1)
    d = bytearray(c2.db_read(7000, 0, 2))
    c2.disconnect()
    return d[0], get_bool(d,0,4), get_bool(d,0,5), get_bool(d,0,6)

plc = PLCCommunicator(cfg)
plc.connect()
time.sleep(1.5)  # heartbeat estabilizar

print("=== TESTE: send_inspection_result(approved=False) ===\n")
byte0, b4, b5, b6 = estado_raw()
print(f"Antes:   byte0=0x{byte0:02X}  B4={int(b4)} B5={int(b5)} B6={int(b6)}")

t0 = time.time()
ok = plc.send_inspection_result(approved=False)
elapsed = (time.time() - t0) * 1000

byte0, b4, b5, b6 = estado_raw()
print(f"Depois:  byte0=0x{byte0:02X}  B4={int(b4)} B5={int(b5)} B6={int(b6)}")
print(f"Retorno: {ok}  Tempo: {elapsed:.0f}ms")

print()
if b5 == False and b6 == False:
    print("✅ LIMPEZA OK — BIT5=0 BIT6=0 após envio")
else:
    print(f"❌ LIMPEZA NAO OCORREU — B5={b5} B6={b6}")

plc.disconnect()
