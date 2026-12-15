"""Modelo pelo equilíbrio de vazões com curva da bomba obtida por volume/tempo; preserva dados e saídas históricas."""
from pathlib import Path
import csv,json,hashlib,math
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

root=Path(__file__).resolve().parents[1]
out=root/'outputs/modelo_sg3525_faixa_ativa_20261204';out.mkdir(exist_ok=True)
figdir=out/'figuras';figdir.mkdir(exist_ok=True)
previous=json.loads((root/'outputs/ponto_operacao_20261125_233125/calculos.json').read_text(encoding='utf-8'))
source=root/'ensaios'/Path(str(previous['sources']['csv']).replace('\\','/')).name;pump=root/'outputs/vazao_volume_tempo_20261203/resumo_por_pwm.csv'
volume_report_path=root/'outputs/vazao_volume_tempo_20261203/calculos.json'
volume_report=json.loads(volume_report_path.read_text(encoding='utf-8'))
assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==digest for p,digest in volume_report['sources'].items())
assert hashlib.sha256(source.read_bytes()).hexdigest()==previous['sources']['csv_sha256']
assert volume_report['method'].startswith('Q=ΔV/Δt')
rows=list(csv.DictReader(source.read_text(encoding='utf-8-sig').splitlines()))
window=[r for r in rows if r['sessao']=='1' and 1203.493<=float(r['tempo_s'])<=1263.493]
assert len(window)==601 and all(r['modo']=='MA' and float(r['ativo'])==1 and float(r['pwm_pct'])==37.34 for r in window)
tw=np.array([float(r['tempo_s']) for r in window]);hw=np.array([float(r['nivel_cm']) for r in window])
h0=float(hw.mean());u0=37.34
flows=list(csv.DictReader(pump.read_text(encoding='utf-8-sig').splitlines()))
pwms=np.array([float(r['pwm_pct']) for r in flows]);qflows=np.array([float(r['vazao_media_cm3_s']) for r in flows])
coef=np.polyfit(pwms,qflows,2)
qfit=np.polyval(coef,pwms);residual=qfit-qflows
Q=float(np.polyval(coef,u0));kq=float(2*coef[0]*u0+coef[1])
offset=Q-kq*u0
quadratic=dict(coefficients=coef.tolist(),range_pct=[float(pwms.min()),float(pwms.max())],
              r2=float(1-sum(residual**2)/sum((qflows-qflows.mean())**2)),
              rmse_cm3_s=float(np.sqrt(np.mean(residual**2))),max_abs_error_cm3_s=float(max(abs(residual))))
# A derivada analítica deve coincidir com uma diferença central independente.
assert abs(kq-(np.polyval(coef,u0+1e-3)-np.polyval(coef,u0-1e-3))/(2e-3))<1e-9
assert np.all(2*coef[0]*pwms+coef[1]>0)
A=math.pi*9.4**2/4;hd=26.;C=Q/math.sqrt(h0+hd)
R=2*math.sqrt(h0+hd)/C;tau=A*R;Km=kq*R
Sd=1/34.572594384;Sa=1.45*Sd;Ma=44.69972313113517;Md=100/3.3
Ka=Km*Ma*Sa;Kd=Km*Md*Sd
Kpa=48300/10080;Kia=1/(10080*.0011);gamma=Ma*Sa/(Md*Sd)
assert abs(h0-previous['plateau']['h0_cm'])<1e-10
assert abs(Q-C*math.sqrt(h0+hd))<1e-12
assert abs((Q/C)**2-hd-h0)<1e-10
assert abs(tau-2*A*(h0+hd)/Q)<1e-8

segment=[r for r in rows if r['sessao']=='1' and 190.993<=float(r['tempo_s'])<=1263.493]
assert all(r['modo']=='MA' and float(r['ativo'])==1 and float(r['pwm_pct'])==u0 for r in segment)
t=np.array([float(r['tempo_s']) for r in segment]);start=float(t[0]);t-=t[0]
measured=np.array([float(r['nivel_cm']) for r in segment])
assert np.all(np.diff(t)>0)
def simulate(step):
    y=np.empty(len(t));y[0]=measured[0]
    def rhs(h):return (Q-C*math.sqrt(max(h+hd,0)))/A
    for k in range(1,len(t)):
        interval=t[k]-t[k-1];n=max(1,math.ceil(interval/step));dt=interval/n;h=y[k-1]
        for _ in range(n):
            k1=rhs(h);k2=rhs(h+dt*k1/2);k3=rhs(h+dt*k2/2);k4=rhs(h+dt*k3)
            h+=dt*(k1+2*k2+2*k3+k4)/6
        y[k]=h
    return y
y=simulate(.05);fine=simulate(.025)
convergence=float(np.max(abs(y-fine)));assert convergence<1e-7
err=y-measured
ma=dict(start_uptime_s=start,end_uptime_s=float(segment[-1]['tempo_s']),samples=len(t),duration_s=float(t[-1]),
        initial_cm=float(measured[0]),measured_final_cm=float(measured[-1]),predicted_final_cm=float(y[-1]),
        rmse_cm=float(np.sqrt(np.mean(err**2))),mae_cm=float(np.mean(abs(err))),max_abs_error_cm=float(max(abs(err))),
        integration_halved_step_difference_cm=convergence,
        independent_validation=False,coefficient_estimated_from='Últimos 60 s do mesmo registro de malha aberta.')
with (out/'curvas_malha_aberta.csv').open('w',encoding='utf-8-sig',newline='') as f:
    writer=csv.writer(f);writer.writerow(['tempo_desde_inicio_s','nivel_medido_cm','nivel_simulado_cm','erro_simulado_menos_medido_cm'])
    writer.writerows(zip(t,measured,y,err))

simt=np.arange(0,500,.01)
pa=np.roots([tau,1+Ka*Kpa,Ka*Kia]);assert np.all(np.real(pa)<0)
weights=[(pa[i]+1/tau)/(pa[i]-pa[1-i]) for i in range(2)]
ya=1-np.real(sum(weights[i]*np.exp(pa[i]*simt) for i in range(2)))
# Conferência independente da expressão analítica por integração do sistema planta+PI.
x=0.;integral=0.;numeric=[];dt=.01
def f(state):
    x,i=state;e=1-x
    return np.array([(-x+Ka*(Kpa*e+i))/tau,Kia*e])
state=np.zeros(2)
for _ in simt:
    numeric.append(state[0]);k1=f(state);k2=f(state+dt*k1/2);k3=f(state+dt*k2/2);k4=f(state+dt*k3)
    state+=dt*(k1+2*k2+2*k3+k4)/6
analytic_difference=float(max(abs(ya-np.array(numeric))));assert analytic_difference<1e-8
aa=math.exp(-1/tau);bb=Kd*(1-aa);x=up=ep=0.;yd=[]
for _ in range(500):
    e=1-x;v=up+10.4975*e-10.3025*ep;subt=np.arange(100)*.01
    yd.extend(np.exp(-subt/tau)*x+Kd*(1-np.exp(-subt/tau))*v)
    x=aa*x+bb*v;up=v;ep=e
yd=np.array(yd)
pd=np.roots([1,-1-aa+bb*10.4975,aa+bb*(-10.3025)])
assert max(abs(pd))<1 and abs(ya[-1]-1)<1e-5 and abs(yd[-1]-1)<1e-5
def metrics(curve):
    outside=np.flatnonzero(abs(curve-1)>.02)
    assert len(outside) and outside[-1]+1<len(curve)
    return dict(rise10_90_s=float(simt[np.flatnonzero(curve>=.9)[0]]-simt[np.flatnonzero(curve>=.1)[0]]),
                overshoot_pct=float(max(0,curve.max()-1)*100),settling2pct_s=float(simt[outside[-1]+1]))

plt.rcParams.update({'font.size':13,'axes.spines.top':False,'axes.spines.right':False})
def save(fig,name):
    for ax in fig.axes:
        ax.xaxis.set_major_formatter(FuncFormatter(lambda x,pos:format(x,'g').replace('.',',')))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda x,pos:format(x,'g').replace('.',',')))
    fig.savefig(figdir/(name+'.png'),dpi=300);fig.savefig(figdir/(name+'.svg'));plt.close(fig)
fig,(ax,axerr)=plt.subplots(2,1,figsize=(8.6,6.1),sharex=True,gridspec_kw={'height_ratios':[3,1]},layout='constrained')
ax.plot(t,measured,color='#205f8d',lw=1.5,label='Nível medido')
ax.plot(t,y,'--',color='#b55032',lw=1.7,label='Modelo com coeficiente estimado pelo patamar')
ax.axhline(h0,color='gray',ls=':',lw=1,label='Patamar utilizado na estimativa')
ax.set(ylabel='Nível (cm)',title='Malha aberta — PWM de 37,34%');ax.legend(fontsize=10,loc='lower right')
axerr.plot(t,err,color='#654980',lw=1.2);axerr.axhline(0,color='gray',lw=.8)
axerr.set(xlabel='Tempo desde o início do trecho (s)',ylabel='Erro (cm)')
for ax in (ax,axerr):ax.grid(alpha=.25)
save(fig,'malha_aberta_sg3525_faixa_ativa_20261204')
fig,ax=plt.subplots(figsize=(8,4.3),layout='constrained')
ax.plot(simt,2*ya,color='#205f8d',label='PI analógico ideal')
ax.plot(simt,2*yd,'--',color='#b55032',label='PI digital ideal, T = 1 s')
ax.axhline(2,color='gray',lw=.8);ax.set(xlim=(0,200),xlabel='Tempo após o degrau (s)',ylabel='Variação de nível (cm)',title='Previsão local ideal para um degrau de 2 cm')
ax.grid(alpha=.25);ax.legend();save(fig,'previsao_pi_sg3525_faixa_ativa_20261204')

# Pontos volume/tempo preservados, com ajuste quadrático não ponderado das nove médias.
fig,ax=plt.subplots(figsize=(8,4.6),layout='constrained')
grid=np.linspace(pwms.min(),pwms.max(),600)
ax.plot(grid,np.polyval(coef,grid),color='#b55032',lw=1.8,label='Ajuste quadrático')
ax.errorbar(pwms,qflows,yerr=[float(r['desvio_padrao_cm3_s']) for r in flows],fmt='o',capsize=4,color='#205f8d',label='Média ± desvio-padrão (3 repetições)')
ax.set(xlabel='PWM aplicado (%)',ylabel='Vazão média (cm³/s)',title='Caracterização da bomba e ajuste quadrático')
ax.grid(alpha=.25);ax.legend(fontsize=10)
save(fig,'caracterizacao_bomba_sg3525_faixa_ativa_20261204')

report=dict(sources={**volume_report['sources'],**{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in [source,pump,volume_report_path]}},
    pump_method=volume_report['method'],pump_volume_cm3=volume_report['volume_cm3'],
    pump_summary=volume_report['summary'],quadratic_fit=quadratic,
    plateau=dict(start_s=float(tw[0]),end_s=float(tw[-1]),samples=len(window),h0_cm=h0,pwm_pct=u0,
                 std_cm=float(hw.std()),trend_cm_min=float(np.polyfit(tw-tw[0],hw,1)[0]*60)),
    model=dict(A_cm2=A,hd_cm=hd,Q0_cm3_s=Q,Ceq_cm_2_5_s=C,h0_cm=h0,u0_pct=u0,R_s_cm2=R,tau_s=tau,
               Km_cm_pp=Km,kq_cm3_s_pp=kq,pump_offset_cm3_s=offset,Sa_V_cm=Sa,Sd_V_cm=Sd,Ma_pp_V=Ma,Md_pp_V=Md,
               electrical_gain_analog=Ka,electrical_gain_digital=Kd,gamma=gamma,Kpa=Kpa,Kia=Kia,
               Kpd_exact=gamma*Kpa,Kid_exact=gamma*Kia,Kpd_applied=10.4,Kid_applied=.195,Ta_s=1),
    open_loop=ma,ideal_simulations=dict(analog=metrics(ya),digital=metrics(yd)),
    checks=dict(continuous_analytic_vs_RK4_max_difference=analytic_difference,stable_analog_poles=pa.tolist(),stable_digital_poles=pd.tolist()),
    assumptions=['Ceq obtido por Qin≈Qout no patamar com pequena subida residual.',
                 'Vazão estimada pelo ajuste quadrático das nove médias históricas, não medida simultaneamente.',
                 'Quadrática caracterizada somente de22.48a100%PWM; não valida partida ou comandos intermediários abaixo dessa faixa.',
                 'Comparação em malha aberta usa registro empregado na identificação; não é validação independente.',
                 'Previsões ideais locais mantêm ganhos aplicados nos ensaios e desprezam filtro, saturação, quantização e tolerâncias.'])
(out/'calculos.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
print(json.dumps({k:v for k,v in report.items() if k not in ['sources','assumptions']},indent=2,ensure_ascii=True))
