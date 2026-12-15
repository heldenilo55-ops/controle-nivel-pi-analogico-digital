"""Seleciona os quatro trechos pedidos pelo operador sem reescrever dados originais."""
from pathlib import Path
import csv
import hashlib
import json
import zipfile
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

root=Path(__file__).resolve().parents[1]
out=root/'outputs/digital_selecionado_20261130'
out.mkdir(exist_ok=True)
source=root/'ensaios/ensaio_20261130_200559_336370.csv'
raw=source.read_bytes()
rows=list(csv.DictReader(raw.decode('utf-8-sig').splitlines()))
columns=list(rows[0])
t=np.array([float(r['tempo_s']) for r in rows])
h=np.array([float(r['nivel_cm']) for r in rows])
u=np.array([float(r['pwm_pct']) for r in rows])
ref=np.array([float(r['referencia_cm']) for r in rows])
active=np.array([float(r['ativo']) for r in rows])
assert all(r['modo']=='MF' and r['sessao']=='1' for r in rows)
assert np.allclose(np.diff(t),.1)
assert all(abs(float(r['kp'])-10.4)<.0001 and abs(float(r['ki'])-.195)<.00001 and float(r['ta_s'])==1 for r in rows)

def stats(a,b):
    m=(t>=a-1e-7)&(t<=b+1e-7)
    return dict(start_uptime_s=a,end_uptime_s=b,n=int(m.sum()),
                mean_level_cm=float(h[m].mean()),std_level_cm=float(h[m].std()),
                trend_cm_min=float(np.polyfit(t[m]-t[m][0],h[m],1)[0]*60),
                mean_pwm_pct=float(u[m].mean()),min_pwm_pct=float(u[m].min()),max_pwm_pct=float(u[m].max()))

segments=[
    dict(key='subida_21_23',title='Referência de 21 para 23 cm',start=782.193,event=842.193,
         final_reference_start=844.093,end=992.593,target=23.,event_basis='Primeira mudança da referência registrada; alvo23cm atingido1,9s depois.',
         pre=[782.193,842.093]),
    dict(key='descida_23_21',title='Referência de 23 para 21 cm',start=932.693,event=992.693,
         final_reference_start=998.793,end=1110.,target=21.,event_basis='Primeira mudança da referência registrada; inclui passagem temporária por20,8cm antes do alvofinal21cm.',
         pre=[932.693,992.593]),
    dict(key='ultima_abertura_torneira',title='Última abertura da segunda torneira',start=1809.5,event=1844.5,
         final_reference_start=None,end=2058.5,target=21.,event_basis='Início aproximado da queda do nível; instante físico da válvula não registrado.',
         pre=[1809.5,1839.5]),
    dict(key='ultimo_fechamento_torneira',title='Último fechamento da segunda torneira',start=2003.5,event=2063.5,
         final_reference_start=None,end=2306.193,target=21.,event_basis='Início aproximado da subida do nível; instante físico da válvula não registrado.',
         pre=[2003.5,2058.5]),
]

for s in segments:
    m=(t>=s['start']-1e-7)&(t<=s['end']+1e-7)
    ids=np.flatnonzero(m)
    assert len(ids)>100 and np.all(active[m]==1)
    selected=[rows[int(i)] for i in ids]
    with (out/(s['key']+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=columns)
        w.writeheader();w.writerows(selected)
    with (out/(s['key']+'.csv')).open(encoding='utf-8-sig',newline='') as f:
        assert list(csv.DictReader(f))==selected
    pre=stats(*s['pre'])
    final=stats(s['end']-60,s['end'])
    response=(t>=s['event'])&(t<=s['end']+1e-7)
    response_ids=np.flatnonzero(response)
    imax=int(response_ids[np.argmax(h[response])]);imin=int(response_ids[np.argmin(h[response])])
    s.update(n=int(m.sum()),actual_first_uptime_s=float(t[ids[0]]),actual_last_uptime_s=float(t[ids[-1]]),
             pre_window=pre,final_window=final,
             max_level_cm=float(h[imax]),max_level_uptime_s=float(t[imax]),
             min_level_cm=float(h[imin]),min_level_uptime_s=float(t[imin]),
             response_min_pwm_pct=float(u[response].min()),response_max_pwm_pct=float(u[response].max()),
             final_mean_error_h_minus_ref_cm=final['mean_level_cm']-s['target'])
    if s['key']=='subida_21_23':
        assert np.all(ref[(t>=844.093-1e-7)&(t<=992.593+1e-7)]==23)
        s['overshoot_above_target_cm']=s['max_level_cm']-23
        s['overshoot_relative_to_2cm_step_pct']=max(0,s['max_level_cm']-23)/2*100
    elif s['key']=='descida_23_21':
        adjustment=(t>=992.693-1e-7)&(t<=998.793+1e-7)
        s['minimum_reference_during_adjustment_cm']=float(ref[adjustment].min())
        assert np.all(ref[(t>=998.793-1e-7)&(t<=s['end'])]==21)
        s['undershoot_below_target_cm']=21-s['min_level_cm']
    else:
        assert np.all(ref[m]==21)
        if 'abertura' in s['key']:
            s['drop_from_pre_mean_cm']=pre['mean_level_cm']-s['min_level_cm']
        else:
            s['rise_from_pre_mean_cm']=s['max_level_cm']-pre['mean_level_cm']
    # Acomodação observada somente nesta janela, relativa ao alvo registrado.
    for band in [.1,.04]:
        valid=(t>=s['event'])&(t<=s['end'])
        vi=np.flatnonzero(valid)
        outside=vi[abs(h[vi]-s['target'])>band]
        candidate=int(outside[-1]+1) if len(outside) else int(vi[0])
        key='observed_last_exit_to_end_band_'+str(band)+'cm_s'
        s[key]=float(t[candidate]-s['event']) if candidate<=int(vi[-1]) else None

report=dict(source=str(source),sha256=hashlib.sha256(raw).hexdigest(),
            total_original_samples=len(rows),configuration=dict(Kp_recorded=10.39998,Ki_recorded=.195001,T_s=1),
            segments=segments,
            excluded='Partida, ajustes20↔21/22cm, primeiro par de perturbações e demais manobras não solicitadas. Dados mantidos integralmente no arquivo original.',
            limitations=['Alterações de referência são manuais e têm duração finita; não foram substituídas por degraus ideais.',
                         'Descida inclui referência20,8cm por breve intervalo; preservar ressalva em comparação de sobressinal/acomodação.',
                         'Últimas manobras de válvula inferidas pelo nível e ordem relatada; instantes não são comandos registrados.',
                         'Janelasfinais60s declaradas, sem suavização; permanência em faixa só avaliada até o fim da janela observada.',
                         'Não se conhece vazão adicional nem igualdade de abertura com o teste analógico; não concluir superioridade de rejeição apenas pelas amplitudes.'])
(out/'selecao_e_resultados.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')

fig,axes=plt.subplots(2,2,figsize=(11,7),layout='constrained')
for ax,s in zip(axes.flat,segments):
    m=(t>=s['start'])&(t<=s['end']+1e-7)
    ax.plot(t[m]-s['event'],h[m],lw=1.35,color='#205f8d',label='Nível medido')
    ax.plot(t[m]-s['event'],ref[m],'--',lw=1.2,color='#b55032',label='Referência registrada')
    ax.axvline(0,color='gray',lw=.9,ls=':')
    ax.set(title=s['title'],ylabel='Nível (cm)',xlabel='Tempo desde o início '+('do ajuste (s)' if s['final_reference_start'] else 'estimado da manobra (s)'))
    ax.grid(alpha=.25);ax.legend(fontsize=8)
fig.savefig(out/'quatro_trechos_selecionados.png',dpi=300)
fig.savefig(out/'quatro_trechos_selecionados.svg')
plt.close(fig)

fig,axes=plt.subplots(2,2,figsize=(11,6.5),layout='constrained')
for ax,s in zip(axes.flat,segments):
    m=(t>=s['start'])&(t<=s['end']+1e-7)
    ax.step(t[m]-s['event'],u[m],where='post',lw=1.2,color='#654980')
    ax.axvline(0,color='gray',lw=.9,ls=':')
    ax.set(title=s['title'],ylabel='PWM (%)',xlabel='Tempo relativo ao evento (s)')
    ax.grid(alpha=.25)
fig.savefig(out/'pwm_trechos_selecionados.png',dpi=250)
fig.savefig(out/'pwm_trechos_selecionados.svg')
plt.close(fig)
with zipfile.ZipFile(out/'trechos_digitais_selecionados.zip','w',zipfile.ZIP_DEFLATED) as z:
    for name in [s['key']+'.csv' for s in segments]+['selecao_e_resultados.json']:
        z.write(out/name,arcname=name)
assert hashlib.sha256(source.read_bytes()).hexdigest()==report['sha256']
print(json.dumps([dict(trecho=s['key'],tempo=[s['actual_first_uptime_s'],s['actual_last_uptime_s']],
                       patamar_antes=s['pre_window']['mean_level_cm'],patamar_final=s['final_window']['mean_level_cm'],
                       minimo=s['min_level_cm'],maximo=s['max_level_cm'],
                       pwm_final=s['final_window']['mean_pwm_pct'],pwm_maximo=s['response_max_pwm_pct']) for s in segments],indent=2))
