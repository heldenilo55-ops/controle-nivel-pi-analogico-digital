"""Analisa sequência analógica relatada, preservando o CSV original e sem gerar PDF."""
from pathlib import Path
import csv
import hashlib
import json
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

root=Path(__file__).resolve().parents[1]
out=root/'outputs/analogico_20261130_193232'
out.mkdir(exist_ok=True)
source=root/'ensaios/ensaio_20261130_193232_590476.csv'
raw=source.read_bytes()
rows=list(csv.DictReader(raw.decode('utf-8-sig').splitlines()))
assert len({r['sessao'] for r in rows})==1
assert all(r['modo']=='LEI' for r in rows)
assert all(not r['pwm_pct'] and not r['referencia_cm'] for r in rows)
uptime=np.array([float(r['tempo_s']) for r in rows])
t=uptime-uptime[0]
h=np.array([float(r['nivel_cm']) for r in rows])
assert np.all(np.diff(t)>0) and np.allclose(np.diff(t),.1)

def stats(a,b):
    m=(t>=a)&(t<b)
    return dict(start_relative_s=a,end_relative_s=b,n=int(m.sum()),
                mean_cm=float(h[m].mean()),std_population_cm=float(h[m].std()),
                min_cm=float(h[m].min()),max_cm=float(h[m].max()),
                trend_cm_min=float(np.polyfit(t[m]-t[m][0],h[m],1)[0]*60))

plateaus=dict(before_start=stats(0,7),initial_operating=stats(220,280),
              after_up_step=stats(390,450),after_down_step=stats(620,680),
              second_valve_open=stats(880,940),second_valve_closed=stats(1120,1180),
              after_drainage=stats(1260,float(t[-1])+.01))
# Marcas aproximadas lidas do início das respostas, NÃO tempos medidos de comando.
events=[('Partida',10.),('Referência +2 cm',285.),('Referência −2 cm',455.),
        ('Abre 2ª torneira',687.),('Fecha 2ª torneira',945.),('Desliga',1182.)]

def extreme(a,b,kind):
    ids=np.flatnonzero((t>=a)&(t<b))
    i=int(ids[np.argmax(h[ids]) if kind=='max' else np.argmin(h[ids])])
    return dict(level_cm=float(h[i]),time_relative_s=float(t[i]),time_uptime_s=float(uptime[i]))

peaks=dict(startup_max=extreme(10,280,'max'),up_step_max=extreme(285,455,'max'),
           down_step_min=extreme(455,687,'min'),valve_open_min=extreme(687,945,'min'),
           valve_close_max=extreme(945,1182,'max'))
low=plateaus['initial_operating']['mean_cm']
high=plateaus['after_up_step']['mean_cm']
down=plateaus['after_down_step']['mean_cm']
opened=plateaus['second_valve_open']['mean_cm']
closed=plateaus['second_valve_closed']['mean_cm']
amplitude_up=high-low
amplitude_down=down-high

def first_crossing(a,b,threshold,rising=True):
    m=(t>=a)&(t<b)&((h>=threshold) if rising else (h<=threshold))
    ids=np.flatnonzero(m)
    return float(t[ids[0]]) if len(ids) else None

rise10=first_crossing(285,455,low+.1*amplitude_up)
rise90=first_crossing(285,455,low+.9*amplitude_up)
fall10=first_crossing(455,687,high+.1*amplitude_down,False)
fall90=first_crossing(455,687,high+.9*amplitude_down,False)
metrics=dict(observed_up_change_cm=amplitude_up,observed_down_change_cm=amplitude_down,
             up_overshoot_above_window_mean_cm=peaks['up_step_max']['level_cm']-high,
             up_overshoot_relative_to_observed_step_pct=(peaks['up_step_max']['level_cm']-high)/amplitude_up*100,
             up_rise_10_90_s=rise90-rise10,
             down_fall_10_90_s=fall90-fall10,
             down_undershoot_below_window_mean_cm=down-peaks['down_step_min']['level_cm'],
             opening_level_drop_cm=down-peaks['valve_open_min']['level_cm'],
             opening_recovered_window_difference_cm=opened-down,
             closing_level_rise_cm=peaks['valve_close_max']['level_cm']-opened,
             closing_recovered_window_difference_cm=closed-opened,
             startup_peak_above_initial_window_mean_cm=peaks['startup_max']['level_cm']-low)
report=dict(source=str(source),sha256=hashlib.sha256(raw).hexdigest(),samples=len(rows),
            start_uptime_s=float(uptime[0]),end_uptime_s=float(uptime[-1]),duration_s=float(t[-1]),
            sample_interval_s=.1,mode='LEI',plateaus=plateaus,extremes=peaks,metrics=metrics,
            estimated_events=[dict(event=label,relative_s=tt,uptime_s=tt+float(uptime[0])) for label,tt in events],
            limitations=['Eventos e ordem informados pelo operador; instantes aproximados inferidos da curva, não registrados como comandos.',
                         'Referência nominal contextual21→23→21cm, sem referência/tensão externa medida no CSV.',
                         'Sem medição de PWM, tensão do PI, vazão adicional ou abertura de válvula. Ativo=1 em LEI não indica bomba ligada.',
                         'Patamares são médias de janelas declaradas; erros em relação à referência exata e tempos de acomodação desde os comandos não determinados.',
                         'Subida10–90% e descida10–90% calculadas com a mudança observada entre médias, não a referência não medida.',
                         'Uma sequência de ensaio não demonstra repetibilidade; aberturas hidráulicas entre ensaios anteriores não confirmadas.'])
(out/'analise.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
fig,ax=plt.subplots(figsize=(12,5.4),layout='constrained')
ax.plot(t,h,color='#205f8d',lw=1.3,label='Nível registrado — controle analógico')
for i,(label,tt) in enumerate(events):
    ax.axvline(tt,color='#777777',lw=.8,ls='--',alpha=.7)
    ax.text(tt+5,25.1 if i%2==0 else 23.9,label,fontsize=9,va='bottom')
for key,color in [('initial_operating','#4a855d'),('after_up_step','#a27039'),
                  ('after_down_step','#4a855d'),('second_valve_open','#80629a'),('second_valve_closed','#80629a')]:
    p=plateaus[key]
    ax.plot([p['start_relative_s'],p['end_relative_s']],[p['mean_cm']]*2,lw=2.4,color=color)
ax.set(xlabel='Tempo desde o início do arquivo (s)',ylabel='Nível (cm)',ylim=(-.3,27),xlim=(0,float(t[-1])),
       title='Ensaio analógico: degraus de referência e perturbações na saída')
ax.grid(alpha=.23)
ax.legend(loc='lower left',fontsize=9)
fig.get_layout_engine().set(rect=(0,.06,1,.94))
fig.text(.5,.008,'Marcas das manobras: instantes aproximados inferidos do nível e da sequência relatada.',ha='center',fontsize=8)
fig.savefig(out/'registro_completo.png',dpi=300)
fig.savefig(out/'registro_completo.svg')
plt.close(fig)

fig,axes=plt.subplots(2,2,figsize=(11,7),layout='constrained')
details=[(260,450,'Degrau de subida',285,high),(440,680,'Degrau de descida',455,down),
         (660,940,'Abertura da segunda torneira',687,down),(925,1180,'Fechamento da segunda torneira',945,opened)]
for ax,(a,b,title,event,baseline) in zip(axes.flat,details):
    m=(t>=a)&(t<=b)
    ax.plot(t[m],h[m],lw=1.4,color='#205f8d')
    ax.axvline(event,ls='--',color='gray',lw=1,label='Início aproximado da resposta')
    ax.axhline(baseline,ls=':',color='#a27039',lw=1,label='Média de patamar usada na comparação')
    ax.set(xlabel='Tempo desde o início do arquivo (s)',ylabel='Nível (cm)',title=title)
    ax.grid(alpha=.25)
    ax.legend(fontsize=7)
fig.savefig(out/'degraus_e_perturbacoes.png',dpi=250)
fig.savefig(out/'degraus_e_perturbacoes.svg')
plt.close(fig)
assert hashlib.sha256(source.read_bytes()).hexdigest()==report['sha256']
print(json.dumps(dict(plateaus=plateaus,extremes=peaks,metrics=metrics),indent=2,ensure_ascii=False))
