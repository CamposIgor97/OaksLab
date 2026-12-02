# 04 — Protocolo do jogo (referência técnica)

Extraído do cliente público `https://pokeidle.io/app.js?v=1.503.6` (2,7 MB, não minificado). Os campos marcados **(verificar)** precisam ser confirmados com tráfego real.

## Conexão

- `new WebSocket(`${proto}//${location.host}`)` — o próprio host do jogo, mensagens **JSON em texto**; o tipo vai no campo `t`.
- Abertura: `{ t: 'hello', nick, token, delta: 1, dispositivo }` (token vem da sessão salva no navegador após o login).
- Envio passa por `enviar(obj)` → `ws.send(JSON.stringify(obj))`. Ações sensíveis passam por `enviarProtegido(acao, msg)` (`compra`, `descarte`, `anuncio`), que pode pedir código de 2 etapas.
- O estado usa **deltas**: o cliente mescla com `/shared/estado-delta.mjs` (`mesclarEstado`). O bot deve importar esse mesmo módulo dentro da página em vez de reimplementar.
- Fechamento com código **4001** = conta aberta em outro lugar (o cliente mostra "sessão tomada" e não reconecta).
- Erros chegam como `{ t: 'erro', chave, msg, params }`. Chaves de conta: `auth.contaBanida`, `auth.ipBanido`, `auth.provedorBanido`, `auth.sessaoInvalida`, `auth.precisaLogin`, `auth.contaExcluida`, `conta.saiuDeTodos`, `login.limiteOnlineIp` (limite de contas online na mesma rede).
- Eventos úteis: `morte` traz `quem` ('selvagem' ou não), `nome`, `xpTreinador`, `xpPokemon`, `ouro`, `ouroLoot`, `drops[] {itemId, nome, qtd}`; `bola` traz `sucesso`, `slot`, `ballId`; `capturado` traz `pokemon` (com `shiny`, `level`, `quality`) e `paraDepot`.
- Pokemon do jogador: `id`, `speciesId`, `nome`, `level`, `xp`, `xpNivel`, `xpProximo`, `hp`, `maxHp`, `shiny`, `potencia`, `ivs`, `quality`, `slot`, `tipos`.
- Versão do cliente vem na query (`?v=1.503.6`): o bot grava a versão e entra em **modo seguro** se ela mudar.

## Confirmado com tráfego real (02/12/2026, cliente 1.503.6)

Gravação da fase 0 com ações feitas à mão. O que o bot usa:

| Ação enviada | Resposta do jogo |
| --- | --- |
| `{ t: 'shop.buy', kind: 'item', id: 200, qty: 100 }` | evento `compra` `{ nome, qtd, gasto }` + `estado` com `gold` e o mapa `items` **inteiro** |
| `{ t: 'auto.set', autoBallAteCapturar, autoBallSemParar, ballIds, autoRevive, reviveIds, autoPotion, potionIds, hpLimiar, autoVoltarHunt, pvpAutoFila }` (sempre o pacote **completo**, com os valores atuais + a mudança) | `estado.automation` de volta |
| `{ t: 'team.active', pokemonId }` | `estado.activeId` |
| `{ t: 'hunt.select', slug }` | evento `hunt` `{ slug, nome, trocaLivreEm }` + `estado.huntSlug`, `noCentro: false` (também tira do Centro) |
| `{ t: 'ball.throw', ballId, slot }` | evento `bola` `{ ballId, slot, sucesso, chance, shiny }` em ~0,4 s; se falhar vem `fugiu` (o corpo some: **1 arremesso por corpo**); se pegar vem `capturado {pokemon: {speciesId, ivs, quality, potencia…}}`. `fugiu` e `capturado` vêm **sem slot**. Arremessos com menos de ~1,2 s entre si são ignorados sem resposta. O slot do corpo vem de `spawn {slot, speciesId}` e `morte {quem:'selvagem', slot}`; no `campo` o corpo aparece com `x: 1` e `xr` (ms até sumir, 30.000) e some em `fora: [slot]` |
| `{ t: 'centro.curar' }` | eventos `curado`, `joy` |
| `{ t: 'centro.desistir' }` | **custa XP**: eventos `morte {quem:'treinador'}`, `xpPerdido {qtd}` (≈10% do XP do nível), `centro {motivo:'desistencia'}`. O bot **nunca** envia. O caminho sem perda é `centro.ir` (botão "ir ao Centro" da hunt). |
| `market.especies` com todos os filtros (`tipo`, `moeda`, `busca`, `ordem`, `nivelMin/Max`, `qualidadeMin/Max`, `notaMin/Max`, `potenciaMin/Max`, `ivHpMin`…`ivSpdMax`, `precoMin/Max`, `soShiny`, `pagina`…; vazio = sem filtro) | `market` `{ aba: 'especies', total, pagina, porPagina, linhas[] {speciesId, nome, anuncios, minGold, minOrb…} }` |

Outros formatos confirmados:

- `hunts[]`: `{ slug, nome, area, nivel, especies[] {pokeId, nome, pontos}, totalSpawns, regiao? }` — 1.049 hunts para a conta (o mapa público tem 347).
- `catalogoBolas[]`: `{ id, nome, catchRate, priceGold, compravel }` (1 Poke 5 · 2 Great 20 · 3 Super 50 · 4 Ultra 130; Beast não é comprável).
- Poções e revives do Market do NPC vêm de `/assets/items.json` (`category` `heal`/`revive` com `npcPrice > 0`): 200 Small 50 · 201 Great 150 · 202 Ultra 400 · 203 Hyper 800 · 204 Ultimate 1.500 · 205 Revive 600 · 206 Max Revive 2.500. Compra máxima por pedido: 9.999.
- Ícones: bolas em `SPRITE_BOLA` do cliente (`/assets/site/assets/ui/ball-poke.png`…), itens em `/assets/items-icons.json` (caminho relativo a `/assets/`).
- `morte.quem`: `'selvagem'` (abate), `'jogador'` (pokemon seu desmaiou, com `id`), `'treinador'` (nocaute do treinador).
- Outros eventos vistos: `ataque {por, golpe, tipo, dano, ef, stab}`, `cura {id, itemId, hp}`, `revive`, `spawn`, `joy`, `topCatchNova`. `shiny.captura` é um aviso global de shiny de outro jogador.
- `estado.automation` também guarda `prey` (`{ dia, cartelas[] {lista, pk, bonus, est, n} }`), `chocadeira`, `autoLock*`, `desistiuHunt`.
- `estado.passe`: `{ ultimo, degrau, ultimoVip, vipAte, ciclos, total, vipPegos }` — `ultimo` é o número do dia do Passe (`floor((ms − 3h) / 24h)`, vira às 00:00 de Brasília).
- Dia do Prey: `chaveDoDiaSazonal` = data de `(ms + 3h)`, vira às 18:00 de Brasília. Roletada grátis: `{ t: 'prey.roletar', cartela: 0, categoria: 'tudo', dia, n: 0 }`; depois `prey.escolher {cartela, dia, pk}` com um `pk` da `lista`. Respostas: eventos `preyRoletou`, `preyEscolheu`.
- Passe: `{ t: 'passe.resgatar' }` (Nv 10+) → mensagem `passe` com `resgate`.
- Chocadeira: `{ t: 'chocadeira.colocar', slot, ovo }` com `ovo` = `'p2' | 'p3' | 'p4' | 'shiny'` (itens 70091–70094); choca sozinha (evento `ovoChocou`).
- `estado.servidorAgora` vem em quase todo delta: dá o relógio do servidor.

## Mensagens recebidas (principais)

| `t` | Conteúdo |
| --- | --- |
| `welcome` | estado inicial + catálogos: `hunts`, `catalogoBolas`, `itensCompraveis`, `itensTipos`, `potencias`, `tabelaTipos`, `captura`, `chanceShiny`, `multShinyStats`, `maxEquipe`, `safariPool`, `misticoPool`, `outlandDex`, `ovoShiny` |
| `estado` | delta do jogador (`estado.eu`) |
| `batalha` | `ev[]` com eventos (`e.k`) |
| `campo.init` / `campo` | cena da hunt (selvagens, corpos) |
| `market` | respostas do Mercado (`aba`: listagem, `cotacaoLote`, `criado`…) |
| `passe`, `pvp`, `guild`, `ranking`, `topCatch`, `perfil`, `economia` | painéis |
| `sessao.renovada` | token novo |
| `vivo`, `pong` | keep-alive |

### Campos de `estado.eu` usados pelo bot

`nick`, `level`, `gold`, `diamonds`, `orbs` (Gemas), `items`, `balls`, `pokemons`, `activeId`, `huntSlug`, `noCentro`, `centro`, `automation`, `pokedex`, `topCatch`, `passe`, `xpShare`, `casa`, `bicicleta`, `boss`, `mistico`, `safari`, `outlandTier`, `diaSazonal`, `guildBonusRank`, `ginasiosPodio`, `teto`, `pastas`, `loja`.

### Eventos de batalha (`batalha.ev[].k`)

`spawn`, `ataque`, `morte`, `bola`, `capturado`, `fugiu`, `levelup`, `evolucao`, `mega`, `refino`, `ovoChocou`, `ovoColocado`, `ovoShinyFabricado`, `bossEntrou`, `bossMorto`, `bossPerdeu`, `bossSaiu`, `bossAuto`, `misticoEntrou`, `misticoCaiu`, `misticoFim`, `misticoPerdeu`, `misticoSaiu`, `safariEntrou`, `safariFim`, `safariAbandonou`, `raidBonus`, `tmAplicado`, `evento`, além dos de amigos/guild.

## Mensagens enviadas que o bot usa

| Ação | Mensagem |
| --- | --- |
| Entrar numa hunt | `{ t: 'hunt.select', slug }` |
| Tier da Outland | `{ t: 'outland.tier', tier }` |
| Arremessar bola num corpo | `{ t: 'ball.throw', ballId, slot }` |
| Pokemon ativo | `{ t: 'team.active', pokemonId }` |
| Mover na equipe | `{ t: 'team.move', pokemonId, slot }` (`slot: null` tira) |
| Ir ao Centro / curar | `centro.ir`, `centro.curar` (nunca `centro.desistir`, que custa XP) |
| Automações do servidor | `{ t: 'auto.set', autoBallAteCapturar, autoBallSemParar, autoBall, ballIds, autoRevive, reviveIds, autoPotion, potionIds, hpLimiar, autoVoltarHunt, pvpAutoFila }` |
| Comprar no NPC | `{ t: 'shop.buy', kind: 'ball' \| 'item', id, qty }` |
| Vender pokemon ao NPC | `{ t: 'shop.sellPokemon', pokemonId }` · `{ t: 'shop.sellAllPokemons', ateId }` |
| Auto Coleção / Auto Venda | `{ t: 'shop.autoColecao', regra }` · `{ t: 'shop.autoVendaDepot', ativo }` |
| Coleção | `{ t: 'colecao.mover', pokemonId, para }` |
| Passe | `{ t: 'passe.resgatar' }` |
| Prey | `{ t: 'prey.roletar', cartela, categoria, dia, n }` · `{ t: 'prey.escolher', cartela, dia, pk }` (valores de `categoria`/`n` **verificar**) |
| Chocadeira | `{ t: 'chocadeira.colocar', slot, ovo }` |
| Sacrifício | `sacrificio.sacrificar`, `sacrificio.resgatar`, `sacrificioShiny.resgatar`, `sacrificio.osso` |
| Oferenda | `oferenda.girar`, `oferenda.tudo` |
| Evoluir | `{ t: 'pokemon.evoluir', pokemonId, alvoId }` |
| XP Share | `{ t: 'xpshare.escolher', casaId, slot, pokemonId }` |
| Boss | `{ t: 'boss.entrar', key }` · `{ t: 'boss.auto', ativo, key }` |
| Raid | `raid.info`, `raid.inscrever`, `raid.equipe` |
| Safari | `{ t: 'safari.entrar', tickets }` |
| Top Catch | `topcatch.pedir` |
| Mercado — vitrine | `{ t: 'market.listar', ...filtros, especieId, pagina }` · `market.especies` · `{ t: 'market.item', itemId, moeda }` |
| Mercado — comprar | `{ t: 'market.comprar', id, qtd, preco, moeda, sorteioUi: 1 }` · `{ t: 'market.comprarLote', ..., qtd, precoMax, totalMax }` |
| Mercado — meus anúncios | `market.meus`, `market.criar`, `market.editar`, `market.cancelar` |

## Mensagens que o bot **nunca** envia

Tudo que mexe com dinheiro real, chat ou ações irreversíveis de conta: `loja.comprar`, `passe.comprarVip`, `orbs.*` (Gemas), `guild.doar`, `amigo.coins`, `banco.coins`, `market.anunciarChat`, `afiliado.recolher`, `convite.resgatar`, `chat.*`, `amigo.dm.enviar`, `comercio.enviar`, `pokemon.megaRetroceder`, `pokemon.reduzirNivel`, `nametag.usar`, `guild.apagar`, `guild.sair`, `guild.transferirLider`, `centro.desistir` (perde XP).

A ponte do bot terá uma **lista de permitidos** — qualquer `t` fora dela é bloqueado antes de sair.

## Dados públicos (sem login)

| Arquivo | Conteúdo |
| --- | --- |
| `/assets/creatures.json` (+ `creatures-novos`, `creatures-outland-novos`, `creatures-formas`, `creatures-audit-overrides`) | espécies: tipos, stats base, `huntLevel`, evolução, `experience`, golpes (power, tipo, categoria, `cooldownMs`) |
| `/assets/items.json` + `/assets/items-icons.json` | 420 itens com ícone e preço NPC |
| `/assets/world/map-markers.json` | 347 hunts (`slug`, `name`, `level`, `area`) |
| `/shared/*.mjs` | regras do próprio jogo (`estado-delta`, `auto-set`, `dia-sazonal`, `teto-captura`, `nota-pokemon`, `sell-value`, `outland-tiers`…) |

Lista completa dos 233 tipos de mensagem enviados pelo cliente: ver `ref/tipos-enviados.txt`.
