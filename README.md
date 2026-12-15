# CFLP com conflitos — Busca Tabu (BT, BT-VNS) e Algoritmo Genético

Trabalho final de Metaheurísticas em Otimização Combinatória (CPS783, 2026/3) — Felipe e Vanius.

Problema de Localização de Facilidades Capacitadas, multi-fonte, com pares de clientes conflitantes.
Este repositório tem **o código que gera os resultados do trabalho (protocolo 1)** e o do path relinking, aplicado depois dele:

- **BT**: Busca Tabu sobre (y, x), com diversificação por frequência;
- **BT-VNS**: a mesma Busca Tabu, com diversificação pela agitação do VNS;
- **AG**: Algoritmo Genético sobre y (x montado por um decodificador);
- **Path relinking**: pós-otimização que combina as soluções finais das três MHs.

Fluxo de cada rodada: **guloso da professora → MH (90% do tempo) → ILS em x (10% do tempo)**.
Parada: *#facilidades* segundos por rodada; 10 rodadas (sementes 0 a 9) por instância e por MH.

## Rodar no Google Colab (sem instalar nada)

[![Abrir no Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/feliperelvas/felipe_vanius_mh_bt_ga/blob/main/cflp_colab.ipynb)

1. Clique no botão acima (ou abra <https://colab.research.google.com>, menu *Arquivo → Abrir notebook → GitHub*,
   cole `feliperelvas/felipe_vanius_mh_bt_ga` e escolha `cflp_colab.ipynb`).
2. Rode a célula **1** (baixa o código e as instâncias).
3. Rode a célula **2** (teste rápido, ~30 s) para conferir que funciona.
4. A célula **3** mostra a tabela do trabalho; a **4** roda o protocolo para uma instância;
   a **5** roda o protocolo completo salvando no Google Drive; a **6** roda o path relinking.

## Rodar no computador

Requer Python 3.8+ e `numpy`.

```
git clone https://github.com/feliperelvas/felipe_vanius_mh_bt_ga.git
cd felipe_vanius_mh_bt_ga
pip install -r requirements.txt
```

Depois:

```
# 1) Teste rápido: I_50, semente 0, 3 MHs, 10% do tempo (~30 s)
python experimentos.py --inst I_50 --seeds 0 --escala 0.1 --saida resultados/teste.csv

# 2) Tabela do trabalho (390 rodadas do protocolo 1, já executadas)
python experimentos.py --so-tabela --saida resultados/protocolo1.csv

# 3) Protocolo para uma instância (30 rodadas; I_50 = 25 min)
python experimentos.py --inst I_50

# 4) Protocolo completo (13 instâncias x 3 MHs x 10 sementes, ~50 h)
python experimentos.py
```

Os resultados vão para `resultados/resultados.csv` (1 linha por rodada) e, ao final, a tabela
(BIni, Best, Gap, Max, AvgV, StdV, AvgT) é impressa na tela. Se a execução for interrompida, rodar o mesmo
comando de novo **continua de onde parou** (rodadas já presentes no CSV são puladas).

Outras opções: `--mhs BT AG` (escolher MHs), `--seeds 0 1 2` (escolher sementes),
`--escala 0.5` (metade do tempo do protocolo), `--saida arquivo.csv`.

> Como a parada é por tempo, os valores obtidos variam com a velocidade da máquina
> (o protocolo 1 rodou num AMD Ryzen, Windows 11, Python 3.12). Por isso, rodar de novo dá números
> próximos, mas não idênticos, aos de `resultados/protocolo1.csv`.

## Path relinking

`path_relinking.py` faz, para cada instância, as 30 rodadas do protocolo (3 MHs × 10 sementes) e depois aplica o path
relinking sobre as 30 soluções finais, fora do limite de tempo das rodadas. As rodadas são refeitas porque
`resultados/protocolo1.csv` guarda só os custos, e o path relinking precisa das soluções.

```
# Teste rápido: I_50 com 10% do tempo (~2,5 min)
python path_relinking.py --inst I_50 --escala 0.1

# Uma instância com o tempo do protocolo (I_50 = ~25 min)
python path_relinking.py --inst I_50

# As 13 instâncias, em sequência (~50 h)
python path_relinking.py
```

Como funciona:

1. **Conjunto elite:** até 10 soluções, da melhor para a pior, com diferença de pelo menos 2 facilidades entre si
   (aberta em uma e fechada na outra).
2. **Caminho (*backward relinking*):** para cada par, parte da melhor solução e caminha até a outra. A cada passo,
   testa abrir ou fechar cada facilidade ainda diferente e aplica o melhor movimento.
3. **Busca local em x** na melhor solução do caminho.
4. **Atualização do elite:** a nova solução pode substituir a pior, e os pares novos entram na fila.

Para quando não há mais pares ou após *#facilidades* segundos. O resultado aparece na tela e é gravado em
`resultados/path_relinking.csv`. Como as rodadas param por tempo, os valores variam de uma máquina para outra.

## Arquivos

| Arquivo | Conteúdo |
|---|---|
| `cflp_mh.py` | Algoritmos: guloso, busca local e ILS em x, BT / BT-VNS, AG + decodificador, `rodar_mh` (uma rodada) |
| `experimentos.py` | Protocolo (instâncias × MHs × sementes) e tabela de resultados |
| `path_relinking.py` | Path relinking (pós-otimização) sobre as soluções finais das rodadas |
| `leitura_instancia.py` | Leitura das instâncias (código da professora, sem alterações) |
| `instancias/` | As 13 instâncias (I_50 … I_1000) |
| `resultados/protocolo1.csv` | Resultados das 390 rodadas do protocolo 1 (os do trabalho) |
| `cflp_colab.ipynb` | Notebook para o Google Colab |

## Parâmetros usados

| | |
|---|---|
| Tempo | *#facilidades* s por rodada: 90% MH, 10% ILS em x (perturbação = 2 movimentos aleatórios) |
| BT / BT-VNS | \|T\| sorteado em [5, 10]; 30 clientes sorteados × 5 facilidades candidatas por iteração; 10 FECHA, 10 ABRE, 5 TROCA_FAC sorteados; diversificação após 50 iterações sem melhora (BT: 10 iterações penalizando a frequência, β = 0,01; BT-VNS: agitação em N1, N2, N3) |
| AG | população 20, elite 2, torneio q = 2, cruzamento uniforme (90%), mutação 5% (bit-flip 1/J por gene); aptidão = custo do decodificador + penalidade por demanda não atendida |
| Path relinking | elite de até 10 soluções; diferença mínima de 2 facilidades; limite de *#facilidades* s por instância |
