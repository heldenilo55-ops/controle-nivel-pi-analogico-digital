# Controle PI em uma bancada de nível

Material complementar do TCC de Heldenilo Aguiar Martins, Universidade Federal do Ceará.

O projeto reúne o firmware do ESP32, os programas de aquisição serial, os dados utilizados no trabalho e os scripts de análise. A comparação considera um controlador PI analógico e um PI digital na mesma bancada de nível.

## Organização

- `firmware/`: projeto PlatformIO e arquivo `EstabilidadeNivel.h` necessário à compilação.
- `aquisicao/`: monitor serial e interface gráfica.
- `ensaios/`: registros CSV empregados nas análises.
- `ferramentas/` e `outputs/`: programas de reprodução e arquivos de apoio. A pasta `outputs/` também contém scripts e dados necessários; não deve ser excluída integralmente.
- `cotacoes/`: levantamento original e revisão dos componentes.
- `VERSOES_OBSERVADAS.json`: versões encontradas na estação de desenvolvimento.

## Reproduzir as análises

Com Python disponível, execute na raiz desta pasta:

```sh
python -m pip install -r requirements-analise.txt
python reproduzir.py
```

Os programas produzem gráficos PNG/SVG e relatórios. Não geram o PDF do TCC. Os resultados dependem dos dados e das hipóteses descritas no manuscrito.

## Firmware

Abra `firmware/` como projeto PlatformIO. Os ajustes dos ensaios digitais descritos no TCC foram Kp=10,40, Ki=0,195 e período de atualização de 1 s. Valores persistidos na memória do ESP32 podem substituir os padrões do código. Executar as análises não grava o firmware no microcontrolador.

## Procedência

Os registros experimentais foram preservados. Alguns programas receberam adaptações de caminhos para permitir a reprodução fora da estação original. Os arquivos de terceiros, como MultiMap e LiquidCrystal, são obtidos pelas dependências do projeto, conforme suas próprias licenças.

O arquivo `MANIFESTO_SHA256.json` permite conferir a integridade dos arquivos distribuídos. Consulte também `LEIA-ME.txt` para os detalhes de operação.

## Publicação

Esta pasta foi preparada para envio ao repositório que o autor criar. Depois da publicação, o endereço definitivo deve ser incluído na seção de recursos de software e no Apêndice A do TCC. Nenhum endereço provisório foi inserido no manuscrito.
