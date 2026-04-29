"""
PLC Logger - Sistema de Logging Dedicado para Comunicação PLC
Monitora e registra todas as operações de comunicação com o PLC Siemens
"""

import logging
import os
from pathlib import Path
from datetime import datetime
from logging.handlers import RotatingFileHandler, TimedRotatingFileHandler

class PLCLogger:
    """Logger dedicado para comunicação PLC"""
    
    def __init__(self, log_dir: str = "data/logs/plc", log_level: str = "INFO"):
        """
        Inicializa o sistema de logging PLC
        
        Args:
            log_dir: Diretório para armazenar logs
            log_level: Nível de log (DEBUG, INFO, WARNING, ERROR)
        """
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        
        # Callbacks para GUI
        self.gui_callbacks = []
        
        # Criar loggers separados
        self.main_logger = self._create_logger('plc_main', 'plc_communication.log', log_level)
        self.operations_logger = self._create_logger('plc_operations', 'plc_operations.log', log_level)
        self.errors_logger = self._create_logger('plc_errors', 'plc_errors.log', 'ERROR')
        
    def _create_logger(self, name: str, filename: str, level: str) -> logging.Logger:
        """Cria um logger configurado"""
        logger = logging.getLogger(name)
        logger.setLevel(getattr(logging, level))
        
        # IMPORTANTE: Desabilitar propagação para evitar interferência do root logger
        logger.propagate = False
        
        # Evitar duplicação de handlers
        if logger.hasHandlers():
            logger.handlers.clear()
        
        # Handler para arquivo (rotação diária)
        file_path = self.log_dir / filename
        file_handler = TimedRotatingFileHandler(
            file_path,
            when='midnight',
            interval=1,
            backupCount=30,  # Manter 30 dias de logs
            encoding='utf-8'
        )
        
        # Handler para console
        console_handler = logging.StreamHandler()
        # Forçar nível do console handler para garantir que mostre logs
        console_handler.setLevel(logging.DEBUG)
        
        # Formato detalhado
        formatter = logging.Formatter(
            '%(asctime)s | %(levelname)-8s | %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        
        file_handler.setFormatter(formatter)
        console_handler.setFormatter(formatter)
        
        logger.addHandler(file_handler)
        logger.addHandler(console_handler)
        
        return logger
    
    def add_gui_callback(self, callback):
        """Adiciona callback para enviar logs para GUI"""
        if callback not in self.gui_callbacks:
            self.gui_callbacks.append(callback)
    
    def remove_gui_callback(self, callback):
        """Remove callback da GUI"""
        if callback in self.gui_callbacks:
            self.gui_callbacks.remove(callback)
    
    def _notify_gui(self, message: str):
        """Notifica todas as GUIs registradas"""
        for callback in self.gui_callbacks:
            try:
                callback(message)
            except Exception as exc:
                # Ignorar erros em callbacks da GUI mas registrar para debug
                self.main_logger.debug(
                    "Falha em callback GUI %r: %s", callback, exc
                )
    
    def info(self, message: str, notify_gui: bool = True):
        """
        Log genérico de informação (para mensagens [DEBUG PLC] e outras)
        
        Args:
            message: Mensagem a ser logada
            notify_gui: Se True, notifica GUI (padrão: True)
        """
        self.main_logger.info(message)
        if notify_gui:
            self._notify_gui(message)
    
    def connection(self, ip: str, rack: int, slot: int, success: bool, error: str = None):
        """Log de tentativa de conexão"""
        if success:
            msg = f"🔌 CONEXÃO: {ip} (Rack:{rack}, Slot:{slot}) - SUCESSO"
            self.main_logger.info(msg)
            self.operations_logger.info(f"CONNECT | {ip} | Rack:{rack} Slot:{slot} | SUCCESS")
            self._notify_gui(f"[PLC] {msg}")
        else:
            msg = f"🔌 CONEXÃO: {ip} (Rack:{rack}, Slot:{slot}) - FALHOU | {error}"
            self.main_logger.error(msg)
            self.errors_logger.error(f"CONNECT | {ip} | Rack:{rack} Slot:{slot} | FAILED | {error}")
            self._notify_gui(f"[PLC] ❌ {msg}")
    
    def disconnection(self, ip: str):
        """Log de desconexão"""
        msg = f"🔌 DESCONEXÃO: {ip}"
        self.main_logger.info(msg)
        self.operations_logger.info(f"DISCONNECT | {ip}")
        self._notify_gui(f"[PLC] {msg}")
    
    def bit_read(self, bit_number: int, bit_name: str, value: bool, notify_gui: bool = False):
        """Log de leitura de bit
        
        Args:
            bit_number: Número do bit
            bit_name: Nome descritivo do bit
            value: Valor lido
            notify_gui: Se True, notifica GUI (usar apenas para operações importantes)
        """
        # Bits importantes (4-7) aparecem em INFO
        if bit_number in [4, 5, 6, 7]:
            msg = f"📖 READ: Bit {bit_number} ({bit_name}) = {value}"
            
            # Sempre registrar em operações (arquivo detalhado)
            self.operations_logger.debug(f"READ | Bit:{bit_number} | {bit_name} | {value}")
            
            # Log principal e GUI apenas se solicitado (evitar flood no terminal/arquivo principal)
            if notify_gui:
                self.main_logger.info(msg)
                self._notify_gui(f"[PLC] {msg}")
        else:
            # Outros bits só em DEBUG (não poluir logs)
            self.main_logger.debug(f"📖 READ: Bit {bit_number} ({bit_name}) = {value}")
            self.operations_logger.debug(f"READ | Bit:{bit_number} | {bit_name} | {value}")
    
    def bit_write(self, bit_number: int, bit_name: str, value: bool, success: bool, error: str = None):
        """Log de escrita de bit"""
        if success:
            msg = f"✏️ WRITE: Bit {bit_number} ({bit_name}) = {value}"
            self.main_logger.info(msg + " - SUCESSO")
            self.operations_logger.info(f"WRITE | Bit:{bit_number} | {bit_name} | {value} | SUCCESS")
            # Notificar GUI apenas para bits importantes (não todos)
            if bit_number in [4, 5, 6, 7]:
                self._notify_gui(f"[PLC] {msg}")
        else:
            self.main_logger.error(f"✏️ WRITE: Bit {bit_number} ({bit_name}) = {value} - FALHOU | {error}")
            self.errors_logger.error(f"WRITE | Bit:{bit_number} | {bit_name} | {value} | FAILED | {error}")
    
    def inspection_result(self, filename: str, approved: bool, score: float, defects: int):
        """Log de resultado de inspeção enviado ao PLC"""
        status = "APROVADA" if approved else "REJEITADA"
        bit_config = "Bit5=1,Bit6=0" if approved else "Bit5=0,Bit6=1"
        
        msg = f"📤 RESULTADO: {filename} | {status} | Score:{score:.3f} | Defeitos:{defects} | [{bit_config}]"
        self.main_logger.info(msg)
        self.operations_logger.info(
            f"RESULT | {filename} | {status} | Score:{score:.3f} | Defects:{defects} | {bit_config}"
        )
        # Notificar GUI com status visual
        emoji = "✅" if approved else "❌"
        self._notify_gui(f"[PLC] {emoji} {status}: {filename} (score: {score:.2f})")
    
    def system_state_change(self, old_state: bool, new_state: bool):
        """Log de mudança de estado do sistema"""
        old = "HABILITADO" if old_state else "DESABILITADO"
        new = "HABILITADO" if new_state else "DESABILITADO"
        
        msg = f"⚠️ ESTADO: {old} → {new}"
        self.main_logger.warning(msg)
        self.operations_logger.info(f"STATE_CHANGE | {old} | {new}")
        self._notify_gui(f"[PLC] {msg}")
    
    def acknowledge_received(self):
        """Log de acknowledge recebido do PLC"""
        msg = "✅ ACKNOWLEDGE: PLC confirmou recebimento (Bit 7 = TRUE)"
        self.main_logger.info(msg)
        self.operations_logger.info(f"ACKNOWLEDGE | Bit7=TRUE")
        self._notify_gui(f"[PLC] {msg}")
    
    def monitor_cycle(self, bit4: bool, bit5: bool, bit6: bool, bit7: bool):
        """Log de ciclo de monitoramento (apenas em DEBUG)"""
        self.main_logger.debug(
            f"🔄 MONITOR: Bit4={bit4} Bit5={bit5} Bit6={bit6} Bit7={bit7}"
        )
    
    def error(self, operation: str, error_msg: str):
        """Log de erro genérico"""
        self.main_logger.error(f"❌ ERRO: {operation} | {error_msg}")
        self.errors_logger.error(f"{operation} | {error_msg}")
    
    def statistics(self, connections: int, commands_sent: int, errors: int, uptime_hours: float):
        """Log de estatísticas"""
        self.main_logger.info(
            f"📊 STATS: Conexões:{connections} | Comandos:{commands_sent} | "
            f"Erros:{errors} | Uptime:{uptime_hours:.2f}h"
        )
        self.operations_logger.info(
            f"STATISTICS | Connections:{connections} | Commands:{commands_sent} | "
            f"Errors:{errors} | Uptime:{uptime_hours:.2f}h"
        )
    
    def db_operation(self, operation: str, db_number: int, start_byte: int, size: int, success: bool):
        """Log de operação no DB"""
        status = "OK" if success else "ERRO"
        self.main_logger.debug(
            f"💾 DB: {operation} | DB{db_number}.DBX{start_byte}.{size} | {status}"
        )

# Instância global (singleton) — protegida por lock para inicialização thread-safe
import threading as _threading
_plc_logger_instance: "PLCLogger | None" = None
_plc_logger_lock = _threading.Lock()

def get_plc_logger(log_dir: str = "data/logs/plc", log_level: str = "INFO") -> PLCLogger:
    """
    Retorna instância global do PLC Logger (singleton thread-safe)

    Args:
        log_dir: Diretório para logs
        log_level: Nível de log (INFO, DEBUG, WARNING, ERROR)

    Returns:
        PLCLogger instance
    """
    global _plc_logger_instance

    # Double-checked locking: evita lock no caminho comum (já inicializado)
    if _plc_logger_instance is None:
        with _plc_logger_lock:
            if _plc_logger_instance is None:
                _plc_logger_instance = PLCLogger(log_dir, log_level)

    return _plc_logger_instance

# Exemplo de uso
if __name__ == "__main__":
    logger = get_plc_logger(log_level="DEBUG")
    
    # Teste de logs
    logger.connection("10.9.86.129", 0, 1, True)
    logger.bit_write(4, "Sistema Habilitado", True, True)
    logger.inspection_result("peca_001.jpg", False, 0.75, 3)
    logger.acknowledge_received()
    logger.statistics(1, 5, 0, 0.5)
    logger.disconnection("10.9.86.129")
