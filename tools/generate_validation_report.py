"""
Gerador de Relatório Diário de Validação
Para uso durante FASE 3 (Piloto em Linha)
"""
import re
import json
from pathlib import Path
from datetime import datetime, timedelta
from typing import List, Dict
from collections import defaultdict, Counter


class DailyReportGenerator:
    """Analisa logs do sistema e gera relatório diário"""
    
    def __init__(self, log_dir: str = "logs", output_dir: str = "reports"):
        self.log_dir = Path(log_dir)
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(exist_ok=True)
    
    def parse_inspection_log(self, log_content: str) -> List[Dict]:
        """Extrai informações de inspeções dos logs"""
        inspections = []
        
        # Padrão: RESULT | IMG_xxx.jpg | APROVADO/REJEITADO | Score:x.xx | Defects:n | ...
        pattern = r'RESULT \| (.*?) \| (APROVADO|REJEITADO) \| Score:([\d.]+) \| Defects:(\d+)'
        
        for match in re.finditer(pattern, log_content):
            image_id = match.group(1)
            resultado = match.group(2)
            score = float(match.group(3))
            num_defeitos = int(match.group(4))
            
            inspections.append({
                'image_id': image_id,
                'resultado': resultado,
                'score': score,
                'num_defeitos': num_defeitos
            })
        
        return inspections
    
    def parse_plc_events(self, log_content: str) -> Dict:
        """Extrai eventos de PLC dos logs"""
        eventos = {
            'conexoes': 0,
            'desconexoes': 0,
            'envios_ok': 0,
            'timeouts': 0,
            'erros_comunicacao': 0
        }
        
        # Conexões
        eventos['conexoes'] = len(re.findall(r'CONEXÃO.*SUCESSO', log_content))
        eventos['desconexoes'] = len(re.findall(r'Desconectado do PLC', log_content))
        
        # Envios
        eventos['envios_ok'] = len(re.findall(r'RESULTADO PROCESSADO COM SUCESSO', log_content))
        eventos['timeouts'] = len(re.findall(r'Timeout aguardando BIT 7', log_content))
        
        # Erros
        eventos['erros_comunicacao'] = len(re.findall(r'ERRO.*PLC|FALHA.*PLC', log_content))
        
        return eventos
    
    def parse_performance_metrics(self, log_content: str) -> Dict:
        """Extrai métricas de performance dos logs"""
        # Procura por tempos de processamento
        # Padrão pode variar, aqui é um exemplo
        tempos = []
        pattern = r'tempo[_\s]processamento[_\s:]+(\d+\.?\d*)\s*ms'
        
        for match in re.finditer(pattern, log_content, re.IGNORECASE):
            tempos.append(float(match.group(1)))
        
        if not tempos:
            return {'tempo_medio_ms': 0, 'tempo_max_ms': 0, 'tempo_min_ms': 0}
        
        return {
            'tempo_medio_ms': sum(tempos) / len(tempos),
            'tempo_max_ms': max(tempos),
            'tempo_min_ms': min(tempos),
            'total_medicoes': len(tempos)
        }
    
    def generate_daily_report(self, date: str = None) -> Dict:
        """Gera relatório para uma data específica (YYYY-MM-DD)"""
        
        if date is None:
            date = datetime.now().strftime("%Y-%m-%d")
        
        print(f"Gerando relatório para {date}...")
        
        # Procura arquivos de log do dia
        log_files = list(self.log_dir.glob(f"*{date.replace('-', '')}*.log"))
        if not log_files:
            log_files = list(self.log_dir.glob("*.log"))  # Fallback para todos os logs
        
        if not log_files:
            print(f"❌ Nenhum arquivo de log encontrado em {self.log_dir}")
            return {}
        
        print(f"Analisando {len(log_files)} arquivo(s) de log...")
        
        # Concatena conteúdo de todos os logs
        all_logs = ""
        for log_file in log_files:
            try:
                with open(log_file, 'r', encoding='utf-8', errors='ignore') as f:
                    all_logs += f.read() + "\n"
            except Exception as e:
                print(f"⚠️  Erro ao ler {log_file}: {e}")
        
        # Analisa logs
        inspections = self.parse_inspection_log(all_logs)
        plc_events = self.parse_plc_events(all_logs)
        performance = self.parse_performance_metrics(all_logs)
        
        # Estatísticas de inspeção
        total_inspecoes = len(inspections)
        aprovadas = sum(1 for i in inspections if i['resultado'] == 'APROVADO')
        rejeitadas = total_inspecoes - aprovadas
        
        # Distribuição de defeitos
        defeitos_dist = Counter(i['num_defeitos'] for i in inspections)
        
        # Scores médios
        scores = [i['score'] for i in inspections] if inspections else [0]
        
        report = {
            'data': date,
            'timestamp_geracao': datetime.now().isoformat(),
            'inspecoes': {
                'total': total_inspecoes,
                'aprovadas': aprovadas,
                'rejeitadas': rejeitadas,
                'taxa_aprovacao_pct': (aprovadas / total_inspecoes * 100) if total_inspecoes > 0 else 0,
                'taxa_rejeicao_pct': (rejeitadas / total_inspecoes * 100) if total_inspecoes > 0 else 0
            },
            'scores': {
                'medio': sum(scores) / len(scores) if scores else 0,
                'maximo': max(scores) if scores else 0,
                'minimo': min(scores) if scores else 0
            },
            'defeitos': {
                'distribuicao': dict(defeitos_dist),
                'total_com_defeitos': sum(count for num_def, count in defeitos_dist.items() if num_def > 0)
            },
            'plc': plc_events,
            'performance': performance,
            'disponibilidade': {
                'uptime_estimado_pct': self._calculate_uptime(all_logs),
                'total_erros': plc_events['erros_comunicacao'] + plc_events['timeouts']
            }
        }
        
        # Salva relatório
        self._save_report(report, date)
        
        return report
    
    def _calculate_uptime(self, log_content: str) -> float:
        """Estima uptime do sistema baseado nos logs"""
        # Procura por eventos de conexão/desconexão
        conexoes = len(re.findall(r'CONEXÃO.*SUCESSO|Sistema habilitado', log_content))
        desconexoes = len(re.findall(r'Desconectado|ERRO.*CONEXÃO', log_content))
        
        if conexoes == 0:
            return 0.0
        
        # Estimativa simples: proporção de tempo conectado
        uptime = ((conexoes - desconexoes) / conexoes * 100) if conexoes > 0 else 0
        return max(0, min(100, uptime))  # Limita entre 0-100%
    
    def _save_report(self, report: Dict, date: str):
        """Salva relatório em múltiplos formatos"""
        
        # JSON
        json_path = self.output_dir / f"relatorio_diario_{date}.json"
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
        
        # Texto formatado
        txt_path = self.output_dir / f"relatorio_diario_{date}.txt"
        with open(txt_path, 'w', encoding='utf-8') as f:
            f.write("="*80 + "\n")
            f.write("RELATÓRIO DIÁRIO DE VALIDAÇÃO - SISTEMA DE INSPEÇÃO YOLO\n")
            f.write(f"Data: {date}\n")
            f.write(f"Gerado em: {report['timestamp_geracao']}\n")
            f.write("="*80 + "\n\n")
            
            # Inspeções
            f.write("📊 INSPEÇÕES REALIZADAS\n")
            f.write("-" * 80 + "\n")
            f.write(f"  Total de Inspeções: {report['inspecoes']['total']}\n")
            f.write(f"  ✅ Aprovadas: {report['inspecoes']['aprovadas']} ({report['inspecoes']['taxa_aprovacao_pct']:.2f}%)\n")
            f.write(f"  ❌ Rejeitadas: {report['inspecoes']['rejeitadas']} ({report['inspecoes']['taxa_rejeicao_pct']:.2f}%)\n\n")
            
            # Scores
            f.write("📈 SCORES DE CONFIANÇA\n")
            f.write("-" * 80 + "\n")
            f.write(f"  Média: {report['scores']['medio']:.4f}\n")
            f.write(f"  Máximo: {report['scores']['maximo']:.4f}\n")
            f.write(f"  Mínimo: {report['scores']['minimo']:.4f}\n\n")
            
            # Defeitos
            f.write("🔍 DISTRIBUIÇÃO DE DEFEITOS\n")
            f.write("-" * 80 + "\n")
            for num_def, count in sorted(report['defeitos']['distribuicao'].items()):
                f.write(f"  {num_def} defeito(s): {count} peças\n")
            f.write(f"\n  Total com defeitos: {report['defeitos']['total_com_defeitos']}\n\n")
            
            # PLC
            f.write("🔌 INTEGRAÇÃO PLC\n")
            f.write("-" * 80 + "\n")
            f.write(f"  Conexões: {report['plc']['conexoes']}\n")
            f.write(f"  Desconexões: {report['plc']['desconexoes']}\n")
            f.write(f"  Envios bem-sucedidos: {report['plc']['envios_ok']}\n")
            f.write(f"  ⚠️  Timeouts: {report['plc']['timeouts']}\n")
            f.write(f"  ❌ Erros de comunicação: {report['plc']['erros_comunicacao']}\n\n")
            
            # Performance
            f.write("⚡ PERFORMANCE\n")
            f.write("-" * 80 + "\n")
            if report['performance']['total_medicoes'] > 0:
                f.write(f"  Tempo médio: {report['performance']['tempo_medio_ms']:.2f} ms\n")
                f.write(f"  Tempo máximo: {report['performance']['tempo_max_ms']:.2f} ms\n")
                f.write(f"  Tempo mínimo: {report['performance']['tempo_min_ms']:.2f} ms\n")
                f.write(f"  Medições: {report['performance']['total_medicoes']}\n\n")
            else:
                f.write("  Sem dados de tempo de processamento\n\n")
            
            # Disponibilidade
            f.write("📡 DISPONIBILIDADE\n")
            f.write("-" * 80 + "\n")
            f.write(f"  Uptime estimado: {report['disponibilidade']['uptime_estimado_pct']:.2f}%\n")
            f.write(f"  Total de erros: {report['disponibilidade']['total_erros']}\n\n")
            
            # Avaliação de critérios
            f.write("✅ CRITÉRIOS DE VALIDAÇÃO\n")
            f.write("-" * 80 + "\n")
            
            # Critérios FASE 3 - Piloto
            criterios = {
                'Tempo médio < 2s': report['performance'].get('tempo_medio_ms', 0) < 2000,
                'Taxa erro PLC < 1%': (report['plc']['erros_comunicacao'] / max(1, report['inspecoes']['total']) * 100) < 1,
                'Uptime ≥ 95%': report['disponibilidade']['uptime_estimado_pct'] >= 95,
                'Mínimo 100 inspeções/dia': report['inspecoes']['total'] >= 100
            }
            
            for criterio, passou in criterios.items():
                status = "✅ APROVADO" if passou else "❌ REPROVADO"
                f.write(f"  {status}: {criterio}\n")
            
            f.write("\n" + "="*80 + "\n")
        
        print(f"✅ Relatório salvo: {txt_path}")
        print(f"✅ Dados JSON salvos: {json_path}")
    
    def generate_weekly_summary(self, start_date: str = None):
        """Gera resumo semanal consolidado"""
        
        if start_date is None:
            # Última semana
            start = datetime.now() - timedelta(days=7)
            start_date = start.strftime("%Y-%m-%d")
        
        print(f"Gerando resumo semanal a partir de {start_date}...")
        
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        
        weekly_data = {
            'total_inspecoes': 0,
            'total_aprovadas': 0,
            'total_rejeitadas': 0,
            'dias_analisados': 0,
            'uptime_medio': 0,
            'erros_plc_total': 0
        }
        
        for day_offset in range(7):
            date = (start_dt + timedelta(days=day_offset)).strftime("%Y-%m-%d")
            daily_report = self.generate_daily_report(date)
            
            if daily_report and daily_report.get('inspecoes', {}).get('total', 0) > 0:
                weekly_data['total_inspecoes'] += daily_report['inspecoes']['total']
                weekly_data['total_aprovadas'] += daily_report['inspecoes']['aprovadas']
                weekly_data['total_rejeitadas'] += daily_report['inspecoes']['rejeitadas']
                weekly_data['uptime_medio'] += daily_report['disponibilidade']['uptime_estimado_pct']
                weekly_data['erros_plc_total'] += daily_report['plc']['erros_comunicacao']
                weekly_data['dias_analisados'] += 1
        
        if weekly_data['dias_analisados'] > 0:
            weekly_data['uptime_medio'] /= weekly_data['dias_analisados']
        
        # Salva resumo semanal
        summary_path = self.output_dir / f"resumo_semanal_{start_date}.txt"
        with open(summary_path, 'w', encoding='utf-8') as f:
            f.write("="*80 + "\n")
            f.write("RESUMO SEMANAL DE VALIDAÇÃO\n")
            f.write(f"Período: {start_date} a {(start_dt + timedelta(days=6)).strftime('%Y-%m-%d')}\n")
            f.write("="*80 + "\n\n")
            
            f.write(f"Dias analisados: {weekly_data['dias_analisados']}\n")
            f.write(f"Total de inspeções: {weekly_data['total_inspecoes']}\n")
            f.write(f"Aprovadas: {weekly_data['total_aprovadas']}\n")
            f.write(f"Rejeitadas: {weekly_data['total_rejeitadas']}\n")
            f.write(f"Uptime médio: {weekly_data['uptime_medio']:.2f}%\n")
            f.write(f"Total erro PLC: {weekly_data['erros_plc_total']}\n\n")
        
        print(f"✅ Resumo semanal salvo: {summary_path}")
        
        return weekly_data


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Gerador de Relatórios de Validação")
    parser.add_argument('--date', type=str, help='Data no formato YYYY-MM-DD (padrão: hoje)')
    parser.add_argument('--logs', type=str, default='logs', help='Diretório de logs')
    parser.add_argument('--output', type=str, default='reports', help='Diretório de saída')
    parser.add_argument('--weekly', action='store_true', help='Gera resumo semanal')
    
    args = parser.parse_args()
    
    generator = DailyReportGenerator(log_dir=args.logs, output_dir=args.output)
    
    if args.weekly:
        generator.generate_weekly_summary(start_date=args.date)
    else:
        report = generator.generate_daily_report(date=args.date)
        
        if report:
            print("\n" + "="*80)
            print("RESUMO DO RELATÓRIO")
            print("="*80)
            print(f"Total de inspeções: {report['inspecoes']['total']}")
            print(f"Taxa de aprovação: {report['inspecoes']['taxa_aprovacao_pct']:.2f}%")
            print(f"Uptime: {report['disponibilidade']['uptime_estimado_pct']:.2f}%")
            print("="*80)
