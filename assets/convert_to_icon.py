"""
Converte uma imagem (PNG, JPG, etc) para formato .ico

Uso:
    python assets/convert_to_icon.py sua_logo.png
    
Saída: assets/icon.ico
"""
import sys
from pathlib import Path
from PIL import Image

def convert_to_ico(input_path: str, output_path: str = None):
    """Converte imagem para .ico com múltiplos tamanhos."""
    
    if output_path is None:
        output_path = Path(__file__).parent / "icon.ico"
    
    # Carregar imagem
    img = Image.open(input_path)
    
    # Converter para RGBA se necessário
    if img.mode != 'RGBA':
        img = img.convert('RGBA')
    
    # Criar múltiplos tamanhos (Windows usa diferentes tamanhos em diferentes contextos)
    sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    
    # Redimensionar e salvar como .ico
    img.save(
        output_path,
        format='ICO',
        sizes=sizes
    )
    
    print(f"OK Icone criado com sucesso: {output_path}")
    print(f"  Tamanhos incluídos: {', '.join([f'{w}x{h}' for w, h in sizes])}")
    print(f"\nAgora execute: pyinstaller qt_gui.spec --noconfirm")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python assets/convert_to_icon.py sua_imagem.png")
        print("\nExemplo:")
        print("  python assets/convert_to_icon.py logo_empresa.png")
        sys.exit(1)
    
    input_file = sys.argv[1]
    if not Path(input_file).exists():
        print(f"ERRO: Arquivo não encontrado: {input_file}")
        sys.exit(1)
    
    convert_to_ico(input_file)
