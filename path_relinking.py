"""
path_relinking.py — Path Relinking (Tema 9) como pós-otimização
================================================================

Para cada instância:
  A. roda as 30 rodadas do protocolo (BT, BT-VNS e AG x 10 sementes), como em experimentos.py, e
     guarda as soluções finais (y, x);
  B. aplica o path relinking sobre essas soluções, fora do limite de tempo das rodadas.

Path relinking:
1. Conjunto elite: as soluções, da melhor para a pior, entram se forem diferentes das que já estão
   lá: nº de facilidades abertas em uma e fechadas na outra >= DMIN. Tamanho máximo: TAM_ELITE.
2. Para cada par do elite, dos melhores para os piores, BACKWARD relinking: parte da MELHOR solução
   do par (inicial) e caminha até a outra (guia). A cada passo avalia TODAS as facilidades que ainda
   têm estado diferente do da guia (abrir ou fechar) e aplica o melhor movimento. Os clientes são
   realocados como na BT (EstadoX.abre / EstadoX.fecha), então toda solução do caminho é viável.
3. A melhor solução do caminho passa pela busca local em x.
4. Atualização do elite: a nova solução entra se for melhor que todas, ou se for melhor que a pior e
   diferente de todas (>= DMIN); sai a pior, e os pares novos entram na fila.
Parada: fila de pares vazia ou #facilidades segundos. O path relinking não usa sorteio.

Exemplos:
  python path_relinking.py --inst I_50 --escala 0.1   # teste rápido (~2,5 min)
  python path_relinking.py --inst I_50                # tempo do protocolo (~25 min)
  python path_relinking.py                            # as 13 instâncias, em sequência (~50 h)
"""

import argparse
import csv
import os
import random
import sys
import time

from cflp_mh import EstadoX, Instancia, _ordens, busca_local_x, custo_x, guloso, rodar_mh, viavel
from experimentos import INSTANCIAS, MHS, PASTA_INST

TAM_ELITE = 10      # tamanho máximo do conjunto elite
DMIN = 2            # diferença mínima em y entre as soluções do elite

CAMPOS = ["inst", "bini", "best_protocolo", "origem_best", "best_pr", "melhoria_pct", "gap_protocolo",
          "gap_pr", "n_caminhos", "tempo", "viavel"]


def delta_y(a, b):
    """Nº de facilidades com estado (aberta/fechada) diferente em a e b."""
    return sum(1 for u, v in zip(a, b) if u != v)


def matriz_x(inst, pares):
    """Matriz x a partir da lista [(cliente, facilidade, quantidade)]."""
    x = [[0] * inst.J for _ in range(inst.I)]
    for i, j, q in pares:
        x[i][j] = q
    return x


def caminho(inst, ini, guia):
    """Backward relinking da solução ini (a melhor do par) até a guia, com atributos em y.
    Devolve (custo, y, alloc) da melhor solução do caminho, ou None se nenhum passo for possível."""
    est = EstadoX(inst, ini["y"], ini["x"])
    dif = [j for j in range(inst.J) if est.y[j] != guia["y"][j]]
    best = None
    while dif:
        melhor = None
        for j in dif:                         # avalia todos os movimentos que trazem um atributo da guia
            m = len(est.log)
            ok = est.abre(j) if guia["y"][j] else est.fecha(j)
            if ok and (melhor is None or est.custo < melhor[0]):
                melhor = (est.custo, j)
            est.desfazer(m)
        if melhor is None:                    # nenhum fechamento cabe nas abertas: o caminho para aqui
            break
        j = melhor[1]
        if guia["y"][j]:
            est.abre(j)
        else:
            est.fecha(j)
        est.log.clear(); dif.remove(j)
        if best is None or est.custo < best[0]:
            best = est.copia()
    return best


def path_relinking(inst, solucoes, tempo_max):
    """Path relinking entre as soluções (dicts com custo, y, x).
    Devolve (melhor solução, nº de caminhos percorridos)."""
    _ordens(inst)
    t0 = time.time()
    S = sorted(solucoes, key=lambda s: s["custo"])
    best = S[0]

    P, nid = {}, 0                            # conjunto elite: id -> solução
    for s in S:
        if len(P) >= TAM_ELITE:
            break
        if all(delta_y(s["y"], e["y"]) >= DMIN for e in P.values()):
            P[nid] = s; nid += 1

    def par(a, b):                            # (inicial, guia): a inicial é a melhor das duas
        return (a, b) if P[a]["custo"] <= P[b]["custo"] else (b, a)

    def prioridade(p):                        # pares de menor custo primeiro; pares desfeitos no fim
        return P[p[0]]["custo"] + P[p[1]]["custo"] if p[0] in P and p[1] in P else float("inf")

    fila = sorted({par(a, b) for a in P for b in P if a < b}, key=prioridade)
    n_caminhos = 0
    while fila and time.time() - t0 < tempo_max:
        a, b = fila.pop(0)
        if a not in P or b not in P:          # uma das soluções já saiu do elite
            continue
        n_caminhos += 1
        r = caminho(inst, P[a], P[b])
        if r is None:
            continue
        _, y, alloc = r
        x = busca_local_x(inst, y, matriz_x(inst, [(i, j, q) for i, d in enumerate(alloc) for j, q in d.items()]))
        nova = dict(custo=custo_x(inst, y, x), y=y, x=x)

        pior = max(P, key=lambda k: P[k]["custo"])
        entra = nova["custo"] < min(e["custo"] for e in P.values()) or (
            nova["custo"] < P[pior]["custo"] and all(delta_y(y, e["y"]) >= DMIN for e in P.values()))
        if entra:
            del P[pior]
            P[nid] = nova
            fila += [par(nid, k) for k in P if k != nid]
            fila.sort(key=prioridade)
            nid += 1
        if nova["custo"] < best["custo"]:
            best = nova
    return best, n_caminhos


def rodar_protocolo(inst, nome, seeds, escala):
    """Roda BT, BT-VNS e AG com cada semente, como em experimentos.py.
    Devolve (soluções finais, BIni = menor custo do guloso)."""
    sols, bini, tempo = [], float("inf"), inst.J * escala
    for mh in MHS:
        for seed in seeds:
            y0, x0, c0 = guloso(inst, random.Random(seed))
            y, x, _ = rodar_mh(inst, mh, y0, x0, seed, tempo)
            sols.append(dict(custo=custo_x(inst, y, x), y=y, x=x, origem=f"{mh} semente {seed}"))
            bini = min(bini, c0)
            print(f"  [{len(sols)}/{len(MHS) * len(seeds)}] {nome} {mh} semente {seed}: {sols[-1]['custo']}", flush=True)
    return sols, bini


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inst", nargs="+", default=INSTANCIAS, choices=INSTANCIAS, metavar="I_N",
                    help="instâncias (padrão: todas)")
    ap.add_argument("--seeds", nargs="+", type=int, default=list(range(10)), help="sementes (padrão: 0..9)")
    ap.add_argument("--escala", type=float, default=1.0,
                    help="fração do tempo do protocolo (1.0 = #facilidades segundos)")
    ap.add_argument("--saida", default="resultados/path_relinking.csv")
    a = ap.parse_args()

    os.makedirs(os.path.dirname(a.saida) or ".", exist_ok=True)
    with open(a.saida, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS); w.writeheader()
        for nome in a.inst:
            inst = Instancia(os.path.join(PASTA_INST, f"{nome}.txt"))
            print(f"{nome}: rodadas do protocolo", flush=True)
            sols, b = rodar_protocolo(inst, nome, a.seeds, a.escala)
            ini = min(sols, key=lambda s: s["custo"])
            t0 = time.time()
            best, n = path_relinking(inst, sols, inst.J * a.escala)
            t = time.time() - t0
            c0, c1 = ini["custo"], best["custo"]
            r = dict(inst=nome, bini=b, best_protocolo=c0, origem_best=ini["origem"], best_pr=c1,
                     melhoria_pct=round(100 * (c0 - c1) / c0, 3), gap_protocolo=round(100 * (b - c0) / c0, 2),
                     gap_pr=round(100 * (b - c1) / c1, 2), n_caminhos=n, tempo=round(t, 1),
                     viavel=viavel(inst, best["y"], best["x"]))
            w.writerow(r); f.flush()
            print(f"{nome}: melhor das rodadas {c0} ({ini['origem']}) -> com path relinking {c1} "
                  f"(melhoria de {r['melhoria_pct']:.3f}%) | {n} caminhos em {t:.1f} s | viável: {r['viavel']}\n", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
