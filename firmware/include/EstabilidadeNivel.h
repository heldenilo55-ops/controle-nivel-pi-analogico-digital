#pragma once
#include <stdint.h>
#include <math.h>

// Indicador de estabilidade local e proximidade da referencia em malha fechada.
// Executado no loop, nunca na ISR ou tarefa do PI.
class EstabilidadeNivel
{
public:
  static constexpr int N = 61;
  static constexpr float LIMITE_TENDENCIA = 0.10f; // cm/min
  static constexpr float LIMITE_DESVIO = 0.05f;    // cm
  static constexpr float LIMITE_ERRO_REFERENCIA = 0.10f; // cm, media da janela
  const char *estado = "AGU";
  float tendencia = NAN, desvio = NAN;

  uint32_t duracaoEstavelMs(uint32_t agora) const
  {
    return emEstavel ? uint32_t(agora - inicioEstavel) : 0;
  }
  uint32_t ultimaDuracaoEstavelMs = 0;
  void reiniciar()
  {
    limpar();
    ultimaDuracaoEstavelMs = 0;
  }
  void pausar(uint32_t agora)
  {
    if (emEstavel) ultimaDuracaoEstavelMs = uint32_t(agora - inicioEstavel);
    limpar();
  }

  void atualizar(uint32_t instante, float nivel, int duty, bool habilitado,
                 bool malhaFechada = false, float referencia = 0.0f)
  {
    if (!habilitado || !isfinite(nivel) || (malhaFechada && !isfinite(referencia)) ||
        malhaFechada != ultimaMalhaFechada ||
        (malhaFechada && referencia != ultimaReferencia) ||
        (!malhaFechada && duty != ultimoDuty) ||
        (quantidade && uint32_t(instante - ultimoInstante) > 2000))
    {
      pausar(instante);
      ultimoDuty = duty;
      ultimaMalhaFechada = malhaFechada;
      ultimaReferencia = referencia;
    }
    if (!habilitado || !isfinite(nivel) || (malhaFechada && !isfinite(referencia))) return;
    if (quantidade && uint32_t(instante - ultimoInstante) < 1000) return;
    ultimoInstante = instante;
    tempos[posicao] = instante;
    niveis[posicao] = nivel;
    posicao = (posicao + 1) % N;
    if (quantidade < N) ++quantidade;
    if (quantidade < N) return;

    double sx=0, sy=0, sxx=0, sxy=0, variancia=0;
    uint32_t origem = tempos[posicao];
    for (int j=0; j<N; ++j)
    {
      double x = uint32_t(tempos[j] - origem) / 1000.0;
      double y = niveis[j];
      sx += x; sy += y; sxx += x*x; sxy += x*y;
    }
    double denominador = N*sxx - sx*sx;
    if (denominador <= 0) { limpar(); return; }
    tendencia = 60.0 * (N*sxy - sx*sy) / denominador;
    for (int j=0; j<N; ++j)
      variancia += (niveis[j]-sy/N)*(niveis[j]-sy/N);
    desvio = sqrt(variancia/(N-1));
    bool candidato = fabs(tendencia) <= LIMITE_TENDENCIA && desvio <= LIMITE_DESVIO &&
        (!malhaFechada || fabs(sy/N - referencia) <= LIMITE_ERRO_REFERENCIA);
    if (!candidato)
    {
      if (emEstavel) ultimaDuracaoEstavelMs = uint32_t(instante - inicioEstavel);
      emEstavel = false;
      confirmando = false;
      estado = "INS";
    }
    else
    {
      if (!confirmando) { inicioConfirmacao = instante; confirmando = true; }
      estado = uint32_t(instante-inicioConfirmacao) >= 30000 ? "EST" : "AGU";
      if (estado[0] == 'E' && !emEstavel)
      {
        inicioEstavel = instante;
        emEstavel = true;
      }
    }
  }

private:
  uint32_t tempos[N] = {}, ultimoInstante = 0, inicioConfirmacao = 0;
  float niveis[N] = {};
  int posicao = 0, quantidade = 0, ultimoDuty = -1;
  bool confirmando = false;
  bool emEstavel = false;
  uint32_t inicioEstavel = 0;
  bool ultimaMalhaFechada = false;
  float ultimaReferencia = 0.0f;
  void limpar()
  {
    posicao = quantidade = 0;
    confirmando = false;
    emEstavel = false;
    estado = "AGU";
    tendencia = desvio = NAN;
  }
};
