"""Script para criar pares correspondentes de imagens para simulação"""

from pathlib import Path
import shutil

print("=" * 80)
print("CRIANDO PARES CORRESPONDENTES PARA SIMULAÇÃO")
print("=" * 80)

grad_dir = Path(r'C:\Users\dw\Documents\projeto_inspecao_yolo\data\images\gradient')
norm_dir = Path(r'C:\Users\dw\Documents\projeto_inspecao_yolo\data\images\normal')

# Pegar primeiras imagens gradient
grad_files = sorted(list(grad_dir.glob('*.png')))[:5]

print(f"\n📋 Criando pares para {len(grad_files)} imagens gradient...")

for grad_file in grad_files:
    # Extrair prefixo do nome
    # Formato: 251029_021417_0000000005_&Cam2Img.GradientY_sem_fundo.png
    parts = grad_file.name.split('&Cam2Img.')
    prefix = parts[0]  # 251029_021417_0000000005_
    
    # Criar nome correspondente da imagem Normal
    # Usar mesma imagem Normal de referência para todos (para teste)
    norm_source = list(norm_dir.glob('*.jpg'))[0] if list(norm_dir.glob('*.jpg')) else None
    
    if not norm_source:
        print(f"❌ Nenhuma imagem Normal encontrada!")
        break
    
    # Criar novo nome para Normal correspondente
    new_norm_name = f"{prefix}&Cam2Img.Normal.jpg"
    new_norm_path = norm_dir / new_norm_name
    
    # Copiar se não existir
    if not new_norm_path.exists():
        shutil.copy2(norm_source, new_norm_path)
        print(f"✅ Criado par:")
        print(f"   Gradient: {grad_file.name}")
        print(f"   Normal:   {new_norm_name}")
    else:
        print(f"⏭️  Par já existe: {new_norm_name}")

print(f"\n" + "=" * 80)
print(f"VERIFICANDO PARES CRIADOS")
print(f"=" * 80)

# Verificar novamente
CAM_TOKEN = "&Cam2Img."

def prefix_before_cam_token(filename: str) -> str:
    i = filename.find(CAM_TOKEN)
    if i == -1:
        return Path(filename).stem
    return filename[:i]

grad_keys = {prefix_before_cam_token(f.name): f.name for f in grad_dir.glob('*.png')}
norm_keys = {prefix_before_cam_token(f.name): f.name for f in norm_dir.glob('*.*') if f.name != '.gitkeep'}

matching = set(grad_keys.keys()) & set(norm_keys.keys())

print(f"\n✅ Pares completos: {len(matching)}")
for key in sorted(matching)[:5]:
    print(f"  • {key}")
    print(f"    - Gradient: {grad_keys[key]}")
    print(f"    - Normal:   {norm_keys[key]}")

print(f"\n" + "=" * 80)
print(f"RESULTADO FINAL")
print(f"=" * 80)
print(f"  Total Gradient: {len(grad_keys)}")
print(f"  Total Normal: {len(norm_keys)}")
print(f"  Pares Completos: {len(matching)}")

if len(matching) > 0:
    print(f"\n🎉 SUCESSO! Sistema agora pode detectar {len(matching)} pares!")
    print(f"\n💡 NOTA: As imagens Normal foram duplicadas de uma referência.")
    print(f"   Isso é suficiente para testar o sistema de detecção de pares.")
else:
    print(f"\n⚠️ Ainda há problemas na detecção de pares.")

print(f"=" * 80)
