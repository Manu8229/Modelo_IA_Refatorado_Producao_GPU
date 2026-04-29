r"""tools/monitor_training.py

Monitor automático de treinamento YOLO - detecta travamentos e relança se necessário.

Uso:
  .\.venv\Scripts\python.exe tools\monitor_training.py --log-pattern "data/logs/train_5c_*.out.log" --timeout 300

Funcionalidades:
  - Monitora arquivo de log do treino (via pattern glob)
  - Detecta travamento (log sem atualização por N segundos)
  - Relança treino automaticamente se travar
  - Gera log de monitoramento em data/logs/monitor.log
"""

from __future__ import annotations

import argparse
import time
import subprocess
import sys
from pathlib import Path
from datetime import datetime
import signal
import psutil


class TrainingMonitor:
    def __init__(
        self,
        log_pattern: str,
        timeout_seconds: float,
        data_yaml: str,
        run_name_prefix: str,
        imgsz: int,
        batch: int,
        epochs: int,
        python_exe: str,
        train_script: str,
        monitor_log: str,
    ):
        self.log_pattern = log_pattern
        self.timeout = timeout_seconds
        self.data_yaml = data_yaml
        self.run_name_prefix = run_name_prefix
        self.imgsz = imgsz
        self.batch = batch
        self.epochs = epochs
        self.python_exe = python_exe
        self.train_script = train_script
        self.monitor_log = Path(monitor_log)
        self.monitor_log.parent.mkdir(parents=True, exist_ok=True)
        self.current_pid: int | None = None
        self.relaunch_count = 0
        self.running = True

    def log(self, msg: str) -> None:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] {msg}"
        print(line)
        with open(self.monitor_log, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def find_latest_log(self) -> Path | None:
        root = Path.cwd()
        candidates = list(root.glob(self.log_pattern))
        if not candidates:
            return None
        candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return candidates[0]

    def find_training_process(self) -> int | None:
        """Encontra PID do processo python.exe rodando train_yolo.py"""
        for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
            try:
                if proc.info['name'] in ('python.exe', 'pythonw.exe'):
                    cmdline = proc.info.get('cmdline') or []
                    cmdline_str = ' '.join(cmdline)
                    if 'train_yolo.py' in cmdline_str:
                        return proc.info['pid']
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return None

    def is_process_alive(self, pid: int) -> bool:
        try:
            proc = psutil.Process(pid)
            return proc.is_running()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return False

    def kill_process(self, pid: int) -> None:
        try:
            proc = psutil.Process(pid)
            proc.kill()
            self.log(f"Processo {pid} encerrado (kill)")
        except (psutil.NoSuchProcess, psutil.AccessDenied) as e:
            self.log(f"Erro ao encerrar processo {pid}: {e}")

    def launch_training(self) -> int | None:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        run_name = f"{self.run_name_prefix}_{ts}"
        log_dir = Path("data/logs")
        log_dir.mkdir(parents=True, exist_ok=True)
        stdout_log = log_dir / f"train_5c_{ts}.out.log"
        stderr_log = log_dir / f"train_5c_{ts}.err.log"

        cmd = [
            str(self.python_exe),
            str(self.train_script),
            "--data", str(self.data_yaml),
            "--name", run_name,
            "--imgsz", str(self.imgsz),
            "--batch", str(self.batch),
            "--epochs", str(self.epochs),
        ]

        self.log(f"Iniciando treino: run={run_name}")
        self.log(f"  stdout: {stdout_log}")
        self.log(f"  stderr: {stderr_log}")

        with open(stdout_log, "w") as out, open(stderr_log, "w") as err:
            proc = subprocess.Popen(cmd, stdout=out, stderr=err)

        time.sleep(2)
        if proc.poll() is None:
            self.log(f"✅ Treino iniciado com PID {proc.pid}")
            self.current_pid = proc.pid
            self.relaunch_count += 1
            return proc.pid
        else:
            self.log(f"❌ Treino encerrou imediatamente (exit code: {proc.returncode})")
            self.log(f"   Verifique stderr: {stderr_log}")
            return None

    def monitor_loop(self) -> None:
        self.log("🔍 Monitor iniciado")
        self.log(f"   Timeout: {self.timeout}s")
        self.log(f"   Log pattern: {self.log_pattern}")

        # Detectar se já existe um treino rodando
        existing_pid = self.find_training_process()
        if existing_pid:
            self.log(f"✅ Treino já em execução detectado: PID {existing_pid}")
            self.current_pid = existing_pid
        else:
            self.log("⚠️ Nenhum treino ativo detectado. Aguardando log ou iniciando...")
            pid = self.launch_training()
            if not pid:
                self.log("❌ Falha ao iniciar treino. Monitor encerrando.")
                return

        last_check_time = time.time()
        last_log_mtime: float | None = None

        while self.running:
            try:
                time.sleep(10)  # check a cada 10s

                # 1. Verificar se processo ainda está vivo
                if self.current_pid and not self.is_process_alive(self.current_pid):
                    self.log(f"⚠️ Processo {self.current_pid} não está mais rodando.")
                    # Dar tempo para escrever log final
                    time.sleep(3)
                    log_file = self.find_latest_log()
                    if log_file:
                        # Verificar se finalizou ou travou
                        content = log_file.read_text(encoding="utf-8", errors="ignore")
                        if "Training complete" in content or "100/100" in content[-2000:]:
                            self.log("✅ Treino completado com sucesso!")
                            self.running = False
                            break
                        else:
                            self.log("❌ Treino encerrou antes de completar. Relançando...")
                            self.current_pid = None
                            pid = self.launch_training()
                            if not pid:
                                self.log("❌ Falha ao relançar. Monitor pausado.")
                                time.sleep(60)
                                continue
                    else:
                        self.log("❌ Log não encontrado. Relançando...")
                        self.current_pid = None
                        pid = self.launch_training()
                        if not pid:
                            time.sleep(60)
                            continue
                    last_log_mtime = None
                    continue

                # 2. Verificar se log está sendo atualizado
                log_file = self.find_latest_log()
                if not log_file:
                    self.log("⚠️ Nenhum arquivo de log encontrado (pattern não bateu).")
                    time.sleep(30)
                    continue

                current_mtime = log_file.stat().st_mtime
                if last_log_mtime is None:
                    last_log_mtime = current_mtime
                    self.log(f"📄 Monitorando: {log_file.name}")
                    last_check_time = time.time()
                    continue

                # Calcular tempo desde última atualização
                time_since_update = time.time() - current_mtime
                if current_mtime > last_log_mtime:
                    # Log foi atualizado
                    last_log_mtime = current_mtime
                    last_check_time = time.time()
                    # Ler progresso
                    try:
                        tail = log_file.read_text(encoding="utf-8", errors="ignore")[-500:]
                        lines = [l for l in tail.split('\n') if '/100' in l and 'Epoch' in l]
                        if lines:
                            progress = lines[-1].strip()[:80]
                            self.log(f"📊 Progresso: {progress}")
                    except Exception:
                        pass
                else:
                    # Log não atualizou
                    if time_since_update > self.timeout:
                        self.log(f"⚠️ Log sem atualização há {time_since_update:.0f}s (timeout: {self.timeout}s)")
                        self.log(f"   Detectado travamento. Relançando treino...")
                        if self.current_pid:
                            self.kill_process(self.current_pid)
                        self.current_pid = None
                        time.sleep(2)
                        pid = self.launch_training()
                        if not pid:
                            self.log("❌ Falha ao relançar após travamento. Aguardando 60s...")
                            time.sleep(60)
                            continue
                        last_log_mtime = None
                        last_check_time = time.time()

            except KeyboardInterrupt:
                self.log("🛑 Monitor interrompido pelo usuário")
                self.running = False
                break
            except Exception as e:
                self.log(f"❌ Erro no loop: {e}")
                time.sleep(30)

        self.log(f"🏁 Monitor encerrado. Total de relançamentos: {self.relaunch_count}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Monitor automático de treinamento YOLO")
    parser.add_argument("--log-pattern", default="data/logs/train_5c_*.out.log", help="Pattern glob para logs")
    parser.add_argument("--timeout", type=float, default=300, help="Timeout em segundos (padrão: 300=5min)")
    parser.add_argument("--data", default="dataset_5c/data.yaml", help="Caminho para data.yaml")
    parser.add_argument("--run-prefix", default="yolo_defeitos_5c", help="Prefixo do run")
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--batch", type=int, default=2)
    parser.add_argument("--epochs", type=int, default=100)
    parser.add_argument("--python", default=".venv/Scripts/python.exe", help="Caminho do python.exe")
    parser.add_argument("--train-script", default="train_yolo.py", help="Script de treino")
    parser.add_argument("--monitor-log", default="data/logs/monitor.log", help="Log do monitor")
    args = parser.parse_args()

    root = Path.cwd()
    python_exe = (root / args.python).resolve()
    train_script = (root / args.train_script).resolve()
    data_yaml = (root / args.data).resolve()

    if not python_exe.exists():
        print(f"❌ Python não encontrado: {python_exe}")
        return 2
    if not train_script.exists():
        print(f"❌ Script de treino não encontrado: {train_script}")
        return 2
    if not data_yaml.exists():
        print(f"❌ data.yaml não encontrado: {data_yaml}")
        return 2

    monitor = TrainingMonitor(
        log_pattern=args.log_pattern,
        timeout_seconds=args.timeout,
        data_yaml=str(data_yaml),
        run_name_prefix=args.run_prefix,
        imgsz=args.imgsz,
        batch=args.batch,
        epochs=args.epochs,
        python_exe=str(python_exe),
        train_script=str(train_script),
        monitor_log=args.monitor_log,
    )

    def signal_handler(sig, frame):
        monitor.log("🛑 SIGINT/SIGTERM recebido - encerrando monitor")
        monitor.running = False

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    monitor.monitor_loop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
