"""
cflp_mh.py — CFLP multi-fonte com conflitos: algoritmos usados no protocolo 1
=============================================================================

Fluxo de cada rodada (rodar_mh), dentro de #facilidades segundos:
    guloso da professora (solução inicial)
    -> MH por 90% do tempo: BT, BT-VNS (sobre (y, x)) ou AG (sobre y; x pelo decodificador)
    -> ILS em x (y fixo) por 10% do tempo

Conteúdo:
  1. Instancia            — leitura padronizada (load_instance_from_txt da professora)
  2. guloso               — heurística construtiva da professora (solução inicial / BIni)
  3. busca_local_x        — melhoria iterativa em x (deslocamento + troca-2)
  4. ils_x                — ILS em x (Tema 5), pós-otimização
  5. busca_tabu           — BT sobre (y, x): padrão (frequência) e variante BT-VNS (Tema 8 / Tema 6)
  6. algoritmo_genetico   — AG sobre y (Tema 11); x montado por decodificar
  7. rodar_mh             — fluxo completo de uma rodada
"""

import random
import time

from leitura_instancia import load_instance_from_txt

FRAC_ILS = 0.1      # fração do tempo total reservada ao ILS em x (a MH usa o resto)
FORCA_ILS = 2       # nº de movimentos aleatórios da perturbação do ILS


# ---------------------------------------------------------------------------
# 1. LEITURA — usa a classe `Instance` / `load_instance_from_txt` da professora
#    (leitura_instancia.py). `Instancia` só adiciona atalhos para os algoritmos.
# ---------------------------------------------------------------------------
class Instancia:
    def __init__(self, caminho):
        self.base = load_instance_from_txt(caminho)   # objeto Instance original da professora
        b = self.base
        self.J = b.J
        self.I = b.I
        # listas Python (acesso elemento a elemento mais rápido que numpy em laços puros)
        self.cap = b.capacidades.tolist()
        self.cf = b.custos_fixos.tolist()
        self.dem = b.demandas.tolist()
        self.c = b.custos_transporte.tolist()         # c[i][j]: cliente i, facilidade j
        self.conf = [b.conflitos[i] for i in range(self.I)]   # 0-based, já montado pela classe
        self.dem_total = sum(self.dem)
        # Ordem gulosa das facilidades: melhor relação CustoFixo/Capacidade primeiro
        self.ordem_fac = sorted(range(self.J), key=lambda j: self.cf[j] / self.cap[j])
        # Penalidade por unidade não atendida (AG): maior que qualquer "economia" possível
        self.M = max(self.cf) + max(max(l) for l in self.c)


# ---------------------------------------------------------------------------
# 2. HEURÍSTICA CONSTRUTIVA GULOSA DA PROFESSORA
# ---------------------------------------------------------------------------
def alocar_guloso(inst, fac_em_ordem, ordem_cli):
    """Para cada facilidade (na ordem dada) e cada cliente (na ordem dada):
      - o cliente ainda tem demanda não atendida?
      - a facilidade ainda tem capacidade sobrando?
      - o cliente não conflita com ninguém já atendido pela facilidade?
    Se sim, envia min{demanda não atendida, capacidade residual}.
    Retorna (x, demanda restante por cliente)."""
    x = [[0] * inst.J for _ in range(inst.I)]
    resto = inst.dem[:]
    resid = inst.cap[:]
    atendidos = [set() for _ in range(inst.J)]
    for j in fac_em_ordem:
        for i in ordem_cli:
            if resto[i] > 0 and resid[j] > 0 and not (inst.conf[i] & atendidos[j]):
                q = min(resto[i], resid[j])
                x[i][j] += q; resto[i] -= q; resid[j] -= q; atendidos[j].add(i)
    return x, resto


def guloso(inst, rng=None):
    """Abre facilidades pela razão CF/Cap até capacidade >= demanda e aloca com alocar_guloso.
    A semente entra apenas na ORDEM DOS CLIENTES, para que as 10 rodadas gerem soluções
    iniciais distintas (BIni = melhor delas).
    Conserto: se os conflitos deixarem demanda sem atender, abre a próxima facilidade da
    ordem CF/Cap e refaz a alocação."""
    ordem_cli = list(range(inst.I))
    if rng is not None:
        rng.shuffle(ordem_cli)

    abertas, cap_tot, k = [], 0, 0
    while cap_tot < inst.dem_total:
        abertas.append(inst.ordem_fac[k]); cap_tot += inst.cap[inst.ordem_fac[k]]; k += 1
    x, resto = alocar_guloso(inst, abertas, ordem_cli)
    while sum(resto) > 0 and k < inst.J:          # conserto: conflitos impediram atender tudo
        abertas.append(inst.ordem_fac[k]); k += 1
        x, resto = alocar_guloso(inst, abertas, ordem_cli)

    y = [0] * inst.J
    for j in abertas:
        y[j] = 1
    return y, x, custo_x(inst, y, x)


def custo_x(inst, y, x):
    return sum(inst.cf[j] for j in range(inst.J) if y[j]) + sum(
        inst.c[i][j] * x[i][j] for i in range(inst.I) for j in range(inst.J))


def viavel(inst, y, x):
    """Confere todas as restrições do modelo (demanda, capacidade, conflitos, x >= 0)."""
    uso = [0] * inst.J
    clientes_em = [set() for _ in range(inst.J)]
    for i in range(inst.I):
        if sum(x[i]) != inst.dem[i]:
            return False
        for j, q in enumerate(x[i]):
            if q < 0:
                return False
            if q:
                uso[j] += q; clientes_em[j].add(i)
    for j in range(inst.J):
        if uso[j] > inst.cap[j] * y[j]:
            return False
        for i in clientes_em[j]:
            if inst.conf[i] & clientes_em[j]:
                return False
    return True


# ---------------------------------------------------------------------------
# 3. BUSCA LOCAL EM x (y fixo) — usada pelo ILS
# ---------------------------------------------------------------------------
def busca_local_x(inst, y, x):
    """Melhoria iterativa da alocação x (y fixo), primeira melhoria, até o ótimo local.
    Movimentos:
      (i)  DESLOCAMENTO: cliente a passa unidades de j para k (k com folga,
           mais barata para a, sem conflito).
      (ii) TROCA-2: cliente a passa q unidades de j para k e cliente b passa q
           unidades de k para j (capacidades não mudam).
           delta = c[a][k] + c[b][j] - c[a][j] - c[b][k]; aceita se < 0 e sem conflito."""
    x = [l[:] for l in x]
    abertas = [j for j in range(inst.J) if y[j]]
    c, cap, conf = inst.c, inst.cap, inst.conf
    uso = [0] * inst.J
    clientes_em = [set() for _ in range(inst.J)]      # clientes com x[i][j] > 0
    for i in range(inst.I):
        for j in abertas:
            if x[i][j] > 0:
                uso[j] += x[i][j]; clientes_em[j].add(i)

    def sem_conflito(i, j):                 # i pode receber de j?
        return not (conf[i] & clientes_em[j])

    def mover(i, de, para, q):              # i passa q unidades de `de` para `para`
        x[i][de] -= q; x[i][para] += q
        uso[de] -= q; uso[para] += q
        if x[i][de] == 0:
            clientes_em[de].discard(i)
        clientes_em[para].add(i)

    melhorou = True
    while melhorou:
        melhorou = False
        for a in range(inst.I):
            xa, ca = x[a], c[a]
            for j in abertas:
                if xa[j] == 0:
                    continue
                for k in abertas:
                    if xa[j] == 0:
                        break
                    if k == j:
                        continue
                    # (i) deslocamento simples: há folga em k
                    folga = cap[k] - uso[k]
                    if folga > 0 and ca[k] < ca[j] and sem_conflito(a, k):
                        mover(a, j, k, min(folga, xa[j])); melhorou = True; continue
                    # (ii) troca-2 com outro cliente b que está em k
                    for b in sorted(clientes_em[k]):
                        if b == a or x[b][k] == 0 or xa[j] == 0:
                            continue
                        delta = ca[k] - ca[j] + c[b][j] - c[b][k]
                        if delta >= 0:
                            continue
                        q = min(xa[j], x[b][k])
                        # testa conflitos como se o movimento já tivesse sido feito
                        sai_a_j = (xa[j] == q); sai_b_k = (x[b][k] == q)
                        ok_a = not any(t in clientes_em[k] and not (t == b and sai_b_k) for t in conf[a])
                        ok_b = not any(t in clientes_em[j] and not (t == a and sai_a_j) for t in conf[b])
                        if ok_a and ok_b:
                            mover(a, j, k, q); mover(b, k, j, q); melhorou = True
    return x


# ---------------------------------------------------------------------------
# 4. ILS EM x (Tema 5): perturbação em x + busca local + aceitação
# ---------------------------------------------------------------------------
def perturbacao_x(inst, y, x, rng, forca):
    """Aplica `forca` movimentos ALEATÓRIOS viáveis em x, sem olhar o custo (podem piorar):
      - deslocamento: cliente a passa q unidades (q sorteado) de j para k, se k tem folga;
      - troca-2: a passa q de j para k e b passa q de k para j.
    Só verifica capacidade e conflitos (a solução continua viável)."""
    x = [l[:] for l in x]
    abertas = [j for j in range(inst.J) if y[j]]
    if len(abertas) < 2:
        return x

    def sem_conflito(i, j):
        return all(x[t][j] == 0 for t in inst.conf[i])

    feitos, tentativas = 0, 0
    while feitos < forca and tentativas < 20 * forca:
        tentativas += 1
        a = rng.randrange(inst.I)
        j = rng.choice([t for t in abertas if x[a][t] > 0])
        k = rng.choice([t for t in abertas if t != j])
        folga = inst.cap[k] - sum(x[i][k] for i in range(inst.I))
        if folga > 0 and sem_conflito(a, k):                       # deslocamento aleatório
            q = rng.randint(1, min(folga, x[a][j]))
            x[a][j] -= q; x[a][k] += q; feitos += 1
            continue
        bs = [b for b in range(inst.I) if b != a and x[b][k] > 0]  # troca-2 aleatória
        if not bs:
            continue
        b = rng.choice(bs); q = rng.randint(1, min(x[a][j], x[b][k]))
        x[a][j] -= q; x[a][k] += q; x[b][k] -= q; x[b][j] += q
        if sem_conflito(a, k) and sem_conflito(b, j):
            feitos += 1
        else:                                                       # desfaz
            x[a][j] += q; x[a][k] -= q; x[b][k] += q; x[b][j] -= q
    return x


def ils_x(inst, y, x0, rng, tempo_max, forca=2):
    """ILS sobre x, com y fixo:
        s* <- BuscaLocal(s0)
        repita até o tempo acabar:
            s'  <- Perturbação(s*)       (`forca` movimentos aleatórios)
            s'' <- BuscaLocal(s')
            se custo(s'') < custo(s*): s* <- s''     (aceita só se melhorar)
    Retorna (x*, custo após a 1ª busca local, t_best)."""
    t0 = time.time()
    x_best = busca_local_x(inst, y, x0); c_best = custo_x(inst, y, x_best)
    c_bl = c_best; t_best = time.time() - t0
    while time.time() - t0 < tempo_max:
        xp = perturbacao_x(inst, y, x_best, rng, forca)
        x2 = busca_local_x(inst, y, xp); c2 = custo_x(inst, y, x2)
        if c2 < c_best:
            x_best, c_best, t_best = x2, c2, time.time() - t0
    return x_best, c_bl, t_best


# ---------------------------------------------------------------------------
# 5. BUSCA TABU sobre a solução (y, x)
#    padrão: diversificação por frequência  |  variante BT-VNS: agitação do VNS
# ---------------------------------------------------------------------------
def _ordens(inst):
    """Listas de candidatos (calculadas uma vez por instância):
    fac_ord[i] = facilidades em ordem crescente de custo para o cliente i;
    cli_ord[j] = clientes em ordem crescente de custo para a facilidade j."""
    if not hasattr(inst, "fac_ord"):
        inst.fac_ord = [sorted(range(inst.J), key=inst.c[i].__getitem__) for i in range(inst.I)]
        inst.cli_ord = [sorted(range(inst.I), key=lambda i, j=j: inst.c[i][j]) for j in range(inst.J)]
    return inst.fac_ord, inst.cli_ord


class EstadoX:
    """Solução (y, x) com estruturas para calcular custos incrementalmente:
    alloc[i] = {j: x_ij > 0}, uso[j], em[j] = clientes atendidos por j, custo total.
    Todo movimento passa por _mv / set_y e fica num registro (log), para poder ser
    desfeito: avaliar um vizinho = aplicar, ler o custo, desfazer."""

    def __init__(self, inst, y, x):
        self.inst = inst
        self.y = y[:]
        self.alloc = [{j: q for j, q in enumerate(l) if q} for l in x]
        self.uso = [0] * inst.J
        self.em = [set() for _ in range(inst.J)]
        for i, d in enumerate(self.alloc):
            for j, q in d.items():
                self.uso[j] += q; self.em[j].add(i)
        self.custo = custo_x(inst, y, x)
        self.log = []

    def _mv(self, i, de, para, q):
        d, c = self.alloc[i], self.inst.c[i]
        d[de] -= q
        if d[de] == 0:
            del d[de]; self.em[de].discard(i)
        d[para] = d.get(para, 0) + q; self.em[para].add(i)
        self.uso[de] -= q; self.uso[para] += q
        self.custo += (c[para] - c[de]) * q

    def mover(self, i, de, para, q):
        self._mv(i, de, para, q); self.log.append((i, de, para, q))

    def set_y(self, j, v):
        self.y[j] = v; self.custo += self.inst.cf[j] if v else -self.inst.cf[j]
        self.log.append(("y", j, v))

    def desfazer(self, marca):
        while len(self.log) > marca:
            e = self.log.pop()
            if e[0] == "y":
                self.y[e[1]] = 1 - e[2]; self.custo += -self.inst.cf[e[1]] if e[2] else self.inst.cf[e[1]]
            else:
                self._mv(e[0], e[2], e[1], e[3])

    def fecha(self, j):
        """Fecha j e realoca cada cliente de j nas facilidades abertas mais baratas para ele
        (com folga e sem conflito). Devolve False se não couber (o chamador desfaz)."""
        inst = self.inst
        for i in sorted(self.em[j]):
            q = self.alloc[i][j]
            for k in inst.fac_ord[i]:
                if k == j or not self.y[k]:
                    continue
                f = inst.cap[k] - self.uso[k]
                if f > 0 and not (inst.conf[i] & self.em[k]):
                    t = q if q < f else f
                    self.mover(i, j, k, t); q -= t
                    if q == 0:
                        break
            if q > 0:
                return False
        self.set_y(j, 0)
        return True

    def abre(self, l, limite=200):
        """Abre l e traz para l a demanda que fica mais barata nela (clientes em ordem de custo
        para l; cada cliente larga primeiro a sua fonte mais cara), respeitando capacidade e conflitos."""
        inst = self.inst
        self.set_y(l, 1)
        for n, i in enumerate(inst.cli_ord[l]):
            if n >= limite or self.uso[l] >= inst.cap[l]:
                break
            if inst.conf[i] & self.em[l]:
                continue
            ci = inst.c[i]
            for s in sorted(self.alloc[i], key=ci.__getitem__, reverse=True):
                if ci[s] <= ci[l]:
                    break
                f = inst.cap[l] - self.uso[l]
                if f <= 0:
                    break
                q = self.alloc[i][s]
                self.mover(i, s, l, q if q < f else f)
        return True

    def matriz(self):
        x = [[0] * self.inst.J for _ in range(self.inst.I)]
        for i, d in enumerate(self.alloc):
            for j, q in d.items():
                x[i][j] = q
        return x

    def copia(self):
        return self.custo, self.y[:], [dict(d) for d in self.alloc]

    def restaura(self, snap):
        inst = self.inst
        self.custo, y, alloc = snap
        self.y = y[:]; self.alloc = [dict(d) for d in alloc]
        self.uso = [0] * inst.J; self.em = [set() for _ in range(inst.J)]
        for i, d in enumerate(self.alloc):
            for j, q in d.items():
                self.uso[j] += q; self.em[j].add(i)
        self.log = []


def _vizinhos_x(est, rng, n_cli, k_cand):
    """Movimentos em x para n_cli clientes sorteados; para cada um, uma fonte j sorteada e as
    k_cand facilidades abertas mais baratas para ele (lista de candidatos):
      DESLOC(a, j->k): a passa min(x_aj, folga_k) de j para k;
      TROCA2(a, j<->b, k): a passa q de j para k e b passa q de k para j (o melhor b de k).
    Devolve (delta, tipo, dados, atributos que tornam o movimento tabu)."""
    inst, alloc, em, uso, y = est.inst, est.alloc, est.em, est.uso, est.y
    c, cap, conf = inst.c, inst.cap, inst.conf
    cands = []
    for a in rng.sample(range(inst.I), min(n_cli, inst.I)):
        da = alloc[a]
        j = rng.choice(list(da))
        qa, ca = da[j], c[a]
        n = 0
        for k in inst.fac_ord[a]:
            if n >= k_cand:
                break
            if k == j or not y[k]:
                continue
            n += 1
            sem_conf_k = not (conf[a] & em[k])
            f = cap[k] - uso[k]
            if f > 0 and sem_conf_k:
                q = qa if qa < f else f
                cands.append(((ca[k] - ca[j]) * q, "D", (a, j, k, q), (("x", a, k),)))
            melhor = None
            for b in em[k]:
                if b == a:
                    continue
                cb = c[b]; qb = alloc[b][k]
                q = qa if qa < qb else qb
                d = (ca[k] - ca[j] + cb[j] - cb[k]) * q
                if melhor is not None and d >= melhor[0]:
                    continue
                sai_b = qb == q; sai_a = qa == q
                if any(t in conf[a] for t in em[k] if not (t == b and sai_b)):
                    continue
                if any(t in conf[b] for t in em[j] if not (t == a and sai_a)):
                    continue
                melhor = (d, b, q)
            if melhor is not None:
                d, b, q = melhor
                cands.append((d, "T", (a, j, b, k, q), (("x", a, k), ("x", b, j))))
    return cands


def _aplicar_x(est, tipo, dados):
    if tipo == "D":
        a, j, k, q = dados; est.mover(a, j, k, q)
    elif tipo == "T":
        a, j, b, k, q = dados; est.mover(a, j, k, q); est.mover(b, k, j, q)
    elif tipo == "F":
        return est.fecha(dados)
    elif tipo == "A":
        return est.abre(dados)
    else:                                  # "S": abre l e fecha j (troca de facilidade)
        j, l = dados
        est.abre(l)
        return est.fecha(j)
    return True


def _agitacao_x(est, rng, k):
    """Agitação do VNS (Tema 6) sobre (y, x), sem olhar o custo:
      N1: ~I/20 movimentos aleatórios em x (deslocamento/troca-2), como a perturbação do ILS;
      N2: abre ou fecha uma facilidade aleatória;   N3: fecha uma aberta e abre uma fechada."""
    inst = est.inst
    abertas = [j for j in range(inst.J) if est.y[j]]
    fechadas = [j for j in range(inst.J) if not est.y[j]]
    if k == 1:
        x = perturbacao_x(inst, est.y, est.matriz(), rng, max(2, inst.I // 20))
        est.restaura((custo_x(inst, est.y, x), est.y, [{j: q for j, q in enumerate(l) if q} for l in x]))
        return
    for _ in range(20):
        m = len(est.log)
        if k == 2:
            if fechadas and (rng.random() < 0.5 or len(abertas) < 2):
                l = rng.choice(fechadas); est.abre(l); est.log.clear(); return
            j = rng.choice(abertas)
            if est.fecha(j):
                est.log.clear(); return
        elif fechadas and len(abertas) > 1:
            j, l = rng.choice(abertas), rng.choice(fechadas)
            est.abre(l)
            if est.fecha(j):
                est.log.clear(); return
        est.desfazer(m)
    est.log.clear()


def busca_tabu(inst, y0, x0, rng, tempo_max, tmin=5, tmax=10, max_sem_melhora=50,
               diversificacao="frequencia", iters_div=10, beta_freq=0.01, kmax=3,
               n_cli=30, k_cand=5, n_fecha=10, n_abre=10, n_troca_fac=5):
    """Busca Tabu sobre a solução final (y, x) — Tema 8. Vizinhança:
      em x : DESLOC e TROCA2, para n_cli clientes sorteados e as k_cand facilidades abertas
             mais baratas de cada um;
      em y : FECHA(j) (realoca os clientes de j), ABRE(l) (traz para l quem fica mais barato),
             TROCA_FAC(j, l) (abre l e fecha j); n_fecha / n_abre / n_troca_fac sorteados.
    O vizinho é sempre viável; o custo é calculado de forma incremental.
    Atributos tabu: ("x", i, j) = cliente i voltar para j  |  ("y", j) = mexer de novo em j.
    |T| dinâmico em [tmin, tmax], aspiração por objetivo e por default.
    Diversificação após max_sem_melhora iterações sem melhora:
      "frequencia" (BT)    : por iters_div iterações, penaliza movimentos frequentes;
      "vns"        (BT-VNS): volta à melhor, agita em N_k, esvazia a lista tabu;
                             k <- 1 se melhorou desde a última agitação, senão k+1.
    Devolve ((custo, y, x), iterações, t_best)."""
    assert diversificacao in ("frequencia", "vns")
    _ordens(inst)
    est = EstadoX(inst, y0, x0)
    best = est.copia(); t_best = 0.0; atual_eh_best = True
    prazo, freq = {}, {}
    T = rng.randint(tmin, tmax); it_troca_T = tmax
    fase_div, k_vns, best_antes = 0, 1, None
    it, t0, sem_melhora = 0, time.time(), 0
    while time.time() - t0 < tempo_max:
        it += 1
        if it > it_troca_T:
            T = rng.randint(tmin, tmax); it_troca_T = it + tmax - 1
        if sem_melhora >= max_sem_melhora:
            sem_melhora = 0
            if diversificacao == "frequencia":
                fase_div = iters_div
            else:
                if best_antes is not None:
                    k_vns = 1 if best[0] < best_antes else (k_vns % kmax) + 1
                if atual_eh_best:
                    best = est.copia()
                else:
                    est.restaura(best)
                _agitacao_x(est, rng, k_vns)
                best_antes = best[0]; prazo.clear(); atual_eh_best = False

        cands = _vizinhos_x(est, rng, n_cli, k_cand)
        abertas = [j for j in range(inst.J) if est.y[j]]
        fechadas = [j for j in range(inst.J) if not est.y[j]]
        c0 = est.custo
        movs_y = [("F", j, (("y", j),)) for j in rng.sample(abertas, min(n_fecha, len(abertas)))
                  if len(abertas) > 1]
        movs_y += [("A", l, (("y", l),)) for l in rng.sample(fechadas, min(n_abre, len(fechadas)))]
        if fechadas and len(abertas) > 1:
            movs_y += [("S", (j, l), (("y", j), ("y", l)))
                       for j, l in ((rng.choice(abertas), rng.choice(fechadas)) for _ in range(n_troca_fac))]
        for tipo, dados, attrs in movs_y:
            m = len(est.log)
            if _aplicar_x(est, tipo, dados):
                cands.append((est.custo - c0, tipo, dados, attrs))
            est.desfazer(m)
        est.log.clear()
        if not cands:
            continue

        if fase_div > 0:                             # diversificação por frequência
            fase_div -= 1
            chave = lambda t: t[0] + beta_freq * c0 * freq.get(t[3][0], 0)
        else:
            chave = lambda t: t[0]
        cands.sort(key=chave)
        escolhido = None
        for cand in cands:
            if all(prazo.get(a, 0) < it for a in cand[3]):
                escolhido = cand; break              # melhor vizinho não-tabu
            if c0 + cand[0] < best[0]:
                escolhido = cand; break              # aspiração por objetivo
        if escolhido is None:                        # aspiração por default
            escolhido = min(cands, key=lambda t: max(prazo.get(a, 0) for a in t[3]))
        delta, tipo, dados, attrs = escolhido

        if atual_eh_best and c0 + delta >= best[0]:  # vai sair da melhor: guarda uma cópia antes
            best = est.copia()
        _aplicar_x(est, tipo, dados); est.log.clear()
        if tipo in ("D", "T"):                       # proíbe o cliente de voltar para a fonte
            a, j = dados[0], dados[1]
            prazo[("x", a, j)] = it + T
            if tipo == "T":
                prazo[("x", dados[2], dados[3])] = it + T
        for a in attrs if tipo not in ("D", "T") else ():
            prazo[a] = it + T
        freq[attrs[0]] = freq.get(attrs[0], 0) + 1

        if est.custo < best[0]:
            best = (est.custo, None, None); atual_eh_best = True
            t_best = time.time() - t0; sem_melhora = 0
        else:
            atual_eh_best = False; sem_melhora += 1
    if atual_eh_best:
        best = est.copia()
    custo, y, alloc = best
    x = [[0] * inst.J for _ in range(inst.I)]
    for i, d in enumerate(alloc):
        for j, q in d.items():
            x[i][j] = q
    return (custo, y, x), it, t_best


# ---------------------------------------------------------------------------
# 6. ALGORITMO GENÉTICO sobre y (cromossomo = vetor binário das facilidades abertas)
# ---------------------------------------------------------------------------
def alocar_barato(inst, y, ordem, devolver_x=False):
    """Decodificador do AG: monta x para um y dado. Cada cliente (na ordem dada) recebe das
    facilidades ABERTAS mais baratas para ele, respeitando capacidade e conflitos.
    Retorna (custo + M * falta, custo, falta[, x])."""
    fac_ord, c, cap, conf = inst.fac_ord, inst.c, inst.cap, inst.conf
    uso = [0] * inst.J
    em = [set() for _ in range(inst.J)]
    x = [[0] * inst.J for _ in range(inst.I)] if devolver_x else None
    custo = sum(inst.cf[j] for j in range(inst.J) if y[j])
    falta = 0
    for i in ordem:
        q = inst.dem[i]; ci = c[i]; cfi = conf[i]
        for k in fac_ord[i]:
            if not y[k]:
                continue
            f = cap[k] - uso[k]
            if f > 0 and not (cfi & em[k]):
                t = q if q < f else f
                uso[k] += t; em[k].add(i); custo += ci[k] * t; q -= t
                if devolver_x:
                    x[i][k] += t
                if q == 0:
                    break
        falta += q
    r = (custo + inst.M * falta, custo, falta)
    return r + (x,) if devolver_x else r


def decodificar(inst, y, ordem, devolver_x=False):
    """Decodificador do AG. Usa alocar_barato; se ele deixar demanda sem atender, tenta também
    a regra do guloso da professora (abertas em ordem CF/Cap, clientes na ordem natural) e fica
    com o melhor dos dois. Retorna como alocar_barato."""
    r = alocar_barato(inst, y, ordem, devolver_x)
    if r[2] == 0:
        return r
    x, resto = alocar_guloso(inst, [j for j in inst.ordem_fac if y[j]], range(inst.I))
    falta = sum(resto); custo = custo_x(inst, y, x)
    r2 = (custo + inst.M * falta, custo, falta) + ((x,) if devolver_x else ())
    return r2 if r2[0] < r[0] else r


def algoritmo_genetico(inst, y0, rng, tempo_max, tam_pop=20, n_elite=2, p_cruz=0.9, p_mut=0.05,
                       q_torneio=2):
    """AG (Tema 11) com cromossomo = vetor binário y.
    Aptidão = custo do x montado por decodificar (clientes em ordem decrescente de demanda)
    + M * demanda não atendida (penalização, sem reparo). Aptidões já calculadas ficam
    guardadas (cromossomos repetidos não são recalculados).
    População inicial: y do guloso + aleatórios. Seleção por torneio (q=2, com reposição);
    cruzamento uniforme; mutação bit-flip (com prob. p_mut o filho é mutado e cada gene vira
    com prob. 1/J); atualização: elitismo (n_elite melhores) + torneio sobre P U filhos.
    Devolve ((aptidão, y), gerações, t_best)."""
    _ordens(inst)
    ordem = sorted(range(inst.I), key=lambda i: -inst.dem[i])
    memo = {}

    def fitness(y):
        k = bytes(y)
        if k not in memo:
            memo[k] = decodificar(inst, y, ordem)[0]
        return memo[k]

    pop = [y0[:]]
    while len(pop) < tam_pop:
        pop.append([rng.randint(0, 1) for _ in range(inst.J)])
    fit = [fitness(y) for y in pop]
    bi = min(range(tam_pop), key=fit.__getitem__)
    best = (fit[bi], pop[bi][:]); t_best = 0.0

    def torneio(F):
        return min((rng.randrange(len(F)) for _ in range(q_torneio)), key=F.__getitem__)

    ger, t0 = 0, time.time()
    while time.time() - t0 < tempo_max:
        ger += 1
        filhos = []
        while len(filhos) < tam_pop:
            p1, p2 = pop[torneio(fit)], pop[torneio(fit)]
            if rng.random() < p_cruz:
                y = [p1[j] if rng.random() < 0.5 else p2[j] for j in range(inst.J)]
            else:
                y = p1[:]
            if rng.random() < p_mut:
                for j in range(inst.J):
                    if rng.random() < 1.0 / inst.J:
                        y[j] ^= 1
            filhos.append(y)
        fit_f = [fitness(y) for y in filhos]
        uniao, fit_u = pop + filhos, fit + fit_f
        nova = sorted(range(len(uniao)), key=fit_u.__getitem__)[:n_elite]
        while len(nova) < tam_pop:
            nova.append(torneio(fit_u))
        pop = [uniao[k][:] for k in nova]
        fit = [fit_u[k] for k in nova]
        k = min(range(tam_pop), key=fit.__getitem__)
        if fit[k] < best[0]:
            best = (fit[k], pop[k][:]); t_best = time.time() - t0
    return best, ger, t_best


# ---------------------------------------------------------------------------
# 7. FLUXO COMPLETO DE UMA RODADA
# ---------------------------------------------------------------------------
def rodar_mh(inst, mh, y0, x0, seed, tempo, frac_ils=FRAC_ILS, forca_ils=FORCA_ILS):
    """Executa uma rodada dentro de `tempo` segundos, a partir da solução inicial (y0, x0) do guloso:
        MH (BT, BT-VNS ou AG) por (1 - frac_ils)*tempo  ->  ILS em x por frac_ils*tempo.
      BT / BT-VNS: busca_tabu sobre (y, x) -> devolve (y, x).
      AG: algoritmo_genetico sobre y -> x montado por decodificar.
    Devolve (y, x_final, t_best), com t_best = instante (s) em que a melhor solução da rodada foi achada."""
    rng = random.Random(seed)
    t_mh = tempo * (1 - frac_ils)
    if mh in ("BT", "BT-VNS"):
        (_, yb, xb), _, t = busca_tabu(inst, y0, x0, rng, t_mh,
                                       diversificacao="vns" if mh == "BT-VNS" else "frequencia")
    elif mh == "AG":
        (_, yb), _, t = algoritmo_genetico(inst, y0, rng, t_mh)
        ordem = sorted(range(inst.I), key=lambda i: -inst.dem[i])
        _, _, falta, xb = decodificar(inst, yb, ordem, devolver_x=True)
        if falta:                                      # (só se nenhum y viável tiver sido achado)
            yb, xb = y0[:], [l[:] for l in x0]
    else:
        raise ValueError(mh)
    x_fin, c_bl, t_ils = ils_x(inst, yb, xb, random.Random(1000 + seed), tempo * frac_ils, forca_ils)
    t_best = t_mh + t_ils if custo_x(inst, yb, x_fin) < c_bl else t   # ILS melhorou: conta a fase da MH inteira
    return yb, x_fin, t_best
