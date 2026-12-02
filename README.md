# Oak's Lab

App de desktop que roda bots para o pokeidle.io — até 4 contas, cada uma com o seu modo. Documentação do jogo, da especificação e da arquitetura em [docs/](docs/README.md).

**Estado atual: fase 3 em desenvolvimento** — o app abre a conta num Chrome próprio, mostra o jogo ao vivo no painel e já cuida sozinho de **estoque**, **automações do jogo** e **bônus diários** (Passe, Prey grátis, Chocadeira). O código também inclui os modos Farm XP, Farm Ouro e Hunt, com ranking de hunts e troca de pokemon. Essas funções ainda precisam de validação no jogo.

## Como rodar

Precisa do Python 3.12 e do Google Chrome instalados.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m app.main
```

Depois da primeira vez, basta dar dois cliques em `run.bat`.

Instalações anteriores reutilizam automaticamente os perfis em `%LOCALAPPDATA%\PokeIdleBot\profiles` quando ainda não existe a nova pasta de perfis.

## Primeiro uso (uma conta)

1. Clique em **Iniciar** na *Conta 1*. Abre uma janela do Chrome só desta conta (perfil próprio, separado do seu Chrome).
2. Faça login nessa janela. O login fica salvo no perfil da conta (em `%LOCALAPPDATA%\OaksLab\profiles`, fora do OneDrive); nas próximas vezes ela já abre logada.
   - Se o captcha do login não passar nessa janela: clique em **Parar**, depois em **Login em janela normal**, faça login, **feche** essa janela e clique em **Iniciar**.
3. Quando o cartão ficar **online**, o painel passa a espelhar a conta.

> A conta só joga em um lugar por vez. Se ela estiver aberta no seu Chrome normal, abrir no bot pausa a outra (e vice-versa). O cartão mostra **aberta em outro lugar** quando isso acontece, e o bot não retoma sozinho.

## Fase 2 — o que o bot faz sozinho

Clique em **Configurar** no cartão da conta:

| Aba | O que faz | Padrão |
| --- | --- | --- |
| **Estoque** | Regras por item do Market do NPC (4 bolas, 5 poções, 2 revives, com o ícone do jogo): "se tiver menos de X, completar até Y". Reserva de ouro que nunca é gasta e teto de gasto por hora. Cada compra tem no máximo 9.999 unidades. | nenhuma regra |
| **Automações do jogo** | Mantém as automações do servidor do jogo: poção abaixo de X% de HP (quais poções), revive (quais), voltar para a hunt depois do Centro. "Copiar o que está no jogo" puxa o que já está valendo. | o bot não mexe |
| **Captura** | Arremessa pokebola nos pokemons derrotados: só nas espécies que faltam na Pokédex, em todos, ou nas espécies que você escolher (com opção de parar depois de capturar). Você escolhe as bolas e a ordem (mais barata ou melhor primeiro). | **desligada** |
| **Bônus** | Passe de Batalha do dia (vira 00:00 de Brasília), roletada grátis do Prey + escolha da espécie (vira 18:00), ovos nas chocadeiras livres. | ligados |

> **Captura e risco de banimento.** No jogo, arremessar sozinho é benefício VIP. Sem VIP, deixar o bot arremessar pode ir contra as regras do jogo e a conta pode ser banida. O bot não tenta se esconder: só joga dentro dos limites do próprio jogo (uma bola por corpo, no mínimo 1,2 s entre arremessos, o mesmo ritmo da automação VIP; para no Centro, na arena do Boss, na Arena Mística e na Casa; se o jogo recusar ou não responder, espera 1, 2, 4… até 30 minutos). Por isso vem desligada e pede confirmação ao ligar. Ligar é por sua conta e risco; com VIP, prefira a automação de bolas do próprio jogo.

- O botão **Bot agindo / Bot pausado** no cartão liga e desliga tudo de uma vez; pausado, o bot só observa.
- A linha de tarefas no cartão mostra o que cada uma está fazendo ("resgatado hoje", "ativo: +10% dano em…", "comprando 1.516 Ultra Ball").
- Depois de cada ação o bot espera o jogo confirmar; se o jogo recusar, a tarefa espera 1, 2, 4… até 30 minutos antes de tentar de novo.
- Nunca: diamante, Gemas, roletadas pagas do Prey, Twitch/Kick, Discord, votos, e "desistir do combate" (o jogo tira ~10% do XP do nível).

## Fase 0 — roteiro da descoberta (≈15 minutos)

A gravação vem **desligada**. Para gravar, ponha `"record_traffic": true` na conta em `data/config.json` (com o app fechado) e inicie a conta. Desligue de novo quando terminar.

Com a conta **online** no bot, faça à mão, na janela do jogo, o que o bot vai precisar automatizar. Cada clique seu vira um exemplo exato da mensagem que o bot vai enviar:

1. Escolha uma hunt no Mapa e deixe caçar uns 3 minutos.
2. Arremesse uma pokebola num corpo caído (se não for VIP).
3. Troque o pokemon ativo uma vez.
4. Ligue/desligue uma automação (poções ou revive) e mude o limiar de HP.
5. Market: compre 1 Poke Ball e 1 Small Potion.
6. Mercado da Comunidade: abra Pokemon, filtre por uma espécie com nota mínima, abra Itens e veja um item.
7. Prey: faça a roletada grátis e escolha uma espécie (se ainda não fez hoje).
8. Passe: resgate o dia (se ainda não resgatou).
9. Vá ao Centro Pokemon pelo botão **ir ao Centro** da hunt e volte (não use "desistir do combate": custa XP).
10. Clique em **Parar**.

A gravação fica em `data/recordings/conta1/` (arquivo `.jsonl` + `.summary.json`). Campos com cara de segredo ou dado pessoal (token, senha, e-mail, aparelho, código 2FA, sessão…, em qualquer grafia) são trocados por `***` antes de gravar, e texto que não é JSON nunca é gravado. Ela permite confirmar os campos marcados **(verificar)** nos documentos.

## Estrutura

```
app/       ponto de entrada
ui/        telas (PySide6): views/, widgets/, resources/
browser/   Chrome por conta, hook.js, leitura do WebSocket
core/      instância, estado do jogo, estatísticas, ações permitidas, gravador, motor
game/      conhecimento do jogo: catálogo da loja, ícones, viradas de dia (inclui simulador de combate)
bot/       ações do jogo, motor de tarefas, estoque/automações/bônus e modos de XP/ouro/hunt
data/      config, gravações, cache, logs (fica só na sua máquina)
docs/      mapeamento, especificação, arquitetura, protocolo
tests/     testes (`.venv\Scripts\python -m pytest`)
```

## Segurança embutida

- O bot só consegue enviar os tipos de mensagem da lista em `core/actions.py` (só o que ele usa hoje), e os campos de cada uma passam por regras: compra no Market do NPC só com ouro e no máximo 9.999 por pedido, Prey só a roletada grátis, arremesso só com bola e corpo válidos. Lista e regras são checadas também dentro da página. Compra com diamante, Gemas, Mercado da Comunidade, chat, transferência de Coins, "desistir do combate" e ações irreversíveis de conta estão bloqueadas.
- Estoque: cada compra só conta como feita quando a quantidade sobe de verdade (ou o jogo manda o evento da compra). O teto por hora usa o que o jogo cobrou e continua valendo depois de reiniciar o app.
- As gravações guardam só a contagem das mensagens de chat, amigos, DMs, tickets e avisos de outros jogadores, nunca o conteúdo, nos dois sentidos.
- Limite de 1 ação por segundo por conta (rajada de 3), e o bot segura as ações por 5 s quando o servidor pede calma.
- Erros de conta (ban, sessão inválida, limite de contas online na mesma rede) e "aberta em outro lugar" mudam o status do cartão e aparecem no log.
