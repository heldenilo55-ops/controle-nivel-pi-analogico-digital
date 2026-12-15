"""Painel Matplotlib; coleta serial e gravacao permanecem independentes da tela."""
from bisect import bisect_left
from collections import deque
import math
import time

from matplotlib.widgets import Button, CheckButtons, TextBox

CORES = {"AGU": "#956600", "INS": "#b43a31", "EST": "#1e8042", "---": "#666666"}
NOMES = {"MA": "Malha aberta", "MF": "Malha fechada", "LEI": "Monitoramento do controlador analogico",
         "SIM": "Simulacao - dados artificiais", "": "Modo nao informado pelo firmware"}


class PainelMonitor:
    MAX_JANELA = 3600

    def __init__(self, figura, janela=120, simular=False):
        self.figura = figura
        self.janela = janela
        self.simular = simular
        self.contexto = {}
        self.modo = None
        self.ultima_leitura = None
        # Conservar historico mesmo quando a janela e reduzida, permitindo ampliar.
        self.tempos, self.niveis, self.pwms, self.referencias = (deque(maxlen=37000) for _ in range(4))
        self.grade = figura.add_gridspec(2, 1, height_ratios=[3, 1])
        self.ax_nivel = figura.add_subplot(self.grade[0])
        self.ax_pwm = figura.add_subplot(self.grade[1], sharex=self.ax_nivel)
        self.curva_nivel, = self.ax_nivel.plot([], [], color="tab:blue", label="Nivel medido")
        self.curva_referencia, = self.ax_nivel.plot([], [], "--", color="tab:green", drawstyle="steps-post", label="Referencia")
        self.curva_pwm, = self.ax_pwm.plot([], [], color="tab:orange", drawstyle="steps-post")
        self.ax_nivel.set_ylabel("Nivel (cm)")
        self.ax_pwm.set_ylabel("PWM (%)")
        self.ax_pwm.set_ylim(-2, 102)
        for ax in (self.ax_nivel, self.ax_pwm):
            ax.grid(True, alpha=.3)
        self.legenda = self.ax_nivel.legend(loc="upper left", fontsize=9)
        self.indicador = self.ax_nivel.text(.98, .95, "AGU", transform=self.ax_nivel.transAxes,
            ha="right", va="top", fontsize=17, fontweight="bold", color=CORES["AGU"],
            bbox={"facecolor": "white", "alpha": .9})
        self.status = figura.text(.025, .025, "Aguardando leituras... CSV sendo gravado.", fontsize=9)
        self.check_eq = CheckButtons(figura.add_axes([.09, .91, .23, .055]), ["Mostrar EQ"], [True])
        self.check_eq.on_clicked(lambda _: self.mostrar_eq())
        self.caixa_janela = TextBox(figura.add_axes([.56, .923, .14, .035]), "Janela (s): ", initial=f"{janela:g}")
        self.caixa_janela.on_submit(self.alterar_janela)
        self.botao_menos = Button(figura.add_axes([.73, .923, .055, .035]), "-60")
        self.botao_mais = Button(figura.add_axes([.80, .923, .055, .035]), "+60")
        self.botao_menos.on_clicked(lambda _: self.caixa_janela.set_val(f"{max(1, self.janela-60):g}"))
        self.botao_mais.on_clicked(lambda _: self.caixa_janela.set_val(f"{min(self.MAX_JANELA, self.janela+60):g}"))
        self.mudar_modo("SIM" if simular else "")

    def mostrar_eq(self):
        self.indicador.set_visible(self.check_eq.get_status()[0])
        self.figura.canvas.draw_idle()

    def alterar_janela(self, texto):
        try:
            valor = float(texto.replace(",", "."))
            if not math.isfinite(valor) or not 1 <= valor <= self.MAX_JANELA:
                raise ValueError
        except ValueError:
            self.status.set_text(f"Janela invalida: use de 1 a {self.MAX_JANELA} segundos. A coleta continua.")
            return False
        self.janela = valor
        self.desenhar()
        self.figura.canvas.draw_idle()
        return True

    def mudar_modo(self, modo):
        if modo == self.modo:
            return
        self.modo = modo
        monitor = modo == "LEI"
        self.ax_pwm.set_visible(not monitor)
        self.grade.set_height_ratios([1, .001] if monitor else [3, 1])
        self.figura.subplots_adjust(left=.09, right=.98, bottom=.16, top=.87, hspace=.12)
        self.ax_nivel.tick_params(labelbottom=monitor)
        xlabel = "Tempo informado pelo ESP32 (s)" if not self.simular else "Tempo simulado (s)"
        self.ax_nivel.set_xlabel(xlabel if monitor else "")
        self.ax_pwm.set_xlabel(xlabel)
        self.curva_referencia.set_visible(modo == "MF")
        # Nenhuma referencia digital e apresentada ao observar o analogico.
        self.legenda.remove()
        curvas = [self.curva_nivel, self.curva_referencia] if modo == "MF" else [self.curva_nivel]
        self.legenda = self.ax_nivel.legend(handles=curvas, loc="upper left", fontsize=9)
        self.figura.suptitle(NOMES.get(modo, NOMES[""]), y=.985)

    def evento(self, tipo, valor):
        if tipo == "contexto":
            self.contexto = valor
            self.mudar_modo(valor.get("modo", ""))
        elif tipo == "reinicio":
            for dados in (self.tempos, self.niveis, self.pwms, self.referencias):
                dados.clear()
            self.contexto = {}
            self.ultima_leitura = None
            print(f"Reinicio detectado: sessao {valor} no CSV.")
        elif tipo == "leitura":
            t, nivel, pwm, eq, tendencia, desvio = valor
            self.ultima_leitura = time.monotonic()
            self.tempos.append(t)
            self.niveis.append(nivel)
            self.pwms.append(pwm if pwm != "" else math.nan)
            ref = self.contexto.get("referencia", "")
            self.referencias.append(ref if self.modo == "MF" and ref != "" else math.nan)
            self.indicador.set_text(eq)
            self.indicador.set_color(CORES[eq])
            linha = f"t={t:.1f}s | Nivel={nivel:.3f}cm"
            if self.modo == "MF" and ref != "":
                linha += f" | Ref={ref:.2f}cm"
            if self.modo != "LEI" and pwm != "":
                linha += f" | PWM={pwm:.2f}%"
            linha += f" | EQ:{eq}"
            ativo = self.contexto.get("ativo", "")
            if ativo != "":
                linha += " | " + (("COLETANDO" if self.modo == "LEI" else "ON") if ativo else ("PAUSADO" if self.modo == "LEI" else "OFF"))
            detalhes = []
            if tendencia != "" and desvio != "":
                detalhes += [f"Tend: {tendencia:+.3f} cm/min", f"DP: {desvio:.3f} cm"]
            for chave, nome in (("coleta_s", "Coleta"), ("ate_est_s", "Ate primeiro EST"),
                                 ("estavel_s", "Estavel ha"), ("ultimo_estavel_s", "Ultimo EST")):
                numero = self.contexto.get(chave, "")
                if numero != "":
                    detalhes.append(f"{nome}: {numero:.1f}s")
            self.status.set_text(linha + ("\n" + " | ".join(detalhes) if detalhes else ""))
        elif tipo == "erro":
            self.status.set_text(f"Captura interrompida: {valor}. Feche a janela para encerrar.")
            self.indicador.set_text("SEM DADOS")
            self.indicador.set_color(CORES["---"])
        elif tipo == "fim":
            self.ultima_leitura = None
            self.indicador.set_text("ENCERRADO")
            self.indicador.set_color(CORES["---"])

    def desenhar(self):
        if self.ultima_leitura is not None and time.monotonic()-self.ultima_leitura > 3:
            self.indicador.set_text("SEM SINAL")
            self.indicador.set_color(CORES["---"])
        if not self.tempos:
            return
        tempos = list(self.tempos)
        inicio = max(0, tempos[-1]-self.janela)
        corte = bisect_left(tempos, inicio)
        self.curva_nivel.set_data(tempos[corte:], list(self.niveis)[corte:])
        self.curva_pwm.set_data(tempos[corte:], list(self.pwms)[corte:])
        self.curva_referencia.set_data(tempos[corte:], list(self.referencias)[corte:])
        self.ax_nivel.set_xlim(inicio, max(1, tempos[-1]))
        self.ax_nivel.relim(visible_only=True)
        self.ax_nivel.autoscale_view(scalex=False, scaley=True)
