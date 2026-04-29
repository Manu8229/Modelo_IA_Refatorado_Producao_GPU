"""
Teste de comparação: performance ANTES vs DEPOIS da otimização rembg.

Mede:
 - Tempo de sessão ONNX (criação vs reutilização)
 - Tempo de inferência rembg (com/sem sessão)
 - Tempo total pipeline (pipeline.run com imagem real)
"""

import time
import numpy as np
import cv2
import os

# ── Configurações ──────────────────────────────────────────────────
IMG_DIR = "data/images/gradient"
CONFIG_PATH = "config.yaml"
N_WARMUP = 1   # descartado
N_RUNS = 3     # média

def find_test_image():
    """Encontra uma imagem gradient real para teste."""
    for f in sorted(os.listdir(IMG_DIR)):
        if f.lower().endswith(('.png', '.jpg', '.bmp')):
            return os.path.join(IMG_DIR, f)
    return None


def benchmark_rembg_old_style():
    """Simula comportamento ANTES: remove() sem session (cria ONNX a cada chamada)."""
    from rembg import remove
    dummy = np.zeros((640, 640, 3), dtype=np.uint8)

    # Warmup
    _ = remove(dummy)

    times = []
    for _ in range(N_RUNS):
        t0 = time.perf_counter()
        _ = remove(dummy)  # Cria nova sessão internamente (u2net default)
        t1 = time.perf_counter()
        times.append(t1 - t0)
    return times


def benchmark_rembg_optimized():
    """Simula comportamento DEPOIS: session pré-carregada + u2netp."""
    from rembg import remove, new_session
    dummy = np.zeros((640, 640, 3), dtype=np.uint8)

    # Criar sessão UMA VEZ
    t_sess0 = time.perf_counter()
    session = new_session("u2netp")
    t_sess1 = time.perf_counter()
    sess_time = t_sess1 - t_sess0

    # Warmup
    _ = remove(dummy, session=session)

    times = []
    for _ in range(N_RUNS):
        t0 = time.perf_counter()
        _ = remove(dummy, session=session)
        t1 = time.perf_counter()
        times.append(t1 - t0)
    return times, sess_time


def benchmark_pipeline_old_style(img_path):
    """Simula pipeline ANTES: 2x remove() sem session."""
    from rembg import remove
    img = cv2.imread(img_path, cv2.IMREAD_GRAYSCALE)

    # Simular: 1) remover_fundo_rembg (sem session) + 2) _create_vis_gradient (sem session)
    # Warmup
    img_bgr = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    _ = remove(img_bgr)

    times = []
    for _ in range(N_RUNS):
        t0 = time.perf_counter()
        # 1ª chamada: detecção (remover_fundo_rembg)
        _ = remove(img_bgr)
        # 2ª chamada: visualização (_create_vis_gradient)
        _ = remove(img_bgr)
        t1 = time.perf_counter()
        times.append(t1 - t0)
    return times


def benchmark_pipeline_optimized(img_path):
    """Pipeline DEPOIS: 1x remove() com session u2netp, máscara reutilizada."""
    from rembg import remove, new_session
    img = cv2.imread(img_path, cv2.IMREAD_GRAYSCALE)

    # Criar sessão UMA VEZ (como load_pipeline faz)
    session = new_session("u2netp")
    img_bgr = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)

    # Warmup
    _ = remove(img_bgr, session=session)

    times = []
    for _ in range(N_RUNS):
        t0 = time.perf_counter()
        # Apenas 1 chamada (máscara reutilizada para visualização)
        _ = remove(img_bgr, session=session)
        t1 = time.perf_counter()
        times.append(t1 - t0)
    return times


def benchmark_full_pipeline(img_path):
    """Teste end-to-end: pipeline.run() com imagem real."""
    from pipeline import load_pipeline

    img = cv2.imread(img_path, cv2.IMREAD_GRAYSCALE)
    if img is None:
        print(f"ERRO: não conseguiu ler {img_path}")
        return []

    pipeline = load_pipeline(CONFIG_PATH)

    # Warmup
    _ = pipeline.run(None, img)

    times = []
    for _ in range(N_RUNS):
        t0 = time.perf_counter()
        result = pipeline.run(None, img)
        t1 = time.perf_counter()
        times.append(t1 - t0)
    return times


def fmt(times):
    """Formata lista de tempos em string."""
    if not times:
        return "N/A"
    avg = sum(times) / len(times)
    return f"{avg*1000:.0f} ms (min={min(times)*1000:.0f}, max={max(times)*1000:.0f})"


def main():
    print("=" * 70)
    print("  TESTE DE PERFORMANCE: ANTES vs DEPOIS DA OTIMIZAÇÃO")
    print("=" * 70)

    img_path = find_test_image()
    if img_path:
        print(f"\nImagem de teste: {os.path.basename(img_path)}")
    else:
        print("\n⚠️  Nenhuma imagem gradient encontrada, usando dummy 640x640")

    # ── Teste 1: rembg isolado ──
    print("\n" + "─" * 70)
    print("TESTE 1: rembg.remove() isolado (dummy 640x640)")
    print("─" * 70)

    print("\n  [ANTES] remove() SEM session (cria ONNX a cada chamada, modelo u2net)...")
    old_times = benchmark_rembg_old_style()
    old_avg = sum(old_times) / len(old_times)
    print(f"  Resultado: {fmt(old_times)}")

    print("\n  [DEPOIS] remove() COM session pré-carregada (modelo u2netp)...")
    new_times, sess_time = benchmark_rembg_optimized()
    new_avg = sum(new_times) / len(new_times)
    print(f"  Criação da sessão (uma vez): {sess_time*1000:.0f} ms")
    print(f"  Resultado: {fmt(new_times)}")

    pct1 = (1 - new_avg / old_avg) * 100 if old_avg > 0 else 0
    print(f"\n  ⚡ GANHO: {pct1:.0f}% mais rápido ({old_avg*1000:.0f} ms → {new_avg*1000:.0f} ms)")

    # ── Teste 2: Simulação de pipeline (2x vs 1x rembg) ──
    if img_path:
        print("\n" + "─" * 70)
        print("TESTE 2: pipeline rembg (imagem real)")
        print("─" * 70)

        print("\n  [ANTES] 2x remove() SEM session (detecção + visualização)...")
        old_pipe = benchmark_pipeline_old_style(img_path)
        old_pipe_avg = sum(old_pipe) / len(old_pipe)
        print(f"  Resultado: {fmt(old_pipe)}")

        print("\n  [DEPOIS] 1x remove() COM session (máscara reutilizada)...")
        new_pipe = benchmark_pipeline_optimized(img_path)
        new_pipe_avg = sum(new_pipe) / len(new_pipe)
        print(f"  Resultado: {fmt(new_pipe)}")

        pct2 = (1 - new_pipe_avg / old_pipe_avg) * 100 if old_pipe_avg > 0 else 0
        print(f"\n  ⚡ GANHO: {pct2:.0f}% mais rápido ({old_pipe_avg*1000:.0f} ms → {new_pipe_avg*1000:.0f} ms)")

    # ── Teste 3: Pipeline completa end-to-end ──
    if img_path:
        print("\n" + "─" * 70)
        print("TESTE 3: pipeline.run() completa end-to-end (YOLO + rembg + viz)")
        print("─" * 70)

        print("\n  [DEPOIS] pipeline.run() otimizada (session cached + 1x rembg)...")
        full_times = benchmark_full_pipeline(img_path)
        full_avg = sum(full_times) / len(full_times) if full_times else 0
        print(f"  Resultado: {fmt(full_times)}")
        if full_avg > 0:
            throughput = 1.0 / full_avg
            print(f"  Throughput: {throughput:.1f} peças/segundo")

    # ── Resumo ──
    print("\n" + "=" * 70)
    print("  RESUMO FINAL")
    print("=" * 70)
    print(f"""
  rembg isolado:
    ANTES:    {fmt(old_times)}
    DEPOIS:   {fmt(new_times)}
    GANHO:    {pct1:.0f}%
""")
    if img_path:
        print(f"""  Pipeline rembg (2x→1x):
    ANTES:    {fmt(old_pipe)}
    DEPOIS:   {fmt(new_pipe)}
    GANHO:    {pct2:.0f}%
""")
        if full_times:
            print(f"""  Pipeline completa (YOLO + rembg + viz):
    TEMPO:    {fmt(full_times)}
    THROUGHPUT: {1.0/(sum(full_times)/len(full_times)):.1f} peças/s
""")
    print("=" * 70)


if __name__ == "__main__":
    main()
