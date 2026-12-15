#include <Arduino.h>
#include <LiquidCrystal.h>
#include <MultiMap.h>
#include "esp_adc_cal.h"
#include <Preferences.h>
#include "EstabilidadeNivel.h"

EstabilidadeNivel estabilidadeNivel;

Preferences preferences;

// ================= CLASSES UTILITÁRIAS =================
template <int N>
class FiltroMedia
{
private:
  float buffer[N];
  int index;
  float soma;
  bool cheio;

public:
  FiltroMedia() : index(0), soma(0.0), cheio(false)
  {
    for (int i = 0; i < N; i++)
      buffer[i] = 0;
  }

  float filtrar(float novoValor)
  {
    soma -= buffer[index];
    buffer[index] = novoValor;
    soma += novoValor;

    index++;
    if (index >= N)
    {
      index = 0;
      cheio = true;
    }

    return soma / (cheio ? N : index);
  }
};

class Botao
{
private:
  int pino;
  unsigned long lastChange;
  bool estadoAnterior;
  bool estadoEstavel;
  bool pressionadoFlag;

public:
  Botao(int p) : pino(p), lastChange(0), estadoAnterior(HIGH), estadoEstavel(HIGH), pressionadoFlag(false)
  {
    pinMode(pino, INPUT_PULLUP);
  }

  void update()
  {
    bool leitura = digitalRead(pino);

    if (leitura != estadoAnterior)
    {
      lastChange = millis();
      estadoAnterior = leitura;
    }

    if (millis() - lastChange >= 80 && leitura != estadoEstavel)
    {
      estadoEstavel = leitura;
      if (estadoEstavel == LOW)
        pressionadoFlag = true;
    }
  }

  bool clicado()
  {
    if (pressionadoFlag)
    {
      pressionadoFlag = false;
      return true;
    }
    return false;
  }

  bool estaPressionado()
  {
    return estadoEstavel == LOW;
  }
};

// ================= CONFIGURAÇÕES DE HARDWARE =================
LiquidCrystal lcd(14, 27, 26, 25, 33, 32);

const int PIN_BTN_OK = 4;
const int PIN_BTN_MENU = 5;
const int PIN_BTN_UP = 18;
const int PIN_BTN_DOWN = 19;

const int PIN_PWM_BOMBA = 23;
const int PWM_CANAL = 0;
const int PWM_FREQ = 15000;
const int PWM_RES = 10;
const int PWM_MAX_DUTY = 1023;

const int PIN_SENSOR_PRESSAO = 34;

// ================= CALIBRAÇÃO E FILTROS =================
// Calibracao de 03/11/2026: medias dos dez pontos .
// Entrada: tensao indicada pelo ESP32 antes do MultiMap, em mV.
float pontos_ADC_mV[] = {
    140.946667f, 274.530000f, 414.993333f, 562.060000f, 700.500000f,
    846.706667f, 994.726667f, 1136.710000f, 1286.000000f, 1433.000000f};
// Saida: tensao medida pelo multimetro apos o divisor, em mV.
float pontos_ADC_REFERENCIA_mV[] = {
    124.000000f, 260.000000f, 402.000000f, 549.000000f, 691.000000f,
    837.000000f, 983.000000f, 1125.333333f, 1272.333333f, 1416.666667f};
const int NUM_PONTOS = sizeof(pontos_ADC_mV) / sizeof(pontos_ADC_mV[0]);
static_assert(sizeof(pontos_ADC_mV) == sizeof(pontos_ADC_REFERENCIA_mV),
              "Os vetores de calibracao devem ter o mesmo tamanho");

// Ajuste linear dos dez pontos: h[cm] = A * V_corrigida[V] + B.
// Os pontos de validacao nao participam deste ajuste.
const float CALIBRACAO_ALTURA_A = 34.572594384f;
const float CALIBRACAO_ALTURA_B = -3.953759718f;

FiltroMedia<30> filtroNivel;
// Media da tensao corrigida na aquisicao de 100 Hz: janela nominal de 1 s.
// Estado atualizado mesmo com a bomba desligada para evitar partida sem historico.
constexpr bool USAR_FILTRO_PI_1S = true; // false restaura a entrada anterior do PI.
FiltroMedia<100> filtroTensaoPI;

// ================= VARIÁVEIS DE PROCESSO =================
// Aquisicao e filtros continuam a 100 Hz; o periodo do PI e escolhido no LCD.
constexpr uint32_t PERIODO_AQUISICAO_US = 10000;
constexpr uint32_t PERIODOS_PI_MS[] = {100, 500, 1000, 2000, 5000, 10000};
constexpr size_t NUM_PERIODOS_PI = sizeof(PERIODOS_PI_MS) / sizeof(PERIODOS_PI_MS[0]);
constexpr uint32_t PERIODO_PI_PADRAO_MS = 1000;
uint32_t periodoPIMs = PERIODO_PI_PADRAO_MS;
size_t indicePeriodoPI = 2;
// Partida: 100% longe do alvo, rampa ate o PWM manual salvo perto do alvo.
// Valores iniciais para validar na bancada; nao alteram a sintonia do PI.
constexpr bool USAR_PARTIDA_RAPIDA = false; // Teste: somente PI desde a ativacao.
constexpr float MARGEM_PARTIDA_CM = 1.0f;
constexpr float MARGEM_ENTRADA_PI_CM = 0.10f;
constexpr uint32_t TEMPO_MAX_RAMPA_PARTIDA_MS = 10000;
const int DUTY_PARTIDA_RAPIDA = PWM_MAX_DUTY;
static_assert(MARGEM_PARTIDA_CM > MARGEM_ENTRADA_PI_CM,
              "A rampa de partida precisa terminar depois de comecar");
volatile float g_alturaAtual = 0.0;
volatile float g_alturaFiltrada = 0.0;
volatile float g_tensaoAtual = 0.0;
volatile uint16_t g_adcBruto = 0;
volatile float g_adcMedio = 0.0;
volatile unsigned long g_instanteLeituraMs = 0;
volatile int g_dutyAtual = 0;

// Envie 'c' pelo monitor serial para CSV ou 'p' para o Serial Plotter.
bool serialFormatoCSV = false;

float referencia_altura = 14.0;
int duty_manual = 0;
int dutyManualSalvo = 0;
bool salvarDutyManualPendente = false;

// Controlador PI (Tustin)
float Kp = 8.0;
float Ki = 0.5;

float tustin_B0 = 0.0, tustin_B1 = 0.0;

esp_adc_cal_characteristics_t *adc_chars;

enum EstadoMenu
{
  MENU_MODO,
  MENU_KP,
  MENU_KI,
  MENU_TA,
  TELA_PROCESSO
};
EstadoMenu menuAtual = MENU_MODO;

enum ModoOperacao
{
  MODO_MALHA_ABERTA,
  MODO_MALHA_FECHADA,
  MODO_LEITURA
};
ModoOperacao modoOperacao = MODO_MALHA_ABERTA;

bool sistemaAtivo = false;
uint32_t inicioColetaMs = 0;
uint32_t tempoColetaMs = 0;
uint32_t tempoAteEquilibrioMs = 0;
bool equilibrioAtingido = false;

TaskHandle_t tarefaControleHandle = NULL;
volatile uint32_t ciclosControlePerdidos = 0;
hw_timer_t *timer = NULL;
portMUX_TYPE timerMux = portMUX_INITIALIZER_UNLOCKED;

// A interface publica comandos; somente a tarefa de controle altera o estado do PI.
struct ComandosControle
{
  bool ativo;
  ModoOperacao modo;
  float referencia;
  int duty;
  float b0;
  float b1;
  uint32_t periodoMs;
  bool reiniciarPI;
};
ComandosControle comandosControle = {};

void rotinaControle();

void publicarComandosControle(bool reiniciarPI = false)
{
  portENTER_CRITICAL(&timerMux);
  comandosControle.ativo = sistemaAtivo;
  comandosControle.modo = modoOperacao;
  comandosControle.referencia = referencia_altura;
  comandosControle.duty = duty_manual;
  comandosControle.b0 = tustin_B0;
  comandosControle.b1 = tustin_B1;
  comandosControle.periodoMs = periodoPIMs;
  comandosControle.reiniciarPI |= reiniciarPI;
  portEXIT_CRITICAL(&timerMux);
}

void tarefaControle(void *)
{
  for (;;)
  {
    uint32_t ciclos = ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
    // Nao simular amostras antigas executando varios passos de PI em rajada.
    if (ciclos > 1)
      ciclosControlePerdidos += ciclos - 1;
    rotinaControle();
  }
}

Botao btnOk(PIN_BTN_OK);
Botao btnMenu(PIN_BTN_MENU);
Botao btnUp(PIN_BTN_UP);
Botao btnDown(PIN_BTN_DOWN);

// ================= FUNÇÕES AUXILIARES =================
void recalcularGanhosTustin()
{
  const float periodoS = periodoPIMs / 1000.0f;
  tustin_B0 = Kp + Ki * (periodoS / 2.0);
  tustin_B1 = -Kp + Ki * (periodoS / 2.0);
  publicarComandosControle(true);
}

void IRAM_ATTR onTimerISR()
{
  BaseType_t prioridadeMaiorAcordada = pdFALSE;
  vTaskNotifyGiveFromISR(tarefaControleHandle, &prioridadeMaiorAcordada);
  if (prioridadeMaiorAcordada == pdTRUE)
    portYIELD_FROM_ISR();
}

// ================= SETUP =================
void setup()
{
  Serial.begin(115200);
  Serial.println("Ensaio: nivel em cm e PWM aplicado em porcentagem, a 10 Hz.");
  Serial.println("Envie 'c' para CSV ou 'p' para Serial Plotter (padrao).");

  adc1_config_width(ADC_WIDTH_BIT_12);
  adc1_config_channel_atten(ADC1_CHANNEL_6, ADC_ATTEN_DB_6);

  adc_chars = (esp_adc_cal_characteristics_t *)calloc(1, sizeof(esp_adc_cal_characteristics_t));
  esp_adc_cal_characterize(ADC_UNIT_1, ADC_ATTEN_DB_6, ADC_WIDTH_BIT_12, 1100, adc_chars);

  lcd.begin(20, 4);
  lcd.print("SISTEMA INICIANDO");

  ledcSetup(PWM_CANAL, PWM_FREQ, PWM_RES);
  ledcAttachPin(PIN_PWM_BOMBA, PWM_CANAL);
  ledcWrite(PWM_CANAL, 0);

  lcd.clear();

  preferences.begin("controle", false);
  Kp = preferences.getFloat("Kp", 15.0);
  Ki = preferences.getFloat("Ki", 1.2);
  const uint32_t periodoSalvo = preferences.getUInt("periodoPI", PERIODO_PI_PADRAO_MS);
  // Aceitar apenas as opcoes do menu; valores ausentes/invalidos usam 1 s.
  for (size_t i = 0; i < NUM_PERIODOS_PI; i++)
  {
    if (periodoSalvo == PERIODOS_PI_MS[i])
    {
      indicePeriodoPI = i;
      periodoPIMs = periodoSalvo;
      break;
    }
  }
  duty_manual = constrain(preferences.getInt("pwmManual", 0), 0, PWM_MAX_DUTY);
  dutyManualSalvo = duty_manual;
  preferences.end();

  recalcularGanhosTustin();

  // Prioridade superior ao loop: LCD e serial nao atrasam o controle.
  if (xTaskCreatePinnedToCore(tarefaControle, "Controle100Hz", 4096, NULL,
                              3, &tarefaControleHandle, 1) != pdPASS)
  {
    Serial.println("Falha ao criar tarefa de controle");
    lcd.clear();
    lcd.print("ERRO NO CONTROLE");
    while (true)
      delay(1000);
  }

  timer = timerBegin(0, 80, true);
  timerAttachInterrupt(timer, &onTimerISR, true);
  timerAlarmWrite(timer, PERIODO_AQUISICAO_US, true);
  timerAlarmEnable(timer);

  lcd.clear();
}

// ================= AQUISICAO/PARTIDA (100Hz), PI NO PERIODO CONFIGURADO =================
void rotinaControle()
{
  static float erro_ant = 0.0, saida_ant = 0.0;
  static bool malhaFechadaAtiva = false;
  static int dutyBasePartida = 0;
  static bool partidaRapidaAtiva = false;
  static float progressoPartida = 0.0f;
  static bool rampaPartidaIniciada = false;
  static uint32_t inicioRampaPartidaMs = 0;
  static uint32_t ultimoPassoPIMs = 0;
  static bool primeiroPassoPI = true;
  static int dutyRetidoPI = 0;
  ComandosControle comandos;
  portENTER_CRITICAL(&timerMux);
  comandos = comandosControle;
  comandosControle.reiniciarPI = false;
  portEXIT_CRITICAL(&timerMux);
  if (comandos.reiniciarPI)
  {
    erro_ant = 0.0;
    saida_ant = 0.0;
    dutyRetidoPI = 0;
    primeiroPassoPI = true;
  }

  uint32_t soma_mv = 0;
  uint32_t soma_adc = 0;
  uint16_t adc_bruto = 0;
  for (int i = 0; i < 32; i++)
  {
    adc_bruto = adc1_get_raw(ADC1_CHANNEL_6);
    soma_adc += adc_bruto;
    soma_mv += esp_adc_cal_raw_to_voltage(adc_bruto, adc_chars);
  }

  float mv_lido = (float)soma_mv / 32.0;

  // 1. CÁLCULO COM MULTIMAP + FILTRO
  float mv_corrigida = multiMap(mv_lido, pontos_ADC_mV, pontos_ADC_REFERENCIA_mV, NUM_PONTOS);
  float tensao_v_corrigida = mv_corrigida / 1000.0;
  const float tensaoPI1s = filtroTensaoPI.filtrar(tensao_v_corrigida);
  const float tensaoEntradaPI = USAR_FILTRO_PI_1S ? tensaoPI1s : tensao_v_corrigida;

  float altura_inst = CALIBRACAO_ALTURA_A * tensao_v_corrigida + CALIBRACAO_ALTURA_B;
  float h_filtrada = filtroNivel.filtrar(altura_inst);

  portENTER_CRITICAL(&timerMux);
  g_tensaoAtual = mv_lido;
  g_instanteLeituraMs = millis();
  g_adcBruto = adc_bruto;
  g_adcMedio = (float)soma_adc / 32.0;
  g_alturaAtual = h_filtrada;
  g_alturaFiltrada = h_filtrada;
  portEXIT_CRITICAL(&timerMux);

  int pwm_saida = 0;
  const bool malhaFechadaAgora = comandos.ativo && comandos.modo == MODO_MALHA_FECHADA;
  const float limitePartida = comandos.referencia - MARGEM_PARTIDA_CM;
  if (!malhaFechadaAgora || !USAR_PARTIDA_RAPIDA)
    partidaRapidaAtiva = false;
  else if (!malhaFechadaAtiva && h_filtrada < limitePartida)
  {
    // A predefinicao manual continua sendo a estimativa de PWM de equilibrio.
    // Sem predefinicao positiva, permanece a partida diretamente pelo PI.
    dutyBasePartida = constrain(comandos.duty, 0, PWM_MAX_DUTY);
    partidaRapidaAtiva = dutyBasePartida > 0;
    progressoPartida = 0.0f;
    rampaPartidaIniciada = false;
  }
  if (malhaFechadaAgora && !malhaFechadaAtiva && !USAR_PARTIDA_RAPIDA)
  {
    // Ensaio somente PI: nao herdar PWM da malha aberta nem adicionar pre-carga.
    saida_ant = 0.0f;
    erro_ant = 0.0f;
    dutyRetidoPI = 0;
    primeiroPassoPI = true;
  }
  malhaFechadaAtiva = malhaFechadaAgora;

  if (comandos.ativo && comandos.modo != MODO_LEITURA)
  {
    if (comandos.modo == MODO_MALHA_FECHADA)
    {
      float tensao_ref = (comandos.referencia - CALIBRACAO_ALTURA_B) / CALIBRACAO_ALTURA_A;
      float erro = tensao_ref - tensaoEntradaPI;

      if (partidaRapidaAtiva)
      {
        const uint32_t agoraMs = millis();
        if (!rampaPartidaIniciada && h_filtrada >= limitePartida)
        {
          inicioRampaPartidaMs = agoraMs;
          rampaPartidaIniciada = true;
        }
        const float progressoAtual = constrain(
            (h_filtrada - limitePartida) / (MARGEM_PARTIDA_CM - MARGEM_ENTRADA_PI_CM),
            0.0f, 1.0f);
        // Mesmo sem atingir o limiar de nivel, entrega ao PI apos 10 s de rampa.
        // Evita ficar preso na partida se o PWM salvo nao sustentar o alvo.
        const float progressoTempo = rampaPartidaIniciada ? constrain(
            float(uint32_t(agoraMs - inicioRampaPartidaMs)) / TEMPO_MAX_RAMPA_PARTIDA_MS,
            0.0f, 1.0f) : 0.0f;
        // A reducao nao e desfeita por pequenas oscilacoes na leitura de nivel.
        progressoPartida = max(progressoPartida, max(progressoAtual, progressoTempo));
        pwm_saida = dutyBasePartida + (int)((DUTY_PARTIDA_RAPIDA - dutyBasePartida) *
                                           (1.0f - progressoPartida));
        // PI acompanha o comando de partida, sem acumular integral de enchimento.
        // Ao terminar a rampa, continua a partir do PWM de equilibrio salvo.
        saida_ant = pwm_saida * 3.3f / PWM_MAX_DUTY;
        erro_ant = erro;
        dutyRetidoPI = pwm_saida;
        ultimoPassoPIMs = agoraMs;
        primeiroPassoPI = false;
        if (progressoPartida >= 1.0f)
          partidaRapidaAtiva = false;
      }
      else
      {
        const uint32_t agoraMs = millis();
        if (primeiroPassoPI || uint32_t(agoraMs - ultimoPassoPIMs) >= comandos.periodoMs)
        {
          float saida = saida_ant + (comandos.b0 * erro) + (comandos.b1 * erro_ant);
          saida_ant = constrain(saida, 0.0, 3.3);
          dutyRetidoPI = (int)((saida_ant / 3.3) * PWM_MAX_DUTY);
          // Guardar o erro somente nos instantes de amostragem do PI.
          erro_ant = erro;
          ultimoPassoPIMs = agoraMs;
          primeiroPassoPI = false;
        }
        // Retencao de ordem zero: PWM constante entre atualizacoes do PI.
        pwm_saida = dutyRetidoPI;
      }
    }
    else
    {
      pwm_saida = comandos.duty;
      saida_ant = (float)comandos.duty * 3.3 / PWM_MAX_DUTY;
      erro_ant = 0;
      dutyRetidoPI = pwm_saida;
      primeiroPassoPI = true;
    }
  }
  else
  {
    pwm_saida = 0;
    saida_ant = 0;
    erro_ant = 0;
    dutyRetidoPI = 0;
    primeiroPassoPI = true;
  }

  pwm_saida = constrain(pwm_saida, 0, PWM_MAX_DUTY);
  portENTER_CRITICAL(&timerMux);
  g_dutyAtual = pwm_saida;
  portEXIT_CRITICAL(&timerMux);
  ledcWrite(PWM_CANAL, pwm_saida);
}

// ================= TELEMETRIA =================
void gerenciarFormatoSerial()
{
  // Limitar o trabalho por passagem para nao atrasar a interface.
  for (int i = 0; i < 16 && Serial.available() > 0; i++)
  {
    char comando = Serial.read();
    if (comando == 'c' || comando == 'C')
    {
      serialFormatoCSV = true;
      Serial.println("tempo_s,nivel_cm,pwm_pct,adc_bruto,adc_medio,gpio34_mv,equilibrio,tend_cm_min,desvio_cm,referencia_cm,modo,coleta_s,ate_est_s,estavel_s,ultimo_estavel_s,ativo,kp,ki,ta_s");
    }
    else if (comando == 'p' || comando == 'P')
      serialFormatoCSV = false;
  }
}

// Envio fora da tarefa de controle. A tensao continua sendo anterior ao MultiMap.
void mostrarLeituraSerial()
{
  uint16_t adcBruto;
  unsigned long instanteMs;
  int duty;
  float adcMedio, tensaoMv, nivelCm;
  portENTER_CRITICAL(&timerMux);
  adcBruto = g_adcBruto;
  adcMedio = g_adcMedio;
  tensaoMv = g_tensaoAtual;
  instanteMs = g_instanteLeituraMs;
  nivelCm = g_alturaFiltrada;
  duty = g_dutyAtual;
  portEXIT_CRITICAL(&timerMux);

  static bool ativoAnterior = false;
  static ModoOperacao modoAnterior = MODO_MALHA_ABERTA;
  if (sistemaAtivo != ativoAnterior || modoOperacao != modoAnterior)
  {
    if (sistemaAtivo || modoOperacao != modoAnterior)
    {
      estabilidadeNivel.reiniciar();
      inicioColetaMs = instanteMs;
      tempoColetaMs = tempoAteEquilibrioMs = 0;
      equilibrioAtingido = false;
    }
    else estabilidadeNivel.pausar(instanteMs);
    ativoAnterior = sistemaAtivo;
    modoAnterior = modoOperacao;
  }
  if (sistemaAtivo) tempoColetaMs = uint32_t(instanteMs - inicioColetaMs);
  estabilidadeNivel.atualizar(instanteMs, nivelCm, duty,
      sistemaAtivo &&
      (modoOperacao != MODO_MALHA_ABERTA || duty > 0) &&
      tensaoMv > pontos_ADC_mV[0] && tensaoMv < pontos_ADC_mV[NUM_PONTOS - 1],
      modoOperacao == MODO_MALHA_FECHADA, referencia_altura);
  if (sistemaAtivo && !equilibrioAtingido && estabilidadeNivel.estado[0] == 'E')
  {
    tempoAteEquilibrioMs = tempoColetaMs;
    equilibrioAtingido = true;
  }
  const char *modoSerial = modoOperacao == MODO_MALHA_FECHADA ? "MF" :
                          (modoOperacao == MODO_LEITURA ? "LEI" : "MA");
  float tempoS = instanteMs / 1000.0f;
  float pwmPct = duty * 100.0f / PWM_MAX_DUTY;
  const float ateEstS = equilibrioAtingido ? tempoAteEquilibrioMs / 1000.0f : NAN;
  const float estavelS = estabilidadeNivel.duracaoEstavelMs(instanteMs) / 1000.0f;
  const float ultimoEstavelS = estabilidadeNivel.ultimaDuracaoEstavelMs / 1000.0f;
  if (serialFormatoCSV)
  {
    Serial.printf("%.3f,%.3f,", tempoS, nivelCm);
    if (modoOperacao != MODO_LEITURA) Serial.printf("%.2f", pwmPct);
    Serial.printf(",%u,%.2f,%.2f,%s,%.4f,%.4f,",
                  (unsigned int)adcBruto, adcMedio, tensaoMv,
                  estabilidadeNivel.estado, estabilidadeNivel.tendencia, estabilidadeNivel.desvio);
    if (modoOperacao != MODO_LEITURA) Serial.printf("%.3f", referencia_altura);
    Serial.printf(",%s,%.3f,%.3f,%.3f,%.3f,%d", modoSerial, tempoColetaMs / 1000.0f,
                  ateEstS, estavelS, ultimoEstavelS, sistemaAtivo);
    if (modoOperacao == MODO_MALHA_FECHADA)
      Serial.printf(",%.5f,%.6f,%.3f\n", Kp, Ki, periodoPIMs / 1000.0f);
    else
      Serial.println(",,,");
  }
  else
  {
    Serial.printf(">Tempo_s:%.3f,Nivel_cm:%.3f", tempoS, nivelCm);
    if (modoOperacao != MODO_LEITURA)
      Serial.printf(",PWM_pct:%.2f,Ref_cm:%.3f", pwmPct, referencia_altura);
    Serial.printf(",ADC_bruto:%u,ADC_medio:%.2f,GPIO34_mV:%.2f,EQ:%s,Tend_cm_min:%.4f,Desvio_cm:%.4f,Modo:%s,Coleta_s:%.3f,Ate_EST_s:%.3f,Estavel_s:%.3f,Ultimo_EST_s:%.3f,Ativo:%d",
                  (unsigned int)adcBruto, adcMedio, tensaoMv,
                  estabilidadeNivel.estado, estabilidadeNivel.tendencia, estabilidadeNivel.desvio,
                  modoSerial, tempoColetaMs / 1000.0f, ateEstS, estavelS, ultimoEstavelS, sistemaAtivo);
    if (modoOperacao == MODO_MALHA_FECHADA)
      Serial.printf(",Kp:%.5f,Ki:%.6f,Ta_s:%.3f", Kp, Ki, periodoPIMs / 1000.0f);
    Serial.print("\r\n");
  }
}

// ================= INTERFACE =================
void gerenciarUI()
{
  // Consumir todos os eventos uma unica vez, inclusive fora de sua tela.
  bool okClicado = btnOk.clicado();
  bool menuClicado = btnMenu.clicado();
  bool upClicado = btnUp.clicado();
  bool downClicado = btnDown.clicado();

  if (menuClicado)
  {
    if (menuAtual == MENU_MODO)
    {
      menuAtual = (modoOperacao == MODO_MALHA_FECHADA) ? MENU_KP : TELA_PROCESSO;
      if (modoOperacao == MODO_LEITURA) sistemaAtivo = true;
    }
    else if (menuAtual == MENU_KP)
      menuAtual = MENU_KI;
    else if (menuAtual == MENU_KI)
      menuAtual = MENU_TA;
    else if (menuAtual == MENU_TA)
    {
      preferences.begin("controle", false);
      preferences.putFloat("Kp", Kp);
      preferences.putFloat("Ki", Ki);
      preferences.putUInt("periodoPI", periodoPIMs);
      preferences.end();
      recalcularGanhosTustin();
      menuAtual = TELA_PROCESSO;
    }
    else if (menuAtual == TELA_PROCESSO)
    {
      sistemaAtivo = false;
      menuAtual = MENU_MODO;
    }
    lcd.clear();
  }

  // Ganhos e periodo so podem ser editados com a atuacao desligada.
  if (menuAtual != TELA_PROCESSO)
    sistemaAtivo = false;

  switch (menuAtual)
  {
  case MENU_MODO:
    lcd.setCursor(0, 0);
    lcd.print("MODO DE OPERACAO:");

    if (upClicado || downClicado)
      modoOperacao = (ModoOperacao)((modoOperacao + 1) % 3);

    lcd.setCursor(0, 1);
    if (modoOperacao == MODO_MALHA_ABERTA)
      lcd.print("> MALHA ABERTA   ");
    else if (modoOperacao == MODO_MALHA_FECHADA)
      lcd.print("> MALHA FECHADA  ");
    else
      lcd.print("> MONITORAMENTO  ");
    break;

  case MENU_KP:
    lcd.setCursor(0, 0);
    lcd.print("AJUSTE KP:");
    lcd.setCursor(0, 1);
    lcd.print(Kp, 2);

    if (btnUp.estaPressionado())
      Kp += 0.05;
    if (btnDown.estaPressionado())
      Kp -= 0.05;
    break;

  case MENU_KI:
    lcd.setCursor(0, 0);
    lcd.print("AJUSTE KI:");
    lcd.setCursor(0, 1);
    lcd.print(Ki, 3);

    if (btnUp.estaPressionado())
      Ki += 0.005;
    if (btnDown.estaPressionado())
      Ki -= 0.005;
    break;

  case MENU_TA:
  {
    // Uma opcao por clique, sem ultrapassar os extremos da lista.
    if (upClicado && indicePeriodoPI + 1 < NUM_PERIODOS_PI)
      indicePeriodoPI++;
    if (downClicado && indicePeriodoPI > 0)
      indicePeriodoPI--;
    periodoPIMs = PERIODOS_PI_MS[indicePeriodoPI];
    lcd.setCursor(0, 0);
    lcd.print("PERIODO DO PI (Ta):");
    lcd.setCursor(0, 1);
    char linhaPeriodo[24];
    snprintf(linhaPeriodo, sizeof(linhaPeriodo), "%.1f s", periodoPIMs / 1000.0f);
    lcd.printf("%-20.20s", linhaPeriodo);
    lcd.setCursor(0, 2);
    lcd.printf("KP:%5.2f KI:%6.3f", Kp, Ki);
    lcd.setCursor(0, 3);
    lcd.print("MENU: salvar        ");
    break;
  }

  case TELA_PROCESSO:
    if (modoOperacao == MODO_LEITURA)
    {
      char linha[32];
      lcd.setCursor(0, 0);
      snprintf(linha, sizeof(linha), "MONITOR %-3s EQ:%s", sistemaAtivo ? "ON" : "OFF", estabilidadeNivel.estado);
      lcd.printf("%-20.20s", linha);
      lcd.setCursor(0, 1);
      snprintf(linha, sizeof(linha), "NIVEL: %6.2f cm", g_alturaAtual);
      lcd.printf("%-20.20s", linha);
      lcd.setCursor(0, 2);
      if (equilibrioAtingido)
        snprintf(linha, sizeof(linha), "T:%5lus ATE:%4lus", min(tempoColetaMs/1000UL,99999UL), min(tempoAteEquilibrioMs/1000UL,9999UL));
      else
        snprintf(linha, sizeof(linha), "T:%5lus ATE: ---", min(tempoColetaMs/1000UL,99999UL));
      lcd.printf("%-20.20s", linha);
      lcd.setCursor(0, 3);
      snprintf(linha, sizeof(linha), "EST:%4lus ULT:%4lus",
               min(estabilidadeNivel.duracaoEstavelMs(millis())/1000UL,9999UL),
               min(estabilidadeNivel.ultimaDuracaoEstavelMs/1000UL,9999UL));
      lcd.printf("%-20.20s", linha);
      if (okClicado) sistemaAtivo = !sistemaAtivo;
      break;
    }
    lcd.setCursor(0, 0);
    lcd.printf(
        "%-3s [%s] %s %02lu:%02lu ",
        sistemaAtivo ? "ON" : "OFF",
        modoOperacao == MODO_MALHA_FECHADA ? "MF" : "MA",
        estabilidadeNivel.estado,
        (millis() / 60000),
        (millis() / 1000) % 60);

    lcd.setCursor(0, 1);
    lcd.printf("NIVEL: %4.1fcm", g_alturaAtual);

    lcd.setCursor(0, 2);
    if (modoOperacao == MODO_MALHA_FECHADA)
    {
      lcd.printf("SETPOINT: %4.1fcm", referencia_altura);
      if (btnUp.estaPressionado())
        referencia_altura += 0.1;
      if (btnDown.estaPressionado())
        referencia_altura -= 0.1;
    }
    else
    {
      lcd.printf("PWM PRE: %4.1f%%", (duty_manual / 10.23));
      int dutyAnterior = duty_manual;
      if (btnUp.estaPressionado())
        duty_manual = constrain(duty_manual + 2, 0, 1023);
      if (btnDown.estaPressionado())
        duty_manual = constrain(duty_manual - 2, 0, 1023);
      if (modoOperacao == MODO_MALHA_ABERTA && duty_manual != dutyAnterior)
        salvarDutyManualPendente = true;
    }

    lcd.setCursor(0, 3);
    if (modoOperacao == MODO_MALHA_FECHADA)
      lcd.printf("Ta:%4.1fs ERR:%5.2f ", periodoPIMs / 1000.0f,
                 referencia_altura - g_alturaAtual);
    else
      lcd.printf("%4.0fmV  ERR:%4.2f", g_tensaoAtual, (referencia_altura - g_alturaAtual));

    if (okClicado)
      sistemaAtivo = !sistemaAtivo;
    break;
  }
  publicarComandosControle();

  // Gravar ao terminar o ajuste, evitando uma escrita flash a cada repeticao.
  // Persistencia fica na interface, fora da tarefa de controle.
  if (salvarDutyManualPendente &&
      ((!btnUp.estaPressionado() && !btnDown.estaPressionado()) ||
       menuAtual != TELA_PROCESSO || modoOperacao != MODO_MALHA_ABERTA))
  {
    if (duty_manual == dutyManualSalvo)
      salvarDutyManualPendente = false;
    else if (preferences.begin("controle", false))
    {
      if (preferences.putInt("pwmManual", duty_manual) == sizeof(int32_t))
      {
        dutyManualSalvo = duty_manual;
        salvarDutyManualPendente = false;
      }
      preferences.end();
    }
  }
}

// ================= LOOP PRINCIPAL =================
void loop()
{
  gerenciarFormatoSerial();
  // Ler botoes frequentemente; o LCD continua sendo atualizado a cada 100 ms.
  btnOk.update();
  btnMenu.update();
  btnUp.update();
  btnDown.update();

  static unsigned long lastUI = 0, lastSerial = 0;
  unsigned long agora = millis();

  if (agora - lastUI >= 100)
  {
    gerenciarUI();
    lastUI = agora;
  }

  if (agora - lastSerial >= 100)
  {
    mostrarLeituraSerial();
    lastSerial = agora;
  }
}
