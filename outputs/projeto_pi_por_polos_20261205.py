from pathlib import Path
import json,math,hashlib
import numpy as np

w=Path(__file__).resolve().parents[1]
source=w/'outputs/modelo_sg3525_faixa_ativa_20261204/calculos.json'
model=json.loads(source.read_text(encoding='utf-8'))['model']
tau=model['tau_s'];K=model['electrical_gain_analog'];cap=.0011
# Novo exemplo de projeto: polos reais em -0.025 e -0.10 /s.
# Esta escolha nao e atribuida retrospectivamente aos ensaios ja realizados.
p1=.025;p2=.10
kp=(tau*(p1+p2)-1)/K
ki=tau*p1*p2/K
r13=1/(ki*cap);r14=kp*r13
assert 0<r13<=50000 and 0<r14<=50000
t=np.arange(0,600,.01)
roots=np.roots([tau,1+K*kp,K*ki])
assert np.allclose(sorted(roots),[-p2,-p1])
weights=[(roots[i]+1/tau)/(roots[i]-roots[1-i]) for i in range(2)]
y=1-sum(weights[i]*np.exp(roots[i]*t) for i in range(2))
def metrics(t,y):
    idx=np.flatnonzero(abs(y-1)>.02)
    return dict(overshoot_pct=float(max(0,max(y)-1)*100),
                settling_2pct_s=float(t[idx[-1]+1]),
                rise_10_90_s=float(t[np.flatnonzero(y>=.9)[0]]-t[np.flatnonzero(y>=.1)[0]]))
m=metrics(t,y)
assert m['overshoot_pct']<=10 and m['settling_2pct_s']<=200
# Verificacao independente por RK4 da planta eletrica e do integrador PI.
def f(state):
    h,i=state;err=1-h
    return np.array([(-h+K*(kp*err+i))/tau,ki*err])
state=np.zeros(2);rk=[];dt=.01
for _ in t:
    rk.append(state[0]);a=f(state);b=f(state+dt*a/2);c=f(state+dt*b/2);d=f(state+dt*c)
    state+=dt*(a+2*b+2*c+d)/6
diff=float(max(abs(y-np.array(rk))));assert diff<1e-8
# Valores praticos arredondados para ajuste dos trimpots.
r13_round=round(r13/100)*100;r14_round=round(r14/100)*100
kp_round=r14_round/r13_round;ki_round=1/(r13_round*cap)
pr=np.roots([tau,1+K*kp_round,K*ki_round])
wr=[(pr[i]+1/tau)/(pr[i]-pr[1-i]) for i in range(2)]
yr=1-sum(wr[i]*np.exp(pr[i]*t) for i in range(2))
mr=metrics(t,yr);assert mr['overshoot_pct']<=10 and mr['settling_2pct_s']<=200
# Digital equivalente: Tustin a1s com retencao; sem filtros/saturacao.
gamma=model['gamma'];kpd=gamma*kp;kid=gamma*ki
Kd=model['electrical_gain_digital'];aa=math.exp(-1/tau);bb=Kd*(1-aa)
B0=kpd+kid/2;B1=-kpd+kid/2
x=up=ep=0.;yd=[]
for _ in range(600):
    err=1-x;command=up+B0*err+B1*ep
    subt=np.arange(100)*.01
    yd.extend(np.exp(-subt/tau)*x+Kd*(1-np.exp(-subt/tau))*command)
    x=aa*x+bb*command;up=command;ep=err
md=metrics(t,np.array(yd));assert md['overshoot_pct']<=10 and md['settling_2pct_s']<=200
report=dict(status='Projeto nominal apresentado no manuscrito; distinto dos ajustes experimentais.',
    source=str(source),source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
    plant=dict(K_analog=K,tau_s=tau),targets=dict(overshoot_max_pct=10,settling_max_s=200),
    desired_poles_per_s=[-p1,-p2],Kp=kp,Ki_per_s=ki,Ti_s=kp/ki,
    C_F=cap,R13_ohm=r13,R14_ohm=r14,continuous=m,
    rounded_components=dict(R13_ohm=r13_round,R14_ohm=r14_round,Kp=kp_round,Ki=ki_round,metrics=mr),
    digital=dict(gamma=gamma,Kp=kpd,Ki=kid,Ta_s=1,metrics=md),
    checks=dict(analytic_vs_RK4_max_error=diff),
    assumptions=['Modelo linear incremental perto do ponto de operacao.',
                 'Ganhos nominais do sensor, acionamento e componentes.',
                 'Sem filtro, saturacao, quantizacao ou tolerancias.',
                 'Metas verificadas na resposta completa, incluindo o zero do PI.'])
out=w/'outputs/projeto_pi_por_polos_20261205';out.mkdir(exist_ok=True)
(out/'calculos.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report,indent=2))
