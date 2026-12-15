"""Figuras e métricas da consolidação do TCC; dados originais preservados; sem PDF."""
from pathlib import Path
import csv,hashlib,json,math
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

root=Path(__file__).resolve().parents[1]
out=root/'outputs/fechamento_tcc_20261130'
figdir=out/'figuras'
figdir.mkdir(parents=True,exist_ok=True)
plt.rcParams.update({'font.size':14,'axes.spines.top':False,'axes.spines.right':False})
def save_png(fig,path):
    for axis in fig.axes:
        axis.xaxis.set_major_formatter(FuncFormatter(lambda x,pos:format(x,'g').replace('.',',')))
        axis.yaxis.set_major_formatter(FuncFormatter(lambda x,pos:format(x,'g').replace('.',',')))
    fig.savefig(path,dpi=300)
ar=json.loads((root/'outputs/analogico_20261130_193232/analise.json').read_text(encoding='utf-8'))
dr=json.loads((root/'outputs/digital_selecionado_20261130/selecao_e_resultados.json').read_text(encoding='utf-8'))
sources={}
def read_record(report):
    p=Path(report['source']);raw=p.read_bytes()
    assert hashlib.sha256(raw).hexdigest()==report['sha256']
    sources[str(p)]=report['sha256']
    rows=list(csv.DictReader(raw.decode('utf-8-sig').splitlines()))
    return rows,np.array([float(r['tempo_s']) for r in rows]),np.array([float(r['nivel_cm']) for r in rows])
ra,ta,ha=read_record(ar);rd,td,hd=read_record(dr)
ta-=ta[0]
refd=np.array([float(r['referencia_cm']) for r in rd])

cases=[]
for i,(aname,daname,ae,ae_end,akey,bkey,pre_start) in enumerate([
    ('Subida analógica','subida_21_23',285,455,'initial_operating','after_up_step',260),
    ('Descida analógica','descida_23_21',455,687,'after_up_step','after_down_step',435)]):
    ds=next(s for s in dr['segments'] if s['key']==daname)
    for kind,t,h,event,end,base,final in [
      ('analogico',ta,ha,ae,ae_end,ar['plateaus'][akey]['mean_cm'],ar['plateaus'][bkey]['mean_cm']),
      ('digital',td,hd,ds['event'],ds['end'],ds['pre_window']['mean_level_cm'],ds['final_window']['mean_level_cm'])]:
        amp=final-base
        ids=np.flatnonzero((t>=event)&(t<=end))
        crosses=[]
        for frac in [.1,.9]:
            valid=ids[(h[ids]>=base+frac*amp) if amp>0 else (h[ids]<=base+frac*amp)]
            crosses.append(float(t[valid[0]]))
        cases.append(dict(implementation=kind,direction='subida' if i==0 else 'descida',
                          base_cm=base,final_cm=final,observed_change_cm=amp,
                          crossing10_s=crosses[0],crossing90_s=crosses[1],rise_or_fall_10_90_s=crosses[1]-crosses[0]))

fig,axes=plt.subplots(1,2,figsize=(10.3,4.8),layout='constrained')
for ax,direction in zip(axes,['subida','descida']):
    for case in [c for c in cases if c['direction']==direction]:
        t,h=(ta,ha) if case['implementation']=='analogico' else (td,hd)
        m=(t>=case['crossing10_s']-12)&(t<=case['crossing10_s']+125)
        ax.plot(t[m]-case['crossing10_s'],h[m]-case['base_cm'],
                label='Analógico' if case['implementation']=='analogico' else 'Digital',
                color='#205f8d' if case['implementation']=='analogico' else '#b55032',lw=1.35)
    ax.set(title='Subida de referência' if direction=='subida' else 'Descida de referência',
           xlabel='Tempo desde o cruzamento de 10% (s)',ylabel='Variação do nível (cm)')
    ax.grid(alpha=.25);ax.legend()
save_png(fig,figdir/'comparacao_degraus_20261130.png');plt.close(fig)

fig,axes=plt.subplots(1,2,figsize=(10.3,4.8),layout='constrained')
for ax,ak,dk,event,prekey,stop in zip(axes,['abertura','fechamento'],['ultima_abertura_torneira','ultimo_fechamento_torneira'],
                                     [687.,945.],['after_down_step','second_valve_open'],[940.,1180.]):
    ds=next(s for s in dr['segments'] if s['key']==dk)
    ma=(ta>=event-15)&(ta<=stop)
    md=(td>=ds['event']-15)&(td<=ds['end'])
    ax.plot(ta[ma]-event,ha[ma]-ar['plateaus'][prekey]['mean_cm'],color='#205f8d',lw=1.35,label='Analógico')
    ax.plot(td[md]-ds['event'],hd[md]-ds['pre_window']['mean_level_cm'],color='#b55032',lw=1.35,label='Digital')
    ax.axhline(0,ls=':',color='gray');ax.axvline(0,ls=':',color='gray')
    ax.set(title='Abertura da válvula auxiliar' if ak=='abertura' else 'Fechamento da válvula auxiliar',
           xlabel='Tempo desde a manobra (s)',ylabel='Desvio do patamar\nanterior (cm)')
    ax.grid(alpha=.25);ax.legend()
save_png(fig,figdir/'comparacao_perturbacoes_20261130.png');plt.close(fig)


(out/'metricas_experimentais.json').write_text(json.dumps(cases,indent=2),encoding='utf-8')
