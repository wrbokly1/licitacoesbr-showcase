import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Optional

try:
    from playwright.async_api import async_playwright, BrowserContext, Page, TimeoutError as PWTimeoutError
except ImportError:
    print("playwright não instalado")
    sys.exit(1)

from agente_utils import load_config, log, telegram, sb_get

ROOT = Path(__file__).resolve().parent.parent
SESSION_DIR = ROOT / "automacao" / ".comprasgov-session"
SESSION_DIR.mkdir(parents=True, exist_ok=True)

class ComprasgovClient:

    def __init__(self, headless: bool = True, ambiente: str = "producao"):
        self.cfg = load_config()
        self.headless = headless
        self.ambiente = ambiente
        self._p = None
        self._ctx: Optional[BrowserContext] = None
        self._page: Optional[Page] = None
        self._captured_responses: dict[str, list[dict]] = {}

    async def __aenter__(self):
        self._p = await async_playwright().start()
        user_data = SESSION_DIR / "chrome-profile"
        if user_data.exists():

            try:
                self._ctx = await self._p.chromium.launch_persistent_context(
                    user_data_dir=str(user_data),
                    channel="chrome",
                    headless=self.headless,
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--no-first-run",
                        "--no-default-browser-check",
                    ],
                    ignore_default_args=["--enable-automation"],
                    locale="pt-BR",
                    timezone_id="America/Sao_Paulo",
                    viewport={"width": 1366, "height": 768},
                )
                log("[api] perfil Chrome persistente carregado")
            except Exception as e:
                log(f"[api] erro carregando perfil: {e}, fallback storage_state")
                self._ctx = await self._fallback_ctx()
        else:
            self._ctx = await self._fallback_ctx()

        await self._ctx.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )

        self._page = self._ctx.pages[0] if self._ctx.pages else await self._ctx.new_page()
        self._page.on("response", self._on_response)
        return self

    async def _fallback_ctx(self) -> BrowserContext:
        browser = await self._p.chromium.launch(headless=self.headless)
        storage = SESSION_DIR / "storage_state.json"
        kwargs = dict(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            locale="pt-BR",
            timezone_id="America/Sao_Paulo",
            viewport={"width": 1366, "height": 768},
        )
        if storage.exists():
            kwargs["storage_state"] = str(storage)
        return await browser.new_context(**kwargs)

    async def __aexit__(self, *args):
        try:
            if self._ctx:
                await self._ctx.close()
        except Exception:
            pass
        try:
            if self._p:
                await self._p.stop()
        except Exception:
            pass

    async def _on_response(self, resp):
        try:
            ct = resp.headers.get("content-type", "")
            if "json" not in ct.lower():
                return
            url = resp.url

            key = url.split("?")[0]
            try:
                body = await resp.json()
            except Exception:
                body = None
            self._captured_responses.setdefault(key, []).append({
                "url": url,
                "status": resp.status,
                "body": body,
            })
        except Exception:
            pass

    def _last_capture(self, path_fragment: str) -> Optional[dict]:
        for key, items in self._captured_responses.items():
            if path_fragment in key:
                return items[-1] if items else None
        return None

    def _all_captures(self, path_fragment: str) -> list[dict]:
        out = []
        for key, items in self._captured_responses.items():
            if path_fragment in key:
                out.extend(items)
        return out

    def _clear_captures(self):
        self._captured_responses.clear()

    async def is_logged_in(self) -> bool:
        self._clear_captures()
        try:
            await self._page.goto("https://cnetmobile.estaleiro.serpro.gov.br/comprasnet-web/seguro/fornecedor",
                                  timeout=20000, wait_until="domcontentloaded")
            await asyncio.sleep(5)
        except PWTimeoutError:
            return False
        usuario = self._last_capture("/comprasnet-usuario/v1/usuario")
        if usuario and usuario.get("status") == 200:
            return True

        url_atual = self._page.url
        return "fornecedor" in url_atual and "login" not in url_atual.lower()

    async def obter_usuario(self) -> Optional[dict]:
        if not self._captured_responses:
            await self.is_logged_in()
        cap = self._last_capture("/comprasnet-usuario/v1/usuario")
        return cap.get("body") if cap else None

    async def listar_participacoes(self) -> list[dict]:
        self._clear_captures()
        try:

            await self._page.goto(
                "https://cnetmobile.estaleiro.serpro.gov.br/comprasnet-web/seguro/fornecedor/participacoes",
                timeout=20000, wait_until="domcontentloaded"
            )
            await asyncio.sleep(7)
        except PWTimeoutError:
            log("[api] timeout listar_participacoes")
            return []
        cap = self._last_capture("/comprasnet-fase-externa/v1/compras/participacoes")
        if not cap or cap.get("status") not in (200, 206):
            log(f"[api] listar_participacoes status={cap.get('status') if cap else 'no capture'}")
            return []
        body = cap.get("body")
        if isinstance(body, list):
            return body
        if isinstance(body, dict):

            return body.get("content") or body.get("data") or []
        return []

    async def obter_detalhe_compra(self, compra_id: str) -> Optional[dict]:
        self._clear_captures()
        url = f"https://cnetmobile.estaleiro.serpro.gov.br/comprasnet-web/public/compras/acompanhamento-compra?compra={compra_id}"
        try:
            await self._page.goto(url, timeout=20000, wait_until="domcontentloaded")
            await asyncio.sleep(5)
        except PWTimeoutError:
            return None

        cap_compra = self._last_capture(f"/compras/{compra_id}")
        cap_itens = self._last_capture(f"/compras/{compra_id}/itens")
        if not cap_compra:
            return None
        return {
            "compra": cap_compra.get("body"),
            "itens": cap_itens.get("body") if cap_itens else None,
        }

    async def obter_mensagens_nao_lidas(self) -> Optional[int]:
        if not self._captured_responses:
            await self.is_logged_in()
        cap = self._last_capture("/comprasnet-mensagem/v1/mensagens/quantidade-nao-lidas")
        if cap and cap.get("body") is not None:
            body = cap["body"]
            if isinstance(body, int):
                return body
            if isinstance(body, dict):
                return body.get("quantidade") or body.get("count") or body.get("total")
        return None

    async def obter_notificacoes(self) -> list[dict]:
        if not self._captured_responses:
            await self.is_logged_in()
        cap = self._last_capture("/comprasnet-mensagem/v1/destinatarios/notificacoes")
        body = cap.get("body") if cap else None
        if isinstance(body, list):
            return body
        if isinstance(body, dict):
            return body.get("content") or body.get("data") or []
        return []

    async def submit_proposta(self, compra_id: str, item_id: str, valor: float, descricao: str):
        return {"ok": False, "stub": True,
                "mensagem": "submit_proposta requer captura HAR de sessão real com proposta enviada"}

    async def submit_lance(self, compra_id: str, item_id: str, valor: float):
        return {"ok": False, "stub": True,
                "mensagem": "submit_lance requer captura HAR de sessão de disputa ativa"}

    async def conectar_websocket_sala(self, compra_id: str):
        return {"ok": False, "stub": True,
                "mensagem": "WebSocket sala_disputa requer participação ativa em pregão"}

async def _cli_test_read():
    print("=== ComprasgovClient — TEST READ ===\n")
    async with ComprasgovClient(headless=False) as cli:

        print("[1] Verificando sessão...")
        logged = await cli.is_logged_in()
        if not logged:
            print("    [FALHA] não logada — abrir navegador manualmente e logar primeiro")
            print("    Dica: python scripts/comprasgov_recon_mode.py --ambiente producao")
            return
        print("    [OK] sessão ativa")

        usuario = await cli.obter_usuario()
        if usuario:
            print(f"    Usuário: {json.dumps(usuario, ensure_ascii=False)[:200]}")

        print("\n[2] Mensagens não lidas:")
        nao_lidas = await cli.obter_mensagens_nao_lidas()
        print(f"    Quantidade: {nao_lidas}")

        notifs = await cli.obter_notificacoes()
        print(f"    Notificações recentes: {len(notifs)}")
        for n in notifs[:3]:
            print(f"      - {json.dumps(n, ensure_ascii=False)[:150]}")

        print("\n[3] Listando participações...")
        parts = await cli.listar_participacoes()
        print(f"    Total: {len(parts)}")
        for p in parts[:5]:
            print(f"      - {json.dumps(p, ensure_ascii=False)[:150]}")

    print("\n=== FIM ===")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--test-read", action="store_true", help="Testar funções READ")
    parser.add_argument("--headless", action="store_true", help="Browser sem janela")
    args = parser.parse_args()
    if args.test_read:
        asyncio.run(_cli_test_read())
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
