"""
PLCCommunicator - Comunicação Específica com PLC Siemens S7
Implementa comunicação com bits específicos no DB7000 conforme especificação do projeto
"""

import time
import threading
from dataclasses import dataclass
from typing import Optional, Dict, Any
from enum import Enum
import logging

logger = logging.getLogger(__name__)

# Importar PLCLogger dedicado
try:
    from plc_logger import get_plc_logger
    plc_logger = get_plc_logger()
    PLC_LOGGER_AVAILABLE = True
except ImportError:
    plc_logger = None
    PLC_LOGGER_AVAILABLE = False
    logger.warning("⚠️ PLCLogger não disponível - usando logging padrão")

def _safe_log(message: str, notify_gui: bool = True):
    """Função segura para logging que SEMPRE funciona"""
    # Tentar plc_logger primeiro (tem callbacks para GUI)
    try:
        if PLC_LOGGER_AVAILABLE and plc_logger is not None:
            plc_logger.info(message, notify_gui=notify_gui)
            return
    except Exception as e:
        logger.debug(f"Falha ao usar plc_logger: {e}")
    
    # Fallback: logger padrão (sem print — evita poluir stdout em produção)
    logger.info(message)

try:
    import snap7
    from snap7.util import get_bool, set_bool
    SNAP7_AVAILABLE = True
except ImportError:
    SNAP7_AVAILABLE = False
    logger.warning("⚠️ Snap7 não disponível - simulação de comunicação PLC")

@dataclass
class PLCConfig:
    """Configuração do PLC específica do projeto"""
    ip_address: str
    rack: int = 0
    slot: int = 1
    db_number: int = 7000
    db_size: int = 3
    
    # Mapeamento de bits — Byte 0: Python escreve / Byte 2: PLC escreve
    bit_sistema_habilitado: int = 4   # DBX0.4 — Python
    bit_peca_aprovada: int = 5        # DBX0.5 — Python
    bit_peca_rejeitada: int = 6       # DBX0.6 — Python
    bit_plc_pronto: int = 16          # DBX2.0 — PLC (acknowledge)
    bit_plc_start: int = 17           # DBX2.1 — PLC (start)
    
    # Timeouts
    connection_timeout: int = 5000
    acknowledge_timeout: int = 2000
    communication_cycle: int = 100
    result_hold_time: int = 300
    max_handshake_timeout_ms: int = 0  # 0 = sem timeout (aguarda indefinidamente)
    
    # Auto-reconnect
    auto_reconnect: bool = True
    auto_reconnect_interval: int = 5  # segundos entre tentativas
    auto_reconnect_max_retries: int = 0  # zero significa infinito
    
    # Heartbeat (sinal de vida)
    heartbeat_config: Optional[Dict[str, Any]] = None

class PLCStatus(str, Enum):
    """Estados possíveis do PLC"""
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    ERROR = "error"
    SYSTEM_DISABLED = "system_disabled"

class HeartbeatState(Enum):
    """Estados do sistema de heartbeat"""
    STOPPED = 0          # Heartbeat não iniciado
    RUNNING = 1          # Funcionando normalmente
    WARNING = 2          # Comunicação lenta/instável
    TIMEOUT = 3          # Falha detectada (sem mudanças)
    RECOVERING = 4       # Tentando reconectar

class HeartbeatManager:
    """
    Gerencia sinal de vida bidirecional com PLC via BIT 4
    
    Funciona alternando (toggle) o BIT 4 a cada 1 segundo.
    Monitora se o bit está mudando (comunicação ativa) ou parado (falha).
    
    Protocolo:
    - T=0s: BIT4=TRUE  → Sistema vivo
    - T=1s: BIT4=FALSE → Toggle OK
    - T=2s: BIT4=TRUE  → Toggle OK
    - T=3s: BIT4=TRUE  → ⚠️ WARNING (sem mudança)
    - T=4s: BIT4=TRUE  → ❌ TIMEOUT (falha detectada)
    """
    
    def __init__(self, plc_communicator, config: dict, on_failure=None):
        """
        Args:
            plc_communicator: Instância de PLCCommunicator
            config: Dicionário com configurações do heartbeat (do config.yaml)
            on_failure: Callable opcional, chamado quando TIMEOUT é detectado.
                        Assinatura: on_failure() -> None
        """
        self.plc = plc_communicator
        self.enabled = config.get('enabled', True)
        self.bit_number = config.get('bit_number', 4)
        self.interval = config.get('interval_ms', 1000) / 1000.0
        self.timeout_cycles = config.get('timeout_cycles', 3)
        self.auto_recovery = config.get('auto_recovery', True)
        self.log_each_beat = config.get('log_each_beat', False)
        self._on_failure = on_failure  # Callback opcional chamado no TIMEOUT
        
        # Estado interno
        self._last_toggle_time = 0
        self._last_bit_state = None
        self._current_state = False  # Estado atual do bit (toggle)
        self._state = HeartbeatState.STOPPED
        self._missed_beats = 0
        self._beats_sent = 0
        self._last_error = None
        
        # Thread de controle
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._paused = False
        self._pause_confirmed = threading.Event()
        self._pause_confirmed.set()
        self._lock = threading.Lock()
        
        logger.info(f"💓 HeartbeatManager criado: BIT {self.bit_number} @ {self.interval}s, timeout={self.timeout_cycles} ciclos")
    
    def start(self):
        """Inicia heartbeat em thread dedicada"""
        if not self.enabled:
            logger.info("💓 Heartbeat desabilitado no config")
            return
        
        if self._running:
            logger.warning("💓 Heartbeat já está rodando")
            return
        
        self._running = True
        self._state = HeartbeatState.RUNNING
        self._thread = threading.Thread(target=self._heartbeat_loop, daemon=True, name="HeartbeatThread")
        self._thread.start()
        logger.info(f"💓 Heartbeat iniciado: Toggle BIT {self.bit_number} a cada {self.interval}s")
    
    def stop(self):
        """Para o heartbeat"""
        if not self._running:
            return
        
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)
        
        self._state = HeartbeatState.STOPPED
        logger.info("💓 Heartbeat parado")
    
    def pause(self, wait_timeout: float = 2.0) -> bool:
        """Pausa escrita do heartbeat e AGUARDA confirmação de que o ciclo
        atual terminou. Garante que nenhum _write_bit está em andamento
        antes de retornar.
        
        Returns:
            True se a pausa foi confirmada dentro do timeout.
        """
        self._pause_confirmed.clear()
        self._paused = True
        confirmed = self._pause_confirmed.wait(timeout=wait_timeout)
        if confirmed:
            logger.debug("💓 Heartbeat PAUSADO e CONFIRMADO")
        else:
            logger.warning("💓 Heartbeat PAUSADO (confirmação não recebida no timeout)")
        return confirmed
    
    def resume(self):
        """Retoma escrita do heartbeat após conclusão do handshake."""
        self._paused = False
        self._pause_confirmed.set()
        logger.debug("💓 Heartbeat RETOMADO")
    
    def _heartbeat_loop(self):
        """Loop principal: toggle BIT 4 a cada intervalo configurado"""
        while self._running:
            try:
                # Se pausado (handshake em andamento), não fazer read-modify-write
                # para evitar sobrescrever BIT7 que o PLC pode estar setando.
                if self._paused:
                    self._pause_confirmed.set()
                    time.sleep(self.interval)
                    continue

                # 1. Toggle o bit (alternar estado)
                with self._lock:
                    self._current_state = not self._current_state
                    self._beats_sent += 1
                
                # 2. Escrever no PLC
                success = self.plc._write_bit(self.bit_number, self._current_state)
                
                if not success:
                    logger.warning(f"💔 Falha ao escrever heartbeat BIT {self.bit_number}")
                    self._handle_write_failure()
                    continue
                
                self._last_toggle_time = time.time()
                
                # 3. Ler bit do PLC para verificar resposta
                plc_bit_value = self.plc._read_bit(self.bit_number)
                
                # 4. Verificar se houve mudança (sinal de vida)
                if plc_bit_value is None:
                    logger.error(f"💔 Falha ao ler heartbeat BIT {self.bit_number}")
                    self._handle_read_failure()
                    continue
                
                # 5. Detectar se bit está mudando ou travado
                if self._last_bit_state is not None and plc_bit_value == self._last_bit_state:
                    # Bit não mudou - possível problema
                    self._missed_beats += 1
                    
                    if self._missed_beats == 1:
                        # Primeira falha - apenas warning
                        self._state = HeartbeatState.WARNING
                        logger.warning(f"⚠️ Heartbeat: BIT {self.bit_number} não mudou (1/{self.timeout_cycles})")
                    
                    elif self._missed_beats >= self.timeout_cycles:
                        # Timeout - falha crítica
                        self._handle_timeout()
                else:
                    # Bit mudou - comunicação OK
                    if self._missed_beats > 0:
                        logger.info(f"✅ Heartbeat recuperado após {self._missed_beats} ciclos perdidos")
                    
                    self._missed_beats = 0
                    self._state = HeartbeatState.RUNNING
                
                self._last_bit_state = plc_bit_value
                
                # 6. Log verbose se habilitado
                if self.log_each_beat:
                    logger.debug(
                        f"💓 Beat #{self._beats_sent}: "
                        f"Enviado={self._current_state}, "
                        f"Lido={plc_bit_value}, "
                        f"Perdidos={self._missed_beats}"
                    )
                
                # 7. Aguardar próximo ciclo
                time.sleep(self.interval)
                
            except Exception as e:
                logger.error(f"❌ Heartbeat exception: {e}")
                self._last_error = str(e)
                self._handle_exception()
    
    def _handle_write_failure(self):
        """Trata falha na escrita do bit"""
        self._missed_beats += 1
        if self._missed_beats >= self.timeout_cycles:
            self._handle_timeout()
    
    def _handle_read_failure(self):
        """Trata falha na leitura do bit"""
        self._missed_beats += 1
        if self._missed_beats >= self.timeout_cycles:
            self._handle_timeout()
    
    def _handle_timeout(self):
        """Trata timeout de comunicação (sem resposta por N ciclos)"""
        self._state = HeartbeatState.TIMEOUT
        logger.error(
            f"💔 HEARTBEAT TIMEOUT! "
            f"BIT {self.bit_number} sem resposta por {self._missed_beats} ciclos ({self._missed_beats * self.interval:.1f}s)"
        )
        
        # Notificar GUI se disponível
        if PLC_LOGGER_AVAILABLE:
            plc_logger._notify_gui(
                f"[PLC] 💔 Heartbeat TIMEOUT - Comunicação perdida ({self._missed_beats}s sem resposta)"
            )

        # Auto-recovery
        if self.auto_recovery:
            logger.info("🔄 Tentando auto-recovery...")
            self._attempt_recovery()
    
    def _handle_exception(self):
        """Trata exceções gerais no loop"""
        self._missed_beats += 1
        if self._missed_beats >= self.timeout_cycles:
            self._handle_timeout()
    
    def _attempt_recovery(self):
        """Tenta recuperar conexão automaticamente"""
        self._state = HeartbeatState.RECOVERING
        
        try:
            logger.error("💔 Heartbeat detectou falha crítica de comunicação")
            
            if PLC_LOGGER_AVAILABLE:
                plc_logger._notify_gui(
                    "[PLC] 💔 Heartbeat TIMEOUT - Comunicação perdida! "
                    "Verifique conexão de rede e PLC."
                )
            
            # Parar o heartbeat para evitar flood de erros
            logger.info("🔄 Heartbeat pausado até reconexão")
            self._running = False
            self._state = HeartbeatState.TIMEOUT

            # Usar callback desacoplado se disponível; fallback para acesso direto
            if self._on_failure is not None:
                try:
                    self._on_failure()
                except Exception as _cb_exc:
                    logger.error("❌ Erro no callback on_failure: %s", _cb_exc)
            else:
                # fallback legado — acesso direto (manter até validação em produção)
                if self.plc.config.auto_reconnect:
                    self.plc.status = PLCStatus.DISCONNECTED
                    self.plc._running = False
                    self.plc._start_auto_reconnect()
                
        except Exception as e:
            logger.error(f"❌ Heartbeat recovery exception: {e}")
            self._state = HeartbeatState.TIMEOUT
    
    def get_status(self) -> dict:
        """
        Retorna status atual do heartbeat
        
        Returns:
            dict: {
                'enabled': bool,
                'state': str,
                'current_bit': bool,
                'missed_beats': int,
                'total_beats': int,
                'last_toggle_ago': float,
                'is_alive': bool,
                'error': str or None
            }
        """
        with self._lock:
            time_since_toggle = time.time() - self._last_toggle_time if self._last_toggle_time > 0 else None
            
            return {
                'enabled': self.enabled,
                'state': self._state.name,
                'current_bit': self._current_state,
                'missed_beats': self._missed_beats,
                'total_beats': self._beats_sent,
                'last_toggle_ago': time_since_toggle,
                'is_alive': self._state == HeartbeatState.RUNNING,
                'error': self._last_error,
                'timeout_threshold': self.timeout_cycles,
                'interval': self.interval
            }
    
    def is_alive(self) -> bool:
        """Verifica se heartbeat está funcionando normalmente"""
        return self._state == HeartbeatState.RUNNING

class PLCCommunicator:
    """Comunicador PLC com funcionalidades específicas do projeto"""
    
    def __init__(self, config: PLCConfig):
        self.config = config
        self.status = PLCStatus.DISCONNECTED
        self._client: Optional[snap7.client.Client] = None
        self._running = False
        self._monitor_thread: Optional[threading.Thread] = None
        self._last_error = None
        self._statistics = {
            'connections': 0,
            'commands_sent': 0,
            'errors': 0,
            'uptime_start': time.time()
        }
        
        # Estado do sistema (para detectar mudanças)
        self._sistema_habilitado = False
        self._last_acknowledge = False
        self._last_bit5 = False  # BIT 5 - Peça aprovada
        self._last_bit6 = False  # BIT 6 - Peça rejeitada
        
        # Lock para thread safety (RLock permite reentrância - mesma thread pode readquirir)
        self._lock = threading.RLock()
        
        # Estado completo do DB7000 (para monitoramento)
        self._db_state = {
            'bit4': False,
            'bit5': False,
            'bit6': False,
            'bit7': False,   # plc_pronto (DBX2.0)
            'bit8': False,   # plc_start (DBX2.1)
            'timestamp': None
        }
        
        # Modo rápido: ativa após detectar que PLC não responde
        self._fast_mode = False  # Se True, usa timeouts muito curtos
        self._acknowledge_failures = 0  # Contador de falhas de acknowledge
        self._consecutive_monitor_errors = 0  # Contador de erros consecutivos no monitor loop
        
        # Auto-reconnect
        self._auto_reconnect_thread: Optional[threading.Thread] = None
        self._auto_reconnect_active = False
        
        # Heartbeat Manager (sinal de vida)
        self._heartbeat: Optional[HeartbeatManager] = None
        self._heartbeat_config = config.heartbeat_config or {}
        if self._heartbeat_config.get('enabled', False):
            logger.info("💓 Heartbeat habilitado na configuração")
        
        if not SNAP7_AVAILABLE:
            logger.warning("⚠️ Modo simulação - PLC será simulado")
            self.status = PLCStatus.DISCONNECTED
    
    def connect(self) -> bool:
        """Conecta ao PLC"""
        if not SNAP7_AVAILABLE:
            logger.info("📡 Simulação: Conectando ao PLC...")
            time.sleep(1)  # Simular delay de conexão
            self.status = PLCStatus.CONNECTED
            self._statistics['connections'] += 1
            return True
        
        try:
            # Limpar estado anterior (heartbeat morto, client quebrado)
            if self._heartbeat:
                try:
                    self._heartbeat.stop()
                except Exception:
                    pass
                self._heartbeat = None
            
            self._running = False  # Parar monitor loop antigo
            if self._client:
                try:
                    self._client.disconnect()
                    self._client.destroy()
                except Exception:
                    pass
                self._client = None
            
            self._consecutive_monitor_errors = 0
            self.status = PLCStatus.CONNECTING
            logger.info(f"📡 Conectando ao PLC {self.config.ip_address}...")
            
            self._client = snap7.client.Client()
            
            # Conectar com os parâmetros (IP, rack, slot)
            self._client.connect(
                self.config.ip_address,
                self.config.rack,
                self.config.slot
            )
            
            if self._client.get_connected():
                self.status = PLCStatus.CONNECTED
                self._statistics['connections'] += 1
                
                # Log com PLCLogger se disponível
                if PLC_LOGGER_AVAILABLE:
                    plc_logger.connection(
                        self.config.ip_address,
                        self.config.rack,
                        self.config.slot,
                        True
                    )
                
                self._start_monitoring()
                
                # Iniciar heartbeat se habilitado
                if self._heartbeat_config.get('enabled', False):
                    try:
                        self._heartbeat = HeartbeatManager(
                            self,
                            self._heartbeat_config,
                            on_failure=self._on_heartbeat_failure,
                        )
                        self._heartbeat.start()
                        logger.info("💓 Heartbeat iniciado com sucesso")
                        _safe_log("✅ [PASSO 1] Heartbeat ativo - BIT 4 alternará como sinal de vida")
                    except Exception as e:
                        logger.error(f"❌ Erro ao iniciar heartbeat: {e}")
                else:
                    # PASSO 1 do protocolo (SEM heartbeat): Habilitar BIT4 = TRUE para informar PLC que sistema está pronto
                    if self._write_bit(self.config.bit_sistema_habilitado, True):
                        _safe_log("✅ [PASSO 1] BIT 4 = TRUE — Sistema pronto informado ao PLC")
                    else:
                        logger.error("❌ [PASSO 1] Falha ao setar BIT 4 = TRUE")
                
                logger.info("✅ Conectado ao PLC com sucesso")
                return True
            else:
                self.status = PLCStatus.ERROR
                self._last_error = "Falha na conexão"
                logger.error("❌ Falha na conexão")
                return False
                
        except Exception as e:
            self.status = PLCStatus.ERROR
            self._last_error = str(e)
            self._statistics['errors'] += 1
            logger.error(f"❌ Erro na conexão: {e}")
            return False
    
    def disconnect(self) -> bool:
        """Desconecta do PLC"""
        try:
            self._running = False
            
            # Parar auto-reconnect
            self._stop_auto_reconnect()
            
            # Parar heartbeat primeiro
            if self._heartbeat:
                try:
                    self._heartbeat.stop()
                    logger.info("💓 Heartbeat parado")
                except Exception as e:
                    logger.error(f"❌ Erro ao parar heartbeat: {e}")
                self._heartbeat = None
            
            # Desabilitar BIT4 = FALSE antes de desconectar (apenas se heartbeat está desabilitado)
            if SNAP7_AVAILABLE and self._client and self.status == PLCStatus.CONNECTED:
                if not self._heartbeat_config.get('enabled', False):
                    try:
                        self._write_bit(self.config.bit_sistema_habilitado, False)
                        _safe_log("🔴 BIT 4 = FALSE — Sistema desabilitado")
                    except Exception:
                        pass
            
            if self._monitor_thread and self._monitor_thread.is_alive():
                self._monitor_thread.join(timeout=2)
            
            if SNAP7_AVAILABLE and self._client:
                self._client.disconnect()
                self._client.destroy()
                self._client = None
            
            self.status = PLCStatus.DISCONNECTED
            logger.info("📡 Desconectado do PLC")
            return True
            
        except Exception as e:
            logger.error(f"❌ Erro na desconexão: {e}")
            return False
    
    def _start_monitoring(self):
        """Inicia monitoramento contínuo do PLC"""
        self._running = True
        self._monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._monitor_thread.start()
        logger.info("🔄 Monitoramento PLC iniciado")
    
    def _monitor_loop(self):
        """Loop de monitoramento do sistema - TODOS OS BITS em tempo real.

        Otimização: faz UMA única leitura do DB inteiro por ciclo (em vez de
        4 leituras separadas), reduzindo tráfego S7 ~75% e latência da varredura.
        """
        while self._running and self.status in (PLCStatus.CONNECTED, PLCStatus.SYSTEM_DISABLED):
            try:
                if SNAP7_AVAILABLE and self._client is not None:
                    # Leitura única de todos os bytes relevantes do DB
                    with self._lock:
                        if not self._client or self.status not in (
                            PLCStatus.CONNECTED, PLCStatus.SYSTEM_DISABLED
                        ):
                            time.sleep(self.config.communication_cycle / 1000.0)
                            continue
                        db_bytes = self._client.db_read(
                            self.config.db_number, 0, self.config.db_size
                        )
                    # Extrai bits localmente usando get_bool (sem nova ida ao PLC)
                    b_sist = self.config.bit_sistema_habilitado
                    b_apr = self.config.bit_peca_aprovada
                    b_rej = self.config.bit_peca_rejeitada
                    b_pron = self.config.bit_plc_pronto
                    bit4 = get_bool(db_bytes, b_sist // 8, b_sist % 8)
                    bit5 = get_bool(db_bytes, b_apr // 8, b_apr % 8)
                    bit6 = get_bool(db_bytes, b_rej // 8, b_rej % 8)
                    bit7 = get_bool(db_bytes, b_pron // 8, b_pron % 8)
                else:
                    # Fallback (snap7 indisponível) — usa métodos individuais (simulação)
                    bit4 = self.read_bit_sistema_habilitado()
                    bit5 = self.read_bit(self.config.bit_peca_aprovada)
                    bit6 = self.read_bit(self.config.bit_peca_rejeitada)
                    bit7 = self.read_bit_plc_pronto()
                
                # Atualizar estado do DB
                self._db_state.update({
                    'bit4': bit4,
                    'bit5': bit5,
                    'bit6': bit6,
                    'bit7': bit7,
                    'timestamp': time.time()
                })
                
                # Log de monitoramento (apenas em DEBUG para não poluir)
                if PLC_LOGGER_AVAILABLE:
                    plc_logger.monitor_cycle(bit4, bit5, bit6, bit7)
                
                # DETECTAR MUDANÇAS e logar/notificar
                
                # BIT 4 - Sistema Habilitado / Heartbeat
                # IMPORTANTE: Se heartbeat está configurado e habilitado,
                # BIT 4 faz toggle (não monitorar estado como habilitado/desabilitado)
                heartbeat_ativo = self._heartbeat_config.get('enabled', False)
                if heartbeat_ativo:
                    # Com heartbeat ativo, BIT4 alterna TRUE/FALSE a cada segundo —
                    # nunca interpretar como "sistema desabilitado".
                    # Usar lock para evitar race condition entre monitor e handshake.
                    with self._lock:
                        self._sistema_habilitado = bit4
                        if self.status == PLCStatus.SYSTEM_DISABLED:
                            self.status = PLCStatus.CONNECTED
                else:
                    # Heartbeat desabilitado - BIT 4 é estado fixo (habilitado/desabilitado)
                    if bit4 != self._sistema_habilitado:
                        if PLC_LOGGER_AVAILABLE:
                            plc_logger.system_state_change(self._sistema_habilitado, bit4)
                        
                        self._sistema_habilitado = bit4
                        if bit4:
                            msg = "✅ Sistema habilitado pelo PLC (BIT 4 = TRUE)"
                            logger.info(msg)
                            self.status = PLCStatus.CONNECTED
                            if PLC_LOGGER_AVAILABLE:
                                plc_logger._notify_gui(f"[PLC] {msg}")
                        else:
                            msg = "⚠️ Sistema desabilitado pelo PLC (BIT 4 = FALSE)"
                            logger.warning(msg)
                            self.status = PLCStatus.SYSTEM_DISABLED
                            if PLC_LOGGER_AVAILABLE:
                                plc_logger._notify_gui(f"[PLC] {msg}")
                
                # BIT 5 - Peça Aprovada (monitorar mudanças)
                if bit5 != self._last_bit5:
                    self._last_bit5 = bit5
                    if bit5:
                        msg = "📤 BIT 5 = TRUE (Peça APROVADA enviada ao PLC)"
                        logger.info(msg)
                        if PLC_LOGGER_AVAILABLE:
                            plc_logger._notify_gui(f"[PLC] {msg}")
                    else:
                        logger.debug("📤 BIT 5 = FALSE (limpo)")
                
                # BIT 6 - Peça Rejeitada (monitorar mudanças)
                if bit6 != self._last_bit6:
                    self._last_bit6 = bit6
                    if bit6:
                        msg = "📤 BIT 6 = TRUE (Peça REJEITADA enviada ao PLC)"
                        logger.info(msg)
                        if PLC_LOGGER_AVAILABLE:
                            plc_logger._notify_gui(f"[PLC] {msg}")
                    else:
                        logger.debug("📤 BIT 6 = FALSE (limpo)")
                
                # BIT plc_pronto - Acknowledge (DBX2.0)
                if bit7 != self._last_acknowledge:
                    self._last_acknowledge = bit7
                    if bit7:
                        msg = "✅ PLC confirmou operação (DBX2.0 = TRUE - acknowledge)"
                        logger.info(msg)
                        if PLC_LOGGER_AVAILABLE:
                            plc_logger._notify_gui(f"[PLC] {msg}")
                    else:
                        logger.debug("🔄 PLC limpou acknowledge (DBX2.0 = FALSE)")
                
                # Aguardar próximo ciclo
                time.sleep(self.config.communication_cycle / 1000.0)
                
                # Leitura OK — resetar contador de erros consecutivos
                self._consecutive_monitor_errors = 0
                
            except Exception as e:
                logger.error(f"❌ Erro no monitoramento: {e}")
                self._statistics['errors'] += 1
                self._consecutive_monitor_errors = getattr(self, '_consecutive_monitor_errors', 0) + 1
                if self._consecutive_monitor_errors >= 5:
                    logger.error("💔 Monitoramento: 5 erros consecutivos — marcando DISCONNECTED")
                    self.status = PLCStatus.DISCONNECTED
                    self._running = False
                    # Parar heartbeat: sem comunicação válida com o PLC ele
                    # continuaria escrevendo bits "vivos" e mascarando a queda.
                    if self._heartbeat:
                        try:
                            self._heartbeat.stop()
                        except Exception as exc:
                            logger.debug(f"Falha ao parar heartbeat: {exc}")
                        self._heartbeat = None
                    if PLC_LOGGER_AVAILABLE:
                        plc_logger._notify_gui(
                            "[PLC] 💔 Conexão perdida (erros consecutivos no monitoramento)"
                        )
                    # Disparar auto-reconnect se configurado
                    if self.config.auto_reconnect:
                        self._start_auto_reconnect()
                    break
                time.sleep(1)
    
    def _on_heartbeat_failure(self):
        """Callback chamado pelo HeartbeatManager ao detectar TIMEOUT.
        Atualiza status com lock e dispara auto-reconnect de forma desacoplada."""
        with self._lock:
            self.status = PLCStatus.DISCONNECTED
            self._running = False
        if self.config.auto_reconnect:
            self._start_auto_reconnect()

    def _start_auto_reconnect(self):
        """Inicia thread de auto-reconnect em background"""
        if self._auto_reconnect_active:
            logger.debug("🔄 Auto-reconnect já ativo, ignorando")
            return
        
        self._auto_reconnect_active = True
        self._auto_reconnect_thread = threading.Thread(
            target=self._auto_reconnect_loop, daemon=True, name="PLC-AutoReconnect"
        )
        self._auto_reconnect_thread.start()
    
    def _stop_auto_reconnect(self):
        """Para thread de auto-reconnect"""
        self._auto_reconnect_active = False
        if self._auto_reconnect_thread and self._auto_reconnect_thread.is_alive():
            self._auto_reconnect_thread.join(timeout=2)
        self._auto_reconnect_thread = None
    
    def _auto_reconnect_loop(self):
        """Loop de tentativas de reconexão automática"""
        interval = max(self.config.auto_reconnect_interval, 2)
        max_retries = self.config.auto_reconnect_max_retries
        attempt = 0
        
        _safe_log(f"🔄 Auto-reconnect iniciado (intervalo={interval}s, max={max_retries or '∞'})")
        
        while self._auto_reconnect_active:
            attempt += 1
            
            if max_retries > 0 and attempt > max_retries:
                _safe_log(f"🔄 Auto-reconnect: máximo de {max_retries} tentativas atingido — parando")
                break
            
            _safe_log(f"🔄 Auto-reconnect: tentativa {attempt}{'/' + str(max_retries) if max_retries > 0 else ''}...")
            
            # Limpar estado anterior antes de reconectar
            try:
                if self._heartbeat:
                    try:
                        self._heartbeat.stop()
                    except Exception:
                        pass
                    self._heartbeat = None
                
                if self._client:
                    try:
                        self._client.disconnect()
                        self._client.destroy()
                    except Exception:
                        pass
                    self._client = None
            except Exception:
                pass
            
            # Tentar reconectar
            try:
                success = self.connect()
                if success:
                    _safe_log(f"✅ Auto-reconnect: reconectado com sucesso na tentativa {attempt}")
                    self._auto_reconnect_active = False
                    return
            except Exception as e:
                logger.error(f"🔄 Auto-reconnect: falha na tentativa {attempt}: {e}")
            
            # Aguardar antes da próxima tentativa
            for _ in range(interval * 10):
                if not self._auto_reconnect_active:
                    return
                time.sleep(0.1)
        
        self._auto_reconnect_active = False
        _safe_log("🔄 Auto-reconnect finalizado")
    
    def _read_bit(self, bit_number: int) -> bool:
        """Lê um bit específico do DB.
        Lê SOMENTE o byte que contém o bit alvo (1 byte),
        reduzindo janela de lock e tráfego de rede.
        """
        if not SNAP7_AVAILABLE:
            if bit_number == self.config.bit_sistema_habilitado:
                return True
            return False
        
        try:
            with self._lock:
                if not self._client or self.status != PLCStatus.CONNECTED:
                    return False
                
                byte_index = bit_number // 8
                bit_index = bit_number % 8
                
                if byte_index >= self.config.db_size:
                    logger.warning(f"⚠️ Bit {bit_number} fora do range do DB")
                    return False
                
                byte_data = self._client.db_read(
                    self.config.db_number, 
                    byte_index, 
                    1
                )
                
                return get_bool(byte_data, 0, bit_index)
                
        except Exception as e:
            logger.error(f"❌ Erro lendo bit {bit_number}: {e}")
            if PLC_LOGGER_AVAILABLE:
                plc_logger.error(f"READ_BIT_{bit_number}", str(e))
            self._statistics['errors'] += 1
            return False
    
    def _write_bit(self, bit_number: int, value: bool) -> bool:
        """Escreve um bit específico no DB.
        Lê e escreve SOMENTE o byte que contém o bit alvo,
        evitando sobrescrever bytes controlados pelo PLC.
        """
        if not SNAP7_AVAILABLE:
            logger.info(f"📡 Simulação: Bit {bit_number} = {value}")
            self._statistics['commands_sent'] += 1
            return True
        
        try:
            with self._lock:
                if not self._client or self.status != PLCStatus.CONNECTED:
                    logger.warning("⚠️ PLC não conectado")
                    return False
                
                byte_index = bit_number // 8
                bit_index = bit_number % 8
                
                if byte_index >= self.config.db_size:
                    logger.warning(f"⚠️ Bit {bit_number} fora do range do DB")
                    return False
                
                # Ler SOMENTE o byte que contém o bit alvo
                byte_data = bytearray(self._client.db_read(
                    self.config.db_number, 
                    byte_index, 
                    1
                ))
                
                set_bool(byte_data, 0, bit_index, value)
                
                # Escrever SOMENTE o byte modificado
                self._client.db_write(
                    self.config.db_number, 
                    byte_index, 
                    byte_data
                )
                
                if PLC_LOGGER_AVAILABLE:
                    bit_names = {
                        4: "Sistema Habilitado",
                        5: "Peça Aprovada",
                        6: "Peça Rejeitada",
                        16: "PLC Pronto/ACK",
                        17: "PLC Start"
                    }
                    plc_logger.bit_write(
                        bit_number,
                        bit_names.get(bit_number, f"Bit {bit_number}"),
                        value,
                        True
                    )
                
                self._statistics['commands_sent'] += 1
                logger.debug(f"📡 Bit {bit_number} = {value}")
                return True
                
        except Exception as e:
            logger.error(f"❌ Erro escrevendo bit {bit_number}: {e}")
            
            if PLC_LOGGER_AVAILABLE:
                bit_names = {
                    4: "Sistema Habilitado",
                    5: "Peça Aprovada",
                    6: "Peça Rejeitada",
                    16: "PLC Pronto/ACK",
                    17: "PLC Start"
                }
                plc_logger.bit_write(
                    bit_number,
                    bit_names.get(bit_number, f"Bit {bit_number}"),
                    value,
                    False,
                    str(e)
                )
            
            self._statistics['errors'] += 1
            return False
    
    # Métodos específicos para cada bit
    def read_bit_sistema_habilitado(self) -> bool:
        """Lê o bit de sistema habilitado"""
        return self._read_bit(self.config.bit_sistema_habilitado)
    
    def read_bit_peca_aprovada(self) -> bool:
        """Lê o bit de peça aprovada"""
        return self._read_bit(self.config.bit_peca_aprovada)
    
    def read_bit_peca_rejeitada(self) -> bool:
        """Lê o bit de peça rejeitada"""
        return self._read_bit(self.config.bit_peca_rejeitada)
    
    def read_bit_plc_pronto(self) -> bool:
        """Lê o bit de PLC pronto (acknowledge)"""
        return self._read_bit(self.config.bit_plc_pronto)
    
    def read_bit_plc_start(self) -> bool:
        """Lê o bit 1.0 do PLC (sinal de start/habilitação para completar conexão)"""
        return self._read_bit(self.config.bit_plc_start)

    def get_db_state(self) -> Dict[str, Any]:
        """
        Retorna o estado atual de TODOS os bits do DB7000 em tempo real
        """
        state = self._db_state.copy()
        
        state['formatted'] = (
            f"DB7000 Estado:\n"
            f"  Byte 0 (Python):\n"
            f"    DBX0.4 Heartbeat:       {'TRUE' if state['bit4'] else 'FALSE'}\n"
            f"    DBX0.5 Peça Aprovada:   {'TRUE' if state['bit5'] else 'FALSE'}\n"
            f"    DBX0.6 Peça Rejeitada:  {'TRUE' if state['bit6'] else 'FALSE'}\n"
            f"  Byte 2 (PLC):\n"
            f"    DBX2.0 PLC Pronto/ACK:  {'TRUE' if state['bit7'] else 'FALSE'}\n"
            f"    DBX2.1 PLC Start:       {'TRUE' if state.get('bit8', False) else 'FALSE'}\n"
            f"  Timestamp: {state['timestamp']}"
        )
        
        return state
    
    def print_db_state(self):
        """Loga o estado atual do DB7000 de forma legível.

        Mantém o nome 'print_db_state' por compatibilidade com chamadores existentes,
        mas a saída agora vai para o logger (não para stdout).
        """
        state = self.get_db_state()
        logger.info("\n" + "=" * 50 + "\n" + state['formatted'] + "\n" + "=" * 50)
    
    def get_heartbeat_status(self) -> Dict[str, Any]:
        """
        Retorna status do heartbeat (sinal de vida com PLC)
        
        Returns:
            dict: {
                'enabled': bool,
                'state': str (STOPPED, RUNNING, WARNING, TIMEOUT, RECOVERING),
                'current_bit': bool,
                'missed_beats': int,
                'total_beats': int,
                'last_toggle_ago': float (segundos),
                'is_alive': bool,
                'error': str or None
            }
        """
        if self._heartbeat:
            return self._heartbeat.get_status()
        else:
            return {
                'enabled': False,
                'state': 'STOPPED',
                'current_bit': False,
                'missed_beats': 0,
                'total_beats': 0,
                'last_toggle_ago': None,
                'is_alive': False,
                'error': 'Heartbeat não inicializado',
                'timeout_threshold': 0,
                'interval': 0
            }
    
    def is_heartbeat_alive(self) -> bool:
        """Verifica se heartbeat está funcionando (atalho para GUI)"""
        if self._heartbeat:
            return self._heartbeat.is_alive()
        return False
    
    def read_bit(self, bit_number: int) -> bool:
        """Método público para ler qualquer bit"""
        return self._read_bit(bit_number)

    def _write_bits_atomic(self, bit5_value: bool, bit6_value: bool) -> bool:
        """
        Escrita ATÔMICA de BIT 5 e BIT 6 em uma única operação.
        Lê SOMENTE o byte 0 do DB, modifica BIT5/BIT6 no bytearray local,
        e escreve SOMENTE o byte 0 de volta. Byte 1 (BIT8 = plc_start)
        nunca é tocado, eliminando risco de sobrescrever bits do PLC.
        """
        if not SNAP7_AVAILABLE:
            logger.info(f"📡 Simulação: BIT5={bit5_value}, BIT6={bit6_value} (atômico)")
            self._statistics['commands_sent'] += 1
            return True

        try:
            with self._lock:
                if not self._client or self.status != PLCStatus.CONNECTED:
                    logger.warning("⚠️ PLC não conectado")
                    return False

                # Ler SOMENTE byte 0 (contém BIT4, BIT5, BIT6, BIT7)
                byte0_data = bytearray(self._client.db_read(
                    self.config.db_number,
                    0,
                    1
                ))

                byte5 = self.config.bit_peca_aprovada // 8
                idx5  = self.config.bit_peca_aprovada % 8
                byte6 = self.config.bit_peca_rejeitada // 8
                idx6  = self.config.bit_peca_rejeitada % 8

                if byte5 != 0 or byte6 != 0:
                    logger.error(
                        "❌ _write_bits_atomic: bits fora do byte 0 "
                        "(aprovada=%d → byte %d, rejeitada=%d → byte %d). Escrita bloqueada.",
                        self.config.bit_peca_aprovada, byte5,
                        self.config.bit_peca_rejeitada, byte6,
                    )
                    return False

                set_bool(byte0_data, byte5, idx5, bit5_value)
                set_bool(byte0_data, byte6, idx6, bit6_value)

                # Escrever SOMENTE byte 0 — byte 1 (BIT8 plc_start) intocado
                self._client.db_write(
                    self.config.db_number,
                    0,
                    byte0_data
                )

                self._statistics['commands_sent'] += 1
                _safe_log(f"[DEBUG PLC] ✅ Escrita atômica byte0: BIT5={bit5_value}, BIT6={bit6_value}")
                return True

        except Exception as e:
            logger.error(f"❌ Erro na escrita atômica BIT5/BIT6: {e}")
            self._statistics['errors'] += 1
            return False

    def set_peca_aprovada(self) -> bool:
        """Seta peça como aprovada: BIT5=TRUE, BIT6=FALSE — escrita atômica (Solução B)"""
        _safe_log("[DEBUG PLC] set_peca_aprovada() CHAMADO")
        _safe_log(f"[DEBUG PLC] Sistema habilitado: {self.is_system_enabled()}")

        if not self.is_system_enabled():
            logger.warning("⚠️ Sistema desabilitado - não enviando resultado")
            _safe_log("[DEBUG PLC] ❌ ABORTADO - sistema desabilitado")
            return False

        # Escrita atômica: BIT5=TRUE e BIT6=FALSE em uma única operação db_write
        _safe_log("[DEBUG PLC] Escrita atômica: BIT5=TRUE (Aprovado), BIT6=FALSE...")
        result = self._write_bits_atomic(bit5_value=True, bit6_value=False)

        if result:
            logger.info("✅ Peça APROVADA enviada ao PLC (atômico)")
            _safe_log("[DEBUG PLC] ✅ APROVADO ENVIADO COM SUCESSO")
        else:
            _safe_log("[DEBUG PLC] ❌ FALHA AO ENVIAR APROVADO")

        return result
    
    def set_peca_rejeitada(self) -> bool:
        """Seta peça como rejeitada: BIT5=FALSE, BIT6=TRUE — escrita atômica (Solução B)"""
        _safe_log("[DEBUG PLC] set_peca_rejeitada() CHAMADO")
        _safe_log(f"[DEBUG PLC] Sistema habilitado: {self.is_system_enabled()}")

        if not self.is_system_enabled():
            logger.warning("⚠️ Sistema desabilitado - não enviando resultado")
            _safe_log("[DEBUG PLC] ❌ ABORTADO - sistema desabilitado")
            return False

        # Escrita atômica: BIT5=FALSE e BIT6=TRUE em uma única operação db_write
        _safe_log("[DEBUG PLC] Escrita atômica: BIT5=FALSE, BIT6=TRUE (Rejeitado)...")
        result = self._write_bits_atomic(bit5_value=False, bit6_value=True)

        if result:
            logger.info("❌ Peça REJEITADA enviada ao PLC (atômico)")
            _safe_log("[DEBUG PLC] ❌ REJEITADO ENVIADO COM SUCESSO")
        else:
            _safe_log("[DEBUG PLC] ❌ FALHA AO ENVIAR REJEITADO")

        return result
    
    def clear_result_bits(self) -> bool:
        """Limpa bits de resultado após acknowledge: BIT5=FALSE, BIT6=FALSE — escrita atômica (Solução B)"""
        result = self._write_bits_atomic(bit5_value=False, bit6_value=False)
        if result:
            logger.debug("🧹 Bits de resultado limpos (atômico)")
        return result
    
    def send_inspection_result(self, approved: bool, is_stale_fn=None) -> bool:
        """
        Envia resultado de inspeção com handshake completo de 7 passos.

        Se is_stale_fn for fornecido e retornar True em qualquer momento,
        o handshake é abortado imediatamente (resultado superseded por um mais
        recente). Isso evita que resultados antigos fiquem na fila e sejam
        enviados ao PLC com atraso, causando confusão de aprovado/rejeitado.

        Args:
            approved: True para aprovado, False para rejeitado
            is_stale_fn: Callable que retorna True se este resultado foi
                         superado por um mais recente (opcional)

        Returns:
            True se handshake completo de 7 passos foi bem-sucedido
        """
        resultado_str = 'APROVADO' if approved else 'REJEITADO'
        _safe_log(f"INICIANDO ENVIO DE RESULTADO: {resultado_str}")

        # Verificar se já foi superado antes de começar
        if is_stale_fn and is_stale_fn():
            _safe_log(f"[HANDSHAKE] {resultado_str} DESCARTADO — resultado mais recente já disponível")
            return False

        ack_timeout_ms = (self.config.acknowledge_timeout
                         if hasattr(self.config, 'acknowledge_timeout')
                         else 10000)

        # Sem pausar o heartbeat: o BIT 4 continua alternando normalmente
        # enquanto o handshake de 7 passos é executado.
        result = self._execute_handshake(approved, resultado_str, ack_timeout_ms, is_stale_fn)

        if is_stale_fn and is_stale_fn():
            try:
                self.clear_result_bits()
            except Exception:
                pass

        return result

    def _execute_handshake(self, approved: bool, resultado_str: str,
                           ack_timeout_ms: int = 60000, is_stale_fn=None) -> bool:
        """Handshake de 7 passos conforme protocolo definido.
        Polling a cada 50ms. ack_timeout_ms controla o timeout dos PASSOS 4 e 6."""

        _hs_start = time.time()

        def _ms() -> str:
            return f"{(time.time() - _hs_start) * 1000:.0f}ms"

        _safe_log(f"╔══ HANDSHAKE INICIADO ══ {resultado_str} ══╗")

        # ── PASSO 1: Sistema habilita BIT 4 (pronto para funcionar) ──
        _safe_log("║ PASSO 1: Sistema habilita BIT 4 (pronto para funcionar)")
        if not self.is_system_enabled():
            _safe_log(f"║          └ BIT 4 = FALSE — sistema NÃO habilitado, ABORTADO ({_ms()})")
            _safe_log("╚══ HANDSHAKE ABORTADO (PASSO 1) ══╝")
            return False
        _safe_log(f"║          └ BIT 4 = TRUE confirmado ({_ms()})")

        # ── PASSO 2: Processa inspeção (já executado antes de enviar) ──
        _safe_log("║ PASSO 2: Processa inspeção (já executado antes de enviar)")
        _safe_log(f"║          └ Resultado: {resultado_str}")

        # ── PASSO 3: Envia resultado ao PLC ──
        _safe_log("║ PASSO 3: Envia resultado ao PLC:")
        if approved:
            _safe_log("║          ├ APROVADO:  BIT 5 = TRUE,  BIT 6 = FALSE")
            result_sent = self.set_peca_aprovada()
        else:
            _safe_log("║          └ REJEITADO: BIT 5 = FALSE, BIT 6 = TRUE")
            result_sent = self.set_peca_rejeitada()

        if not result_sent:
            _safe_log(f"║          └ FALHA na escrita — ABORTADO ({_ms()})")
            _safe_log("╚══ HANDSHAKE ABORTADO (PASSO 3) ══╝")
            return False
        _safe_log(f"║          └ Bits escritos com sucesso ({_ms()})")

        # ── PASSO 4: Aguarda PLC enviar DBX2.0 = TRUE (acknowledge) ──
        _safe_log(f"║ PASSO 4: Aguarda PLC enviar DBX2.0 (BIT16) = TRUE (acknowledge) — polling 50ms, timeout {ack_timeout_ms}ms")
        p4_start = time.time()
        if not self._wait_acknowledge_true(timeout_ms=ack_timeout_ms, is_stale_fn=is_stale_fn):
            p4_ms = (time.time() - p4_start) * 1000
            _safe_log(f"║          └ TIMEOUT/ABORT aguardando DBX2.0 = TRUE após {p4_ms:.0f}ms")
            _safe_log("╚══ HANDSHAKE ABORTADO (PASSO 4 TIMEOUT) ══╝")
            return False
        p4_ms = (time.time() - p4_start) * 1000
        _safe_log(f"║          └ DBX2.0 = TRUE recebido em {p4_ms:.0f}ms ({_ms()})")

        # ── PASSO 5: Limpa bits de resultado ──
        _safe_log("║ PASSO 5: Limpa bits de resultado:")
        self.clear_result_bits()
        _safe_log(f"║          └ DBX0.5 = FALSE, DBX0.6 = FALSE ({_ms()})")

        # ── PASSO 6: Aguarda PLC enviar DBX2.0 = FALSE (confirmação) ──
        _safe_log(f"║ PASSO 6: Aguarda PLC enviar DBX2.0 (BIT16) = FALSE (confirmação) — polling 50ms, timeout {ack_timeout_ms}ms")
        p6_start = time.time()
        if not self._wait_acknowledge_false(timeout_ms=ack_timeout_ms, is_stale_fn=is_stale_fn):
            p6_ms = (time.time() - p6_start) * 1000
            _safe_log(f"║          └ TIMEOUT/ABORT aguardando DBX2.0 = FALSE após {p6_ms:.0f}ms")
            _safe_log("╚══ HANDSHAKE ABORTADO (PASSO 6 TIMEOUT) ══╝")
            return False
        p6_ms = (time.time() - p6_start) * 1000
        _safe_log(f"║          └ DBX2.0 = FALSE recebido em {p6_ms:.0f}ms ({_ms()})")

        # ── PASSO 7: Finaliza processamento da imagem ──
        total_ms = (time.time() - _hs_start) * 1000
        _safe_log("║ PASSO 7: Finaliza processamento da imagem")
        _safe_log(f"║          └ Retorna TRUE (sucesso) — total {total_ms:.0f}ms")
        _safe_log("╚══════════════════════════════════════════════╝")

        if PLC_LOGGER_AVAILABLE:
            plc_logger.inspection_result(
                filename="<imagem>",
                approved=approved,
                score=1.0 if approved else 0.0,
                defects=0 if approved else 1
            )

        return True
    
    def _wait_bits_cleared(self, timeout_ms: Optional[int] = 30000) -> bool:
        """Aguarda BIT5 E BIT6 ficarem FALSE (reconhecimento implícito do PLC)."""
        start_time = time.time()
        poll_interval = 0.2  # 200ms - mais rápido que antes
        log_interval = 3.0   # Log a cada 3s
        last_log_time = start_time
        
        while self._running:
            bit5 = self.read_bit_peca_aprovada()
            bit6 = self.read_bit_peca_rejeitada()
            
            # PLC zerou ambos os bits - reconhecimento implícito!
            if not bit5 and not bit6:
                elapsed = (time.time() - start_time) * 1000
                _safe_log(f"✅ PLC zerou BIT5/BIT6 em {elapsed:.0f}ms (ACK implícito)")
                return True
            
            # Log periódico
            now = time.time()
            if now - last_log_time >= log_interval:
                elapsed = (now - start_time) * 1000
                _safe_log(f"⏳ Aguardando PLC zerar BIT5/BIT6... BIT5={bit5}, BIT6={bit6} ({elapsed:.0f}ms)")
                last_log_time = now
            
            # Verificar timeout apenas se definido
            if timeout_ms is not None:
                if (time.time() - start_time) * 1000 >= timeout_ms:
                    elapsed = (time.time() - start_time) * 1000
                    logger.warning(f"⚠️ Timeout aguardando bits serem zerados ({elapsed:.0f}ms)")
                    return False
            
            time.sleep(poll_interval)
        return False  # _running = False (shutdown)
    
    def _wait_bit_state(self, expected: bool, timeout_ms: Optional[int] = None, is_stale_fn=None) -> bool:
        """Aguarda plc_pronto (BIT 7) atingir o estado esperado.

        Args:
            expected: Estado esperado (True ou False)
            timeout_ms: Timeout em ms; None = sem timeout
            is_stale_fn: Callback; se retornar True, aborta o handshake
        """
        start_time = time.time()
        poll_interval = 0.05
        log_interval = 3.0
        last_log_time = start_time
        state_str = "TRUE" if expected else "FALSE"

        while self._running:
            if is_stale_fn and is_stale_fn():
                _safe_log("⚠️ Handshake abortado — resultado mais recente disponível")
                return False

            if self.read_bit_plc_pronto() == expected:
                return True

            now = time.time()
            if now - last_log_time >= log_interval:
                elapsed = (now - start_time) * 1000
                _safe_log(f"║          ⏳ Aguardando BIT 7 = {state_str}... ({elapsed:.0f}ms)")
                last_log_time = now

            if timeout_ms is not None and timeout_ms > 0:
                if (time.time() - start_time) * 1000 >= timeout_ms:
                    elapsed = (time.time() - start_time) * 1000
                    logger.warning(f"⚠️ Timeout aguardando BIT 7 = {state_str} ({elapsed:.0f}ms)")
                    return False

            time.sleep(poll_interval)
        return False  # _running = False (shutdown)

    def _wait_acknowledge_true(self, timeout_ms: Optional[int] = None, is_stale_fn=None) -> bool:
        """Aguarda BIT 7 ficar TRUE (PASSO 4 do handshake de 7 passos)."""
        _t = timeout_ms if timeout_ms is not None else (self.config.max_handshake_timeout_ms or None)
        return self._wait_bit_state(True, timeout_ms=_t, is_stale_fn=is_stale_fn)

    def _wait_acknowledge_false(self, timeout_ms: Optional[int] = None, is_stale_fn=None) -> bool:
        """Aguarda BIT 7 ficar FALSE (PASSO 6 do handshake de 7 passos)."""
        _t = timeout_ms if timeout_ms is not None else (self.config.max_handshake_timeout_ms or None)
        return self._wait_bit_state(False, timeout_ms=_t, is_stale_fn=is_stale_fn)
    
    def is_system_enabled(self) -> bool:
        """Verifica se sistema está habilitado.
        Com heartbeat ativo, usa estado interno (_sistema_habilitado) pois o BIT 4
        físico alterna TRUE/FALSE a cada 1s - leitura direta daria falsos negativos.
        Sem heartbeat, lê o BIT 4 diretamente do PLC.
        """
        if self.status != PLCStatus.CONNECTED:
            return False
        if self._heartbeat_config.get('enabled', False):
            # Heartbeat ativo: considera habilitado se heartbeat está rodando
            # (o _sistema_habilitado interno é atualizado pelo monitor)
            return True
        return self.read_bit_sistema_habilitado()
    
    def get_status(self) -> Dict[str, Any]:
        """Retorna status completo do sistema"""
        uptime = time.time() - self._statistics['uptime_start']
        
        return {
            'status': self.status,
            'connected': self.status == PLCStatus.CONNECTED,
            'system_enabled': self.is_system_enabled(),
            'last_error': self._last_error,
            'statistics': {
                **self._statistics,
                'uptime_hours': uptime / 3600
            },
            'bits': {
                'sistema_habilitado': self.read_bit_sistema_habilitado(),
                'peca_aprovada': self.read_bit_peca_aprovada(),
                'peca_rejeitada': self.read_bit_peca_rejeitada(),
                'plc_pronto': self.read_bit_plc_pronto()
            } if self.status == PLCStatus.CONNECTED else {}
        }
    
    def test_connection(self) -> bool:
        """Testa a conexão com o PLC"""
        if not SNAP7_AVAILABLE:
            return True  # Simulação sempre OK
        
        try:
            return self._client and self._client.get_connected()
        except Exception:
            return False
