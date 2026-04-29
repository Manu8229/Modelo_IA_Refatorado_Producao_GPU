# Como Adicionar Ícone Personalizado ao Executável

## Opção 1: Converter sua imagem (recomendado)

1. **Tenha uma imagem do seu logotipo** (PNG, JPG, etc) - idealmente **256x256 pixels** ou maior, fundo transparente

2. **Execute o conversor:**
   ```powershell
   python assets\convert_to_icon.py caminho\para\sua_logo.png
   ```
   
   Exemplo:
   ```powershell
   python assets\convert_to_icon.py C:\Downloads\logo_empresa.png
   ```

3. **Rebuild o executável:**
   ```powershell
   .\.venv\Scripts\pyinstaller.exe qt_gui.spec --noconfirm
   ```

## Opção 2: Usar ferramenta online

1. Visite: https://convertico.com/ ou https://www.icoconverter.com/
2. Faça upload da sua imagem
3. Baixe como `icon.ico`
4. Coloque em: `projeto_inspecao_yolo\assets\icon.ico`
5. Rebuild: `.\.venv\Scripts\pyinstaller.exe qt_gui.spec --noconfirm`

## Opção 3: Usar Pillow diretamente (Python)

```python
from PIL import Image

img = Image.open('logo.png')
img.save('assets/icon.ico', format='ICO', sizes=[(256,256)])
```

---

## Verificar o ícone aplicado

Após rebuild, verifique:
- `dist\InspecaoVisual\InspecaoVisual.exe` deve ter seu ícone personalizado
- Visível no explorador de arquivos do Windows
- Visível na barra de tarefas quando executando

## Dicas de Design

✓ **Quadrado** - Ícones funcionam melhor em 1:1 (mesma largura e altura)  
✓ **Simples** - Detalhes finos desaparecem em tamanhos pequenos (16x16)  
✓ **Alto contraste** - Facilita visualização  
✓ **Fundo transparente** - Melhor integração com o Windows  

### Tamanhos recomendados incluídos automaticamente:
- 16x16 - Barra de tarefas (pequena)
- 32x32 - Barra de tarefas (padrão)
- 48x48 - Explorador de arquivos
- 64x64 - Explorador (visualização grande)
- 128x128 - Desktop
- 256x256 - Alta resolução

---

**Arquivo de configuração:** O spec file já está configurado (`icon='assets/icon.ico'`)  
**Localização esperada:** `c:\Users\dw\Documents\projeto_inspecao_yolo\assets\icon.ico`
