"""
NetworkFileWatcher - Monitoramento de Pastas de Rede
Monitora pastas STD e TST para novas imagens e processa automaticamente
"""

import os
import time
import threading
from collections import OrderedDict
from pathlib import Path
from typing import List, Dict, Callable, Optional, Set
import logging
from datetime import datetime

logger = logging.getLogger(__name__)


class _BoundedSet:
    """Conjunto FIFO de tamanho limitado.

    Compatível com a API de set() usada pelo watcher (`add`, `in`, `len`,
    `clear`). Quando atinge o tamanho máximo, descarta os itens mais antigos
    (FIFO). Evita crescimento ilimitado em produção contínua (24/7).
    """

    __slots__ = ("_od", "_max")

    def __init__(self, maxlen: int):
        self._od: "OrderedDict[str, None]" = OrderedDict()
        self._max = maxlen

    def add(self, item: str) -> None:
        if item in self._od:
            self._od.move_to_end(item)
            return
        self._od[item] = None
        while len(self._od) > self._max:
            self._od.popitem(last=False)

    def __contains__(self, item: object) -> bool:
        return item in self._od

    def __len__(self) -> int:
        return len(self._od)

    def clear(self) -> None:
        self._od.clear()

class NetworkFileWatcher:
    """Monitora pastas de rede para novas imagens"""
    
    def __init__(self, 
                 std_folder: str,
                 tst_folder: str,
                 poll_interval: float = 1.0,
                 supported_extensions: List[str] = None):
        """
        Inicializa o monitor de arquivos de rede
        
        Args:
            std_folder: Caminho para pasta STD
            tst_folder: Caminho para pasta TST
            poll_interval: Intervalo de verificação em segundos
            supported_extensions: Extensões de arquivo suportadas
        """
        self.std_folder = Path(std_folder)
        self.tst_folder = Path(tst_folder)
        self.poll_interval = poll_interval
        self.supported_extensions = supported_extensions or ['.jpg', '.jpeg', '.png', '.bmp', '.tiff']
        
        # Estado do monitor
        self._running = False
        self._monitor_thread: Optional[threading.Thread] = None
        
        # Arquivos já processados (evita reprocessamento)
        # Bounded para impedir crescimento ilimitado em produção contínua.
        # 50.000 itens cobre ~14h a 1 imagem/seg.
        self._processed_files: _BoundedSet = _BoundedSet(maxlen=50000)
        # Arquivos pendentes (detectados mas ainda sendo escritos)
        self._pending_files: Dict[str, Path] = {}
        
        # Callbacks para eventos
        self._on_new_file_callback: Optional[Callable] = None
        self._on_error_callback: Optional[Callable] = None
        
        # Estatísticas
        self._statistics = {
            'files_detected': 0,
            'files_processed': 0,
            'errors': 0,
            'start_time': time.time()
        }
        
        logger.info(f"📁 Monitor criado para:")
        logger.info(f"   STD: {self.std_folder}")
        logger.info(f"   TST: {self.tst_folder}")
    
    def set_on_new_file_callback(self, callback: Callable[[Path, str], None]):
        """
        Define callback para quando um novo arquivo é detectado
        
        Args:
            callback: Função(file_path, folder_type) a ser chamada
        """
        self._on_new_file_callback = callback
        logger.info("📞 Callback de novo arquivo configurado")
    
    def set_on_error_callback(self, callback: Callable[[str], None]):
        """
        Define callback para quando ocorre um erro
        
        Args:
            callback: Função(error_message) a ser chamada
        """
        self._on_error_callback = callback
        logger.info("📞 Callback de erro configurado")
    
    def start_monitoring(self) -> bool:
        """Inicia o monitoramento das pastas"""
        if self._running:
            logger.warning("⚠️ Monitor já está em execução")
            return False
        
        # Verificar se pastas existem
        if not self._check_folders():
            logger.error("❌ Erro na verificação de pastas")
            return False
        
        self._running = True
        self._monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._monitor_thread.start()
        
        logger.info("🚀 Monitoramento de pastas iniciado")
        logger.info("📋 Indexação de arquivos existentes em andamento (em background)...")
        return True
    
    def _index_existing_files(self):
        """Indexa todos os arquivos existentes para serem ignorados"""
        existing_count = 0
        
        for folder, folder_name in [(self.std_folder, "STD"), (self.tst_folder, "TST")]:
            try:
                if not folder.exists():
                    continue
                
                for file_path in folder.iterdir():
                    if not self._running:  # Parar se monitoramento foi interrompido
                        return
                    
                    try:
                        if (file_path.is_file() and 
                            file_path.suffix.lower() in self.supported_extensions):
                            file_key = f"{folder_name}:{file_path.name}"
                            self._processed_files.add(file_key)
                            existing_count += 1
                    except Exception:
                        # Ignorar erros em arquivos individuais
                        pass
            except Exception as e:
                logger.error(f"❌ Erro indexando pasta {folder_name}: {e}")
        
        logger.info(f"✅ {existing_count} arquivos existentes marcados (serão ignorados)")
        logger.info("🔍 Aguardando novos arquivos...")
    
    def stop_monitoring(self) -> bool:
        """Para o monitoramento das pastas"""
        if not self._running:
            logger.warning("⚠️ Monitor não está em execução")
            return False
        
        self._running = False
        
        if self._monitor_thread and self._monitor_thread.is_alive():
            self._monitor_thread.join(timeout=5)
        
        logger.info("⏹️ Monitoramento de pastas parado")
        return True
    
    def _check_folders(self) -> bool:
        """Verifica se as pastas estão acessíveis"""
        folders_ok = True
        
        for folder, name in [(self.std_folder, "STD"), (self.tst_folder, "TST")]:
            try:
                if folder.exists() and folder.is_dir():
                    logger.info(f"✅ Pasta {name} acessível: {folder}")
                else:
                    logger.warning(f"⚠️ Pasta {name} não acessível: {folder}")
                    folders_ok = False
            except Exception as e:
                logger.error(f"❌ Erro verificando pasta {name}: {e}")
                folders_ok = False
                if self._on_error_callback:
                    self._on_error_callback(f"Erro verificando pasta {name}: {e}")
        
        return folders_ok
    
    def _monitor_loop(self):
        """Loop principal de monitoramento"""
        logger.info("🔄 Loop de monitoramento iniciado")
        
        # Indexar arquivos existentes primeiro (em background)
        self._index_existing_files()
        
        while self._running:
            try:
                # Verificar pasta STD
                self._check_folder_for_new_files(self.std_folder, "STD")
                
                # Verificar pasta TST
                self._check_folder_for_new_files(self.tst_folder, "TST")
                
                # Aguardar próximo ciclo
                time.sleep(self.poll_interval)
                
            except Exception as e:
                logger.error(f"❌ Erro no loop de monitoramento: {e}")
                self._statistics['errors'] += 1
                if self._on_error_callback:
                    self._on_error_callback(f"Erro no monitoramento: {e}")
                time.sleep(5)  # Aguardar mais tempo em caso de erro
        
        logger.info("🛑 Loop de monitoramento finalizado")
    
    def _check_folder_for_new_files(self, folder: Path, folder_type: str):
        """Verifica uma pasta específica por novos arquivos.

        Usa dois conjuntos para evitar detecções duplicadas:
        - _processed_files: arquivos já notificados (definitivo)
        - _pending_files: arquivos detectados mas ainda sendo escritos
          (aguardam _is_file_ready antes de notificar)
        """
        try:
            if not folder.exists():
                return

            # Listar arquivos suportados
            for file_path in folder.iterdir():
                if (file_path.is_file() and
                    file_path.suffix.lower() in self.supported_extensions):

                    file_key = f"{folder_type}:{file_path.name}"

                    # Já processado ou já pendente — ignorar
                    if file_key in self._processed_files:
                        continue
                    if file_key in self._pending_files:
                        continue

                    # Marcar como pendente IMEDIATAMENTE (evita duplicatas)
                    self._pending_files[file_key] = file_path

            # Processar arquivos pendentes que já estão prontos
            ready_keys = []
            for file_key, file_path in list(self._pending_files.items()):
                # Somente processar pendentes desta pasta
                if not file_key.startswith(f"{folder_type}:"):
                    continue

                if self._is_file_ready(file_path):
                    ready_keys.append(file_key)
                    self._processed_files.add(file_key)
                    self._statistics['files_detected'] += 1

                    logger.info(
                        f"🆕 NOVO arquivo detectado: "
                        f"{file_path.name} ({folder_type})"
                    )

                    # Chamar callback
                    if self._on_new_file_callback:
                        try:
                            self._on_new_file_callback(file_path, folder_type)
                            self._statistics['files_processed'] += 1
                        except Exception as e:
                            logger.error(f"❌ Erro no callback: {e}")
                            if self._on_error_callback:
                                self._on_error_callback(
                                    f"Erro processando {file_path.name}: {e}"
                                )

            # Remover pendentes processados
            for key in ready_keys:
                self._pending_files.pop(key, None)

        except Exception as e:
            logger.error(f"❌ Erro verificando pasta {folder}: {e}")
            self._statistics['errors'] += 1
    
    def _is_file_ready(self, file_path: Path) -> bool:
        """
        Verifica se o arquivo está pronto para ser processado
        (não está sendo escrito).

        Combina três sinais:
        1. Arquivo abre para leitura (não está com lock exclusivo).
        2. Tamanho estável entre duas leituras (separadas por 50 ms).
        3. mtime estável e com pelo menos 100 ms de "idade" — protege contra
           gravações longas em pastas de rede onde o tamanho pode ficar
           momentaneamente estável entre flushes.
        """
        try:
            # 1) Verificar se o arquivo pode ser aberto (sem lock exclusivo)
            with open(file_path, 'rb') as f:
                f.read(1)

            # 2/3) Snapshot inicial de tamanho + mtime
            stat1 = file_path.stat()
            initial_size = stat1.st_size
            initial_mtime = stat1.st_mtime
            time.sleep(0.05)
            stat2 = file_path.stat()
            final_size = stat2.st_size
            final_mtime = stat2.st_mtime

            if initial_size == 0:
                return False
            if initial_size != final_size:
                return False
            if initial_mtime != final_mtime:
                return False
            # Garantir que terminou há pelo menos 100 ms (evita pegar arquivo
            # ainda sendo gravado em pastas de rede lentas).
            if (time.time() - final_mtime) < 0.1:
                return False
            return True

        except (PermissionError, OSError):
            # Arquivo ainda está sendo escrito
            return False
        except Exception as e:
            logger.warning(f"⚠️ Erro verificando arquivo {file_path.name}: {e}")
            return False
    
    def get_statistics(self) -> Dict:
        """Retorna estatísticas do monitoramento"""
        uptime = time.time() - self._statistics['start_time']
        
        return {
            'running': self._running,
            'uptime_hours': uptime / 3600,
            'files_detected': self._statistics['files_detected'],
            'files_processed': self._statistics['files_processed'],
            'errors': self._statistics['errors'],
            'processed_files_count': len(self._processed_files),
            'folders': {
                'std_accessible': self.std_folder.exists() if self.std_folder else False,
                'tst_accessible': self.tst_folder.exists() if self.tst_folder else False,
                'std_path': str(self.std_folder),
                'tst_path': str(self.tst_folder)
            }
        }
    
    def clear_processed_files_cache(self):
        """Limpa o cache de arquivos processados"""
        count = len(self._processed_files)
        self._processed_files.clear()
        logger.info(f"🧹 Cache limpo: {count} arquivos removidos")
    
    def force_scan(self) -> Dict[str, List[str]]:
        """
        Força uma varredura imediata das pastas
        Retorna dicionário com arquivos encontrados
        """
        found_files = {'STD': [], 'TST': []}
        
        try:
            # Verificar pasta STD
            if self.std_folder.exists():
                for file_path in self.std_folder.iterdir():
                    if (file_path.is_file() and 
                        file_path.suffix.lower() in self.supported_extensions):
                        found_files['STD'].append(file_path.name)
            
            # Verificar pasta TST
            if self.tst_folder.exists():
                for file_path in self.tst_folder.iterdir():
                    if (file_path.is_file() and 
                        file_path.suffix.lower() in self.supported_extensions):
                        found_files['TST'].append(file_path.name)
                        
            logger.info(f"🔍 Varredura forçada: {len(found_files['STD'])} STD, {len(found_files['TST'])} TST")
            
        except Exception as e:
            logger.error(f"❌ Erro na varredura forçada: {e}")
            if self._on_error_callback:
                self._on_error_callback(f"Erro na varredura: {e}")
        
        return found_files
    
    def is_running(self) -> bool:
        """Verifica se o monitor está em execução"""
        return self._running
    
    def get_folder_status(self) -> Dict[str, bool]:
        """Retorna status de acessibilidade das pastas"""
        return {
            'std_accessible': self.std_folder.exists() if self.std_folder else False,
            'tst_accessible': self.tst_folder.exists() if self.tst_folder else False
        }