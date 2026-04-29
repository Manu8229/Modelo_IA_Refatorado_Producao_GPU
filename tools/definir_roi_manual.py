"""Ferramenta interativa para definir ROI retangular manualmente.

Uso:
    python tools/definir_roi_manual.py
    
Instruções:
    1. Clique e arraste para desenhar um retângulo sobre a área de interesse
    2. Pressione ENTER para confirmar
    3. Pressione ESC para cancelar
    4. Pressione 'R' para resetar a seleção
"""

import cv2
import numpy as np
from pathlib import Path
import json
import sys


class ROISelector:
    def __init__(self, image_path: str, max_display_size=(3000, 3000)):  # Tamanho maior para mostrar real
        self.image_path = image_path
        self.image = cv2.imread(image_path)
        if self.image is None:
            raise ValueError(f"Não foi possível carregar: {image_path}")
        
        # Usar tamanho real da imagem (sem redimensionar)
        h, w = self.image.shape[:2]
        self.scale = 1.0  # Sempre usar escala 1:1
        
        self.display_image = self.image.copy()
        print(f"    📐 Imagem no tamanho real: {w}x{h}")
        
        self.original = self.display_image.copy()
        self.drawing = False
        self.start_point = None
        self.end_point = None
        self.roi_rect = None
        
        self.window_name = "Selecionar ROI - Arraste para desenhar retangulo"
        
    def mouse_callback(self, event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN:
            self.drawing = True
            self.start_point = (x, y)
            self.end_point = (x, y)
            
        elif event == cv2.EVENT_MOUSEMOVE:
            if self.drawing:
                self.end_point = (x, y)
                self.update_display()
                
        elif event == cv2.EVENT_LBUTTONUP:
            self.drawing = False
            self.end_point = (x, y)
            self.update_display()
            
    def update_display(self):
        display = self.original.copy()
        
        if self.start_point and self.end_point:
            cv2.rectangle(display, self.start_point, self.end_point, (0, 255, 0), 2)
            
            # Mostrar dimensões
            x1, y1 = self.start_point
            x2, y2 = self.end_point
            w = abs(x2 - x1)
            h = abs(y2 - y1)
            text = f"{w}x{h}px"
            cv2.putText(display, text, (min(x1, x2), min(y1, y2) - 10),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        
        cv2.imshow(self.window_name, display)
        
    def get_roi_rect(self):
        """Retorna (x, y, width, height) nas coordenadas originais da imagem."""
        if not self.start_point or not self.end_point:
            return None
            
        x1, y1 = self.start_point
        x2, y2 = self.end_point
        
        x = min(x1, x2)
        y = min(y1, y2)
        w = abs(x2 - x1)
        h = abs(y2 - y1)
        
        # Converter para coordenadas originais se imagem foi redimensionada
        if self.scale < 1.0:
            x = int(x / self.scale)
            y = int(y / self.scale)
            w = int(w / self.scale)
            h = int(h / self.scale)
        
        return (x, y, w, h)
    
    def run(self):
        cv2.namedWindow(self.window_name, cv2.WINDOW_NORMAL)
        cv2.setMouseCallback(self.window_name, self.mouse_callback)
        cv2.imshow(self.window_name, self.display_image)
        
        print("\n" + "="*60)
        print("SELEÇÃO DE ROI MANUAL")
        print("="*60)
        print("  📐 Imagem exibida no tamanho real")
        print("Instruções:")
        print("  1. Clique e arraste para desenhar retângulo")
        print("  2. Pressione ENTER para confirmar")
        print("  3. Pressione ESC para cancelar")
        print("  4. Pressione 'R' para resetar")
        print("  5. Use scroll do mouse para zoom (se necessário)")
        print("="*60 + "\n")
        
        while True:
            key = cv2.waitKey(1) & 0xFF
            
            if key == 13:  # ENTER
                roi = self.get_roi_rect()
                if roi:
                    cv2.destroyAllWindows()
                    return roi
                    
            elif key == 27:  # ESC
                cv2.destroyAllWindows()
                return None
                
            elif key == ord('r') or key == ord('R'):
                self.start_point = None
                self.end_point = None
                cv2.imshow(self.window_name, self.original)


def process_images_for_roi():
    """Processa múltiplas imagens para definir ROI."""
    
    # Diretórios de imagens
    gradient_dir = Path("data/images/gradient")
    normal_dir = Path("data/images/normal")
    
    # Coletar imagens
    gradient_files = sorted(gradient_dir.glob("*.jpg"))
    
    if not gradient_files:
        print("❌ Nenhuma imagem encontrada em data/images/gradient/")
        return
    
    print(f"✓ Encontradas {len(gradient_files)} imagens GRADIENT")
    print("\nVamos definir a ROI em algumas imagens para calcular uma média.\n")
    
    rois = []
    
    # Processar até 5 imagens para definir ROI
    for i, grad_file in enumerate(gradient_files[:5], 1):
        print(f"\n[{i}/5] Processando: {grad_file.name}")
        
        selector = ROISelector(str(grad_file))
        roi = selector.run()
        
        if roi:
            x, y, w, h = roi
            print(f"    ✓ ROI definida: x={x}, y={y}, w={w}, h={h}")
            rois.append(roi)
        else:
            print(f"    ⚠ ROI cancelada")
    
    if not rois:
        print("\n❌ Nenhuma ROI foi definida!")
        return
    
    # Calcular ROI média
    x_avg = int(np.mean([r[0] for r in rois]))
    y_avg = int(np.mean([r[1] for r in rois]))
    w_avg = int(np.mean([r[2] for r in rois]))
    h_avg = int(np.mean([r[3] for r in rois]))
    
    roi_media = {
        "x": x_avg,
        "y": y_avg,
        "width": w_avg,
        "height": h_avg,
        "samples": len(rois),
        "all_rois": [{"x": r[0], "y": r[1], "width": r[2], "height": r[3]} for r in rois]
    }
    
    print("\n" + "="*60)
    print("RESULTADO - ROI MÉDIA CALCULADA")
    print("="*60)
    print(f"Baseado em {len(rois)} imagens:")
    print(f"  X: {x_avg}")
    print(f"  Y: {y_avg}")
    print(f"  Largura: {w_avg}")
    print(f"  Altura: {h_avg}")
    print("="*60)
    
    # Salvar em arquivo JSON
    output_file = Path("data/roi_manual.json")
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(roi_media, f, indent=2, ensure_ascii=False)
    
    print(f"\n✅ ROI salva em: {output_file}")
    
    # Atualizar config.yaml
    print("\n📝 Para ativar a ROI, edite config.yaml:")
    print(f"""
roi_manual:
  enabled: true
  x: {x_avg}
  y: {y_avg}
  width: {w_avg}
  height: {h_avg}
    """)
    
    # Visualizar ROI na primeira imagem
    if gradient_files:
        test_img = cv2.imread(str(gradient_files[0]))
        cv2.rectangle(test_img, (x_avg, y_avg), 
                     (x_avg + w_avg, y_avg + h_avg), (0, 255, 0), 3)
        cv2.putText(test_img, "ROI MEDIA", (x_avg, y_avg - 10),
                   cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
        
        preview_path = Path("data/output/roi_manual_preview.png")
        cv2.imwrite(str(preview_path), test_img)
        print(f"✅ Preview salvo em: {preview_path}")


if __name__ == "__main__":
    try:
        process_images_for_roi()
    except Exception as e:
        print(f"\n❌ ERRO: {e}")
        import traceback
        traceback.print_exc()
