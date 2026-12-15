"""Vazão média por A*5cm/tempo de passagem20→25cm; preserva os registros originais."""
from pathlib import Path
import argparse,csv,hashlib,itertools,json,math,statistics

ROOT=Path(__file__).resolve().parents[1]

def cruzamento(pontos,nivel,apos=-math.inf):
    """Localiza a primeira passagem ascendente por interpolação entre duas leituras."""
    for anterior,atual in zip(pontos,pontos[1:]):
        if atual['nivel_cm']>anterior['nivel_cm'] and anterior['nivel_cm']<=nivel<=atual['nivel_cm']:
            fracao=(nivel-anterior['nivel_cm'])/(atual['nivel_cm']-anterior['nivel_cm'])
            instante=anterior['tempo_s']+fracao*(atual['tempo_s']-anterior['tempo_s'])
            if instante>=apos:
                return instante,dict(tempo_antes_s=anterior['tempo_s'],nivel_antes_cm=anterior['nivel_cm'],tempo_depois_s=atual['tempo_s'],nivel_depois_cm=atual['nivel_cm'])
    raise ValueError(f'Não encontrada passagem ascendente por {nivel}cm.')

def salvar_csv(path,rows):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--diametro-cm',type=float,default=9.4)
    parser.add_argument('--saida',type=Path,default=ROOT/'outputs/vazao_volume_tempo_20261203')
    parser.add_argument('--manifesto-repeticoes',type=Path,default=ROOT/'analise_vazao/resultados_por_repeticao.csv')
    args=parser.parse_args();assert args.diametro_cm>0
    out=args.saida;out.mkdir(parents=True,exist_ok=True)
    # Referência analítica: h=10+2t cruza20cm em5s e25cm em7.5s.
    synthetic=[dict(tempo_s=t,nivel_cm=10+2*t) for t in [0,3,6,9]]
    t1,_=cruzamento(synthetic,20);t2,_=cruzamento(synthetic,25,t1)
    assert abs(t1-5)<1e-12 and abs(t2-7.5)<1e-12
    area=math.pi*args.diametro_cm**2/4;volume=area*5
    assert abs(volume/(t2-t1)-area*2)<1e-12
    manifest=list(csv.DictReader(args.manifesto_repeticoes.read_text(encoding='utf-8-sig').splitlines()))
    assert len(manifest)==27
    sources={str(args.manifesto_repeticoes):hashlib.sha256(args.manifesto_repeticoes.read_bytes()).hexdigest()}
    cache={};results=[];details=[]
    for trial in manifest:
        file=ROOT/'ensaios'/trial['arquivo'];raw=file.read_bytes()
        sources[str(file)]=hashlib.sha256(raw).hexdigest()
        if file not in cache:
            records=list(csv.DictReader(raw.decode('utf-8-sig').splitlines()))
            cache[file]=[(key,list(group)) for key,group in itertools.groupby(records,lambda r:(r['origem'],r['sessao'],float(r['pwm_pct'])))]
        start=float(trial['tempo_inicial_s']);end=float(trial['tempo_final_s']);pwm=float(trial['pwm_pct'])
        groups=[group for (origin,session,u),group in cache[file] if origin=='esp32' and session==trial['sessao'] and u==pwm and float(group[0]['tempo_s'])<=start and float(group[-1]['tempo_s'])>=end]
        assert len(groups)==1,(file,start,end)
        group=groups[0]
        points=[dict(tempo_s=float(r['tempo_s']),nivel_cm=float(r['nivel_cm'])) for r in group]
        assert all(b['tempo_s']>a['tempo_s'] for a,b in zip(points,points[1:]))
        assert points[0]['nivel_cm']<20 and points[-1]['nivel_cm']>25
        ti,bi=cruzamento(points,20);tf,bf=cruzamento(points,25,ti)
        assert ti<tf and ti<=start and tf>=end-.2
        elapsed=tf-ti;q=volume/elapsed
        results.append(dict(arquivo=file.name,sessao=trial['sessao'],pwm_pct=pwm,repeticao=int(trial['repeticao']),
            nivel_inicial_cm=20.,nivel_final_cm=25.,tempo_20_cm_s=ti,tempo_25_cm_s=tf,tempo_decorrido_s=elapsed,
            volume_cm3=volume,vazao_media_cm3_s=q,vazao_anterior_ajuste_cm3_s=float(trial['vazao_ml_s']),
            diferenca_relativa_anterior_pct=100*(q/float(trial['vazao_ml_s'])-1)))
        details.append(dict(arquivo=file.name,repeticao=int(trial['repeticao']),passagem20=bi,passagem25=bf))
    summary=[]
    for pwm in sorted({r['pwm_pct'] for r in results}):
        vals=[r['vazao_media_cm3_s'] for r in results if r['pwm_pct']==pwm]
        assert len(vals)==3
        summary.append(dict(pwm_pct=pwm,repeticoes=3,vazao_media_cm3_s=statistics.mean(vals),desvio_padrao_cm3_s=statistics.stdev(vals)))
    assert len(summary)==9 and all(b['vazao_media_cm3_s']>a['vazao_media_cm3_s'] for a,b in zip(summary,summary[1:]))
    salvar_csv(out/'resultados_por_repeticao.csv',results);salvar_csv(out/'resumo_por_pwm.csv',summary)
    report=dict(method='Q=ΔV/Δt; ΔV=A*(25−20); tempos de passagem interpolados entre leituras consecutivas do CSV.',
        A_cm2=area,volume_cm3=volume,initial_cm=20,final_cm=25,repetitions=27,summary=summary,sources=sources,crossing_brackets=details,
        assumptions=['Saída fechada nas subidas; área constante; níveis e tempos registrados preservados.',
                     'Interpolação somente para localizar passagem por20/25cm entre leituras; não se ajusta uma reta à curva inteira.',
                     'Mesmo conjunto de27acionamentos da caracterização anterior; não foram incluídos ensaios posteriores.'])
    (out/'calculos.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps(dict(volume_cm3=volume,summary=summary),indent=2,ensure_ascii=True))

if __name__=='__main__':main()
