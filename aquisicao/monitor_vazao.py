"""Grafico de nivel por tempo do ESP32 e captura CSV independente da tela."""

import argparse
import csv
import math
from datetime import datetime
from pathlib import Path
import queue
import threading
import time


def interpretar_linha(linha):
    """Aceita a telemetria rotulada do firmware; ignora mensagens de boot/rede."""
    if not linha.startswith(">"):
        return None
    try:
        campos = dict(parte.split(":", 1) for parte in linha[1:].strip().split(","))
        t, nivel = (float(campos[k]) for k in ("Tempo_s", "Nivel_cm"))
        # Monitoramento nao mede o PWM do controlador analogico.
        pwm = "" if campos.get("Modo") == "LEI" else float(campos["PWM_pct"])
    except (ValueError, KeyError):
        return None
    if not all(math.isfinite(v) for v in (t, nivel)):
        return None
    if t < 0 or (pwm != "" and (not math.isfinite(pwm) or not 0 <= pwm <= 100)):
        return None
    return t, nivel, pwm


def capturar(porta, arquivo, eventos, parar, simular=False):
    """Grava todas as leituras validas, mesmo quando o grafico mostra so uma janela."""
    sessao = 1
    ultimo_tempo = None
    inicio = time.monotonic()
    ultimo_estado = None
    ultima_referencia = None
    ultimo_modo = None
    try:
        escritor = csv.writer(arquivo)
        escritor.writerow(["origem", "sessao", "tempo_s", "nivel_cm", "pwm_pct",
                           "equilibrio", "tend_cm_min", "desvio_cm", "referencia_cm", "modo",
                           "coleta_s", "ate_est_s", "estavel_s", "ultimo_estavel_s", "ativo",
                           "kp", "ki", "ta_s"])
        arquivo.flush()
        while not parar.is_set():
            if simular:
                equilibrio, tendencia, desvio = "AGU", "", ""
                referencia, modo = "", "SIM"
                contexto = dict(modo=modo, referencia=referencia)
                t = time.monotonic() - inicio
                valores = (t, 5 + 0.12 * t + 0.02 * math.sin(t), 40.0)
                parar.wait(0.1)
            else:
                linha = porta.readline().decode("utf-8", errors="replace").strip()
                valores = interpretar_linha(linha)
                if valores is None:
                    continue
                equilibrio, tendencia, desvio = interpretar_estabilidade(linha)
                referencia, modo = interpretar_referencia(linha)
                contexto = interpretar_contexto(linha)
            t, nivel, pwm = valores
            if ultimo_tempo is not None and t < ultimo_tempo:
                sessao += 1
                eventos.put(("reinicio", sessao))
                ultimo_estado = None
                ultima_referencia = None
                ultimo_modo = None
            ultimo_tempo = t
            escritor.writerow(["simulacao" if simular else "esp32", sessao, t, nivel, pwm,
                               equilibrio, tendencia, desvio, referencia, modo,
                               *(contexto.get(k, "") for k in ("coleta_s", "ate_est_s", "estavel_s", "ultimo_estavel_s", "ativo", "kp", "ki", "ta_s"))])
            arquivo.flush()
            eventos.put(("contexto", contexto))
            eventos.put(("leitura", (*valores, equilibrio, tendencia, desvio)))
            if modo != ultimo_modo:
                print(f"Modo: {NOMES_MODOS.get(modo, 'nao informado pelo firmware')}")
                ultimo_modo = modo
            if modo == "MF" and referencia != "" and referencia != ultima_referencia:
                print(f"t={t:.3f}s | Referencia: {referencia:.3f} cm | {modo}")
            ultima_referencia = referencia
            if equilibrio != ultimo_estado:
                detalhe = ""
                if equilibrio == "EST" and contexto.get("ate_est_s", "") != "":
                    detalhe = f" | Primeira deteccao apos {contexto['ate_est_s']:.1f}s de coleta"
                elif ultimo_estado == "EST" and contexto.get("ultimo_estavel_s", "") != "":
                    detalhe = f" | Periodo estavel durou {contexto['ultimo_estavel_s']:.1f}s"
                print(f"t={t:.1f}s | EQ:{equilibrio} | {DESCRICOES[equilibrio]}{detalhe}")
                ultimo_estado = equilibrio
    except Exception as erro:
        eventos.put(("erro", str(erro)))
    finally:
        eventos.put(("fim", None))


DESCRICOES = {"AGU": "aguardando historico/confirmacao", "INS": "nivel fora dos criterios de estabilidade",
              "EST": "estavel pelo criterio configurado", "---": "firmware sem indicador"}
CORES = {"AGU": "#956600", "INS": "#b43a31", "EST": "#1e8042", "---": "#666666"}
NOMES_MODOS = {"MA": "Malha aberta", "MF": "Malha fechada", "LEI": "Monitoramento do controlador analogico", "SIM": "Simulacao"}


def interpretar_estabilidade(linha):
    """Usa o resultado do ESP32 para concordar com o LCD; firmware antigo e aceito."""
    try:
        campos = dict(parte.split(":", 1) for parte in linha[1:].strip().split(","))
        estado = campos.get("EQ", "---")
        if estado not in DESCRICOES:
            return "---", "", ""
        def numero(chave):
            valor = float(campos.get(chave, "nan"))
            return valor if math.isfinite(valor) else ""
        return estado, numero("Tend_cm_min"), numero("Desvio_cm")
    except (ValueError, KeyError):
        return "---", "", ""


def interpretar_referencia(linha):
    """Metadados opcionais; firmware anterior produz campos vazios no CSV."""
    try:
        campos = dict(parte.split(":", 1) for parte in linha[1:].strip().split(","))
        modo = campos.get("Modo", "")
        if modo not in ("MA", "MF", "LEI"):
            modo = ""
        referencia = float(campos.get("Ref_cm", "nan"))
        return (referencia if math.isfinite(referencia) and modo != "LEI" else ""), modo
    except ValueError:
        return "", ""


def interpretar_contexto(linha):
    referencia, modo = interpretar_referencia(linha)
    contexto = dict(referencia=referencia, modo=modo)
    try:
        campos = dict(parte.split(":", 1) for parte in linha[1:].strip().split(","))
    except ValueError:
        return contexto
    for chave, origem in (("coleta_s", "Coleta_s"), ("ate_est_s", "Ate_EST_s"),
                           ("estavel_s", "Estavel_s"), ("ultimo_estavel_s", "Ultimo_EST_s"), ("ativo", "Ativo")):
        try:
            valor = float(campos.get(origem, "nan"))
            contexto[chave] = valor if math.isfinite(valor) and valor >= 0 else ""
        except ValueError:
            contexto[chave] = ""
    # Estes parametros pertencem somente ao PI digital. Firmware antigo,
    # malha aberta e monitoramento analogico deixam os campos vazios.
    for chave, origem in (("kp", "Kp"), ("ki", "Ki"), ("ta_s", "Ta_s")):
        try:
            valor = float(campos.get(origem, "nan"))
            valido = math.isfinite(valor) and valor >= 0 and (chave != "ta_s" or valor > 0)
            contexto[chave] = valor if modo == "MF" and valido else ""
        except ValueError:
            contexto[chave] = ""
    return contexto


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--porta", help="Porta USB do ESP32, por exemplo COM5")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--listar-portas", action="store_true")
    parser.add_argument("--simular", action="store_true", help="Testa sem ESP32; CSV marcado como simulacao")
    parser.add_argument("--janela", type=float, default=120, help="Segundos visiveis no grafico (padrao: 120)")
    parser.add_argument("--duracao", type=float, help="Encerra automaticamente apos este numero de segundos")
    parser.add_argument("--saida", type=Path, help="Novo arquivo CSV; arquivos existentes nao sao sobrescritos")
    args = parser.parse_args()
    if not math.isfinite(args.janela) or not 1 <= args.janela <= 3600 or (args.duracao is not None and (not math.isfinite(args.duracao) or args.duracao <= 0)):
        parser.error("Janela deve estar entre 1 e 3600 s; duracao deve ser positiva.")

    porta = None
    if args.listar_portas or not args.simular:
        try:
            import serial
            from serial.tools import list_ports
        except ImportError:
            parser.exit(1, "Instale as dependencias: python -m pip install -r ferramentas/requirements.txt\n")
        if args.listar_portas:
            portas = list(list_ports.comports())
            for item in portas:
                print(f"{item.device}: {item.description}")
            if not portas:
                print("Nenhuma porta serial encontrada.")
            return
        if not args.porta:
            parser.error("Informe --porta COM5 ou use --listar-portas / --simular.")
    try:
        import PyQt6.QtCore
        import matplotlib
        matplotlib.use("QtAgg")
        import matplotlib.pyplot as plt
        from matplotlib.animation import FuncAnimation
    except ImportError:
        parser.exit(1, "Instale as dependencias: python -m pip install -r ferramentas/requirements.txt\n")

    if not args.simular:
        try:
            # Abrir a porta pode reiniciar o ESP32; a captura ignora as mensagens de boot.
            porta = serial.Serial(args.porta, args.baud, timeout=0.2)
            porta.write(b"p\n")
        except (serial.SerialException, OSError) as erro:
            parser.exit(1, f"Nao foi possivel abrir a porta: {erro}\nFeche o Serial Plotter e o Monitor Serial.\n")

    destino = args.saida or (Path(__file__).resolve().parents[1] / "ensaios" /
                            f"{'simulacao' if args.simular else 'ensaio'}_{datetime.now():%Y%m%d_%H%M%S_%f}.csv")
    try:
        destino.parent.mkdir(parents=True, exist_ok=True)
        arquivo = destino.open("x", newline="", encoding="utf-8")
    except OSError as erro:
        if porta is not None:
            porta.close()
        parser.exit(1, f"Nao foi possivel criar o CSV: {erro}\n")

    eventos = queue.Queue()
    parar = threading.Event()
    from painel_monitor import PainelMonitor
    figura = plt.figure(figsize=(11, 7))
    painel = PainelMonitor(figura, args.janela, args.simular)
    figura.canvas.mpl_connect("close_event", lambda evento: parar.set())
    trabalhador = threading.Thread(target=capturar, args=(porta, arquivo, eventos, parar, args.simular), daemon=True)
    trabalhador.start()

    def atualizar(_):
        for _ in range(5000):
            try:
                tipo, valor = eventos.get_nowait()
            except queue.Empty:
                break
            painel.evento(tipo, valor)
        painel.desenhar()

    animacao = FuncAnimation(figura, atualizar, interval=100, cache_frame_data=False)
    # Encerrar por tempo nao depende da animacao nem de receber leituras.
    if args.duracao is not None:
        PyQt6.QtCore.QTimer.singleShot(max(1, int(args.duracao * 1000)), lambda: plt.close(figura))
    figura.canvas.draw()
    print(f"CSV: {destino.resolve()}\nFeche a janela ou pressione Ctrl+C para encerrar.")
    try:
        plt.show()
    except KeyboardInterrupt:
        pass
    finally:
        parar.set()
        trabalhador.join()
        arquivo.close()
        if porta is not None:
            porta.close()
        plt.close(figura)
        print(f"Captura encerrada. CSV salvo: {destino.resolve()}")


if __name__ == "__main__":
    main()
