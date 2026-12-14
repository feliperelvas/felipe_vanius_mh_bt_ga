"""
experimentos.py — protocolo do trabalho (protocolo 1: BT, BT-VNS e AG)
=======================================================================

Para cada instância, cada MH (BT, BT-VNS, AG) e cada semente (10 rodadas):
  guloso da professora (ordem dos clientes sorteada pela semente)  -> solução inicial
  -> MH (90% do tempo) -> ILS em x (10% do tempo)
  Parada: #facilidades segundos por rodada (tudo incluído).

Grava 1 linha por rodada no CSV assim que ela termina. Se for interrompido, rodar de novo
continua de onde parou (rodadas já presentes no CSV são puladas). No fim, imprime a tabela
(BIni, Best, Gap, Max, AvgV, StdV, AvgT).

Exemplos:
  python experimentos.py                                     # protocolo completo (13 inst. x 3 MHs x 10 sementes)
  python experimentos.py --inst I_50                         # só a I_50 (30 rodadas de 50 s = 25 min)
  python experimentos.py --inst I_50 --seeds 0 --escala 0.2  # teste rápido (3 rodadas de 10 s)
  python experimentos.py --so-tabela                         # só imprime a tabela do CSV já existente
"""

import argparse
import csv
import os
import random
import statistics as st
import sys
import time
from collections import defaultdict

from cflp_mh import Instancia, custo_x, guloso, rodar_mh, viavel

PASTA_INST = "instancias"
INSTANCIAS = ["I_50", "I_100", "I_150", "I_200", "I_250", "I_300", "I_400",
              "I_500", "I_600", "I_700", "I_800", "I_900", "I_1000"]
MHS = ["BT", "BT-VNS", "AG"]
CAMPOS = ["inst", "mh", "seed", "tempo_limite", "custo_guloso", "custo_final", "t_best", "n_abertas", "viavel"]


def uma_rodada(inst, nome, mh, seed, escala):
    tempo = inst.J * escala                              # regra do trabalho: #facilidades segundos
    y0, x0, c0 = guloso(inst, random.Random(seed))       # solução inicial (BIni = melhor das 10 sementes)
    y, x, t_best = rodar_mh(inst, mh, y0, x0, seed, tempo)
    return dict(inst=nome, mh=mh, seed=seed, tempo_limite=round(tempo, 2), custo_guloso=c0,
                custo_final=custo_x(inst, y, x), t_best=round(t_best, 3), n_abertas=sum(y),
                viavel=viavel(inst, y, x))


def tabela(caminho_csv):
    with open(caminho_csv, newline="", encoding="utf-8") as f:
        linhas = list(csv.DictReader(f))
    por = defaultdict(list)
    bini = defaultdict(lambda: float("inf"))
    for r in linhas:
        por[(r["inst"], r["mh"])].append(r)
        bini[r["inst"]] = min(bini[r["inst"]], float(r["custo_guloso"]))
    out = ["TABELA COMPARATIVA DE MÉTRICAS DE DESEMPENHO PARA 10 RODADAS", "=" * 96,
           f"{'Inst':7s}|{'MH':7s}|{'BIni':>12s}|{'Best':>12s}|{'Gap':>9s}|{'Max':>12s}|{'AvgV':>12s}|"
           f"{'StdV':>10s}|{'AvgT':>7s}| n", "-" * 96]
    ordem_mh = {m: k for k, m in enumerate(MHS)}
    for inst, mh in sorted(por, key=lambda k: (int(k[0].split("_")[1]), ordem_mh.get(k[1], 9))):
        rs = por[(inst, mh)]
        v = [float(r["custo_final"]) for r in rs]
        t = [float(r["t_best"]) for r in rs]
        b, best = bini[inst], min(v)
        aviso = "" if all(r["viavel"] == "True" for r in rs) else "  <-- INVIÁVEL!"
        out.append(f"{inst:7s}|{mh:7s}|{b:12.2f}|{best:12.2f}|{(b - best) / best * 100:8.2f}%|{max(v):12.2f}|"
                   f"{st.mean(v):12.2f}|{st.pstdev(v):10.2f}|{st.mean(t):7.1f}|{len(v):2d}{aviso}")
    out.append("=" * 96)
    out.append("Gap = (BIni - Best)/Best x 100%; StdV = desvio padrão populacional; "
               "AvgT = tempo médio (s) até a melhor solução; n = nº de rodadas.")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inst", nargs="+", default=INSTANCIAS, help="instâncias (padrão: todas)")
    ap.add_argument("--mhs", nargs="+", default=MHS, choices=MHS, help="MHs (padrão: as 3)")
    ap.add_argument("--seeds", nargs="+", type=int, default=list(range(10)), help="sementes (padrão: 0..9)")
    ap.add_argument("--escala", type=float, default=1.0,
                    help="fração do tempo do protocolo (1.0 = #facilidades segundos)")
    ap.add_argument("--saida", default="resultados/resultados.csv")
    ap.add_argument("--so-tabela", action="store_true", help="não roda nada; só imprime a tabela do CSV")
    a = ap.parse_args()

    if not a.so_tabela:
        os.makedirs(os.path.dirname(a.saida) or ".", exist_ok=True)
        feitas = set()
        if os.path.exists(a.saida):
            with open(a.saida, newline="", encoding="utf-8") as f:
                feitas = {(r["inst"], r["mh"], int(r["seed"])) for r in csv.DictReader(f)}
        tarefas = [(n, mh, s) for n in a.inst for mh in a.mhs for s in a.seeds if (n, mh, s) not in feitas]
        total_s = sum(int(n.split("_")[1]) * a.escala for n, _, _ in tarefas)
        print(f"{len(tarefas)} rodadas a fazer ({len(feitas)} já no CSV) -> ~{total_s / 3600:.1f} h", flush=True)

        novo = not os.path.exists(a.saida)
        t0 = time.time()
        with open(a.saida, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=CAMPOS)
            if novo:
                w.writeheader()
            inst, nome_atual = None, None
            for k, (nome, mh, seed) in enumerate(tarefas, 1):
                if nome != nome_atual:
                    inst, nome_atual = Instancia(os.path.join(PASTA_INST, f"{nome}.txt")), nome
                linha = uma_rodada(inst, nome, mh, seed, a.escala)
                w.writerow(linha); f.flush()
                print(f"[{k}/{len(tarefas)} | {(time.time() - t0) / 60:.1f} min] {nome} {mh} semente {seed}: "
                      f"guloso {linha['custo_guloso']} -> final {linha['custo_final']} "
                      f"(melhor em {linha['t_best']:.1f} s) | viável: {linha['viavel']}", flush=True)
    if os.path.exists(a.saida):
        print("\n" + tabela(a.saida))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
