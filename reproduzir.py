from pathlib import Path
import subprocess, sys
root=Path(__file__).resolve().parent
(root/'outputs').mkdir(exist_ok=True)
scripts=[
    'ferramentas/analisar_vazao_volume_tempo.py',
    'outputs/reproduzir_calibracao.py',
    'outputs/analisar_analogico_20261130.py',
    'outputs/selecionar_digital_20261130.py',
    'outputs/reproduzir_comparacao_experimental.py',
    'outputs/recalcular_sg3525_faixa_ativa_20261204.py',
    'outputs/projeto_pi_por_polos_20261205.py',
    'outputs/calcular_banda_amostragem_20261205.py']
for script in scripts:
    print('Executando:',script,flush=True)
    subprocess.run([sys.executable,str(root/script)],cwd=root,check=True)
print('Analises concluidas. Resultados e figuras na pasta outputs. Nenhum PDF gerado.')
