# 02 — Especificação do bot (o que você pediu → como o jogo permite)

Cada função abaixo tem: **o que faz**, **opções configuráveis** (todas com liga/desliga por instância), **lógica** e **mensagens do jogo** usadas (ver [04-protocolo-websocket.md](04-protocolo-websocket.md)).

---

## 1. Instâncias (até 4 contas)

- Cada instância = **1 conta + 1 perfil de navegador isolado** (cookies, login e localStorage próprios) + **1 configuração** + **1 modo**.
- Login **manual uma vez** por perfil (o jogo usa Cloudflare Turnstile no login). Depois o bot reabre logado.
- Estados da instância: `parada` → `abrindo` → `aguardando login` → `online` → `rodando` / `pausada` / `erro`.
- Supervisor: reabre a página se o WebSocket cair por mais de 60 s, detecta "Conta aberta em outro lugar" e **não** retoma sozinho (avisa).
- Opções: nome, cor, modo, iniciar com o app, minimizar janela, ligar Modo ULTRA Economia do jogo, limite de ações/s.
- **Fase 1 roda 1 instância**; as outras 3 são cópias com perfis diferentes.

## 2. Modos de objetivo (um ativo por instância)

### Regra transversal: tipo do pokemon contra o inimigo (sempre ligada)

O **Avaliador de Confronto** pontua cada par (pokemon do time × hunt):

```
dano_por_seg(meu → selvagem)  usando melhor golpe, STAB, efetividade amplificada da hunt,
                                Dia Sazonal, Prey, Bestiário, pódio de ginásio, Z-Move/AoE
dano_por_seg(selvagem → meu)   com ×1,8 de selvagem e a melhor efetividade dele contra mim
tempo_para_matar = HP_selvagem(×5) / dano_por_seg(meu)
tempo_para_morrer = HP_meu / dano_por_seg(selvagem)
viável se tempo_para_morrer > tempo_para_matar × margem   (margem configurável, padrão 3×)
```

- Escolhe o **melhor pokemon ativo** do time para a hunt (`team.active`), respeitando: nível ≤ treinador + 5, espera de 3 s entre trocas, e a regra "não usar Nv 18 em hunt Nv 19" (**margem de nível** configurável, padrão: hunt ≤ nível do pokemon, liberando até +N níveis se a vantagem de tipo for ≥ ×2,5).
- Hunt de espécies de **dois tipos**: efetividade multiplicada nos dois.
- Recalcula às 18:00 (Dia Sazonal e Prey mudam).

### 2.1 Modo Hunt (concluir hunt)

- **Hunt fixa**: o jogador escolhe a hunt na lista (com filtros de região, tipo e nível).
- **Hunts aleatórias não concluídas**: sorteia entre hunts liberadas cuja espécie ainda não foi capturada (anel dourado = capturada) e que passam no Avaliador.
- "Concluir" = capturar a espécie da hunt (configurável: 1 captura, N capturas, ou captura com nota mínima).
- Ao concluir: próxima hunt da fila ou parar.
- Mensagens: `hunt.select`, `team.active`, `ball.throw`, `auto.set`.

### 2.2 Modo Farm XP / Farm Gold

- Ranqueia **todas as hunts liberadas** por XP/h (treinador ou pokemon, à escolha) ou ouro/h **líquido** (ouro − custo de poção/bola).
- Estimativa: simulador de combate (fórmulas da wiki) → valida com **medição real** (abates/h, XP/h, ouro/h da sessão) por 10 min → fica na melhor. Re-testa a 2ª colocada de tempos em tempos (exploração 10%).
- Evita automaticamente hunts da tipagem do dia (se o jogador estiver sem Shield).
- Opções: métrica (XP treinador · XP pokemon · ouro líquido), região permitida, nível mín./máx., tolerância a mortes/h (0 = qualquer morte descarta a hunt), trocar ativo por tipo a cada hunt, Outland (tier máximo liberado) como alternativa para drops raros.
- Mensagens: `hunt.select`, `team.active`, `outland.tier`, `auto.set` (poções/revive/voltar à hunt).

### 2.3 Modo Shiny / Stats

**Shiny de uma espécie:**
- Vai para a hunt da espécie (ou a de melhor relação corpos-da-espécie/hora) e **arremessa em todo corpo dela** com a melhor bola permitida.
- Liga Prey na espécie com bônus **Spawn** se ela aparecer nas 9 opções (roletada grátis; pagas só com teto).
- Para no primeiro shiny (opcional) ou continua.
- Opções: espécie, bolas permitidas e ordem, também arremessar em outras espécies (sim/não), parar ao capturar.

**Stats (caçar pokemon com nascimento específico):**
- Alvo: espécie (ou qualquer) + filtros: Potência mín., Qualidade mín., IV mín. por stat, IV total mín., Nota mín., shiny.
- Arremessa em todo corpo da espécie; ao capturar, compara com o alvo.
- Usa o **Auto Coleção do próprio jogo** para guardar quem passar e (opcional) **Auto Venda DEPOT** para vender o resto na hora.
- Mensagens: `hunt.select`, `ball.throw`, `shop.autoColecao`, `shop.autoVendaDepot`, `colecao.mover`.

### 2.4 Modo Pokedex

- Lê a Pokedex da conta (`estado.eu.pokedex`) e a lista de hunts → monta a fila de **espécies não capturadas com hunt liberada**.
- Ordena por: viabilidade no Avaliador (tipo + nível) → chance de captura do estágio (1º de três é mais fácil) → distância de nível.
- Pula espécies inviáveis com o time atual e volta a elas quando o time subir.
- Arremessa só na espécie-alvo; capturou → próxima.
- Bônus: também sobe o **Top Catch** da semana (marcos dão boosts e 1.000 Beast Balls no marco 600).
- Opcional: evoluir para completar a Pokedex quando houver pedra + nível (`pokemon.evoluir`) **(verificar se evolução registra "capturado" na Pokedex)**.
- Opções: regiões, incluir Outland/formas, máx. de corpos por espécie antes de pular, bolas permitidas.

### 2.5 Modo Sniper (Mercado da Comunidade)

- Regras: espécie (ou qualquer) + filtros (shiny, potência, qualidade, nota, nível, IV por stat) + **preço máximo** + **moeda**.
- Monitora `market.listar` com os filtros do próprio jogo (respeitando o refresh de 5 s e o limite de ações).
- Anúncio novo que bate → agenda a compra para **o instante da liberação** (fim dos 2 min de retenção) e envia **um** `market.comprar` com o preço visto (trava de preço). Ganha quem for sorteado.
- Travas obrigatórias: orçamento por hora/dia, saldo mínimo de reserva, máximo de compras por dia, lista de espécies proibidas.
- **Gemas = dinheiro real (USDT).** Padrão: só **Coins**. Gemas ficam desligadas e, se ligadas, exigem teto por compra e por dia digitado pelo jogador. Como shiny só se vende em Gemas, sniper de shiny depende disso.
- Se a conta tiver 2 etapas ligada para "compra", o sniper pausa (não digita código).
- Mensagens: `market.listar`, `market.especies`, `market.item`, `market.comprar`, `market.comprarLote` (itens).

## 3. Estoque (metas de itens)

- Regras do tipo **"se Ultra Ball < 300 → comprar até 2.000"** para cada bola e cada poção/revive comprável com ouro.
- Itens e preços vêm do `welcome` (`catalogoBolas`, `itensCompraveis`) — com ícones do próprio jogo.
- Travas: ouro mínimo de reserva, gasto máximo por hora, compra máx. 9.999 por pedido.
- Opcional: comprar pedras/fragmentos no Mercado da Comunidade em **Coins** com preço máx. (`market.comprarLote`).
- Mensagem: `shop.buy` (`kind: 'ball' | 'item'`, `id`, `qty`).

## 4. Bônus (só os grátis e de dentro do jogo)

| Tarefa | Quando | Padrão |
| --- | --- | --- |
| Resgatar Passe de Batalha | 1× por dia após 00:00 | ligado |
| Prey: roletada grátis + escolher espécie | após 18:00 | ligado (escolhe a espécie do modo atual; senão a de maior XP/h) |
| Prey: roletadas pagas | — | desligado (teto em Coins) |
| Colocar ovos nas chocadeiras livres | quando houver ovo e chocadeira livre | ligado |
| Resgatar Sacrifício | quando a barra chegar no nível escolhido (padrão 5) | ligado |
| Sacrificar pokemon de nota 3,5+ do Depot | — | desligado (consome pokemon) |
| Sacrifício Shiny | — | desligado |
| Oferendar tudo do Depot | — | desligado |
| Inscrever no Raid Gigantamax | terça 12:00 → segunda 16:00 | desligado (gasta Boss Token) |
| Top Catch | contínuo | efeito do modo Pokedex |

Fora do escopo (como pedido): tudo de diamante, Gemas, Twitch/Kick, Discord, IdleHub (votos).

## 5. Interface (telas)

1. **Painel geral**: 4 cartões de instância (status, nível, ouro, hunt atual, XP/h, ouro/h, shinies, último evento) + iniciar/pausar tudo.
2. **Instância**: abas *Modo* · *Time* · *Estoque* · *Bônus* · *Sniper* · *Log*.
3. **Hunts**: tabela com nível, tipos, XP/h e ouro/h estimados e medidos, viabilidade (verde/amarelo/vermelho) para o time atual.
4. **Itens**: grade com ícone, quantidade, meta e regra de compra.
5. **Configurações**: limites de ações, horários, alertas (som / notificação do Windows).

Imagens: ícones de itens e sprites vêm do próprio jogo (`/assets/...`) e ficam em cache local.
