"""Duas curvas medidas; MultiMap descrito brevemente; modelo e firmware preservados."""
from pathlib import Path
import json,re,hashlib,difflib
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

workspace=Path(__file__).resolve().parents[1]
root=workspace
out=workspace/'outputs/calibracao_duas_curvas_20261203';out.mkdir(exist_ok=True)
datafile=workspace/'outputs/comparacao_adc_20261123/dados.json'
data=json.loads(datafile.read_text(encoding='utf-8'))
rows=data['calibration'];assert len(rows)==10
h=np.array([x['height_m']*100 for x in rows])
vs=np.array([np.mean(x['sensor_v']) for x in rows])
vd=np.array([np.mean(x['divider_v']) for x in rows])
fits=[]
for value in [vs,vd]:
    aa,bb=np.polyfit(h,value,1);prediction=aa*h+bb
    fits.append(dict(slope=float(aa),offset=float(bb),r2=float(1-np.sum((value-prediction)**2)/np.sum((value-value.mean())**2))))
assert abs(fits[0]['slope']-.0419862)<1e-7 and abs(fits[1]['slope']-.0289244)<1e-7

plt.rcParams.update({'font.size':13,'axes.spines.top':False,'axes.spines.right':False})
fig,ax=plt.subplots(figsize=(8,4.8),layout='constrained')
xx=np.linspace(h.min(),h.max(),200)
for value,fit,color,label,marker in [(vs,fits[0],'#205f8d','Saída do sensor — SENSOR_OUT','o'),(vd,fits[1],'#b55032','Após o divisor — multímetro','s')]:
    ax.plot(xx,fit['slope']*xx+fit['offset'],color=color,lw=1.4)
    ax.scatter(h,value,color=color,marker=marker,s=33,label=label,zorder=3)
ax.set(xlabel='Nível da régua (cm)',ylabel='Tensão medida (V)',title='Calibração do sensor e do divisor de tensão')
ax.grid(alpha=.25);ax.legend(loc='upper left',fontsize=11)
for axis in [ax.xaxis,ax.yaxis]:axis.set_major_formatter(FuncFormatter(lambda x,pos:format(x,'g').replace('.',',')))
png=out/'calibracao_sensor_duas_curvas_20261203.png';svg=png.with_suffix('.svg')
fig.savefig(png,dpi=300);fig.savefig(svg);plt.close(fig)

