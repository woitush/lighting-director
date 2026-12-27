# Pokazy proponowane przez model językowy

Program ma serwer MCP. Połączony z nim model czyta, co program usłyszał w utworze, i zapisuje **propozycję** pokazu. Twojego pokazu nie zmieni: propozycję oglądasz i przyjmujesz w Edycji. Model nie ma dostępu do dymu, laserów ani do ustawień bezpieczeństwa.

Przykładowy wpis dla programów, które czytają `.mcp.json` (ścieżkę zmień na swoją):

```json
{
  "mcpServers": {
    "lightshow": {
      "command": "C:\\lighting-director\\.venv\\Scripts\\python.exe",
      "args": ["-m", "lightshow.mcp_server"],
      "env": {"PYTHONPATH": "C:\\lighting-director", "PYTHONIOENCODING": "utf-8"}
    }
  }
}
```

To samo z wiersza poleceń: `.venv\Scripts\python -m lightshow.agent --help`.

Pamiętaj, że model dostaje tytuły i ścieżki utworów z Twojej biblioteki.
