# 01 — Mapeamento do jogo (PokeIdle) para o bot

Fontes: Wiki do jogo (arquivo enviado, números de 02/12/2026), cliente público do jogo (`/app.js` v1.503.6) e catálogos públicos (`/assets/*.json`). Tudo que está marcado com **(verificar)** ainda precisa ser confirmado com tráfego real de uma conta logada.

---

## 1. Regras que o bot nunca pode quebrar

| Regra | Valor | Impacto no bot |
| --- | --- | --- |
| Automação é permitida pelos Termos | jogo e Mercado, inclusive extensões | ok, mas sem explorar bug |
| Uma sessão por conta | abrir em outro lugar **pausa** a sessão antiga ("Jogar aqui"); o servidor fecha o WebSocket com código **4001** | cada conta roda em **um** perfil só; nunca abrir a mesma conta no Chrome pessoal e no bot ao mesmo tempo |
| Limite de contas online por rede | erro `login.limiteOnlineIp` | o número exato não está na wiki; o bot mostra o erro no cartão — confirmar na fase 6 com 4 contas |
| Rajada de mensagens por conta | servidor segura e responde "Devagar aí — muitas mensagens" | fila de ações com limite (~1 ação/s, rajada 3) |
| Login com Cloudflare Turnstile | captcha no login | login **manual**, uma vez por perfil; o bot reaproveita a sessão salva |
| Verificação em 2 etapas por ação | `compra`, `descarte`, `anuncio` podem pedir código | se ligada, o bot **pausa** essas ações e avisa (não digita código) |
| Contas na mesma rede | PvP vale 0 PR; saque de Gemas exige "grupo de vínculo" (até **4 contas**) | 4 instâncias é compatível; vincular as contas é passo manual do jogador |
| O jogo só caça com a aba aberta | sem modo offline; queda até 90 s não perde nada | o navegador da instância não pode congelar a aba em 2º plano |

## 2. Progressão

- **Dois níveis**: treinador (destrava áreas) e pokemon ativo (stats). Cada abate dá o mesmo XP aos dois.
- **Pokemon entra em campo se ≤ nível do treinador + 5** (o inicial é exceção).
- Curva cúbica sem teto: `xpTotal(L) = round(50/3 × (L³ − 6L² + 17L − 12))`.
- **Desmaiar** (time inteiro) custa 10% do XP do nível atual do treinador (zero com Boost dos Atrasados).
- **Trocar de área**: 10 s de espera após entrar; chegar até 10 s depois de trocar dano encontra a área vazia. A volta automática pós-nocaute não paga a espera.
- **Trocar de pokemon ativo**: 3 s entre trocas; a recarga dos golpes é **do pokemon** (pausa no banco, continua ao voltar).

### Regiões (nível mínimo do treinador)

| Região | Nv | Região | Nv |
| --- | --- | --- | --- |
| Kanto | 1 | Unova | 5.000 |
| Outland | 150 | Kalos | 10.000 |
| Johto | 200 | Alola | 25.000 |
| Hoenn | 500 | Galar | 40.000 |
| Sinnoh | 1.000 | Paldea | 75.000 |

- 347 hunts no mapa público (`/assets/world/map-markers.json`: `slug`, `name`, `level`, `area`).
- **Outland**: 40 tiers (Outland 1 no Nv 150 … Outland 40 no Nv 65.000), mesmo mapa e nível 150; o tier só multiplica os 5 drops raros (×1 a ×20). Shiny **não** rola na Outland.
- **Hunt Analyser** (no Mapa): o próprio jogo estima XP treinador/h, XP pokemon/h, ouro/h, forte/fraco contra.

## 3. Combate (o que o bot precisa simular)

```
dano = (((2×nível/5 + 2) × power × atk/def) / 50 + 2) × STAB(1,5) × efetividade × aleatório(0,85–1,00)
```

| Regra da hunt | Valor |
| --- | --- |
| HP do selvagem | ×5 (HP de combate = máx(24, round(hp×12)) × 5) |
| Dano do selvagem | ×1,8 |
| Intervalo mínimo entre golpes (seu / dele) | 0,9 s / 1,4 s |
| Investida (golpe básico) | power 30, a cada 2 s, física, sempre com STAB |
| Recarga dos golpes | sai do power: 15→10 s, 60→20,6 s, 100→30 s, 600→60 s |
| Speed | Speed base + IV de SPD reduzem a recarga em até 7%; IV reduz a Investida até 1,68 s |
| Corpo no chão | 30 s (janela para a bola) |
| Ondas | nova onda em < 3 s quando o campo esvazia |

O pokemon escolhe sozinho o golpe de **maior dano esperado** entre os prontos. O bot não escolhe golpe; escolhe **hunt** e **pokemon ativo**.

### Tipos — vantagem amplificada na hunt (1,5× mais forte)

| Tabela normal | Na hunt |
| --- | --- |
| ×0 | ×0 |
| ×0,25 | ×0,167 |
| ×0,5 | ×0,333 |
| ×1 | ×1 |
| ×2 | ×2,5 |
| ×4 | ×5,5 |

A tabela completa de tipos vem no `welcome` do servidor (`m.tabelaTipos`) — o bot usa a do servidor, não uma cópia fixa.

### Modificadores de dano que mudam a melhor hunt

- **Dia Sazonal** (vira às 18:00 BRT): a tipagem do dia fica 2× mais forte (ataque, defesa, vida) **para os dois lados**. Efeito por golpe: do dia → outro ×2; outro → do dia ×¼; do dia → do dia ×½. **Shield do Novato** (abaixo da mediana do servidor, hoje Nv 1.351): os selvagens do dia não ficam mais fortes contra você.
- **Prey** (cartela diária): +10% a +50% de dano, −10% a −50% de dano recebido, +2% a +10% de captura ou +1 a +5 de spawn, numa espécie.
- **Bestiário**: +0,05% / +0,15% / +0,50% contra a tipagem por 25k / 50k / 100k abates da espécie.
- **Pódio de ginásio**: +25% / +10% / +5% para pokemon daquele tipo (hunt e boss).
- **Z-Move** (power 2800, 3×3 no alvo) e **TM AoE** (golpes em área 11×11) — mudam muito o abates/hora.

## 4. Captura

| Bola | Efic. | 1º de três | Meio / 1º de dois | Última / não evolui | Preço |
| --- | --- | --- | --- | --- | --- |
| Poke Ball | ×1 | 0,37% | 0,30% | 0,30% | 5 ouro |
| Great Ball | ×2 | 0,73% | 0,59% | 0,47% | 20 ouro |
| Super Ball | ×3 | 1,10% | 0,88% | 0,70% | 50 ouro |
| Ultra Ball | ×4 | 1,46% | 1,17% | 0,94% | 130 ouro |
| Beast Ball | ×8 | 2,93% | 2,35% | 1,88% | só diamante |

- `chance = 0,0075 × (eficiência / fator) × (1,4 − hp/hpMáx)`, entre 0,30% e 10%. Fator: 2,87 · 3,57 · 4,47 pelo estágio.
- **Uma tentativa por corpo**: errou no corpo, ele some. Bola em selvagem vivo que falha não some.
- **Nível ao capturar** = teto da espécie (cadeia de 3: 20·40·100; cadeia de 2: 40·100; não evolui: 100). Até Nv 100 nada muda.
- Multiplicadores: Capture Boost (×2, Loja), live (+15%), Prey (+2% a +10%), Safari (+15%). Teto 10%.
- **Lançar até Capturar / Lançar sem Parar** são automações **VIP** do servidor (1,2 s entre arremessos). Sem VIP, o bot arremessa com a mesma mensagem do botão manual (`ball.throw`).

## 5. Shiny

- **1 em 24.000 por arremesso**, igual para toda espécie; sorteado **no arremesso**, antes de saber se a bola fecha. Escapou, foi embora.
- Secret Lure (Loja) dobra: 1/12.000. Twitch/Kick +15% cada. Safari +15%.
- Ou seja: **farmar shiny = arremessar em todo corpo da espécie-alvo**. Mais corpos/hora da espécie = mais shiny/hora → Prey com bônus **Spawn** na espécie-alvo é a melhor alavanca grátis.
- Outras fontes: Mystery Egg (chance normal), **Ovo Shiny** (10 fragmentos que caem em hunts Nv 5.000+; nasce shiny com certeza), Arena Mística.
- Shiny: ×3 nos stats, IV somado > 110, vale 10× no NPC, só se vende por **Gemas** no Mercado.

## 6. Stats do pokemon (o que o modo "stats" filtra)

| Eixo | Faixa | Observação |
| --- | --- | --- |
| IV | 1–32 por stat (6 stats, máx 192) | sorteio independente por stat |
| Qualidade | 0,8–1,8 (buraco em 1,6–1,7) | expoente em cada stat (0,95 HP/Speed, 0,8 o resto) |
| Potência | P1 74,5% · P2 20% · P3 5% · P4 0,5% · P5 0,005% | +0% / +5% / +10% / +25% / +100% nos stats |
| Shiny | 1/24.000 | ×3 |
| Lendário/Mítico | só Arena Mística | ×4, sem nota (GLITCH) |
| Nota N= | 0–10 dentro da espécie | Mercado exige 3,5+ e Nv 50+ (shiny, P5 e lendário passam) |

Faixas de qualidade: 0,8–1 Fraca (10%) · 1–1,1 Comum (34%) · 1,1–1,3 Incomum (30%) · 1,3–1,5 Rara (20%) · 1,5–1,6 Épica (5%) · 1,7–1,8 Lendária (0,96%).

## 7. Economia

### Ouro por abate (pelo nível do selvagem)

| Nível | Total | Com Loot Boost |
| --- | --- | --- |
| 1 | 41 | 43 |
| 100 | 658 | 692 |
| 1.000 | 2.624 | 2.761 |
| 5.000 | 6.900 | 7.260 |
| 25.000 | 18.142 | 19.088 |
| 160.300 | 31.681 | 38.043 |

Drops comuns: só **pedras de evolução** dos tipos do selvagem (0,2% / 0,35% / 0,5% pelo estágio).

### Market (NPC) — compra ilimitada, sem taxa, até 9.999 por compra

| Item | Preço | Item | Preço |
| --- | --- | --- | --- |
| Small Potion (+60) | 50 | Golden Potion (50% HP) | 2.500 |
| Great Potion (+150) | 150 | Revive (10% HP) | 600 |
| Ultra Potion (+400) | 400 | Max Revive (100% HP) | 5.000 |
| Hyper Potion (+1.000) | 800 | Mystery Egg P2 / P3 / P4 | 20M / 120M / 250M |
| Ultimate Potion (+3.000) | 1.500 | | |

Venda ao NPC (só pokemon): `valorBase × (1 + mín(nível,100)/50) × qualidade × (shiny ? 10 : 1)`. Potência não conta.

### Mercado da Comunidade (o que o sniper precisa saber)

- Anúncio fica **retido 2 min** (visível, sem compra). Na liberação, todo pedido dos **primeiros 3 s** entra num **sorteio igual** — ser mais rápido não ganha.
- **Um pedido por jogador por anúncio**; sem saldo, o pedido é recusado.
- **Trava de preço**: a compra leva o preço visto; se subiu, recusa; se caiu, paga o menor.
- Preço de um anúncio muda no máximo a cada 30 min. Refresh da vitrine: 5 s.
- Filtros de pokemon: espécie, tipo, shiny, P5, lendário, sem Outland, faixas (nível, potência, qualidade, nota, preço), IV mín/máx de cada stat, moeda.
- **Shiny só se vende em Gemas.** Gemas = **USDT de verdade** (1 Gema = US$ 0,01).
- Comissão (paga pelo vendedor): 15% em ouro; pokemon em Gema 13% / 10% / 7,5% por faixa.
- "Comprar em quantidade" junta os anúncios mais baratos de um item (até 500 anúncios).

## 8. Calendário (o bot agenda tarefas por esses relógios — horário de Brasília)

| Quando | O que vira |
| --- | --- |
| 00:00 diário | Passe de Batalha (1 resgate/dia; faltou um dia, volta ao Dia 1) · Mini Games |
| 18:00 diário | Dia Sazonal · Prey (cartelas voltam a "?", roletada grátis volta) · rotação dos prêmios dos bosses |
| 19:00 diário | Guerra de Guilds (automática, servidor) |
| Segunda 20:00 | Raid Gigantamax (inscrição terça 12:00 → segunda 16:00, custa 1 Boss Token) |
| Sábado 23:59 | Top Catch e PvP Ranqueado zeram (prêmios por posição) |
| Dia 1º 00:00 | prêmios mensais (Top Treinadores, Coins, Bosses, Gemas, Guild Global) |

## 9. Bônus e ganhos ativáveis (classificação para o item 4)

| Bônus | Custo | Bot pode ativar? |
| --- | --- | --- |
| Passe de Batalha — resgate diário grátis | grátis | **sim** (`passe.resgatar`) |
| Prey — roletada grátis do dia + escolher espécie | grátis | **sim** (`prey.roletar`, `prey.escolher`) |
| Prey — roletadas pagas | 1M Coins, dobra a cada vez | opcional, com teto |
| Top Catch — marcos da semana | automático ao capturar espécies | **sim** (efeito do modo Pokedex) |
| Sacrifício (+20% XP) — resgatar | pokemon nota 3,5+ | **sim** (resgate só no nível configurado; Nível 5 rende mais) |
| Sacrifício Shiny (+20% XP, +10% farm) | shinys | opcional (desligado por padrão: consome shiny) |
| Oferenda (pedras) | pokemon do Depot | opcional (`oferenda.tudo` usa a peneira do jogo) |
| Chocadeira — colocar ovo | ovos na mochila | **sim** (`chocadeira.colocar`) |
| Raid Gigantamax — inscrição | 1 Boss Token | opcional |
| Boss — repetir automático | 1 Boss Token por luta | opcional |
| Safari | Safari Ticket | opcional |
| VIP, boosts da Loja, Beast Ball, Escape Rope, chocadeira extra, Absorb Bulb, Prey 2ª cartela, banco da guild | **diamante (dinheiro real)** | **não** (fora do escopo, como pedido) |
| Twitch / Kick | pontos de live | **não** (externo, como pedido) |
| Vote & Ganhe (IdleHub), Discord (convites, TAG, /resgatar) | site externo / Discord | **não** (externo, como pedido) |
| Gemas (depósito/saque) | **dinheiro real** | **não** |

## 10. Automações nativas do jogo que o bot reaproveita

O servidor já tem automações; o bot só liga/desliga e configura:

- `auto.set`: `autoBallAteCapturar`, `autoBallSemParar` (VIP), `ballIds`, `autoRevive`, `reviveIds`, `autoPotion`, `potionIds`, `hpLimiar` (10–100%), `autoVoltarHunt`, `pvpAutoFila` (VIP).
- **Voltar à hunt** só dispara com poção/revive na mochila (evita laço de mortes).
- **Auto Coleção** (`shop.autoColecao`): Lendário/Mítico, Shiny, Potência mín., Qualidade mín., IV mín., Nota mín., Potencial de Nota — quem passar vai para a Coleção (protegido de venda).
- **Auto Venda DEPOT** (`shop.autoVendaDepot`): vende ao NPC na captura tudo que não foi para a Coleção (nunca vende especiais).
- **Modo ULTRA Economia**: só uma caixa de texto; a caça continua. Ideal para 4 instâncias com pouca RAM.

## 11. Dicas e melhores práticas (consolidadas da wiki)

1. **Tipo é a mecânica nº 1**: ×2,5 a favor contra ×0,333 contra. Hunt do seu nível com tipo errado rende menos que hunt abaixo com tipo certo.
2. **Selvagem tem HP ×5 e bate ×1,8**: não caçar acima do nível sem vantagem de tipo; limiar de poção mais alto (50%+) em hunt puxada.
3. **Evitar a hunt da tipagem do dia** (sem Shield) — o ícone pisca vermelho; ou usar pokemon **da** tipagem do dia, que bate ×2.
4. **Bola boa em todo corpo** quando o alvo é shiny/espécie nova: o corpo some no primeiro erro.
5. **Prey Spawn na espécie-alvo** = mais corpos/hora = mais shiny/captura por hora.
6. **XP Share (Casa)** e **Exp. Share** dão XP **extra** a outros pokemon sem tirar do ativo.
7. **Sacrifício: espere o Nível 5** (14 dias com 1.000 pontos) — 20 resgates do Nível 1 dão só 6d16h.
8. **Outland tier mais alto** só melhora drops raros; XP/ouro iguais. Para Boss Token, use o maior tier liberado.
9. **Boss**: leve **5 pokemon no nível do boss** — cada um a menos multiplica por 3 o dano recebido (até ×243).
10. **Top Catch**: recapturar espécies já conhecidas conta de novo toda semana; marco de 600 espécies = 1.000 Beast Balls + 24 h de Secret Lure.
11. **Venda ao NPC paga nível até 100** e não paga potência: P3+ e nota alta valem mais no Mercado.
12. **Bicicleta** só encurta caminhada; rende mais para quem tem AoE.
