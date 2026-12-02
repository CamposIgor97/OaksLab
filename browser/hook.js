// Injetado na página do jogo ANTES de qualquer script dela (document_start, mundo principal).
// Função única: guardar a referência do WebSocket do jogo para o bot poder enviar ações
// pelo mesmo canal que os botões do jogo usam, e avisar o bot quando a conexão abre/fecha.
// A leitura das mensagens é feita pelo próprio Playwright (eventos de frame), não aqui.
(() => {
  if (window.__pokebot) return;

  const ALLOWED = new Set(__ALLOWED_TYPES__);
  const NativeWebSocket = window.WebSocket;
  const emit = (kind, data) => {
    try { window.__pokebotEmit?.(kind, data ?? null); } catch { /* bot fechado */ }
  };

  let gameSocket = null;

  window.WebSocket = new Proxy(NativeWebSocket, {
    construct(target, args, newTarget) {
      const ws = Reflect.construct(target, args, newTarget);
      let sameHost = false;
      try { sameHost = new URL(String(args[0]), location.href).host === location.host; } catch { /* url inválida */ }
      if (sameHost) {
        gameSocket = ws;
        ws.addEventListener('open', () => emit('ws-open', { url: ws.url }));
        ws.addEventListener('close', (ev) => emit('ws-close', { code: ev.code, reason: ev.reason || '' }));
      }
      return ws;
    },
  });

  const api = {
    version: '0.1.0',
    ready() {
      return !!gameSocket && gameSocket.readyState === NativeWebSocket.OPEN;
    },
    send(msg) {
      if (!msg || typeof msg !== 'object' || typeof msg.t !== 'string') return { ok: false, erro: 'mensagem inválida' };
      if (!ALLOWED.has(msg.t)) return { ok: false, erro: `ação '${msg.t}' bloqueada` };
      if (!api.ready()) return { ok: false, erro: 'desconectado' };
      gameSocket.send(JSON.stringify(msg));
      return { ok: true };
    },
  };
  Object.defineProperty(window, '__pokebot', { value: Object.freeze(api), configurable: false, writable: false });
})();
