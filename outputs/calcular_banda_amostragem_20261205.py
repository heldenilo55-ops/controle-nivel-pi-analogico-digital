from pathlib import Path
import json,numpy as np
w=Path(__file__).resolve().parents[1]
nominal=json.loads((w/'outputs/projeto_pi_por_polos_20261205/calculos.json').read_text())
model=json.loads(Path(nominal['source']).read_text())['model']
tau=model['tau_s'];results=[]
for name,K,kp,ki in [('projeto_nominal',model['electrical_gain_analog'],nominal['Kp'],nominal['Ki_per_s']),
                     ('ajustes_digitais_aplicados',model['electrical_gain_digital'],10.4,.195)]:
    # |T(jw)|^2=1/2 resulta em quadratica na variavel x=w^2.
    coeff=[tau**2,(1+K*kp)**2-2*tau*K*ki-2*(K*kp)**2,-(K*ki)**2]
    roots=np.roots(coeff)
    wb=float(np.sqrt(next(x.real for x in roots if abs(x.imag)<1e-10 and x.real>0)))
    s=1j*wb
    T=K*(kp*s+ki)/(tau*s*s+(1+K*kp)*s+K*ki)
    assert abs(abs(T)-1/np.sqrt(2))<1e-10
    results.append(dict(case=name,omega_b_rad_s=wb,omega_s_rad_s=2*np.pi,
                        ratio=float(2*np.pi/wb),Ta_max_for_minimum_10_s=float(2*np.pi/(10*wb))))
(w/'outputs/justificativa_Ta_20261205.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
print(json.dumps(results,indent=2))
