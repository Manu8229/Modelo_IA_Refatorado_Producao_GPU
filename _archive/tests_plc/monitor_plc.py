#!/usr/bin/env python3
"""Monitor em tempo real dos bits do DB7000"""
import snap7, time, sys
from snap7.util import get_bool

NOMES = {4: 'HEARTBEAT', 5: 'APROVADO', 6: 'REJEITADO', 7: 'ACK'}
DURACAO = int(sys.argv[1]) if len(sys.argv) > 1 else 20

c = snap7.client.Client()
c.connect('10.9.86.129', 0, 1)
print(f'Conectado. Monitorando {DURACAO}s...')
print(f'{"Hora":8s} | B0 B1 B2 B3 | B4 B5 B6 B7 | Evento')
print('-' * 62)

prev = None
start = time.time()
while time.time() - start < DURACAO:
    d = c.db_read(7000, 0, 2)
    bits = [get_bool(d, 0, i) for i in range(8)]
    if bits != prev:
        ts = time.strftime('%H:%M:%S')
        b = [int(x) for x in bits]
        eventos = []
        if prev:
            for i, nm in NOMES.items():
                if bits[i] != prev[i]:
                    seta = 'TRUE' if bits[i] else 'FALSE'
                    eventos.append(f'{nm}={seta}')
        linha = f'{ts} | {b[0]} {b[1]} {b[2]} {b[3]}  | {b[4]} {b[5]} {b[6]} {b[7]}  | {" ".join(eventos)}'
        print(linha)
        prev = bits
    time.sleep(0.010)

c.disconnect()
print('-' * 62)
print('Monitor encerrado.')
