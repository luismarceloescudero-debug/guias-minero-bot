"""Cliente mínimo de la API de GitHub: solo crea issues (pedidos de mejora del bot)."""
import json
import urllib.error
import urllib.request


class GitHub:
    def __init__(self, token, repo):
        self.token, self.repo = token, repo  # repo = "dueño/nombre" (GITHUB_REPOSITORY en Actions)

    def crear_issue(self, titulo, cuerpo, etiquetas=()):
        """Devuelve la URL del issue. Si la etiqueta no se puede poner, lo crea igual sin etiqueta."""
        try:
            return self._post_issue(titulo, cuerpo, list(etiquetas))
        except RuntimeError as e:
            if etiquetas and "HTTP 422" in str(e):
                return self._post_issue(titulo, cuerpo, [])
            raise

    def _post_issue(self, titulo, cuerpo, etiquetas):
        datos = {"title": titulo, "body": cuerpo}
        if etiquetas:
            datos["labels"] = etiquetas
        req = urllib.request.Request(
            f"https://api.github.com/repos/{self.repo}/issues", data=json.dumps(datos).encode(),
            headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json",
                     "User-Agent": "guias-minero-bot"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())["html_url"]
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"GitHub issues: HTTP {e.code} {e.read()[:200]!r}") from None
        except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
            raise RuntimeError(f"GitHub issues: {type(e).__name__}: {e}") from None
